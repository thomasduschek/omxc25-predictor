"""
Orchestrate the daily free-float valuation update.

Share counts are refreshed when necessary.
Existing float factors are carried forward.
"""

import argparse
import os
import subprocess
import sys

from datetime import date, datetime
from zoneinfo import ZoneInfo

from src.db import connect
from src.verify_market_coverage import verify_market_coverage

from src.trading_calendar import trading_days

from src.save_daily_free_float import save_snapshot

from src.free_float_quality import (
    assess_free_float_quality,
)


SHARE_REFRESH_DAYS = 7


def set_output(key, value):

    output_file = os.environ.get(
        "GITHUB_OUTPUT"
    )

    if output_file:

        with open(
            output_file,
            "a",
            encoding="utf-8",
        ) as handle:

            handle.write(
                f"{key}={value}\n"
            )


def share_count_status(as_of):

    con = connect()

    try:

        return con.execute("""
            WITH latest AS (
                SELECT
                    ticker,
                    MAX(snapshot_date) AS share_date
                FROM company_market_snapshot
                WHERE snapshot_date <= ?
                  AND shares > 0
                GROUP BY ticker
            )
            SELECT
                COUNT(*) AS securities,
                COUNT(l.share_date) AS covered,
                MAX(
                    DATE_DIFF(
                        'day',
                        l.share_date,
                        CAST(? AS DATE)
                    )
                ) AS max_age
            FROM universe u
            LEFT JOIN latest l
                ON u.ticker = l.ticker
        """, [
            as_of,
            as_of,
        ]).fetchone()

    finally:

        con.close()


def update_daily(dry_run=True, as_of=None):

    local_today = datetime.now(ZoneInfo("Europe/Copenhagen")).date()
    today = as_of or local_today

    print("DAILY FREE FLOAT UPDATE")
    print("=" * 72)
    print("Calculation date:", today)
    print("Dry run:", dry_run)

    set_output("snapshot_ready", "false")

    if len(trading_days(today, today)) == 0:

        print("SKIP: Nasdaq Copenhagen is closed")

        set_output("status", "MARKET_CLOSED")

        return

    con = connect()

    try:

        market_date = con.execute("""
            SELECT MAX(date)
            FROM daily_market
            WHERE date <= ?
        """, [today]).fetchone()[0]

    finally:

        con.close()

    print("Latest market date:", market_date)

    if market_date != today:

        set_output(
            "status",
            "AWAITING_MARKET_DATA",
        )

        raise RuntimeError(
            "Today's market data are not available"
        )

    verify_market_coverage(today)

    securities, covered, max_age = (
        share_count_status(today)
    )

    print("Universe:", securities)
    print("Share count coverage:", covered)
    print("Maximum share count age:", max_age)

    refresh_required = (
        covered != securities
        or max_age is None
        or max_age >= SHARE_REFRESH_DAYS
    )

    if refresh_required:

        print("Share count refresh required")

        if dry_run:

            print(
                "DRY RUN: Nasdaq refresh skipped"
            )

        elif today < local_today:

            print("Historical replay: current Nasdaq share counts are not used.")

        else:

            try:

                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "src.fetch_nasdaq_summary",
                    ],
                    check=True,
                )

            except subprocess.CalledProcessError:

                print(
                    "WARNING: Nasdaq refresh failed. "
                    "Existing share data retained."
                )

            securities, covered, max_age = (
                share_count_status(today)
            )

            print("Updated coverage:", covered)
            print("Updated maximum age:", max_age)

            if (
                covered != securities
                or max_age is None
                or max_age >= SHARE_REFRESH_DAYS
            ):

                print(
                    "WARNING: Share count refresh "
                    "incomplete"
                )

    else:

        print("PASS: Share counts sufficiently recent")

    save_snapshot(
        today,
        dry_run=dry_run,
    )

    if dry_run:

        print("PASS: Daily update dry run completed")

        set_output("status", "DRY_RUN")

        return

    quality = assess_free_float_quality(today)

    if not quality.get("available"):

        raise RuntimeError(
            "Snapshot quality assessment unavailable"
        )

    for warning in quality.get("warnings", []):

        print(warning)

    set_output("snapshot_ready", "true")
    set_output("status", "SUCCESS")

    print("PASS: Daily free-float update completed")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--commit",
        action="store_true",
    )

    parser.add_argument("--as-of", type=date.fromisoformat)
    args = parser.parse_args()

    update_daily(
        dry_run=not args.commit, as_of=args.as_of
    )
