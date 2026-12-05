
import argparse
from datetime import date

from src.period_analysis import analyze_period

from src.forecast_archive import (
    save_forecast,
)


def main(as_of=None):

    print("OMXC25 DAILY FORECAST ARCHIVE")
    print("=" * 70)

    result = analyze_period(as_of=as_of)

    mode = result["calculation_mode"]

    print("Period:", result["period_id"])
    print("Methodology:", result["methodology"])
    print("Calculation mode:", mode)

    if mode != "forecast":

        for warning in result.get("warnings", []):
            print("WARNING:", warning)

        raise RuntimeError(
            "No active forecast available for archiving."
        )

    if as_of is not None and (result["market_cutoff"] != as_of or result["free_float_date"] != as_of):
        raise RuntimeError("Both market and free-float snapshots must match the requested session.")

    print("Market cutoff:", result["market_cutoff"])
    print("Free-float snapshot:", result["free_float_date"])
    print("Elapsed days:", result["elapsed_days"])
    print("Remaining days:", result["remaining_days"])

    print(
        "Projected cutoff:",
        result["projected_cutoff_ticker"],
    )

    for warning in result.get("warnings", []):
        print("WARNING:", warning)

    saved = save_forecast(result)

    print("Snapshot ID:", saved["snapshot_id"])

    if saved["created"]:
        print("SUCCESS: New forecast archived.")
    else:
        print("SUCCESS: Identical forecast already archived.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", type=date.fromisoformat)
    main(parser.parse_args().as_of)