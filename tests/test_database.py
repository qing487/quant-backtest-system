import sqlite3

import pandas as pd
import pytest

from src.data.database import import_single_file, initialize_database


VALID_ROW = {
    "stock_code": "000001",
    "trade_date": "2026-08-06",
    "open": 10.0,
    "high": 11.0,
    "low": 9.0,
    "close": 10.5,
    "volume": 100.0,
    "amount": 1000.0,
    "amplitude": 20.0,
    "pct_change": 5.0,
    "change": 0.5,
    "turnover_rate": 1.0,
    "adjust_type": "qfq",
}


@pytest.fixture
def connection():
    conn = sqlite3.connect(":memory:")
    initialize_database(conn)
    try:
        yield conn
    finally:
        conn.close()


def test_schema_creates_only_required_daily_price_indexes(connection):
    indexes = {
        row[0]
        for row in connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'index' AND tbl_name = 'daily_price'
            """
        )
    }

    assert indexes == {
        "idx_date_stock",
        "idx_stock_date",
        "sqlite_autoindex_daily_price_1",
    }


def test_schema_generates_daily_price_created_at(connection):
    created_at = next(
        row
        for row in connection.execute("PRAGMA table_info('daily_price')")
        if row[1] == "created_at"
    )

    assert created_at[2] == "TEXT"
    assert created_at[3] == 1
    assert created_at[4] == "CURRENT_TIMESTAMP"


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("stock_code", "ABC"),
        ("trade_date", "20260806"),
        ("open", -1.0),
        ("high", 8.0),
        ("low", 12.0),
        ("volume", -1.0),
        ("amount", -1.0),
        ("amplitude", -1.0),
        ("turnover_rate", -1.0),
        ("adjust_type", "invalid"),
    ],
)
def test_daily_price_check_constraints_reject_dirty_data(
    connection, field, invalid_value
):
    row = {**VALID_ROW, field: invalid_value}
    placeholders = ", ".join("?" for _ in row)

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            f"INSERT INTO daily_price ({', '.join(row)}) VALUES ({placeholders})",
            tuple(row.values()),
        )


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("stock_code", "ABC"),
        ("adjust_type", "invalid"),
        ("last_trade_date", "20260806"),
        ("status", "invalid"),
        ("retry_count", -1),
    ],
)
def test_data_sync_log_check_constraints_reject_dirty_data(
    connection, field, invalid_value
):
    row = {
        "stock_code": "000001",
        "adjust_type": "qfq",
        "last_trade_date": "2026-08-06",
        "status": "pending",
        "retry_count": 0,
        field: invalid_value,
    }
    placeholders = ", ".join("?" for _ in row)

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            f"INSERT INTO data_sync_log ({', '.join(row)}) VALUES ({placeholders})",
            tuple(row.values()),
        )


def test_import_resumes_after_last_successful_trade_date(connection, tmp_path):
    csv_path = tmp_path / "000001.csv"
    rows = [
        VALID_ROW,
        {
            **VALID_ROW,
            "trade_date": "2026-08-07",
            "open": 10.5,
            "high": 11.5,
            "low": 10.0,
            "close": 11.0,
        },
    ]
    pd.DataFrame(rows).to_csv(csv_path, index=False)

    assert import_single_file(connection, csv_path, "qfq") == 2
    assert import_single_file(connection, csv_path, "qfq") == 0

    count = connection.execute("SELECT COUNT(*) FROM daily_price").fetchone()[0]
    sync_log = connection.execute(
        """
        SELECT last_trade_date, status, retry_count
        FROM data_sync_log
        WHERE stock_code = '000001' AND adjust_type = 'qfq'
        """
    ).fetchone()

    assert count == 2
    assert sync_log == ("2026-08-07", "success", 0)
