"""List OAM issuer-name mapping candidates, never treat a match as verified."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
import re
import sys
import unicodedata

from src.free_float_sources.oam_treasury import api, load_issuers


def normalize(name):
    value = unicodedata.normalize("NFKD", name.casefold()).encode("ascii", "ignore").decode()
    value = re.sub(r"\bser(?:ie)?\.?\s*[ab]\s*$", "", value)
    value = re.sub(r"\b(a/s|aps|a/s [ab])\s*$", "", value)
    return re.sub(r"[^a-z0-9]", "", value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--universe", type=Path, default=Path("config/universe.csv"))
    parser.add_argument("--verified-pilot", type=Path, default=Path("config/oam_treasury_pilot.csv"))
    args = parser.parse_args()
    known = {ticker: identifier for identifier, tickers in load_issuers(args.verified_pilot).items()
             for ticker in tickers}
    data = api("/api/esap/config")
    issuers = next(x["options"] for x in data["components"]["filters"] if x["key"] == "IssuerFilter")
    by_name = defaultdict(list)
    by_id = {}
    for issuer in issuers:
        by_id[issuer["id"]] = issuer
        if key := normalize(issuer["label"]):
            by_name[key].append(issuer)
    outfile = csv.writer(sys.stdout)
    outfile.writerow(["ticker", "isin", "universe_name", "status", "oam_issuer_id", "oam_name"])
    with args.universe.open(newline="", encoding="utf-8-sig") as file:
        for record in csv.DictReader(file):
            ticker, isin, company = (record[k] for k in ("ticker", "isin", "company"))
            match = by_name.get(normalize(company), [])
            if ticker in known and known[ticker] in by_id:
                option = by_id[known[ticker]]
                status = "verified_pilot_issuer_only"
            elif len(match) == 1:
                option = match[0]
                status = "unverified_exact_normalized_name"
            else:
                option = {}
                status = "unmatched" if not match else "ambiguous"
            outfile.writerow([ticker, isin, company, status, option.get("id"), option.get("label")])


if __name__ == "__main__":
    main()
