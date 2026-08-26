"""Unified entry point for backtest visualization functions.

The implementations are split by chart type to keep each module focused. This
module preserves the project deliverable path and provides one stable import
location for callers.
"""

from src.visualization.drawdown import calculate_drawdown, plot_drawdown
from src.visualization.equity_curve import (
    load_equal_weight_buy_hold_nav,
    load_equal_weight_nav,
    plot_equity_curves,
)
from src.visualization.factor_values import plot_factor_values
from src.visualization.monthly_returns import (
    calculate_monthly_returns,
    plot_monthly_returns,
)
from src.visualization.trade_markers import plot_trade_markers

__all__ = [
    "calculate_drawdown",
    "calculate_monthly_returns",
    "load_equal_weight_buy_hold_nav",
    "load_equal_weight_nav",
    "plot_drawdown",
    "plot_equity_curves",
    "plot_factor_values",
    "plot_monthly_returns",
    "plot_trade_markers",
]
