from datetime import date
import csv
import math
import sqlite3

import pytest

from src.backtest.reporting import write_daily_equity_report
from src.backtest.bollinger_tuning import tune_bollinger_strategy
from src.backtest.technical_strategy_runner import (
    TechnicalStrategyResult,
    build_strategy,
    run_technical_strategy,
    write_report,
)
from src.strategy.mean_reversion import MeanReversionStrategy
from src.strategy.momentum import MomentumStrategy


def make_db(path):
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE daily_price (stock_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, amount REAL, amplitude REAL, pct_change REAL, change REAL, turnover_rate REAL, adjust_type TEXT)")
        rows = [("600519", f"2024-01-{day:02d}", close, close + 1, close - 1, close, 1000, close * 1000, None, None, None, None, "qfq") for day, close in enumerate([10, 9, 8, 9, 10, 11], 1)]
        conn.executemany("INSERT INTO daily_price VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)


@pytest.mark.parametrize("name, expected", [("momentum", MomentumStrategy), ("mean_reversion", MeanReversionStrategy)])
def test_build_strategy(name, expected):
    assert isinstance(build_strategy(name), expected)


def test_run_and_write_report(tmp_path):
    db = tmp_path / "data.db"
    make_db(db)
    results, failures = run_technical_strategy(["600519", "000001"], date(2024, 1, 1), date(2024, 1, 6), "momentum", db)
    assert [item.stock_code for item in results] == ["600519"]
    assert failures == ["000001"]
    output = tmp_path / "report.csv"
    write_report(results, output)
    with output.open(newline="", encoding="utf-8") as handle:
        row = next(csv.DictReader(handle))
    assert set(row) == {
        "stock_code",
        "bars",
        "trades",
        "initial_equity",
        "final_equity",
        "return_rate",
        "annualized_return",
        "max_drawdown",
        "sharpe_ratio",
    }

    equity_output = tmp_path / "daily_equity.csv"
    write_daily_equity_report(results, equity_output)
    with equity_output.open(newline="", encoding="utf-8") as handle:
        equity_rows = list(csv.DictReader(handle))
    assert len(equity_rows) == results[0].bars
    assert set(equity_rows[0]) == {"stock_code", "trade_date", "equity"}


def test_unknown_strategy_rejected():
    with pytest.raises(ValueError):
        build_strategy("unknown")


def test_result_calculates_risk_metrics_from_daily_equity():
    result = TechnicalStrategyResult(
        stock_code="600519",
        bars=4,
        trades=0,
        initial_equity=100,
        final_equity=110,
        equity_history=(
            (date(2024, 1, 1), 100),
            (date(2024, 1, 2), 120),
            (date(2024, 1, 3), 90),
            (date(2024, 1, 4), 110),
        ),
    )

    assert result.max_drawdown == pytest.approx(0.25)
    assert result.annualized_return == pytest.approx((110 / 100) ** (252 / 4) - 1)
    assert math.isfinite(result.sharpe_ratio)


def test_tune_bollinger_strategy_runs_parameter_grid(tmp_path):
    db = tmp_path / "data.db"
    make_db(db)
    results, failures = tune_bollinger_strategy(
        ["600519"], date(2024, 1, 1), date(2024, 1, 6), db,
        windows=[2], std_multipliers=[1.0, 2.0]
    )
    assert [(item.window, item.num_std) for item in results] == [(2, 1.0), (2, 2.0)]
    assert all(item.stocks == 1 for item in results)
    assert failures == {(2, 1.0): [], (2, 2.0): []}
