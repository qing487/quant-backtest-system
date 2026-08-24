import pandas as pd
import pytest

from src.visualization.equity_curve import load_equal_weight_buy_hold_nav, load_equal_weight_nav


def test_load_equal_weight_nav_fills_missing_history_as_cash(tmp_path):
    source = tmp_path / "daily_equity.csv"
    pd.DataFrame(
        {
            "stock_code": ["000001", "000001", "000002"],
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-02"],
            "equity": [1_000_000, 1_100_000, 1_200_000],
        }
    ).to_csv(source, index=False)

    nav = load_equal_weight_nav(source)

    assert nav.loc["2024-01-01"] == pytest.approx(1.0)
    assert nav.loc["2024-01-02"] == pytest.approx(1.15)


def test_load_equal_weight_nav_rejects_duplicate_dates(tmp_path):
    source = tmp_path / "daily_equity.csv"
    pd.DataFrame(
        {
            "stock_code": ["000001", "000001"],
            "trade_date": ["2024-01-01", "2024-01-01"],
            "equity": [1_000_000, 1_100_000],
        }
    ).to_csv(source, index=False)

    with pytest.raises(ValueError, match="重复"):
        load_equal_weight_nav(source)


def test_load_equal_weight_buy_hold_nav_uses_first_price_and_equal_weights(tmp_path):
    import sqlite3

    db = tmp_path / "prices.db"
    with sqlite3.connect(db) as connection:
        connection.execute(
            "CREATE TABLE daily_price (stock_code TEXT, trade_date TEXT, close REAL, adjust_type TEXT)"
        )
        connection.executemany(
            "INSERT INTO daily_price VALUES (?, ?, ?, ?)",
            [
                ("000001", "2024-01-01", 10, "qfq"),
                ("000001", "2024-01-02", 12, "qfq"),
                ("000002", "2024-01-01", 20, "qfq"),
                ("000002", "2024-01-02", 18, "qfq"),
            ],
        )

    nav = load_equal_weight_buy_hold_nav(
        db, ["000001", "000002"], "2024-01-01", "2024-01-02"
    )

    assert nav.iloc[0] == pytest.approx(1.0 - 0.0003)
    assert nav.iloc[1] == pytest.approx(((1.2 + 0.9) / 2) * (1 - 0.0003) * (1 - 0.0005))


def test_load_equal_weight_buy_hold_nav_applies_entry_and_exit_costs(tmp_path):
    import sqlite3

    db = tmp_path / "prices.db"
    with sqlite3.connect(db) as connection:
        connection.execute(
            "CREATE TABLE daily_price (stock_code TEXT, trade_date TEXT, close REAL, adjust_type TEXT)"
        )
        connection.executemany(
            "INSERT INTO daily_price VALUES (?, ?, ?, ?)",
            [("000001", "2024-01-01", 10, "qfq"), ("000001", "2024-01-02", 12, "qfq")],
        )

    nav = load_equal_weight_buy_hold_nav(
        db, ["000001"], "2024-01-01", "2024-01-02",
        commission_rate=0.01, stamp_duty_rate=0.02,
    )

    assert nav.iloc[0] == pytest.approx(0.99)
    assert nav.iloc[1] == pytest.approx(1.2 * 0.99 * 0.98)
