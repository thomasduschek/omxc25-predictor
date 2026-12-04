"""Re-rank a stored Top-35 snapshot with explicit scenario inputs (read only)."""
import argparse
import csv
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch

import duckdb


def read_overrides(path, scenario):
    by_key = {}
    with path.open(newline="", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            key = row["ticker"], row["scenario"]
            factor = Decimal(row["factor"])
            if key in by_key or not factor.is_finite() or not 0 <= factor <= 1:
                raise ValueError(f"Duplicate or invalid factor: {key}")
            by_key[key] = {**row, "factor": factor}
    result = {ticker: val for (ticker, name), val in by_key.items() if name == "base"}
    result.update({ticker: val for (ticker, name), val in by_key.items() if name == scenario})
    if scenario != "base" and not any(name == scenario for _, name in by_key):
        raise ValueError(f"Unknown scenario: {scenario}")
    return result


def compare(rows, overrides, *, full=False):
    if len(rows) < 35:
        raise ValueError("Incomplete free-float snapshot")
    old_top = set()
    ranked = []
    found = set()
    for ticker, cap, old_cap, rank, factor in rows:
        if ticker in found:
            raise ValueError(f"Duplicate ticker in snapshot: {ticker}")
        found.add(ticker)
        if rank <= 35:
            old_top.add(ticker)
        override = overrides.get(ticker)
        value = Decimal(str(cap)) * override["factor"] if override else Decimal(str(old_cap))
        if not value.is_finite() or value < 0:
            raise ValueError(f"Invalid capitalization for {ticker}")
        ranked.append({"ticker": ticker, "old_rank": rank, "old_factor": factor,
                       "scenario_factor": float(override["factor"]) if override else factor,
                       "scenario_free_float_dkk": value, "review": override["quality"] if override else None})
    if len(old_top) != 35 or not overrides.keys() <= found:
        raise ValueError("Invalid production Top 35 or unknown scenario ticker")
    ranked.sort(key=lambda r: (-r["scenario_free_float_dkk"], r["ticker"]))
    new_top = {r["ticker"] for r in ranked[:35]}
    for rank, row in enumerate(ranked, 1):
        row["rank"] = rank
        row["scenario_free_float_dkk"] = round(float(row["scenario_free_float_dkk"]), 2)
    return {"added_to_top35": sorted(new_top - old_top), "removed_from_top35": sorted(old_top - new_top),
            "rankings_30_to_40_or_changed_inputs":
                [r for r in ranked if full or 30 <= r["rank"] <= 40 or r["ticker"] in overrides]}


def compare_forecasts(database, snapshot, ranked):
    """Run the existing forecast engine twice on an isolated database copy."""
    from src import db
    from src.period_analysis import analyze_period

    if database.with_suffix(database.suffix + ".wal").exists():
        raise ValueError("Use a checkpointed database copy, not a live database with an active WAL")
    with TemporaryDirectory(prefix="c25-scenario-") as tmp:
        target = Path(tmp) / "scenario.duckdb"
        copyfile(database, target)
        with patch.object(db, "DB_PATH", target):
            def call():
                result = analyze_period()
                if result.get("free_float_date") != snapshot:
                    raise ValueError("Forecast engine did not select the supplied snapshot")
                return {
                    "review": result["period_id"],
                    "market_cutoff": str(result["market_cutoff"]),
                    "cutoff_ticker": result["projected_cutoff_ticker"],
                    "entrants": result["entrants"]["ticker"].tolist(),
                    "exits": result["exits"]["ticker"].tolist(),
                }
            baseline = call()
            with db.connect() as con:
                rows = [(r["scenario_factor"], r["scenario_free_float_dkk"], r["rank"],
                         r["rank"] <= 35, snapshot, r["ticker"]) for r in ranked]
                con.execute("BEGIN")
                con.executemany("""
                    UPDATE free_float_snapshot SET free_float_factor=?, free_float_market_cap=?,
                        market_cap_rank=?, top35_eligible=?
                    WHERE as_of_date=? AND ticker=?
                """, rows)
                con.execute("COMMIT")
            return {"production_snapshot": baseline, "scenario": call()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--snapshot", type=date.fromisoformat, required=True)
    parser.add_argument("--factors", type=Path, required=True)
    parser.add_argument("--scenario", default="base")
    parser.add_argument("--forecast", action="store_true", help="Run forecast on an isolated temporary database copy")
    args = parser.parse_args()
    with duckdb.connect(str(args.db), read_only=True) as con:
        rows = con.execute("""
            SELECT ticker, market_cap, free_float_market_cap, market_cap_rank, free_float_factor
            FROM free_float_snapshot WHERE as_of_date = ?
        """, [args.snapshot]).fetchall()
    overrides = read_overrides(args.factors, args.scenario)
    result = compare(rows, overrides)
    if args.forecast:
        all_rows = compare(rows, overrides, full=True)["rankings_30_to_40_or_changed_inputs"]
        result["forecast_comparison"] = compare_forecasts(args.db, args.snapshot, all_rows)
    print(json.dumps({"snapshot": str(args.snapshot), "scenario": args.scenario,
                      **result}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
