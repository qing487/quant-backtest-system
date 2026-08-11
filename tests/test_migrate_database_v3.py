import sqlite3

from src.data.migrate_database_v3 import migrate_database


LEGACY_SCHEMA_SQL = """
CREATE TABLE daily_price (
    stock_code TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    open REAL NOT NULL CHECK (open > 0),
    high REAL NOT NULL CHECK (high > 0),
    low REAL NOT NULL CHECK (low > 0),
    close REAL NOT NULL CHECK (close > 0),
    volume REAL NOT NULL CHECK (volume >= 0),
    amount REAL NOT NULL CHECK (amount >= 0),
    amplitude REAL,
    pct_change REAL,
    change REAL,
    turnover_rate REAL,
    adjust_type TEXT NOT NULL CHECK (adjust_type IN ('qfq', 'hfq', 'none')),
    PRIMARY KEY (stock_code, trade_date, adjust_type)
);
CREATE INDEX idx_date_stock ON daily_price(trade_date, stock_code);
CREATE INDEX idx_stock_date ON daily_price(stock_code, trade_date);
"""


def test_migration_adds_created_at_and_preserves_rows(tmp_path):
    db_path = tmp_path / "stock_data.db"
    with sqlite3.connect(db_path) as conn:
        conn.executescript(LEGACY_SCHEMA_SQL)
        conn.execute(
            """
            INSERT INTO daily_price VALUES (
                '000001', '2026-08-07', 10, 11, 9, 10,
                100, 1000, NULL, NULL, NULL, NULL, 'qfq'
            )
            """
        )

    result = migrate_database(db_path)

    assert result == {
        "already_v3": False,
        "source_rows": 1,
        "migrated_rows": 1,
    }
    with sqlite3.connect(db_path) as conn:
        created_at = conn.execute(
            "SELECT created_at FROM daily_price"
        ).fetchone()[0]
        assert created_at
        created_at_info = next(
            row
            for row in conn.execute("PRAGMA table_info('daily_price')")
            if row[1] == "created_at"
        )
        assert created_at_info[3] == 1


def test_migration_is_idempotent(tmp_path):
    db_path = tmp_path / "stock_data.db"
    with sqlite3.connect(db_path) as conn:
        conn.executescript(LEGACY_SCHEMA_SQL)
        conn.execute(
            """
            INSERT INTO daily_price VALUES (
                '000001', '2026-08-07', 10, 11, 9, 10,
                100, 1000, NULL, NULL, NULL, NULL, 'qfq'
            )
            """
        )

    migrate_database(db_path)
    result = migrate_database(db_path)

    assert result["already_v3"] is True
    assert result["source_rows"] == 1
    assert result["migrated_rows"] == 1
