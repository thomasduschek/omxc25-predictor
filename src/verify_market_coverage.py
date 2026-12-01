"""Verify daily Nasdaq data coverage before forecasting."""

import math
import pandas as pd

from src.db import connect, ROOT


def verify_market_coverage(as_of, raw_dir=None):

    if raw_dir is None:
        raw_dir = ROOT / "data" / "raw"

    con = connect()

    try:
        tickers = [
            row[0]
            for row in con.execute("""
                SELECT ticker
                FROM universe
                ORDER BY ticker
            """).fetchall()
        ]

        imported = {
            row[0]: (row[1], row[2])
            for row in con.execute("""
                SELECT ticker, turnover, close
                FROM daily_market
                WHERE date = ?
            """, [as_of]).fetchall()
        }

    finally:
        con.close()

    traded = []
    no_trade = []
    errors = []

    for ticker in tickers:

        path = raw_dir / (
            f"{ticker}_{as_of:%Y%m%d}_000000.csv"
        )

        try:

            if not path.exists():
                raise ValueError("Missing Nasdaq file")

            df = pd.read_csv(
                path,
                sep=";",
                skiprows=1,
                dtype=str,
                keep_default_na=False,
            )

            rows = df[
                df["Date"] == as_of.isoformat()
            ]

            if len(rows) != 1:
                raise ValueError(
                    "Expected exactly one market-date row"
                )

            row = rows.iloc[0]

            text = row["Turnover"].strip()

            if text in (
                "", "-", "None", "null", "N/A"
            ):

                if (
                    ticker in imported
                    and imported[ticker][0] != 0
                ):
                    raise ValueError(
                        "Unexpected imported turnover"
                    )

                no_trade.append(ticker)
                continue

            turnover = float(
                text.replace(",", "")
            )

            if not math.isfinite(turnover):
                raise ValueError("Invalid turnover")

            if turnover < 0:
                raise ValueError("Negative turnover")

            if ticker not in imported:
                raise ValueError("Missing imported row")

            actual_turnover, actual_close = (
                imported[ticker]
            )

            if not math.isclose(
                turnover,
                actual_turnover,
                rel_tol=1e-9,
                abs_tol=0.01,
            ):
                raise ValueError("Turnover mismatch")

            if turnover > 0:

                close = float(
                    row["Closing price"].replace(",", "")
                )

                if (
                    not math.isfinite(close)
                    or close <= 0
                    or actual_close is None
                    or not math.isclose(
                        close,
                        actual_close,
                        rel_tol=1e-9,
                        abs_tol=0.00001,
                    )
                ):
                    raise ValueError("Closing price mismatch")

                traded.append(ticker)

            else:
                no_trade.append(ticker)

        except Exception as exc:

            errors.append(
                f"{ticker}: {exc}"
            )

    print("MARKET COVERAGE")
    print("Date:", as_of)
    print("Universe:", len(tickers))
    print("Traded:", len(traded))
    print("No trades:", len(no_trade))
    print("Errors:", len(errors))

    if no_trade:
        print("No-trade securities:", ", ".join(no_trade))

    if errors:

        for error in errors:
            print("ERROR:", error)

        raise RuntimeError(
            "Incomplete market data coverage"
        )

    if not tickers:
        raise RuntimeError("Empty universe")

    print("PASS: Full Nasdaq market coverage")

    return {
        "securities": len(tickers),
        "traded": len(traded),
        "no_trade": len(no_trade),
        "errors": len(errors),
    }


if __name__ == "__main__":

    import argparse
    from datetime import date

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--as-of",
        required=True,
        type=date.fromisoformat,
    )

    args = parser.parse_args()

    verify_market_coverage(args.as_of)
