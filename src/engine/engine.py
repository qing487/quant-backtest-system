"""回测引擎核心调度器与运行配置。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import TYPE_CHECKING, List, Optional

from config.settings import DEFAULT_COMMISSION_RATE, DEFAULT_INITIAL_CASH
from src.engine.broker import Broker
from src.engine.portfolio import Portfolio
from src.engine.trade import Order, OrderStatus, Trade
from src.strategy.base import StrategyContext

if TYPE_CHECKING:
    from src.data.data_feed import DataFeed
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
    """

    start_date: date
    end_date: date
    initial_cash: float = DEFAULT_INITIAL_CASH
    commission_rate: float = DEFAULT_COMMISSION_RATE
    lot_size: int = 100
    slippage_rate: float = 0.0
    stamp_duty_rate: float = 0.0
    minimum_commission: float = 0.0
    enforce_price_limits: bool = False
    price_limit_pct: float = 0.10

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
        if self.slippage_rate < 0 or self.stamp_duty_rate < 0:
            raise ValueError("滑点和印花税率不能为负数")
        if self.minimum_commission < 0:
            raise ValueError("最低佣金不能为负数")
        if self.price_limit_pct <= 0 or self.price_limit_pct >= 1:
            raise ValueError("涨跌停比例必须在 0 和 1 之间")


@dataclass
class BacktestEngine:
    """协调行情推进、策略调用、模拟成交和账户更新。

    策略在 T 日收盘后产生订单，引擎在 T+1 日 Bar 到来时交给
    Broker 按开盘价执行。

    Attributes:
        config: 回测参数。
        strategy: 策略实例。
        portfolio: 回测资金账户。
        state: 引擎运行状态。
        orders: 回测期间产生的订单。
        trades: 回测期间产生的成交。
        data_feed: 已加载行情的数据喂入器。
        broker: 模拟券商。
    """

    config: BacktestConfig
    strategy: "BaseStrategy"
    portfolio: Optional[Portfolio] = None
    data_feed: Optional["DataFeed"] = None
    broker: Optional[Broker] = None
    state: EngineState = field(default=EngineState.CREATED, init=False)
    orders: List[Order] = field(default_factory=list, init=False)
    trades: List[Trade] = field(default_factory=list, init=False)
    equity_curve: List[float] = field(default_factory=list, init=False)
    equity_history: List[tuple[date, float]] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        """按配置初始化资金账户。"""

        if self.portfolio is None:
            self.portfolio = Portfolio(initial_cash=self.config.initial_cash)
        elif self.portfolio.initial_cash != self.config.initial_cash:
            raise ValueError("账户初始资金必须与回测配置一致")
        if self.broker is not None and self.broker.portfolio is not self.portfolio:
            raise ValueError("Broker 必须使用引擎的 Portfolio")

    def set_data_feed(self, data_feed: "DataFeed") -> None:
        """向引擎注入已经加载行情的数据喂入器。

        Args:
            data_feed: 已调用 load_stock_data() 的 DataFeed。
        """

        self.data_feed = data_feed

    def set_broker(self, broker: Broker) -> None:
        """向引擎注入使用同一账户的模拟券商。

        Args:
            broker: 模拟券商。

        Raises:
            ValueError: Broker 与引擎未共享同一个 Portfolio。
        """

        if broker.portfolio is not self.portfolio:
            raise ValueError("Broker 必须使用引擎的 Portfolio")
        self.broker = broker

    def run(self) -> None:
        """执行逐日回测主循环。

        上一交易日收盘后产生的订单在当前交易日按开盘价执行；当前
        交易日收盘后产生的订单进入下一交易日的待处理队列。

        Raises:
            ValueError: 数据源未注入或没有已加载行情。
        """

        if self.data_feed is None:
            raise ValueError("运行回测前必须注入 DataFeed")
        if len(self.data_feed) == 0:
            raise ValueError("DataFeed 尚未加载行情")
        if self.state is not EngineState.CREATED:
            raise ValueError("回测引擎只能运行一次")
        if self.broker is None:
            self.broker = Broker(
                portfolio=self.portfolio,
                commission_rate=self.config.commission_rate,
                lot_size=self.config.lot_size,
                slippage_rate=self.config.slippage_rate,
                stamp_duty_rate=self.config.stamp_duty_rate,
                minimum_commission=self.config.minimum_commission,
                enforce_price_limits=self.config.enforce_price_limits,
                price_limit_pct=self.config.price_limit_pct,
            )

        pending_orders: List[Order] = []
        self.state = EngineState.RUNNING
        self.data_feed.reset()
        self.equity_curve.clear()
        self.equity_history.clear()
        try:
            self.strategy.initialize()
            while True:
                bar = self.data_feed.next()
                if bar is None:
                    break

                for order in pending_orders:
                    trade = self.broker.execute_order(order, bar)
                    if trade is not None:
                        self.trades.append(trade)
                pending_orders = []

                self.portfolio.update_market_price(bar.stock_code, bar.close)
                self.equity_curve.append(self.portfolio.total_equity)
                self.equity_history.append(
                    (bar.trade_date, self.portfolio.total_equity)
                )
                context = StrategyContext(
                    current_time=bar.trade_date,
                    bar=bar,
                    portfolio=self.portfolio,
                )
                order = self.strategy.on_bar(context)
                if order is not None:
                    self.orders.append(order)
                    pending_orders.append(order)

            for order in pending_orders:
                order.status = OrderStatus.CANCELLED
            self.state = EngineState.FINISHED
        except Exception:
            self.state = EngineState.FAILED
            raise
