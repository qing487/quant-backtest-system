"""回测订单与成交领域模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import uuid4


class OrderSide(str, Enum):
    """订单买卖方向。"""

    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    """订单类型。"""

    MARKET = "market"
    LIMIT = "limit"


class OrderStatus(str, Enum):
    """订单生命周期状态。"""

    CREATED = "created"
    SUBMITTED = "submitted"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


@dataclass
class Order:
    """策略产生、等待模拟撮合的订单。

    Attributes:
        symbol: 六位 A 股代码。
        side: 买卖方向。
        quantity: 委托股数。
        order_type: 市价单或限价单。
        limit_price: 限价单价格；市价单应为 ``None``。
        created_at: 订单创建时间。
        order_id: 订单唯一标识。
        status: 当前订单状态。
    """

    symbol: str
    side: OrderSide
    quantity: int
    order_type: OrderType = OrderType.MARKET
    limit_price: Optional[float] = None
    created_at: datetime = field(default_factory=datetime.now)
    order_id: str = field(default_factory=lambda: uuid4().hex)
    status: OrderStatus = OrderStatus.CREATED

    def __post_init__(self) -> None:
        """校验订单核心字段。"""

        self.symbol = _validate_symbol(self.symbol)
        if self.quantity <= 0:
            raise ValueError("订单数量必须大于 0")
        if self.order_type is OrderType.LIMIT:
            if self.limit_price is None or self.limit_price <= 0:
                raise ValueError("限价单必须提供大于 0 的限价")
        elif self.limit_price is not None:
            raise ValueError("市价单不能设置限价")


@dataclass(frozen=True)
class Trade:
    """订单成交后产生的不可变成交记录。

    Attributes:
        order_id: 来源订单标识。
        symbol: 六位 A 股代码。
        side: 买卖方向。
        quantity: 成交股数。
        price: 成交单价。
        commission: 手续费。
        traded_at: 成交时间。
    """

    order_id: str
    symbol: str
    side: OrderSide
    quantity: int
    price: float
    commission: float = 0.0
    stamp_duty: float = 0.0
    traded_at: datetime = field(default_factory=datetime.now)

    def __post_init__(self) -> None:
        """校验成交记录核心字段。"""

        object.__setattr__(self, "symbol", _validate_symbol(self.symbol))
        if not self.order_id:
            raise ValueError("成交记录必须关联订单")
        if self.quantity <= 0:
            raise ValueError("成交数量必须大于 0")
        if self.price <= 0:
            raise ValueError("成交价格必须大于 0")
        if self.commission < 0:
            raise ValueError("手续费不能为负数")
        if self.stamp_duty < 0:
            raise ValueError("印花税不能为负数")

    @property
    def total_fees(self) -> float:
        """返回手续费与印花税合计。"""

        return self.commission + self.stamp_duty

    @property
    def gross_amount(self) -> float:
        """返回未计手续费的成交金额。"""

        return self.quantity * self.price


def _validate_symbol(symbol: str) -> str:
    """校验并返回六位 A 股代码。"""

    normalized = str(symbol).strip()
    if len(normalized) != 6 or not normalized.isdigit():
        raise ValueError("股票代码必须是六位数字")
    return normalized
