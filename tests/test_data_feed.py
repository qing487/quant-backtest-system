"""Tests for the SQLite daily DataFeed."""

import sqlite3
from datetime import date

import pytest

from src.data.data_feed import DataFeed


def create_daily_price_database(path) -> None:
    """Create a minimal daily_price table with two ordered rows."""

    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE daily_price (
                stock_code TEXT,
                trade_date TEXT,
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
                adjust_type TEXT
            )
            """
        )
        connection.executemany(
            """
            INSERT INTO daily_price VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("600519", "2024-01-03", 11, 13, 10, 12, 100, 1200, None, None, None, None, "qfq"),
                ("600519", "2024-01-02", 10, 12, 9, 11, 90, 990, 3, 1, 0.1, 0.2, "qfq"),
            ],
        )


def test_data_feed_loads_ordered_date_bars(tmp_path):
    """DataFeed should query SQLite and return immutable Bars in date order."""

    db_path = tmp_path / "prices.db"
    create_daily_price_database(db_path)

    feed = DataFeed(db_path).load_stock_data(
        "600519",
        start_date=date(2024, 1, 2),
        end_date=date(2024, 1, 3),
        adjust_type="qfq",
    )

    assert len(feed) == 2
    assert feed.next().trade_date == date(2024, 1, 2)
    assert feed.next().trade_date == date(2024, 1, 3)
    assert feed.next() is None
    feed.reset()
    assert feed.next().stock_code == "600519"


def test_data_feed_rejects_empty_query(tmp_path):
    """DataFeed should reject a valid query with no matching rows."""

    db_path = tmp_path / "prices.db"
    create_daily_price_database(db_path)

    with pytest.raises(ValueError, match="未查询到行情"):
        DataFeed(db_path).load_stock_data("000001", adjust_type="qfq")
