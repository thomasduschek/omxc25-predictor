"""Seed the password-protected Render pilot's DONKEY smoke-test database.

Never runs in GitHub Actions. Only the first XCSE session is imported here.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from . import db, fetch_nasdaq, import_nasdaq


def main():
    if not (Path(".").resolve() == db.ROOT and os.environ.get("RENDER") == "true"):
        raise SystemExit("Run only in the Render pilot build")
    row = fetch_nasdaq.get_universe().set_index("ticker").loc["DONKEY"]
    day = fetch_nasdaq.MAIN_MARKET_START["DONKEY"]
    db.DB_PATH = db.ROOT / "db" / "pilot_donkey.duckdb"
    with TemporaryDirectory() as raw:
        fetch_nasdaq.RAW_DIR = Path(raw)
        result = fetch_nasdaq.download_share("DONKEY", row["nasdaq_id"], as_of=day)
        if result.get("status") != "UPDATED" or result.get("rows") != 1:
            raise SystemExit("DONKEY pilot: expected one traded Main Market session")
        db.init()
        if import_nasdaq.import_file(Path(result["file"])) != ("DONKEY", 1):
            raise SystemExit("DONKEY pilot: first session did not import")
    with db.connect() as con:
        rows = con.execute(
            "SELECT date, count(*) FROM daily_market WHERE ticker = 'DONKEY' GROUP BY date"
        ).fetchall()
        if rows != [(day, 1)]:
            raise SystemExit("DONKEY pilot: unexpected date or duplicate")
    print("DONKEY pilot: verified one Main Market session in private build storage")


if __name__ == "__main__":
    main()
