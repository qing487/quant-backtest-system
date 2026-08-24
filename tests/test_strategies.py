"""Tests for the phase-one technical strategies."""

from datetime import date, timedelta

import pytest

from src.data.data_feed import Bar
from src.engine.portfolio import Portfolio, Position
from src.engine.trade import OrderSide
from src.strategy.base import StrategyContext
from src.strategy.dual_ma import DualMovingAverageStrategy
from src.strategy.mean_reversion import MeanReversionStrategy
from src.strategy.momentum import MomentumStrategy


def make_context(close: float, index: int, portfolio: Portfolio) -> StrategyContext:
    """Build a valid strategy context for a synthetic closing price."""

    return StrategyContext(
        current_time=date(2024, 1, 1) + timedelta(days=index),
        bar=Bar(
            stock_code="600519",
            trade_date=date(2024, 1, 1) + timedelta(days=index),
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1000,
            amount=close * 1000,
            amplitude=None,
            pct_change=None,
            change=None,
            turnover_rate=None,
            adjust_type="qfq",
        ),
        portfolio=portfolio,
    )


def feed_prices(strategy, prices, portfolio):
    """Call a strategy once for every synthetic close and return the orders."""

    strategy.initialize()
    return [
        strategy.on_bar(make_context(price, index, portfolio))
        for index, price in enumerate(prices)
    ]


def test_dual_moving_average_emits_buy_on_golden_cross():
    """A short average crossing above the long average should buy."""

    portfolio = Portfolio(initial_cash=10_000)
    strategy = DualMovingAverageStrategy(
        short_window=2, long_window=3, commission_rate=0
    )

    orders = feed_prices(strategy, [1, 1, 1, 3], portfolio)

    assert orders[-1] is not None
    assert orders[-1].side is OrderSide.BUY
    assert orders[-1].quantity == 3_300


def test_dual_moving_average_emits_sell_on_dead_cross():
    """A short average crossing below the long average should sell held shares."""

    portfolio = Portfolio(
        initial_cash=1_000,
        positions={
            "600519": Position(
                symbol="600519", quantity=100, average_cost=1, market_price=1
            )
        },
    )
    strategy = DualMovingAverageStrategy(short_window=2, long_window=3)

    orders = feed_prices(strategy, [3, 3, 3, 1], portfolio)

    assert orders[-1] is not None
    assert orders[-1].side is OrderSide.SELL
    assert orders[-1].quantity == 100


def test_momentum_uses_lookback_return_for_buy_and_sell():
    """Positive momentum buys without a position and negative momentum sells it."""

    buy_portfolio = Portfolio(initial_cash=10_000)
    buy_orders = feed_prices(
        MomentumStrategy(lookback=2, commission_rate=0), [10, 11, 12], buy_portfolio
    )
    assert buy_orders[-1] is not None
    assert buy_orders[-1].side is OrderSide.BUY

    sell_portfolio = Portfolio(
        initial_cash=1_000,
        positions={
            "600519": Position(
                symbol="600519", quantity=100, average_cost=1, market_price=1
            )
        },
    )
    sell_orders = feed_prices(
        MomentumStrategy(lookback=2), [12, 11, 10], sell_portfolio
    )
    assert sell_orders[-1] is not None
    assert sell_orders[-1].side is OrderSide.SELL


def test_mean_reversion_trades_at_bollinger_bands():
    """Prices outside the Bollinger bands should create entry and exit orders."""

    buy_portfolio = Portfolio(initial_cash=10_000)
    buy_orders = feed_prices(
        MeanReversionStrategy(window=3, num_std=1, commission_rate=0),
        [10, 10, 5],
        buy_portfolio,
    )
    assert buy_orders[-1] is not None
    assert buy_orders[-1].side is OrderSide.BUY

    sell_portfolio = Portfolio(
        initial_cash=1_000,
        positions={
            "600519": Position(
                symbol="600519", quantity=100, average_cost=1, market_price=1
            )
        },
    )
    sell_orders = feed_prices(
        MeanReversionStrategy(window=3, num_std=1),
        [10, 10, 15],
        sell_portfolio,
    )
    assert sell_orders[-1] is not None
    assert sell_orders[-1].side is OrderSide.SELL


def test_mean_reversion_stops_out_after_five_percent_loss():
    """A held position should be sold when the close reaches the stop loss."""

    portfolio = Portfolio(
        initial_cash=1_000,
        positions={
            "600519": Position(
                symbol="600519", quantity=100, average_cost=100, market_price=100
            )
        },
    )
    strategy = MeanReversionStrategy(window=30, stop_loss_pct=0.05)

    orders = feed_prices(strategy, [94.99], portfolio)

    assert orders[-1] is not None
    assert orders[-1].side is OrderSide.SELL
    assert orders[-1].quantity == 100


def test_mean_reversion_does_not_stop_out_at_exact_threshold():
    """A loss must exceed, rather than merely reach, the configured threshold."""

    portfolio = Portfolio(
        initial_cash=1_000,
        positions={
            "600519": Position(
                symbol="600519", quantity=100, average_cost=100, market_price=100
            )
        },
    )

    orders = feed_prices(
        MeanReversionStrategy(window=30, stop_loss_pct=0.05), [95], portfolio
    )

    assert orders[-1] is None


@pytest.mark.parametrize(
    "strategy",
    [
        lambda: DualMovingAverageStrategy(short_window=3, long_window=2),
        lambda: MomentumStrategy(lookback=0),
        lambda: MeanReversionStrategy(window=1),
        lambda: MeanReversionStrategy(num_std=0),
    ],
)
def test_strategies_reject_invalid_windows(strategy):
    """Technical strategies should reject unusable lookback windows."""

    with pytest.raises(ValueError):
        strategy()
