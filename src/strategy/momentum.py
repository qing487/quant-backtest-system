"""动量策略。"""

from __future__ import annotations

from typing import TYPE_CHECKING, List, Optional

from config.settings import DEFAULT_COMMISSION_RATE
from src.strategy.base import BaseStrategy, StrategyContext, build_order

if TYPE_CHECKING:
    from src.engine.trade import Order


class MomentumStrategy(BaseStrategy):
    """根据过去一段时间的收盘价收益率进行趋势跟随。

    回看收益率高于 ``threshold`` 时持有，低于或等于阈值时退出。策略不
    做空，且同一时间只持有当前股票。
    """

    def __init__(
        self,
        lookback: int = 20,
        threshold: float = 0.0,
        lot_size: int = 100,
        commission_rate: float = DEFAULT_COMMISSION_RATE,
        name: Optional[str] = None,
    ) -> None:
        """初始化动量策略参数。"""

        super().__init__(name=name)
        if lookback <= 0:
            raise ValueError("动量回看窗口必须大于 0")
        if lot_size <= 0:
            raise ValueError("交易单位必须大于 0")
        if commission_rate < 0:
            raise ValueError("手续费率不能为负数")
        self.lookback = lookback
        self.threshold = float(threshold)
        self.lot_size = lot_size
        self.commission_rate = commission_rate
        self._closes: List[float] = []

    def initialize(self) -> None:
        """清空历史收盘价。"""

        self._closes = []

    def on_bar(self, context: StrategyContext) -> Optional[Order]:
        """根据回看收益率产生买入或卖出订单。"""

        from src.engine.trade import OrderSide

        self._closes.append(context.bar.close)
        if len(self._closes) <= self.lookback:
            return None

        return_rate = self._closes[-1] / self._closes[-self.lookback - 1] - 1
        side = OrderSide.BUY if return_rate > self.threshold else OrderSide.SELL
        return build_order(context, side, self.lot_size, self.commission_rate)


Momentum = MomentumStrategy
