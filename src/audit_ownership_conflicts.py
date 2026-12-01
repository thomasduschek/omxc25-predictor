from pathlib import Path

import pandas as pd

from src.db import connect


ROOT = Path(__file__).resolve().parents[1]
RESEARCH_FILE = ROOT / "config" / "free_float_research.csv"


def normalize_bool(value):
    if pd.isna(value):
        return None

    value = str(value).strip().lower()

    if value in ("true", "1", "yes"):
        return True

    if value in ("false", "0", "no"):
        return False

    return None


def audit_conflicts():

    research = pd.read_csv(RESEARCH_FILE)

    research = research[
        research["data_type"] == "ownership"
    ]

    con = connect()

    conflicts = []
    matched = 0

    try:

        for _, row in research.iterrows():

            ticker = row["ticker"]
            owner = row["owner"]
            as_of = row["as_of_date"]
            source = row["source"]

            manual_float = normalize_bool(
                row["include_in_float"]
            )

            records = con.execute(
                """
                SELECT
                    owner_type,
                    include_in_float,
                    classification_method,
                    classification_reason,
                    classification_status
                FROM ownership_positions
                WHERE ticker = ?
                  AND owner = ?
                  AND as_of_date = ?
                  AND source = ?
                """,
                [ticker, owner, as_of, source],
            ).fetchall()

            if not records:

                conflicts.append({
                    "ticker": ticker,
                    "owner": owner,
                    "issue": "MISSING_RECORD",
                    "manual": manual_float,
                    "database": None,
                    "reason": "No matching database record",
                })

                continue

            if len(records) != 1:

                conflicts.append({
                    "ticker": ticker,
                    "owner": owner,
                    "issue": "DUPLICATE_RECORD",
                    "manual": manual_float,
                    "database": None,
                    "reason": f"{len(records)} matching rows",
                })

                continue

            record = records[0]

            if record[1] != manual_float:

                conflicts.append({
                    "ticker": ticker,
                    "owner": owner,
                    "issue": "CLASSIFICATION_CONFLICT",
                    "manual": manual_float,
                    "database": record[1],
                    "reason": record[3],
                })

            else:
                matched += 1

    finally:
        con.close()

    print("OWNERSHIP CLASSIFICATION AUDIT")
    print("=" * 72)

    print("Manual ownership records:", len(research))
    print("Matching classifications:", matched)
    print("Conflicts:", len(conflicts))

    for item in conflicts:

        print("\n" + "-" * 72)

        for key, value in item.items():
            print(f"{key:12}: {value}")

    return conflicts


if __name__ == "__main__":
    audit_conflicts()
