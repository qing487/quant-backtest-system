"""量化策略抽象基类。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Optional

from src.data.data_feed import Bar

if TYPE_CHECKING:
    from src.engine.portfolio import Portfolio
    from src.engine.trade import Order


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
