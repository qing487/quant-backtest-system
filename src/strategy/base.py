"""量化策略抽象基类。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Optional

from src.data.data_feed import Bar
if TYPE_CHECKING:
    from src.engine.portfolio import Portfolio
    from src.engine.trade import Order, OrderSide


@dataclass(frozen=True)
class StrategyContext:
    """策略在单个交易时点可访问的只读上下文。

    Attributes:
        current_time: 当前交易日期。
        bar: 当前股票的标准日线 Bar。
        portfolio: 当前账户状态。
    """

    current_time: date
    bar: Bar
    portfolio: "Portfolio"


class BaseStrategy(ABC):
    """所有回测策略必须继承的抽象基类。

    策略只负责根据行情和账户状态产生订单，不直接修改资金和持仓。
    """

    def __init__(self, name: Optional[str] = None) -> None:
        """初始化策略。

        Args:
            name: 策略显示名称，默认使用类名。
        """

        self.name = name or self.__class__.__name__

    def initialize(self) -> None:
        """在回测开始前执行一次初始化。"""

    @abstractmethod
    def on_bar(self, context: StrategyContext) -> Optional["Order"]:
        """处理一根日 K 线并返回可选订单。

        Args:
            context: 当前行情和账户状态。

        Returns:
            新订单；无交易信号时返回 ``None``。
        """

        raise NotImplementedError


def calculate_buy_quantity(
    context: StrategyContext,
    lot_size: int,
    commission_rate: float,
) -> int:
    """按当前收盘价估算可用现金能够买入的整手数量。

    策略信号在收盘产生，实际成交价可能更高，因此券商仍会在下一交易日
    按开盘价重新校验资金。

    Args:
        context: 当前策略上下文。
        lot_size: A 股交易单位。
        commission_rate: 手续费率。

    Returns:
        可买入的股数；资金不足一手时返回 0。
    """

    estimated_unit_cost = context.bar.close * (1 + commission_rate)
    lots = int(float(context.portfolio.cash) // (estimated_unit_cost * lot_size))
    return lots * lot_size


def current_position_quantity(context: StrategyContext) -> int:
    """返回当前股票持仓数量，没有持仓时返回 0。"""

    position = context.portfolio.get_position(context.bar.stock_code)
    return 0 if position is None else position.quantity


def build_order(
    context: StrategyContext,
    side: "OrderSide",
    lot_size: int,
    commission_rate: float,
) -> Optional[Order]:
    """根据账户状态构造整手买入单或全部持仓卖出单。

    Args:
        context: 当前策略上下文。
        side: 订单方向。
        lot_size: A 股交易单位。
        commission_rate: 买入资金估算使用的手续费率。

    Returns:
        可提交订单；资金不足或没有持仓时返回 ``None``。
    """

    from src.engine.trade import Order, OrderSide

    position_quantity = current_position_quantity(context)
    if side is OrderSide.BUY:
        if position_quantity > 0:
            return None
        quantity = calculate_buy_quantity(context, lot_size, commission_rate)
    else:
        quantity = position_quantity
    if quantity <= 0:
        return None
    return Order(symbol=context.bar.stock_code, side=side, quantity=quantity)
