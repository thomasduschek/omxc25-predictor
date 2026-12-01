"""
Data quality assessment for daily free-float snapshots.
"""

from datetime import date

from src.db import connect


SHARE_COUNT_WARNING_DAYS = 14
FREE_FLOAT_WARNING_DAYS = 30
CRITICAL_AGE_DAYS = 90


def assess_free_float_quality(
    snapshot_date,
):

    if isinstance(snapshot_date, str):
        snapshot_date = date.fromisoformat(
            snapshot_date[:10]
        )

    con = connect()

    try:

        columns = {
            row[0]
            for row in con.execute("""
                DESCRIBE free_float_snapshot
            """).fetchall()
        }

        required = {
            "price_date",
            "valuation_method",
            "factor_update_status",
            "stale_price",
            "factor_snapshot_date",
        }

        if not required.issubset(columns):

            return {
                "available": False,
                "warnings": [
                    "Detailed daily valuation metadata "
                    "is not available."
                ],
            }

        df = con.execute("""
            SELECT *
            FROM free_float_snapshot
            WHERE as_of_date = ?
        """, [snapshot_date]).df()

        if df.empty:

            return {
                "available": False,
                "warnings": [
                    "Free-float snapshot not found."
                ],
            }

        conflicts = con.execute("""
            SELECT DISTINCT ticker
            FROM ownership_positions
            WHERE classification_status = 'CONFLICT'
              AND as_of_date <= ?
            ORDER BY ticker
        """, [snapshot_date]).fetchall()

    finally:
        con.close()

    import pandas as pd

    as_of = pd.Timestamp(snapshot_date)

    def age_stats(column):

        dates = pd.to_datetime(
            df[column],
            errors="coerce",
        )

        ages = (as_of - dates).dt.days

        valid = ages.dropna()

        return {
            "oldest_date": (
                dates.min().date()
                if dates.notna().any()
                else None
            ),
            "newest_date": (
                dates.max().date()
                if dates.notna().any()
                else None
            ),
            "max_age_days": (
                int(valid.max())
                if not valid.empty
                else None
            ),
            "min_age_days": (
                int(valid.min())
                if not valid.empty
                else None
            ),
            "missing_dates": int(
                dates.isna().sum()
            ),
        }

    price = age_stats("price_date")

    shares = age_stats("share_count_date")

    factors = age_stats(
        "free_float_source_date"
    )

    stale_prices = df.loc[
        df["stale_price"].fillna(False),
        "ticker",
    ].tolist()

    carried_forward = int(
        (
            df["factor_update_status"]
            == "CARRIED_FORWARD"
        ).sum()
    )

    conflict_tickers = [
        row[0] for row in conflicts
    ]

    warnings = []

    for label, stats, threshold in [
        (
            "Share count data",
            shares,
            SHARE_COUNT_WARNING_DAYS,
        ),
        (
            "Free-float factors",
            factors,
            FREE_FLOAT_WARNING_DAYS,
        ),
    ]:

        age = stats["max_age_days"]

        if age is not None and age >= threshold:

            severity = (
                "CRITICAL"
                if age >= CRITICAL_AGE_DAYS
                else "WARNING"
            )

            warnings.append(
                f"{severity}: {label} "
                f"are up to {age} days old."
            )

        if stats["missing_dates"]:

            warnings.append(
                f"WARNING: {label}: "
                f"{stats['missing_dates']} "
                "missing source dates."
            )

        if (
            stats["min_age_days"] is not None
            and stats["min_age_days"] < 0
        ):

            warnings.append(
                f"CRITICAL: {label} "
                "contain future source dates."
            )

    if stale_prices:

        warnings.append(
            "Stale prices: "
            + ", ".join(stale_prices)
        )

    if conflict_tickers:

        warnings.append(
            "Unresolved ownership conflicts: "
            + ", ".join(conflict_tickers)
        )

    if carried_forward:

        warnings.append(
            f"{carried_forward} free-float factors "
            "carried forward from earlier observations."
        )

    return {
        "available": True,
        "snapshot_date": snapshot_date,
        "securities": len(df),
        "top35": int(
            df["top35_eligible"]
            .fillna(False)
            .sum()
        ),
        "price": price,
        "share_count": shares,
        "free_float": factors,
        "stale_prices": stale_prices,
        "carried_forward": carried_forward,
        "ownership_conflicts": conflict_tickers,
        "source_quality": (
            df["free_float_source_quality"]
            .fillna("UNKNOWN")
            .value_counts()
            .to_dict()
        ),
        "warnings": warnings,
    }


if __name__ == "__main__":

    import argparse
    from pprint import pprint

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--as-of",
        required=True,
        type=date.fromisoformat,
    )

    args = parser.parse_args()

    pprint(
        assess_free_float_quality(args.as_of),
        sort_dicts=False,
    )
