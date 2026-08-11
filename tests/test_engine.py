"""Tests for the backtest core domain models."""

from datetime import date

import pytest

from src.engine.engine import BacktestConfig, BacktestEngine, EngineState
from src.engine.portfolio import Portfolio, Position
from src.engine.trade import Order, OrderSide, OrderType, Trade
from src.strategy.base import BaseStrategy, StrategyContext


class HoldStrategy(BaseStrategy):
    """Return no order and hold the current portfolio."""

    def on_bar(self, context: StrategyContext):
        """Return no order for the current bar."""

        return None


def test_engine_initializes_core_components():
    """Engine should initialize an account from immutable configuration."""

    config = BacktestConfig(date(2024, 1, 1), date(2024, 12, 31))
    engine = BacktestEngine(config=config, strategy=HoldStrategy())

    assert engine.state is EngineState.CREATED
    assert engine.portfolio.initial_cash == 1_000_000
    assert engine.portfolio.total_equity == 1_000_000
    assert engine.orders == []
    assert engine.trades == []


def test_portfolio_calculates_market_value_and_equity():
    """Portfolio valuation should include cash and all positions."""

    portfolio = Portfolio(
        initial_cash=100_000,
        cash=50_000,
        positions={
            "600519": Position(
                symbol="600519",
                quantity=100,
                average_cost=1_400,
                market_price=1_500,
            )
        },
    )

    assert portfolio.market_value == 150_000
    assert portfolio.total_equity == 200_000
    assert portfolio.get_position("600519").unrealized_pnl == 10_000


def test_order_and_trade_validate_financial_fields():
    """Order and trade should reject invalid financial values."""

    order = Order(
        symbol="600519",
        side=OrderSide.BUY,
        quantity=100,
        order_type=OrderType.LIMIT,
        limit_price=1_500,
    )
    trade = Trade(
        order_id=order.order_id,
        symbol=order.symbol,
        side=order.side,
        quantity=100,
        price=1_498,
        commission=5,
    )

    assert trade.gross_amount == 149_800
    with pytest.raises(ValueError, match="订单数量"):
        Order(symbol="600519", side=OrderSide.BUY, quantity=0)


def test_backtest_config_rejects_reversed_dates():
    """Configuration should reject an inverted date range."""

    with pytest.raises(ValueError, match="开始日期"):
        BacktestConfig(date(2024, 2, 1), date(2024, 1, 1))
