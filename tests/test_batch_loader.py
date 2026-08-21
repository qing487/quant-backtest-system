import sqlite3

import pandas as pd

from src.data.database import initialize_database
from src.factors import batch_loader


def _factor_frame(stock_code: str, pe: float = 10.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2025-12-31"]),
            "pe": [pe],
            "pb": [2.0],
            "roe": [12.0],
            "profit_growth": [8.0],
            "gross_margin": [35.0],
            "stock_code": [stock_code],
        }
    )


def test_upsert_fundamental_factors_is_idempotent():
    conn = sqlite3.connect(":memory:")
    try:
        initialize_database(conn)
        assert (
            batch_loader.upsert_fundamental_factors(conn, _factor_frame("1", pe=10.0))
            == 1
        )
        assert (
            batch_loader.upsert_fundamental_factors(
                conn, _factor_frame("000001", pe=11.0)
            )
            == 1
        )

        row = conn.execute("SELECT stock_code, pe FROM factor_values").fetchone()
        assert row == ("000001", 11.0)
    finally:
        conn.close()


def test_load_skips_existing_and_force_reloads(tmp_path, monkeypatch):
    db_path = tmp_path / "factor.db"
    calls = []

    def fake_fetch(stock_code):
        calls.append(stock_code)
        return _factor_frame(stock_code)

    with sqlite3.connect(db_path) as conn:
        initialize_database(conn)
        conn.execute(
            """
            INSERT INTO daily_price (
                stock_code, trade_date, open, high, low, close,
                volume, amount, adjust_type
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("000001", "2025-12-31", 10, 11, 9, 10.5, 100, 1000, "qfq"),
        )
        conn.commit()

    first = batch_loader.load_fundamental_factors(
        db_path=db_path,
        stock_codes=["000001"],
        delay=0,
        fetcher=fake_fetch,
    )
    second = batch_loader.load_fundamental_factors(
        db_path=db_path,
        stock_codes=["000001"],
        delay=0,
        fetcher=fake_fetch,
    )
    forced = batch_loader.load_fundamental_factors(
        db_path=db_path,
        stock_codes=["000001"],
        delay=0,
        force=True,
        fetcher=fake_fetch,
    )

    assert (first.selected, first.loaded, first.skipped) == (1, 1, 0)
    assert (second.selected, second.loaded, second.skipped) == (1, 0, 1)
    assert (forced.selected, forced.loaded, forced.skipped) == (1, 1, 0)
    assert calls == ["000001", "000001"]


def test_load_records_empty_fetches(tmp_path):
    db_path = tmp_path / "factor.db"
    with sqlite3.connect(db_path) as conn:
        initialize_database(conn)
        conn.execute(
            """
            INSERT INTO daily_price (
                stock_code, trade_date, open, high, low, close,
                volume, amount, adjust_type
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("000002", "2025-12-31", 10, 11, 9, 10.5, 100, 1000, "qfq"),
        )
        conn.commit()

    stats = batch_loader.load_fundamental_factors(
        db_path=db_path,
        stock_codes=["000002"],
        delay=0,
        fetcher=lambda _: pd.DataFrame(),
    )

    assert (stats.loaded, stats.empty, stats.failed) == (0, 1, 0)


def test_load_reads_backtest_universe_file(tmp_path):
    universe_file = tmp_path / "universe.txt"
    universe_file.write_text(
        "# current backtest universe\n600519\n000001\n600519\n", encoding="utf-8"
    )

    assert batch_loader.get_stock_codes(
        sqlite3.connect(":memory:"), universe_file=universe_file
    ) == ["000001", "600519"]
