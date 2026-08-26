"""买入持有策略。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from config.settings import DEFAULT_COMMISSION_RATE
from src.strategy.base import BaseStrategy, StrategyContext

if TYPE_CHECKING:
    from src.engine.trade import Order


class BuyAndHoldStrategy(BaseStrategy):
    """第一根 Bar 收盘后使用可用资金产生一次买入订单。"""

    def __init__(
        self,
        lot_size: int = 100,
        commission_rate: float = DEFAULT_COMMISSION_RATE,
        name: Optional[str] = None,
    ) -> None:
        """初始化买入持有策略。

        Args:
            lot_size: A 股买入交易单位。
            commission_rate: 用于估算可买数量的手续费率。
            name: 策略显示名称。

        Raises:
            ValueError: 交易单位或手续费率非法。
        """

        super().__init__(name=name)
        if lot_size <= 0:
            raise ValueError("交易单位必须大于 0")
        if commission_rate < 0:
            raise ValueError("手续费率不能为负数")
        self.lot_size = lot_size
        self.commission_rate = commission_rate
        self._has_submitted = False

    def initialize(self) -> None:
        """重置订单提交状态。"""

        self._has_submitted = False

    def on_bar(self, context: StrategyContext) -> Optional[Order]:
        """第一根 Bar 收盘后生成尽量使用全部资金的买入订单。

        Args:
            context: 当前 Bar 和账户状态。

        Returns:
            首次调用时返回买入订单；资金不足一手或已提交时返回 None。
        """

        from src.engine.trade import Order, OrderSide

        if self._has_submitted:
            return None

        estimated_unit_cost = context.bar.close * (1 + self.commission_rate)
        lots = int(
            float(context.portfolio.cash) // (estimated_unit_cost * self.lot_size)
        )
        quantity = lots * self.lot_size
        self._has_submitted = True
        if quantity <= 0:
            return None
        return Order(
            symbol=context.bar.stock_code,
            side=OrderSide.BUY,
            quantity=quantity,
        )
