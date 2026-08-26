# Backtest visualization guide

The equity-curve implementation lives in `src/visualization/equity_curve.py`.
The remaining basic charts are exposed from `src.visualization` and save PNG
files directly.

## Automatic HTML report

The dual moving-average, momentum, and mean-reversion command-line runners
automatically generate a self-contained HTML report when they have successful
results. It includes the run parameters, aggregate metrics, embedded net-value,
drawdown, and monthly-return charts, per-stock metrics, and detailed trade
records. The default location is `data/reports/<strategy>_backtest_YYYYMMDD.html`.

Use `--html-report` to choose a different location:

```bash
PYTHONPATH=. python -m src.backtest.technical_strategy_runner momentum \
  --stock-code 600519 --html-report data/reports/momentum.html
```

## Drawdown

Drawdown is calculated as `NAV / running peak - 1`.

```python
from src.visualization import plot_drawdown
from src.visualization.equity_curve import load_equal_weight_nav

nav = load_equal_weight_nav("data/reports/strategy_daily_equity.csv")
plot_drawdown(nav, "data/reports/strategy_drawdown.png")
```

## Monthly returns

Monthly returns use the last available NAV in each calendar month. A heatmap
is useful for seasonality; use `chart_type="bar"` for a chronological view.

```python
from src.visualization import plot_monthly_returns

plot_monthly_returns(nav, "data/reports/monthly_heatmap.png")
plot_monthly_returns(nav, "data/reports/monthly_bar.png", chart_type="bar")
```

## Trade markers

Pass one stock's OHLC data and either the engine's `Trade` objects or a
DataFrame containing `traded_at` (or `trade_date`), `side`, and `price`.

```python
from src.visualization import plot_trade_markers

plot_trade_markers(
    prices,             # trade_date, open, high, low, close
    engine.trades,
    "data/reports/000001_trades.png",
    title="000001 Price and Trades",
)
```

Generate one trade chart per stock. Mixing trades from different symbols on a
single K-line chart is not meaningful.

## Factor values

The default combines a time-series panel with a histogram. It accepts either
a named Series or a DataFrame plus `factor_name`.

```python
from src.visualization import plot_factor_values

plot_factor_values(
    factor_frame,
    "data/reports/000001_rsi14.png",
    factor_name="rsi_14",
    date_column="trade_date",
)
```

Use `chart_type="time_series"` or `chart_type="histogram"` when only one view
is needed. Fundamental factor data can use `date_column="report_date"`.
