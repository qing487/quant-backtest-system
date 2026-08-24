"""Tests for next-day-open order execution."""

from datetime import date

import pytest

from src.data.data_feed import Bar
from src.engine.broker import Broker
from src.engine.portfolio import Portfolio
from src.engine.trade import Order, OrderSide, OrderStatus, OrderType


def execution_bar(open_price: float = 11.0) -> Bar:
    """Build a valid T+1 execution Bar."""

    return Bar(
        stock_code="600519",
        trade_date=date(2024, 1, 3),
        open=open_price,
        high=max(open_price, 12.0),
        low=min(open_price, 10.0),
        close=11.5,
        volume=1000,
        amount=11500,
        amplitude=None,
        pct_change=None,
        change=None,
        turnover_rate=None,
        adjust_type="qfq",
    )


def test_broker_fills_market_order_at_next_open():
    """A market order should fill at the T+1 open and update the account."""

    portfolio = Portfolio(initial_cash=100_000)
    broker = Broker(portfolio=portfolio, commission_rate=0.0003)
    order = Order(symbol="600519", side=OrderSide.BUY, quantity=100)

    trade = broker.execute_order(order, execution_bar())

    assert trade.price == 11.0
    assert trade.commission == pytest.approx(0.33)
    assert order.status is OrderStatus.FILLED
    assert portfolio.cash == pytest.approx(98_899.67)
    assert portfolio.get_position("600519").quantity == 100


def test_broker_rejects_buy_limit_below_next_open():
    """A buy limit should reject when the T+1 open exceeds the limit."""

    portfolio = Portfolio(initial_cash=100_000)
    broker = Broker(portfolio=portfolio)
    order = Order(
        symbol="600519",
        side=OrderSide.BUY,
        quantity=100,
        order_type=OrderType.LIMIT,
        limit_price=10.5,
    )

    assert broker.execute_order(order, execution_bar(open_price=11.0)) is None
    assert order.status is OrderStatus.REJECTED
    assert portfolio.total_equity == 100_000


def test_broker_applies_slippage_stamp_duty_and_minimum_commission():
    portfolio = Portfolio(initial_cash=100_000)
    broker = Broker(
        portfolio=portfolio,
        commission_rate=0.0003,
        slippage_rate=0.01,
        stamp_duty_rate=0.001,
        minimum_commission=5,
    )
    buy = broker.execute_order(Order("600519", OrderSide.BUY, 100), execution_bar(10))
    assert buy.price == pytest.approx(10.1)
    assert buy.commission == pytest.approx(5)

    sell = broker.execute_order(Order("600519", OrderSide.SELL, 100), execution_bar(10))
    assert sell.price == pytest.approx(9.9)
    assert sell.commission == pytest.approx(5)
    assert sell.stamp_duty == pytest.approx(0.99)


def test_broker_rejects_locked_limit_up_buy():
    bar = execution_bar(11)
    bar = Bar(
        **{**bar.__dict__, "high": 11, "low": 11, "close": 11, "pct_change": 10.0}
    )
    broker = Broker(portfolio=Portfolio(initial_cash=100_000), enforce_price_limits=True)
    order = Order("600519", OrderSide.BUY, 100)

    assert broker.execute_order(order, bar) is None
    assert order.status is OrderStatus.REJECTED
