
from datetime import date

from src.db import connect
from src.reference_period import get_reference_period
from src.trading_calendar import trading_days
from src.c25_membership import get_membership_context


def build_historical_turnover(
    review_month,
    review_year,
):
    """
    Build a historical turnover ranking without
    applying the free-float Top-35 filter.
    """

    period = get_reference_period(
        review_month,
        review_year,
    )

    as_of = date.today()

    if period.end_date >= as_of:
        raise ValueError(
            "Historical turnover requires "
            "a completed reference period."
        )

    con = connect()

    try:
        df = con.execute(
            """
            SELECT
                d.ticker,
                COALESCE(
                    u.company,
                    d.ticker
                ) AS company,

                SUM(d.turnover)
                    AS accumulated_turnover,

                COUNT(DISTINCT d.date)
                    AS observed_days,

                MIN(d.date)
                    AS first_observation,

                MAX(d.date)
                    AS last_observation

            FROM daily_market d

            LEFT JOIN universe u
                ON u.ticker = d.ticker

            WHERE d.date BETWEEN ? AND ?

            GROUP BY
                d.ticker,
                u.company
            """,
            [
                period.start_date,
                period.end_date,
            ],
        ).df()

        if df.empty:
            raise RuntimeError(
                "No historical market data "
                "for the selected period."
            )

        df = df.sort_values(
            [
                "accumulated_turnover",
                "ticker",
            ],
            ascending=[False, True],
        ).reset_index(drop=True)

        df["turnover_rank"] = range(
            1,
            len(df) + 1,
        )

        expected_dates = set(
            trading_days(
                period.start_date,
                period.end_date,
            )
        )

        observed_dates = {
            row[0]
            for row in con.execute(
                """
                SELECT DISTINCT date
                FROM daily_market
                WHERE date BETWEEN ? AND ?
                """,
                [
                    period.start_date,
                    period.end_date,
                ],
            ).fetchall()
        }

        expected_days = len(expected_dates)

        covered_days = len(
            expected_dates & observed_dates
        )

        missing_dates = sorted(
            expected_dates - observed_dates
        )

        unexpected_dates = sorted(
            observed_dates - expected_dates
        )

        df["avg_daily_turnover"] = (
            df["accumulated_turnover"]
            / expected_days
        )

        df["observation_coverage_pct"] = (
            df["observed_days"]
            / expected_days
            * 100
        )

        membership = get_membership_context(
            con,
            period,
        )

        df["c25_before_review"] = (
            df["ticker"].isin(
                membership["baseline_members"]
            )
        )

        actual_members = membership[
            "actual_members"
        ]

        if actual_members is not None:

            df["c25_after_review"] = (
                df["ticker"].isin(
                    actual_members
                )
            )

            missing_members = sorted(
                actual_members
                - set(df["ticker"])
            )

        else:
            df["c25_after_review"] = None
            missing_members = None

        missing_baseline_members = sorted(
            membership["baseline_members"]
            - set(df["ticker"])
        )

        return {
            "period_id": period.period_id,
            "review": period.review_name,
            "methodology": period.methodology,
            "reference_start": period.start_date,
            "reference_end": period.end_date,
            "reference_date": period.reference_date,
            "effective_date": period.effective_date,

            "calculation_mode": "turnover_only",
            "top35_applied": False,

            "expected_days": expected_days,
            "observed_days": covered_days,

            "market_day_coverage_pct": (
                covered_days
                / expected_days
                * 100
            ),

            "missing_market_dates": missing_dates,
            "unexpected_market_dates": unexpected_dates,

            "securities": len(df),

            "baseline_members":
                membership["baseline_members"],

            "actual_members":
                actual_members,

            "actual_entrants":
                membership["actual_entrants"],

            "actual_exits":
                membership["actual_exits"],

            "missing_c25_members":
                missing_members,

            "missing_baseline_members":
                missing_baseline_members,

            "table": df,
        }

    finally:
        con.close()