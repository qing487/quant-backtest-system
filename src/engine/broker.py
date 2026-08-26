"""A 股日线回测的模拟券商。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from typing import Optional

from config.settings import DEFAULT_COMMISSION_RATE
from src.data.data_feed import Bar
from src.engine.portfolio import Portfolio
from src.engine.trade import Order, OrderSide, OrderStatus, OrderType, Trade


@dataclass
class Broker:
    """校验订单并按下一交易日开盘价模拟成交。"""

    portfolio: Portfolio
    commission_rate: float = DEFAULT_COMMISSION_RATE
    lot_size: int = 100
    slippage_rate: float = 0.0
    stamp_duty_rate: float = 0.0
    minimum_commission: float = 0.0
    enforce_price_limits: bool = False
    price_limit_pct: float = 0.10

    def __post_init__(self) -> None:
        """校验券商参数。"""

        if self.commission_rate < 0:
            raise ValueError("手续费率不能为负数")
        if self.lot_size <= 0:
            raise ValueError("交易单位必须大于 0")
        if self.slippage_rate < 0 or self.stamp_duty_rate < 0:
            raise ValueError("滑点和印花税率不能为负数")
        if self.minimum_commission < 0:
            raise ValueError("最低佣金不能为负数")
        if self.price_limit_pct <= 0 or self.price_limit_pct >= 1:
            raise ValueError("涨跌停比例必须在 0 和 1 之间")

    def execute_order(self, order: Order, execution_bar: Bar) -> Optional[Trade]:
        """使用 T+1 日开盘价执行订单。

        Args:
            order: T 日收盘后产生的订单。
            execution_bar: T+1 日 Bar。

        Returns:
            成交成功时返回 Trade；拒单时返回 None。
        """

        order.status = OrderStatus.SUBMITTED
        price = execution_bar.open * (
            1 + self.slippage_rate
            if order.side is OrderSide.BUY
            else 1 - self.slippage_rate
        )
        if order.symbol != execution_bar.stock_code:
            return self._reject(order)
        if order.side is OrderSide.BUY and order.quantity % self.lot_size != 0:
            return self._reject(order)
        if not self._limit_price_allows_fill(order, price):
            return self._reject(order)
        if not self._price_limit_allows_fill(order, execution_bar):
            return self._reject(order)

        gross_amount = price * order.quantity
        commission = max(gross_amount * self.commission_rate, self.minimum_commission)
        stamp_duty = (
            gross_amount * self.stamp_duty_rate if order.side is OrderSide.SELL else 0.0
        )
        if order.side is OrderSide.BUY:
            required_cash = gross_amount + commission
            if float(self.portfolio.cash) < required_cash:
                return self._reject(order)
        elif order.side is OrderSide.SELL:
            position = self.portfolio.get_position(order.symbol)
            if position is None or position.quantity < order.quantity:
                return self._reject(order)
        else:
            return self._reject(order)

        trade = Trade(
            order_id=order.order_id,
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            price=price,
            commission=commission,
            stamp_duty=stamp_duty,
            traded_at=datetime.combine(execution_bar.trade_date, time.min),
        )
        self.portfolio.apply_trade(trade)
        order.status = OrderStatus.FILLED
        return trade

    @staticmethod
    def _limit_price_allows_fill(order: Order, open_price: float) -> bool:
        """返回 T+1 开盘价是否满足订单限价。"""

        if order.order_type is OrderType.MARKET:
            return True
        if order.side is OrderSide.BUY:
            return open_price <= float(order.limit_price)
        return open_price >= float(order.limit_price)

    def _price_limit_allows_fill(self, order: Order, bar: Bar) -> bool:
        """拒绝开盘即封死涨跌停的订单（需行情含涨跌幅字段）。"""

        if not self.enforce_price_limits or bar.pct_change is None:
            return True
        locked_limit = abs(float(bar.pct_change)) >= self.price_limit_pct * 100 - 1e-9
        if not locked_limit or not (bar.open == bar.high == bar.low):
            return True
        if order.side is OrderSide.BUY:
            return float(bar.pct_change) < 0
        return float(bar.pct_change) > 0

    @staticmethod
    def _reject(order: Order) -> None:
        """将订单标记为拒绝并返回 None。"""

        order.status = OrderStatus.REJECTED
        return None
