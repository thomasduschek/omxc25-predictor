
from datetime import date

from src.db import connect
from src.free_float_quality import assess_free_float_quality

from src.reference_period import (
    get_active_reference_period,
    get_reference_period,
)

from src.projected_cutoff import (
    build_forecast,
    latest_free_float_date,
)

from src.historical_turnover import (
    build_historical_turnover,
)

from src.trading_calendar import (
    count_trading_days,
)


def analyze_period(
    review_month=None,
    review_year=None,
    *, as_of=None,
):
    """
    Select the appropriate analysis for a reference
    period based on available historical data.
    """

    today = as_of or date.today()

    if review_month is None and review_year is None:
        period = get_active_reference_period(as_of=today)

    elif review_month is not None and review_year is not None:
        period = get_reference_period(
            review_month,
            review_year,
        )

    else:
        raise ValueError(
            "Specify both review_month and review_year."
        )

    period_completed = (
        period.reference_date < today
    )

    review_completed = (
        period.effective_date <= today
    )

    metadata = {
        "period_id": period.period_id,
        "review": period.review_name,
        "methodology": period.methodology,
        "reference_start": period.start_date,
        "reference_end": period.end_date,
        "reference_date": period.reference_date,
        "effective_date": period.effective_date,
        "period_completed": period_completed,
        "review_completed": review_completed,
    }

    con = connect()

    try:
        market_row = con.execute(
            """
            SELECT MAX(date)
            FROM daily_market
            WHERE date BETWEEN ? AND ?
            """,
            [
                period.start_date,
                min(period.end_date, today),
            ],
        ).fetchone()

        market_cutoff = market_row[0]

        if market_cutoff is None:
            return {
                **metadata,
                "calculation_mode": "unavailable",
                "top35_applied": False,
                "warnings": [
                    "No market data available "
                    "for the selected period."
                ],
            }

        try:
            ff_date = latest_free_float_date(
                con,
                as_of=market_cutoff,
            )

        except RuntimeError as exc:

            if not str(exc).startswith(
                "No usable free_float_snapshot"
            ):
                raise

            ff_date = None

    finally:
        con.close()

    warnings = []

    if ff_date is not None:

        result = build_forecast(
            period.review_month,
            period.review_year,
            as_of=as_of,
        )

        mode = (
            "reconstruction"
            if period_completed
            else "forecast"
        )

        snapshot_age = (
            market_cutoff - ff_date
        ).days

        if snapshot_age > 0:
            warnings.append(
                f"Free-float snapshot predates "
                f"market cutoff by "
                f"{snapshot_age} calendar days."
            )

        expected_days = count_trading_days(
            period.start_date,
            market_cutoff,
        )

        observed_days = result["elapsed_days"]

        if observed_days != expected_days:
            warnings.append(
                "Observed trading days differ "
                "from the trading calendar."
            )

        if period_completed:

            warnings.append(
                "Historical reconstruction, "
                "not an archived forecast."
            )

            if result["remaining_days"] > 0:
                warnings.append(
                    "The reference period has ended, "
                    "but final market data are missing."
                )

        quality = assess_free_float_quality(
            result["free_float_date"]
        )

        warnings.extend(
            quality.get("warnings", [])
        )

        return {
            **result,
            **metadata,
            "free_float_quality": quality,
            "calculation_mode": mode,
            "top35_applied": True,
            "free_float_age_days": snapshot_age,
            "expected_elapsed_days": expected_days,
            "warnings": warnings,
        }

    if period.end_date < today:

        result = build_historical_turnover(
            period.review_month,
            period.review_year,
        )

        warnings.append(
            "Historical free-float data unavailable. "
            "Nasdaq Top-35 filter not applied."
        )

        if result["missing_c25_members"]:
            warnings.append(
                "Turnover data missing for historical "
                "C25 members: "
                + ", ".join(
                    result["missing_c25_members"]
                )
            )

        if result["missing_baseline_members"]:
            warnings.append(
                "Turnover data missing for members "
                "before the review: "
                + ", ".join(
                    result["missing_baseline_members"]
                )
            )

        if len(result["baseline_members"]) != 25:
            warnings.append(
                "Historical baseline contains "
                f'{len(result["baseline_members"])} '
                "members instead of 25."
            )

        if (
            result["actual_members"] is not None
            and len(result["actual_members"]) != 25
        ):
            warnings.append(
                "Historical membership after review "
                "differs from 25."
            )

        if result["missing_market_dates"]:
            warnings.append(
                "Historical market dates are missing."
            )

        if result["unexpected_market_dates"]:
            warnings.append(
                "Unexpected market dates detected."
            )

        return {
            **result,
            **metadata,
            "free_float_date": None,
            "warnings": warnings,
        }

    return {
        **metadata,
        "calculation_mode": "unavailable",
        "top35_applied": False,
        "market_cutoff": market_cutoff,
        "free_float_date": None,
        "warnings": [
            "No usable free-float snapshot "
            "available for the active period."
        ],
    }