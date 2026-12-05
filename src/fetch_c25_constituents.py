import argparse
from datetime import date
from io import BytesIO
import sys

import pandas as pd
import requests

from src.db import connect


INDEX_CODE = "OMXC25"

URL_TEMPLATE = (
    "https://indexes.nasdaq.com/"
    "Index/ExportWeightings/{index_code}"
    "?tradeDate={trade_date}T00:00:00.000"
    "&timeOfDay=SOD"
)


def download_official_c25(as_of=None):
    today = as_of or date.today()

    url = URL_TEMPLATE.format(
        index_code=INDEX_CODE,
        trade_date=today.strftime("%Y-%m-%d"),
    )

    headers = {
        "User-Agent": (
            "Mozilla/5.0 "
            "(Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 "
            "Chrome/120 Safari/537.36"
        ),
        "Referer": "https://indexes.nasdaq.com/",
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=60,
    )

    response.raise_for_status()

    raw = pd.read_excel(
        BytesIO(response.content),
        sheet_name="Weightings",
        header=None,
    )

    # Find rækken med de faktiske kolonneoverskrifter.
    header_row = None

    for i, row in raw.iterrows():
        values = [
            str(value).strip()
            for value in row.tolist()
            if pd.notna(value)
        ]

        if (
            "Company Name" in values
            and "Security Symbol" in values
        ):
            header_row = i
            break

    if header_row is None:
        raise RuntimeError(
            "Could not find Nasdaq weighting headers."
        )

    df = pd.read_excel(
        BytesIO(response.content),
        sheet_name="Weightings",
        header=header_row,
    )

    if "Security Symbol" not in df.columns:
        raise RuntimeError(
            "Security Symbol column missing."
        )

    df = df[
        ["Company Name", "Security Symbol"]
    ].copy()

    df = df.dropna(
        subset=["Security Symbol"]
    )

    df["Security Symbol"] = (
        df["Security Symbol"]
        .astype(str)
        .str.strip()
    )

    df["Company Name"] = (
        df["Company Name"]
        .astype(str)
        .str.strip()
    )

    df = df[
        df["Security Symbol"] != ""
    ]

    df = df.drop_duplicates(
        subset=["Security Symbol"]
    )

    return df.reset_index(drop=True), url


def get_expected_c25(as_of=None):
    as_of = as_of or date.today()
    con = connect()

    rows = con.execute(
        """
        SELECT ticker
        FROM c25_membership_history
        WHERE valid_from <= ? AND (valid_to IS NULL OR valid_to >= ?)
        ORDER BY ticker
        """,
        [as_of, as_of]
    ).fetchall()

    con.close()

    return {
        row[0]
        for row in rows
    }


def main(as_of=None):

    print("OFFICIAL OMXC25 CONSTITUENT CHECK")
    print("=" * 72)

    try:
        official_df, url = download_official_c25(as_of)

        official = set(
            official_df["Security Symbol"]
        )

        expected = get_expected_c25(as_of)

        print("Source:", url)
        print("Official securities:", len(official))
        print("Local securities:", len(expected))

        if len(official) != 25:
            print("ERROR: Invalid official component count.")
            return 3

        added = official - expected
        removed = expected - official

        print()
        print("Official OMXC25 members:")

        for ticker in sorted(official):
            print("  ", ticker)

        print()
        print("Added:", ", ".join(sorted(added)) or "None")
        print("Removed:", ", ".join(sorted(removed)) or "None")

        if added or removed:
            print("WARNING: OMXC25 membership differs.")
            return 2

        print("SUCCESS: Official OMXC25 membership matches.")
        return 0

    except Exception as exc:
        print(
            f"ERROR: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--strict", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--as-of", type=date.fromisoformat)
    sys.exit(main(parser.parse_args().as_of))