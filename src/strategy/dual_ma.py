"""双均线交叉策略。"""

from __future__ import annotations

from typing import TYPE_CHECKING, List, Optional

from config.settings import DEFAULT_COMMISSION_RATE
from src.strategy.base import (
    BaseStrategy,
    StrategyContext,
    build_order,
)

if TYPE_CHECKING:
    from src.engine.trade import Order


class DualMovingAverageStrategy(BaseStrategy):
    """使用短期和长期简单移动平均线交叉产生交易信号。

    金叉（短均线上穿长均线）买入，死叉（短均线下穿长均线）卖出。
    信号在当前 Bar 收盘产生，由回测引擎在下一交易日开盘执行。
    """

    def __init__(
        self,
        short_window: int = 5,
        long_window: int = 20,
        lot_size: int = 100,
        commission_rate: float = DEFAULT_COMMISSION_RATE,
        name: Optional[str] = None,
    ) -> None:
        """初始化双均线策略参数。"""

        super().__init__(name=name)
        if short_window <= 0 or long_window <= 0:
            raise ValueError("均线窗口必须大于 0")
        if short_window >= long_window:
            raise ValueError("短期均线窗口必须小于长期均线窗口")
        if lot_size <= 0:
            raise ValueError("交易单位必须大于 0")
        if commission_rate < 0:
            raise ValueError("手续费率不能为负数")
        self.short_window = short_window
        self.long_window = long_window
        self.lot_size = lot_size
        self.commission_rate = commission_rate
        self._closes: List[float] = []

    def initialize(self) -> None:
        """清空历史收盘价。"""

        self._closes = []

    def on_bar(self, context: StrategyContext) -> Optional[Order]:
        """处理当前 Bar，并在均线发生交叉时产生订单。"""

        from src.engine.trade import OrderSide

        self._closes.append(context.bar.close)
        if len(self._closes) < self.long_window + 1:
            return None

        previous = self._closes[:-1]
        previous_short = sum(previous[-self.short_window :]) / self.short_window
        previous_long = sum(previous[-self.long_window :]) / self.long_window
        current_short = sum(self._closes[-self.short_window :]) / self.short_window
        current_long = sum(self._closes[-self.long_window :]) / self.long_window

        if previous_short <= previous_long and current_short > current_long:
            return build_order(
                context, OrderSide.BUY, self.lot_size, self.commission_rate
            )
        if previous_short >= previous_long and current_short < current_long:
            return build_order(
                context, OrderSide.SELL, self.lot_size, self.commission_rate
            )
        return None


# 常见简称，方便策略配置文件按名称加载。
DualMAStrategy = DualMovingAverageStrategy
