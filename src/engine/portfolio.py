"""回测资金账户与持仓领域模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional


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
