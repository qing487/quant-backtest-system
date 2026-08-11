"""回测引擎核心调度器与运行配置。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import TYPE_CHECKING, List, Optional

from src.engine.portfolio import Portfolio
from src.engine.trade import Order, Trade

if TYPE_CHECKING:
    from src.strategy.base import BaseStrategy


class EngineState(str, Enum):
    """回测引擎运行状态。"""

    CREATED = "created"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"


@dataclass(frozen=True)
class BacktestConfig:
    """一次回测所需的不可变配置。

    Attributes:
        start_date: 回测开始日期。
        end_date: 回测结束日期。
        initial_cash: 初始资金。
        commission_rate: 按成交金额计算的手续费率。
        lot_size: A 股默认交易单位。
        price_field: 模拟成交使用的行情字段。
    """

    start_date: date
    end_date: date
    initial_cash: float = 1_000_000.0
    commission_rate: float = 0.0003
    lot_size: int = 100
    price_field: str = "close"

    def __post_init__(self) -> None:
        """校验回测参数。"""

        if self.start_date > self.end_date:
            raise ValueError("回测开始日期不能晚于结束日期")
        if self.initial_cash <= 0:
            raise ValueError("初始资金必须大于 0")
        if self.commission_rate < 0:
            raise ValueError("手续费率不能为负数")
        if self.lot_size <= 0:
            raise ValueError("交易单位必须大于 0")
        if not self.price_field:
            raise ValueError("成交价格字段不能为空")


@dataclass
class BacktestEngine:
    """协调行情推进、策略调用、模拟成交和账户更新。

    3.1 阶段只定义核心依赖和运行状态；逐 K 线执行流程将在后续
    核心接口与验证框架中实现。

    Attributes:
        config: 回测参数。
        strategy: 策略实例。
        portfolio: 回测资金账户。
        state: 引擎运行状态。
        orders: 回测期间产生的订单。
        trades: 回测期间产生的成交。
    """

    config: BacktestConfig
    strategy: "BaseStrategy"
    portfolio: Optional[Portfolio] = None
    state: EngineState = field(default=EngineState.CREATED, init=False)
    orders: List[Order] = field(default_factory=list, init=False)
    trades: List[Trade] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        """按配置初始化资金账户。"""

        if self.portfolio is None:
            self.portfolio = Portfolio(initial_cash=self.config.initial_cash)
        elif self.portfolio.initial_cash != self.config.initial_cash:
            raise ValueError("账户初始资金必须与回测配置一致")
