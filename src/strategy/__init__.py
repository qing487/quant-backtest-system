"""交易策略公共接口。"""

from src.strategy.base import BaseStrategy, StrategyContext
from src.strategy.buy_hold import BuyAndHoldStrategy
from src.strategy.dual_ma import DualMAStrategy, DualMovingAverageStrategy
from src.strategy.mean_reversion import MeanReversion, MeanReversionStrategy
from src.strategy.momentum import Momentum, MomentumStrategy

__all__ = [
    "BaseStrategy",
    "BuyAndHoldStrategy",
    "DualMAStrategy",
    "DualMovingAverageStrategy",
    "MeanReversion",
    "MeanReversionStrategy",
    "Momentum",
    "MomentumStrategy",
    "StrategyContext",
]
