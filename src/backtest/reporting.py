"""批量回测报告的共享写出工具。"""

from __future__ import annotations

import csv
import base64
from datetime import date
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Iterable, Mapping, Protocol

import pandas as pd

from src.visualization import plot_drawdown, plot_monthly_returns


class HasEquityHistory(Protocol):
    """Structural contract for results that expose dated account equity."""

    stock_code: str
    initial_equity: float
    equity_history: tuple[tuple[date, float], ...]


class HasBacktestResult(HasEquityHistory, Protocol):
    """Structural contract required by the HTML backtest report writer."""

    bars: int
    trades: int
    final_equity: float
    return_rate: float
    annualized_return: float
    max_drawdown: float
    sharpe_ratio: float


def write_daily_equity_report(
    results: Iterable[HasEquityHistory], output: str | Path
) -> None:
    """逐行写出每只股票在每个交易日收盘时的账户权益。"""

    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["stock_code", "trade_date", "equity"]
        )
        writer.writeheader()
        for result in results:
            for trade_date, equity in result.equity_history:
                writer.writerow(
                    {
                        "stock_code": result.stock_code,
                        "trade_date": trade_date.isoformat(),
                        "equity": round(equity, 2),
                    }
                )


def write_html_backtest_report(
    results: Iterable[HasBacktestResult],
    output: str | Path,
    *,
    strategy_name: str,
    parameters: Mapping[str, object],
) -> Path:
    """Write a self-contained HTML report for a batch backtest.

    The report embeds its charts as data URLs, so moving the HTML file does not
    break its visual content. Result objects may optionally expose
    ``trade_history`` containing engine ``Trade`` instances.
    """

    items = list(results)
    if not items:
        raise ValueError("回测结果不能为空，无法生成 HTML 报告")
    nav = _aggregate_nav(items)
    metrics = _portfolio_metrics(nav)
    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory() as directory:
        # equity_curve imports runner defaults, so defer it to avoid a cycle with
        # the runner modules that use this reporting helper.
        from src.visualization.equity_curve import plot_equity_curves

        chart_dir = Path(directory)
        equity_path = chart_dir / "equity.png"
        drawdown_path = chart_dir / "drawdown.png"
        monthly_path = chart_dir / "monthly.png"
        plot_equity_curves({"Strategy": nav}, equity_path, f"{strategy_name} Net Value")
        plot_drawdown(nav, drawdown_path, f"{strategy_name} Drawdown")
        chart_paths = [equity_path, drawdown_path]
        try:
            plot_monthly_returns(
                nav, monthly_path, title=f"{strategy_name} Monthly Returns"
            )
            chart_paths.append(monthly_path)
        except ValueError:
            pass
        charts = [_image_data_url(path) for path in chart_paths]

    parameter_rows = "".join(
        f"<tr><th>{escape(str(key))}</th><td>{escape(_display_value(value))}</td></tr>"
        for key, value in parameters.items()
    )
    metric_rows = "".join(
        f"<tr><th>{label}</th><td>{value}</td></tr>"
        for label, value in (
            ("Stocks", str(len(items))),
            ("Total trades", str(sum(item.trades for item in items))),
            ("Cumulative return", f"{metrics['return_rate']:.2%}"),
            ("Annualized return", f"{metrics['annualized_return']:.2%}"),
            ("Maximum drawdown", f"{metrics['max_drawdown']:.2%}"),
            ("Sharpe ratio", f"{metrics['sharpe_ratio']:.2f}"),
        )
    )
    result_rows = "".join(
        "<tr>"
        f"<td>{escape(item.stock_code)}</td><td>{item.bars}</td><td>{item.trades}</td>"
        f"<td>{item.final_equity:,.2f}</td><td>{item.return_rate:.2%}</td>"
        f"<td>{item.max_drawdown:.2%}</td><td>{item.sharpe_ratio:.2f}</td>"
        "</tr>"
        for item in items
    )
    trade_rows = _trade_rows(items)
    chart_markup = "".join(
        f'<figure><img src="{source}" alt="Backtest chart"></figure>'
        for source in charts
    )
    output_path.write_text(
        _html_document(
            strategy_name,
            parameter_rows,
            metric_rows,
            chart_markup,
            result_rows,
            trade_rows,
        ),
        encoding="utf-8",
    )
    return output_path


