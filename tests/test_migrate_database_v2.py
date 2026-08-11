import sqlite3

import pytest

from src.data.migrate_database_v2 import migrate_database


LEGACY_SCHEMA_SQL = """
CREATE TABLE daily_price (
    stock_code TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    amount REAL,
    amplitude REAL,
    pct_change REAL,
    change REAL,
    turnover_rate REAL,
    adjust_type TEXT NOT NULL,
    PRIMARY KEY (stock_code, trade_date, adjust_type)
);
CREATE INDEX idx_stock_code ON daily_price(stock_code);
CREATE INDEX idx_trade_date ON daily_price(trade_date);
CREATE INDEX idx_adjust_type ON daily_price(adjust_type);
"""


def test_migration_normalizes_codes_and_quarantines_invalid_rows(tmp_path):
    db_path = tmp_path / "stock_data.db"
    with sqlite3.connect(db_path) as conn:
        conn.executescript(LEGACY_SCHEMA_SQL)
        conn.executemany(
            """
            INSERT INTO daily_price VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            [
                (
                    "1",
                    "2026-08-07",
                    10.0,
                    11.0,
                    9.0,
                    10.5,
                    100.0,
                    1000.0,
                    20.0,
                    5.0,
                    0.5,
                    1.0,
                    "qfq",
                ),
                (
                    "920030",
                    "2026-08-07",
                    0.0,
                    0.0,
                    0.0,
                    0.0,
                    100.0,
                    1000.0,
                    None,
                    None,
                    None,
                    None,
                    "qfq",
                ),
            ],
        )

    result = migrate_database(db_path)

    assert result == {
        "already_v2": False,
        "source_rows": 2,
        "migrated_rows": 1,
        "rejected_rows": 1,
    }
    with sqlite3.connect(db_path) as conn:
        assert conn.execute(
            "SELECT stock_code FROM daily_price"
        ).fetchone() == ("000001",)
        assert conn.execute(
            "SELECT stock_code, rejection_reason FROM daily_price_rejected"
        ).fetchone() == ("920030", "invalid_ohlc_price")
        assert conn.execute(
            """
            SELECT last_trade_date, status
            FROM data_sync_log
            WHERE stock_code = '000001' AND adjust_type = 'qfq'
            """
        ).fetchone() == ("2026-08-07", "success")

        indexes = {
            row[1]
            for row in conn.execute("PRAGMA index_list('daily_price')")
        }
        assert indexes == {
            "idx_date_stock",
            "idx_stock_date",
            "sqlite_autoindex_daily_price_1",
        }

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO daily_price (
                    stock_code, trade_date, open, high, low, close,
                    volume, amount, amplitude, pct_change, change,
                    turnover_rate, adjust_type
                ) VALUES (
                    '000002', '2026-08-07', -1, 11, 9, 10,
                    100, 1000, NULL, NULL, NULL, NULL, 'qfq'
                )
                """
            )


def test_migration_is_idempotent(tmp_path):
    db_path = tmp_path / "stock_data.db"
    with sqlite3.connect(db_path) as conn:
        conn.executescript(LEGACY_SCHEMA_SQL)
        conn.execute(
            """
            INSERT INTO daily_price VALUES (
                '600519', '2026-08-07', 10, 11, 9, 10,
                100, 1000, NULL, NULL, NULL, NULL, 'none'
            )
            """
        )

    migrate_database(db_path)
    result = migrate_database(db_path)

    assert result["already_v2"] is True
    assert result["source_rows"] == 1
    assert result["migrated_rows"] == 1
    assert result["rejected_rows"] == 0
