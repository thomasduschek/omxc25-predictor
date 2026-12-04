import duckdb
import pytest

from src import db, import_nasdaq


@pytest.fixture
def database(tmp_path, monkeypatch):
    file = tmp_path / "test.duckdb"
    monkeypatch.setattr(db, "DB_PATH", file)
    return file


def market_csv(directory, body):
    path = directory / "TEST_20261204_120000.csv"
    path.write_text(
        "Nasdaq export\n"
        "Date;Opening price;High price;Low price;Closing price;Average price;Total volume;Turnover;Trades\n"
        + body, encoding="utf-8"
    )
    return path


def test_additive_migration_keeps_preexisting_row(database):
    with duckdb.connect(str(database)) as conn:
        conn.execute("""
            CREATE TABLE daily_market (date DATE,ticker VARCHAR,turnover DOUBLE,
            volume DOUBLE,trades DOUBLE,vwap DOUBLE,close DOUBLE,source_file VARCHAR,UNIQUE(date,ticker));
            INSERT INTO daily_market VALUES ('2026-11-30','TEST',100,1,1,100,100,'old.csv');
        """)
    db.init()
    db.init()
    with duckdb.connect(str(database), read_only=True) as conn:
        assert conn.execute('SELECT ticker,turnover,close,"open","high","low" FROM daily_market').fetchall() == [
            ("TEST", 100, 100, None, None, None)
        ]


def test_import_updates_ohlc_without_erasing_known_values(database, tmp_path):
    db.init()
    csv = market_csv(tmp_path,
        "2026-12-01;1,100.00;1,130.00;1,080.00;1,115.00;1,112.00;100;111200;7\n"
        "2026-12-02;;;;1100;1100;0;;0\n")
    assert import_nasdaq.import_file(csv) == ("TEST", 1)
    csv = market_csv(tmp_path,
        "2026-12-01;0;1,140.00;inf;1,118.00;1,113.00;102;113526;8\n"
        "2026-12-03;;103;;102;101;5;505;2\n")
    assert import_nasdaq.import_file(csv) == ("TEST", 2)
    with duckdb.connect(str(database), read_only=True) as conn:
        assert conn.execute('SELECT turnover,close,"open","high","low" FROM daily_market ORDER BY date').fetchall() == [
            (113526, 1118, 1100, 1140, 1080), (505, 102, None, 103, None)
        ]
