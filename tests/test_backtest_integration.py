"""Integration test for the minimum buy-and-hold backtest."""

import sqlite3
from datetime import date

import pytest

from src.data.data_feed import DataFeed
from src.engine.engine import BacktestConfig, BacktestEngine, EngineState
from src.engine.trade import OrderStatus
from src.strategy.buy_hold import BuyAndHoldStrategy


def create_backtest_database(path) -> None:
    """Create three deterministic Bars for the integration test."""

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
            "INSERT INTO daily_price VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("600519", "2024-01-02", 9.5, 10.5, 9.0, 10.0, 100, 1000, None, None, None, None, "qfq"),
                ("600519", "2024-01-03", 10.0, 12.0, 9.5, 11.5, 120, 1380, None, None, None, None, "qfq"),
                ("600519", "2024-01-04", 12.0, 13.0, 11.5, 12.5, 130, 1625, None, None, None, None, "qfq"),
            ],
        )


def test_buy_and_hold_signals_on_first_bar_and_fills_next_open(tmp_path):
    """The strategy should signal on T and fill at the T+1 open."""

    db_path = tmp_path / "backtest.db"
    create_backtest_database(db_path)
    config = BacktestConfig(
        start_date=date(2024, 1, 2),
        end_date=date(2024, 1, 4),
        initial_cash=100_000,
        commission_rate=0.0003,
        lot_size=100,
    )
    feed = DataFeed(db_path).load_stock_data(
        "600519", config.start_date, config.end_date, "qfq"
    )
    strategy = BuyAndHoldStrategy(
        lot_size=config.lot_size,
        commission_rate=config.commission_rate,
    )
    engine = BacktestEngine(config=config, strategy=strategy, data_feed=feed)

    engine.run()

    assert engine.state is EngineState.FINISHED
    assert len(engine.orders) == 1
    assert len(engine.trades) == 1
    assert engine.orders[0].status is OrderStatus.FILLED
    assert engine.trades[0].price == 10.0
    assert engine.trades[0].traded_at.date() == date(2024, 1, 3)
    assert engine.trades[0].quantity == 9_900
    assert engine.trades[0].commission == pytest.approx(29.70)
    assert engine.portfolio.cash == pytest.approx(970.30)
    assert engine.portfolio.get_position("600519").quantity == 9_900
    assert engine.portfolio.get_position("600519").market_price == 12.5
    assert engine.portfolio.total_equity == pytest.approx(124_720.30)
