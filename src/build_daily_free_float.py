"""
Daily mark-to-market calculation of free-float market cap.

Existing float factors are carried forward without
changing their original source dates or quality.
"""

import argparse
from datetime import date

import numpy as np
import pandas as pd

from src.db import connect
from src.build_free_float_snapshot import (
    latest_share_capital,
)


def calculate_daily_free_float(
    as_of_date=None,
):

    con = connect()

    try:

        if as_of_date is None:

            as_of_date = con.execute("""
                SELECT MAX(date)
                FROM daily_market
            """).fetchone()[0]

        if as_of_date is None:
            raise RuntimeError("No market data available")

        if as_of_date > date.today():
            raise ValueError("Future calculation date")

        market_date = con.execute("""
            SELECT MAX(date)
            FROM daily_market
            WHERE date <= ?
        """, [as_of_date]).fetchone()[0]

        if market_date is None:
            raise RuntimeError("No eligible market data")

        snapshot_columns = {
            row[0]
            for row in con.execute(
                "DESCRIBE free_float_snapshot"
            ).fetchall()
        }

        factor_origin = (
            "COALESCE(f.factor_snapshot_date, f.as_of_date)"
            if "factor_snapshot_date" in snapshot_columns
            else "f.as_of_date"
        )

        df = con.execute(f"""
            WITH prices AS (
                SELECT
                    ticker,
                    date AS price_date,
                    close
                FROM daily_market
                WHERE date <= ?
                  AND close > 0
                  AND isfinite(close)
                QUALIFY ROW_NUMBER() OVER (
                    PARTITION BY ticker
                    ORDER BY date DESC
                ) = 1
            ),
            factors AS (
                SELECT *
                FROM free_float_snapshot
                WHERE as_of_date <= ?
                  AND free_float_factor BETWEEN 0 AND 1
                  AND (
                      free_float_source_date IS NULL
                      OR free_float_source_date <= ?
                  )
                QUALIFY ROW_NUMBER() OVER (
                    PARTITION BY ticker
                    ORDER BY as_of_date DESC
                ) = 1
            )
            SELECT
                u.ticker,
                EXISTS (
                    SELECT 1
                    FROM c25_membership_history h
                    WHERE h.ticker = u.ticker
                      AND h.valid_from <= ?
                      AND (
                          h.valid_to IS NULL
                          OR h.valid_to >= ?
                      )
                ) AS current_c25,
                p.price_date,
                p.close,
                {factor_origin} AS factor_snapshot_date,
                f.free_float_factor,
                f.free_float_source,
                f.free_float_source_date,
                f.free_float_source_quality,
                f.calculation_method,
                f.market_cap_rank AS previous_rank,
                f.top35_eligible AS previous_top35
            FROM universe u
            LEFT JOIN prices p
                ON p.ticker = u.ticker
            LEFT JOIN factors f
                ON f.ticker = u.ticker
            ORDER BY u.ticker
        """, [
            as_of_date,
            as_of_date,
            as_of_date,
            as_of_date,
            as_of_date,
        ]).df()

        if df.empty:
            raise RuntimeError("Empty universe")

        if df["ticker"].duplicated().any():
            raise RuntimeError("Duplicate universe tickers")

        share_counts = []
        share_dates = []
        share_sources = []

        for ticker in df["ticker"]:

            shares = latest_share_capital(
                con,
                ticker,
                as_of_date,
            )

            if shares is None:

                share_counts.append(None)
                share_dates.append(None)
                share_sources.append(None)

            else:

                share_counts.append(shares["shares"])
                share_dates.append(shares["date"])
                share_sources.append(shares["method"])

        df["total_shares"] = share_counts

        df["share_count_date"] = pd.to_datetime(
            share_dates
        )

        df["share_count_source"] = share_sources

    finally:
        con.close()

    df["as_of_date"] = pd.Timestamp(as_of_date)

    df["market_data_date"] = pd.Timestamp(market_date)

    df["market_data_status"] = (
        "CURRENT"
        if market_date == as_of_date
        else "AWAITING_MARKET_DATA"
    )


    df["price_date"] = pd.to_datetime(
        df["price_date"]
    )

    df["free_float_source_date"] = pd.to_datetime(
        df["free_float_source_date"]
    )

    df["factor_snapshot_date"] = pd.to_datetime(
        df["factor_snapshot_date"]
    )

    df["price_age_days"] = (
        df["as_of_date"] - df["price_date"]
    ).dt.days

    df["share_count_age_days"] = (
        df["as_of_date"] - df["share_count_date"]
    ).dt.days

    df["free_float_age_days"] = (
        df["as_of_date"]
        - df["free_float_source_date"]
    ).dt.days

    df["stale_price"] = (
        df["price_date"] < pd.Timestamp(market_date)
    )

    for column in [
        "price_age_days",
        "share_count_age_days",
        "free_float_age_days",
    ]:

        if (df[column] < 0).any():
            raise RuntimeError(
                f"Future source date detected: {column}"
            )

    valid = (
        df["close"].notna()
        & df["total_shares"].notna()
        & df["free_float_factor"].notna()
        & df["free_float_source_date"].notna()
        & df["share_count_date"].notna()
        & (df["close"] > 0)
        & (df["total_shares"] > 0)
        & df["free_float_factor"].between(0, 1)
    )

    df["market_cap"] = np.where(
        valid,
        df["close"] * df["total_shares"],
        np.nan,
    )

    df["free_float_market_cap"] = (
        df["market_cap"]
        * df["free_float_factor"]
    )

    df["valuation_method"] = "DAILY_MARK_TO_MARKET"

    df["factor_update_status"] = "CARRIED_FORWARD"

    df["data_status"] = np.where(
        valid,
        "COMPLETE",
        "MISSING_DATA",
    )

    df = df.sort_values(
        ["free_float_market_cap", "ticker"],
        ascending=[False, True],
        na_position="last",
    ).reset_index(drop=True)

    df["market_cap_rank"] = pd.Series(
        range(1, len(df) + 1),
        dtype="Int64",
    )

    df.loc[
        df["data_status"] != "COMPLETE",
        "market_cap_rank",
    ] = pd.NA

    df["top35_eligible"] = (
        df["market_cap_rank"] <= 35
    ).fillna(False)

    df["rank_change"] = (
        df["previous_rank"]
        - df["market_cap_rank"]
    )

    return df


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=None,
    )

    args = parser.parse_args()

    df = calculate_daily_free_float(
        args.as_of
    )

    df["market_cap_bn"] = (
        df["market_cap"] / 1e9
    )

    df["ffmc_bn"] = (
        df["free_float_market_cap"] / 1e9
    )

    columns = [
        "market_cap_rank",
        "previous_rank",
        "rank_change",
        "ticker",
        "current_c25",
        "close",
        "total_shares",
        "free_float_factor",
        "market_cap_bn",
        "ffmc_bn",
        "price_date",
        "share_count_date",
        "free_float_source_date",
    ]

    print("DAILY FREE FLOAT CALCULATION")
    print("=" * 100)

    print(
        "Calculation date:",
        df["as_of_date"].iloc[0].date(),
    )

    print("\n=== TOP 45 ===")

    print(
        df.head(45)[columns]
        .round({
            "market_cap_bn": 3,
            "ffmc_bn": 3,
        })
        .to_string(index=False)
    )

    print("\n=== ENTERING TOP 35 ===")

    print(
        df[
            df["top35_eligible"]
            & ~df["previous_top35"].fillna(False)
        ][columns].to_string(index=False)
    )

    print("\n=== LEAVING TOP 35 ===")

    print(
        df[
            ~df["top35_eligible"]
            & df["previous_top35"].fillna(False)
        ][columns].to_string(index=False)
    )

    print("\n=== DATA QUALITY ===")

    print("Universe:", len(df))

    print(
        "Complete valuations:",
        (df["data_status"] == "COMPLETE").sum(),
    )

    print("Top 35:", df["top35_eligible"].sum())

    print("Stale prices:", df["stale_price"].sum())

    print(
        "Missing valuations:",
        (df["data_status"] != "COMPLETE").sum(),
    )

    print("\n=== SOURCE AGE SUMMARY ===")

    print(
        df[[
            "price_age_days",
            "share_count_age_days",
            "free_float_age_days",
        ]].describe().to_string()
    )

    print("\n=== STALE PRICES ===")

    print(
        df[df["stale_price"]][[
            "ticker",
            "price_date",
            "price_age_days",
        ]].to_string(index=False)
    )

    assert (
        df["data_status"] == "COMPLETE"
    ).all(), "Incomplete valuation coverage"

    assert df["top35_eligible"].sum() == 35

    print("\nPASS: Daily calculation completed")
    print("No database changes")


if __name__ == "__main__":
    main()
