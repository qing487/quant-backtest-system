import sqlite3
from datetime import date, timedelta

from src.backtest.cross_sectional_momentum import (
    run_cross_sectional_momentum,
    run_parameter_sensitivity,
)


def test_cross_sectional_momentum_ranks_and_rebalances(tmp_path):
    db = tmp_path / "prices.db"
    with sqlite3.connect(db) as connection:
        connection.execute(
            "CREATE TABLE daily_price (stock_code TEXT, trade_date TEXT, close REAL, adjust_type TEXT)"
        )
        rows = []
        for day in range(8):
            trade_date = (date(2024, 1, 1) + timedelta(days=day)).isoformat()
            rows.extend([
                ("000001", trade_date, 10 + day, "qfq"),
                ("000002", trade_date, 10 + day * 0.1, "qfq"),
            ])
        connection.executemany("INSERT INTO daily_price VALUES (?, ?, ?, ?)", rows)

    result = run_cross_sectional_momentum(
        ["000001", "000002"], date(2024, 1, 1), date(2024, 1, 8), db,
        lookback=2, rebalance_period=2, top_n=1,
        commission_rate=0, stamp_duty_rate=0,
    )

    assert result.stock_count == 2
    assert result.missing_codes == ()
    assert result.return_rate > 0


def test_parameter_sensitivity_reuses_requested_grid(tmp_path):
    db = tmp_path / "prices.db"
    with sqlite3.connect(db) as connection:
        connection.execute(
            "CREATE TABLE daily_price (stock_code TEXT, trade_date TEXT, close REAL, adjust_type TEXT)"
        )
        rows = []
        for day in range(12):
            trade_date = (date(2024, 1, 1) + timedelta(days=day)).isoformat()
            rows.extend([
                ("000001", trade_date, 10 + day, "qfq"),
                ("000002", trade_date, 10 + day * 0.1, "qfq"),
            ])
        connection.executemany("INSERT INTO daily_price VALUES (?, ?, ?, ?)", rows)

    results = run_parameter_sensitivity(
        ["000001", "000002"], date(2024, 1, 1), date(2024, 1, 12), db,
        lookbacks=[2, 4], top_ns=[1, 2], rebalance_period=2,
    )

    assert [(item.result.lookback, item.result.top_n) for item in results] == [
        (2, 1), (2, 2), (4, 1), (4, 2)
    ]
