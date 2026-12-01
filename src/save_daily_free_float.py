"""
Transactional storage of daily free-float valuations.
"""

import argparse
from datetime import date

import pandas as pd

from src.db import connect
from src.build_daily_free_float import (
    calculate_daily_free_float,
)


NEW_COLUMNS = {
    "price_date": "DATE",
    "close_price": "DOUBLE",
    "market_data_date": "DATE",
    "valuation_method": "VARCHAR",
    "factor_update_status": "VARCHAR",
    "factor_snapshot_date": "DATE",
    "stale_price": "BOOLEAN",
    "created_at": "TIMESTAMP",
}


def ensure_columns(con):

    for name, dtype in NEW_COLUMNS.items():

        con.execute(f"""
            ALTER TABLE free_float_snapshot
            ADD COLUMN IF NOT EXISTS
                {name} {dtype}
        """)


def validate_snapshot(df):

    if df.empty:
        raise ValueError("Empty snapshot")

    if df["ticker"].duplicated().any():
        raise ValueError("Duplicate tickers")

    if not (df["data_status"] == "COMPLETE").all():
        raise ValueError("Incomplete valuations")

    if not (
        df["market_data_status"] == "CURRENT"
    ).all():
        raise ValueError(
            "AWAITING_MARKET_DATA: "
            "Today's market data are not available"
        )

    if df["top35_eligible"].sum() != 35:
        raise ValueError("Expected 35 eligible securities")

    if df["current_c25"].sum() != 25:
        raise ValueError("Expected 25 C25 members")

    if df["as_of_date"].nunique() != 1:
        raise ValueError("Multiple snapshot dates")

    if not (
        df["free_float_market_cap"]
        .notna().all()
    ):
        raise ValueError("Missing free-float market cap")

    if (
        df.loc[
            df["top35_eligible"],
            "free_float_market_cap",
        ] <= 0
    ).any():
        raise ValueError("Invalid Top-35 valuation")

    for column in [
        "price_date",
        "share_count_date",
        "free_float_source_date",
        "factor_snapshot_date",
    ]:

        if df[column].isna().any():
            raise ValueError(
                f"Missing source dates: {column}"
            )

        if (df[column] > df["as_of_date"]).any():
            raise ValueError(
                f"Future source date: {column}"
            )


def save_snapshot(
    as_of_date=None,
    dry_run=True,
):

    df = calculate_daily_free_float(as_of_date)

    validate_snapshot(df)

    snapshot_date = (
        df["as_of_date"].iloc[0].date()
    )

    con = connect()

    try:

        con.execute("BEGIN TRANSACTION")

        ensure_columns(con)

        expected = con.execute("""
            SELECT COUNT(*) FROM universe
        """).fetchone()[0]

        if len(df) != expected:
            raise RuntimeError(
                "Snapshot does not cover full universe"
            )

        existing = con.execute("""
            SELECT COUNT(*)
            FROM free_float_snapshot
            WHERE as_of_date = ?
        """, [snapshot_date]).fetchone()[0]

        if existing:

            methods = con.execute("""
                SELECT DISTINCT valuation_method
                FROM free_float_snapshot
                WHERE as_of_date = ?
            """, [snapshot_date]).fetchall()

            if any(
                row[0] != "DAILY_MARK_TO_MARKET"
                for row in methods
            ):
                raise RuntimeError(
                    "Protected historical snapshot: "
                    f"{snapshot_date}"
                )

        history_before = con.execute("""
            SELECT COUNT(*)
            FROM free_float_snapshot
            WHERE as_of_date <> ?
        """, [snapshot_date]).fetchone()[0]

        staged = df.copy()

        staged["close_price"] = staged["close"]

        # Fully consume the previous DuckDB result.
        con.fetchall()

        con.register("daily_staging", staged)

        con.execute("""
            DELETE FROM free_float_snapshot
            WHERE as_of_date = ?
        """, [snapshot_date])

        con.execute("""
            INSERT INTO free_float_snapshot (
                as_of_date,
                ticker,
                total_shares,
                market_cap,
                free_float_factor,
                free_float_market_cap,
                market_cap_rank,
                top35_eligible,
                calculation_method,
                calculation_status,
                source_summary,
                free_float_source,
                free_float_source_date,
                free_float_source_quality,
                share_count_source,
                share_count_date,
                price_date,
                close_price,
                market_data_date,
                valuation_method,
                factor_update_status,
                factor_snapshot_date,
                stale_price,
                created_at
            )
            SELECT
                as_of_date,
                ticker,
                total_shares,
                market_cap,
                free_float_factor,
                free_float_market_cap,
                market_cap_rank,
                top35_eligible,
                calculation_method,
                data_status,
                'Daily valuation with carried-forward factor',
                free_float_source,
                free_float_source_date,
                free_float_source_quality,
                share_count_source,
                share_count_date,
                price_date,
                close_price,
                market_data_date,
                valuation_method,
                factor_update_status,
                factor_snapshot_date,
                stale_price,
                CURRENT_TIMESTAMP
            FROM daily_staging
        """)

        saved, top35 = con.execute("""
            SELECT
                COUNT(*),
                COUNT(*) FILTER (
                    WHERE top35_eligible
                )
            FROM free_float_snapshot
            WHERE as_of_date = ?
        """, [snapshot_date]).fetchone()

        history_after = con.execute("""
            SELECT COUNT(*)
            FROM free_float_snapshot
            WHERE as_of_date <> ?
        """, [snapshot_date]).fetchone()[0]

        if saved != expected:
            raise RuntimeError("Incorrect snapshot size")

        if top35 != 35:
            raise RuntimeError("Incorrect Top-35 count")

        if history_before != history_after:
            raise RuntimeError("Historical row count changed")

        print("Snapshot date:", snapshot_date)
        print("Existing rows:", existing)
        print("Calculated rows:", saved)
        print("Top 35:", top35)
        print("Historical rows preserved:", history_after)

        if dry_run:

            con.execute("ROLLBACK")

            print("PASS: Dry run completed")
            print("No changes committed")

        else:

            con.execute("COMMIT")

            print("PASS: Daily snapshot saved")

    except Exception:

        con.execute("ROLLBACK")
        print("ERROR: Transaction rolled back")
        raise

    finally:

        con.close()


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        default=None,
    )

    parser.add_argument(
        "--commit",
        action="store_true",
        help="Persist validated snapshot",
    )

    args = parser.parse_args()

    save_snapshot(
        args.as_of,
        dry_run=not args.commit,
    )


if __name__ == "__main__":
    main()
