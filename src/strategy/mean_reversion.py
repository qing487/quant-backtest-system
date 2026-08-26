"""基于布林带的均值回归策略。"""

from __future__ import annotations

from statistics import pstdev
from typing import TYPE_CHECKING, Optional

from config.settings import DEFAULT_COMMISSION_RATE
from src.strategy.base import (
    BaseStrategy,
    StrategyContext,
    build_order,
    current_position_quantity,
)

if TYPE_CHECKING:
    from src.engine.trade import Order


class MeanReversionStrategy(BaseStrategy):
    """使用布林带上下轨产生均值回归交易信号。

    中轨为 ``window`` 日收盘价均值，上下轨分别为中轨加减
    ``num_std`` 倍总体标准差。收盘价跌破下轨时买入，突破上轨时卖出。
    策略不做空，同一时间只持有当前股票。
    """

    def __init__(
        self,
        window: int = 20,
        num_std: float = 2.0,
        lot_size: int = 100,
        commission_rate: float = DEFAULT_COMMISSION_RATE,
        stop_loss_pct: float = 0.05,
        name: Optional[str] = None,
    ) -> None:
        """初始化布林带策略参数。"""

        super().__init__(name=name)
        if window < 2:
            raise ValueError("布林带窗口必须至少为 2")
        if num_std <= 0:
            raise ValueError("布林带标准差倍数必须大于 0")
        if lot_size <= 0:
            raise ValueError("交易单位必须大于 0")
        if commission_rate < 0:
            raise ValueError("手续费率不能为负数")
        if not 0 < stop_loss_pct < 1:
            raise ValueError("止损比例必须在 0 和 1 之间")
        self.window = window
        self.num_std = float(num_std)
        self.lot_size = lot_size
        self.commission_rate = commission_rate
        self.stop_loss_pct = float(stop_loss_pct)
        self._closes: list[float] = []

    def initialize(self) -> None:
        """清空历史收盘价。"""

        self._closes = []

    def on_bar(self, context: StrategyContext) -> Optional[Order]:
        """根据收盘价相对布林带上下轨的位置产生订单。"""

        from src.engine.trade import OrderSide

        self._closes.append(context.bar.close)
        position = context.portfolio.get_position(context.bar.stock_code)
        if (
            position is not None
            and current_position_quantity(context) > 0
            and context.bar.close < position.average_cost * (1 - self.stop_loss_pct)
        ):
            return build_order(
                context, OrderSide.SELL, self.lot_size, self.commission_rate
            )
        if len(self._closes) < self.window:
            return None

        closes = self._closes[-self.window :]
        middle_band = sum(closes) / self.window
        band_width = self.num_std * pstdev(closes)
        lower_band = middle_band - band_width
        upper_band = middle_band + band_width
        if context.bar.close <= lower_band:
            return build_order(
                context, OrderSide.BUY, self.lot_size, self.commission_rate
            )
        if context.bar.close >= upper_band:
            return build_order(
                context, OrderSide.SELL, self.lot_size, self.commission_rate
            )
        return None


MeanReversion = MeanReversionStrategy