def _aggregate_nav(results: list[HasBacktestResult]) -> pd.Series:
    """Aggregate per-symbol equity histories into an equal-weight NAV series."""

    frames: list[pd.Series] = []
    for result in results:
        if result.initial_equity <= 0 or not result.equity_history:
            continue
        frame = pd.Series(
            {
                pd.Timestamp(day): equity / result.initial_equity
                for day, equity in result.equity_history
            },
            name=result.stock_code,
        )
        frames.append(frame)
    if not frames:
        raise ValueError("回测结果不包含有效净值历史")
    combined = pd.concat(frames, axis=1).sort_index().ffill().fillna(1.0)
    nav = combined.mean(axis=1)
    nav.name = "net_value"
    return nav


def _portfolio_metrics(nav: pd.Series) -> dict[str, float]:
    """Calculate aggregate return and risk metrics from a NAV series."""

    daily_returns = nav.pct_change().dropna()
    max_drawdown = (nav.div(nav.cummax()).sub(1.0)).min()
    annualized = nav.iloc[-1] ** (252 / len(nav)) - 1
    deviation = daily_returns.std(ddof=1)
    sharpe = (
        daily_returns.mean() / deviation * (252**0.5)
        if len(daily_returns) >= 2 and pd.notna(deviation) and deviation > 0
        else 0.0
    )
    return {
        "return_rate": float(nav.iloc[-1] - 1),
        "annualized_return": float(annualized),
        "max_drawdown": max(0.0, float(-max_drawdown)),
        "sharpe_ratio": float(sharpe),
    }


def _trade_rows(results: list[HasBacktestResult]) -> str:
    """Render result trade histories as escaped HTML table rows."""

    rows: list[str] = []
    for result in results:
        for trade in getattr(result, "trade_history", ()):
            rows.append(
                "<tr>"
                f"<td>{escape(result.stock_code)}</td><td>{escape(trade.traded_at.isoformat(sep=' ', timespec='seconds'))}</td>"
                f"<td>{escape(trade.side.value)}</td><td>{trade.quantity:,}</td><td>{trade.price:,.2f}</td>"
                f"<td>{trade.total_fees:,.2f}</td>"
                "</tr>"
            )
    return "".join(rows) or '<tr><td colspan="6" class="empty">No trades</td></tr>'


def _image_data_url(path: Path) -> str:
    """Encode a PNG file as a Base64 data URL."""

    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _display_value(value: object) -> str:
    """Format a configuration value for report display."""

    return f"{value:.4g}" if isinstance(value, float) else str(value)


def _html_document(
    strategy_name: str,
    parameter_rows: str,
    metric_rows: str,
    chart_markup: str,
    result_rows: str,
    trade_rows: str,
) -> str:
    """Render the complete standalone HTML report document."""

    title = escape(f"{strategy_name} Backtest Report")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>
body {{ margin: 0; background: #f8fafc; color: #172033; font: 14px Arial, sans-serif; }}
main {{ max-width: 1180px; margin: 0 auto; padding: 36px 24px 56px; }}
h1 {{ margin: 0 0 6px; font-size: 28px; }} h2 {{ margin: 32px 0 12px; font-size: 19px; }}
.muted {{ color: #667085; }} .grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 20px; }}
.panel {{ background: #fff; border: 1px solid #d9e1ec; border-radius: 6px; padding: 16px; overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; }} th, td {{ padding: 9px 10px; border-bottom: 1px solid #e5eaf1; text-align: left; white-space: nowrap; }}
th {{ color: #475467; font-weight: 600; }} figure {{ margin: 20px 0; background: #fff; border: 1px solid #d9e1ec; padding: 10px; }}
img {{ display: block; width: 100%; height: auto; }} .empty {{ color: #667085; text-align: center; }}
@media (max-width: 700px) {{ main {{ padding: 24px 14px; }} .grid {{ grid-template-columns: 1fr; }} }}
</style></head><body><main><h1>{title}</h1><p class="muted">Automatically generated from the completed backtest run.</p>
<div class="grid"><section class="panel"><h2>Strategy Parameters</h2><table>{parameter_rows}</table></section>
<section class="panel"><h2>Backtest Metrics</h2><table>{metric_rows}</table></section></div>
<section><h2>Charts</h2>{chart_markup}</section>
<section class="panel"><h2>Per-stock Results</h2><table><thead><tr><th>Symbol</th><th>Bars</th><th>Trades</th><th>Final equity</th><th>Return</th><th>Max drawdown</th><th>Sharpe</th></tr></thead><tbody>{result_rows}</tbody></table></section>
<section class="panel"><h2>Trade Records</h2><table><thead><tr><th>Symbol</th><th>Time</th><th>Side</th><th>Quantity</th><th>Price</th><th>Fees</th></tr></thead><tbody>{trade_rows}</tbody></table></section>
</main></body></html>"""
