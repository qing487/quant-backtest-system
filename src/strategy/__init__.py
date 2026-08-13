"""交易策略公共接口。"""

from src.strategy.base import BaseStrategy, StrategyContext
from src.strategy.buy_hold import BuyAndHoldStrategy

__all__ = ["BaseStrategy", "BuyAndHoldStrategy", "StrategyContext"]
