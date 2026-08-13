"""回测资金账户与持仓领域模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional

from src.engine.trade import OrderSide, Trade


@dataclass
class Position:
    """单只股票的持仓快照。

    Attributes:
        symbol: 六位 A 股代码。
        quantity: 当前持仓股数。
        average_cost: 持仓平均成本，不含未实现盈亏。
        market_price: 最近一个交易日的价格。
    """

    symbol: str
    quantity: int = 0
    average_cost: float = 0.0
    market_price: float = 0.0

    def __post_init__(self) -> None:
        """校验持仓字段。"""

        if len(self.symbol) != 6 or not self.symbol.isdigit():
            raise ValueError("股票代码必须是六位数字")
        if self.quantity < 0:
            raise ValueError("基础框架暂不支持负持仓")
        if self.average_cost < 0 or self.market_price < 0:
            raise ValueError("成本价和市场价不能为负数")

    @property
    def market_value(self) -> float:
        """返回当前持仓市值。"""

        return self.quantity * self.market_price

    @property
    def unrealized_pnl(self) -> float:
        """返回当前未实现盈亏。"""

        return self.quantity * (self.market_price - self.average_cost)


@dataclass
class Portfolio:
    """保存回测现金、持仓和账户估值。

    Attributes:
        initial_cash: 回测初始资金。
        cash: 当前可用现金；默认等于初始资金。
        positions: 按股票代码索引的持仓。
    """

    initial_cash: float
    cash: Optional[float] = None
    positions: Dict[str, Position] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """初始化账户现金并校验资金。"""

        if self.initial_cash <= 0:
            raise ValueError("初始资金必须大于 0")
        if self.cash is None:
            self.cash = float(self.initial_cash)
        if self.cash < 0:
            raise ValueError("基础框架暂不支持负现金")

    @property
    def market_value(self) -> float:
        """返回全部持仓市值。"""

        return sum(position.market_value for position in self.positions.values())

    @property
    def total_equity(self) -> float:
        """返回现金与持仓市值之和。"""

        return float(self.cash) + self.market_value

    def get_position(self, symbol: str) -> Optional[Position]:
        """按股票代码查询持仓。

        Args:
            symbol: 六位 A 股代码。

        Returns:
            对应持仓；账户未持有该股票时返回 ``None``。
        """

        return self.positions.get(symbol)

    def update_market_price(self, symbol: str, price: float) -> None:
        """更新已有持仓的最近市场价格。

        Args:
            symbol: 六位 A 股代码。
            price: 最新市场价格。

        Raises:
            ValueError: 市场价格不为正数。
        """

        if price <= 0:
            raise ValueError("市场价格必须大于 0")
        position = self.positions.get(symbol)
        if position is not None:
            position.market_price = float(price)

    def apply_trade(self, trade: Trade) -> None:
        """根据成交记录更新现金、持仓数量和平均成本。

        Args:
            trade: Broker 已生成的不可变成交记录。

        Raises:
            ValueError: 资金不足、持仓不足或成交方向非法。
        """

        if trade.side is OrderSide.BUY:
            self._apply_buy(trade)
        elif trade.side is OrderSide.SELL:
            self._apply_sell(trade)
        else:
            raise ValueError("不支持的成交方向")

    def _apply_buy(self, trade: Trade) -> None:
        """执行买入成交记账。"""

        total_cost = trade.gross_amount + trade.commission
        if float(self.cash) < total_cost:
            raise ValueError("可用资金不足")

        position = self.positions.get(trade.symbol)
        if position is None:
            position = Position(symbol=trade.symbol)
            self.positions[trade.symbol] = position

        previous_cost = position.quantity * position.average_cost
        new_quantity = position.quantity + trade.quantity
        position.quantity = new_quantity
        position.average_cost = (previous_cost + total_cost) / new_quantity
        position.market_price = trade.price
        self.cash = float(self.cash) - total_cost

    def _apply_sell(self, trade: Trade) -> None:
        """执行卖出成交记账。"""

        position = self.positions.get(trade.symbol)
        if position is None or position.quantity < trade.quantity:
            raise ValueError("可卖持仓不足")

        self.cash = float(self.cash) + trade.gross_amount - trade.commission
        position.quantity -= trade.quantity
        position.market_price = trade.price
        if position.quantity == 0:
            del self.positions[trade.symbol]
