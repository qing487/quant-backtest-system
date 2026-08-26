"""Candlestick charts with buy and sell markers."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd

from src.engine.trade import Trade


def _prepare_prices(prices: pd.DataFrame, date_column: str) -> pd.DataFrame:
    """Validate and normalize OHLC data for candlestick rendering."""

    required = {"open", "high", "low", "close"}
    missing = required - set(prices.columns)
    if missing:
        raise ValueError(f"K线数据缺少字段: {', '.join(sorted(missing))}")
    frame = prices.copy()
    if date_column in frame:
        frame.index = pd.to_datetime(frame.pop(date_column), errors="coerce")
    else:
        frame.index = pd.to_datetime(frame.index, errors="coerce")
    columns = ["open", "high", "low", "close"]
    frame = frame.loc[frame.index.notna(), columns].sort_index()
    frame[columns] = frame[columns].apply(pd.to_numeric, errors="coerce")
    frame = frame.dropna()
    if frame.empty:
        raise ValueError("K线数据不能为空")
    if (frame[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("K线价格必须大于 0")
    if (
        (frame["high"] < frame[["open", "close"]].max(axis=1)).any()
        or (frame["low"] > frame[["open", "close"]].min(axis=1)).any()
        or (frame["high"] < frame["low"]).any()
    ):
        raise ValueError("K线 high/low 数据不合法")
    return frame


def _prepare_trades(trades: pd.DataFrame | Iterable[Trade]) -> pd.DataFrame:
    """Normalize engine trades or tabular trades into marker columns."""

    if isinstance(trades, pd.DataFrame):
        frame = trades.copy()
    else:
        frame = pd.DataFrame(
            {
                "traded_at": trade.traded_at,
                "side": trade.side.value,
                "price": trade.price,
            }
            for trade in trades
        )
    if frame.empty:
        return pd.DataFrame(columns=["traded_at", "side", "price"])
    date_column = next(
        (name for name in ("traded_at", "trade_date", "date") if name in frame), None
    )
    if date_column is None or not {"side", "price"}.issubset(frame.columns):
        raise ValueError("成交数据必须包含 traded_at/trade_date、side 和 price")
    result = frame[[date_column, "side", "price"]].rename(
        columns={date_column: "traded_at"}
    )
    result["traded_at"] = pd.to_datetime(result["traded_at"], errors="coerce")
    result["price"] = pd.to_numeric(result["price"], errors="coerce")
    result["side"] = (
        result["side"]
        .astype(str)
        .str.lower()
        .str.replace("orderside.", "", regex=False)
    )
    result = result.dropna(subset=["traded_at", "price"])
    invalid = ~result["side"].isin(["buy", "sell"])
    if invalid.any():
        raise ValueError("成交方向必须是 buy 或 sell")
    return result


def plot_trade_markers(
    prices: pd.DataFrame,
    trades: pd.DataFrame | Iterable[Trade],
    output: str | Path,
    title: str = "Price and Trades",
    date_column: str = "trade_date",
) -> Path:
    """Save an OHLC candlestick chart annotated with buy/sell trades."""

    candles = _prepare_prices(prices, date_column)
    markers = _prepare_trades(trades)
    figure, axis = plt.subplots(figsize=(13, 6.4))
    x_values = mdates.date2num(candles.index.to_pydatetime())
    spacing = float(np.median(np.diff(x_values))) if len(x_values) > 1 else 1.0
    width = spacing * 0.62
    for x_value, (_, row) in zip(x_values, candles.iterrows()):
        rising = row["close"] >= row["open"]
        color = "#D92D20" if rising else "#16835A"
        axis.vlines(x_value, row["low"], row["high"], color=color, linewidth=0.8)
        bottom = min(row["open"], row["close"])
        height = max(abs(row["close"] - row["open"]), np.finfo(float).eps)
        axis.add_patch(
            Rectangle(
                (x_value - width / 2, bottom),
                width,
                height,
                facecolor=color,
                edgecolor=color,
            )
        )

    for side, marker, color, label in (
        ("buy", "^", "#2563EB", "Buy"),
        ("sell", "v", "#F79009", "Sell"),
    ):
        selected = markers[markers["side"] == side]
        if selected.empty:
            continue
        axis.scatter(
            selected["traded_at"],
            selected["price"],
            marker=marker,
            s=72,
            color=color,
            edgecolor="white",
            linewidth=0.6,
            label=label,
            zorder=4,
        )

    axis.xaxis_date()
    axis.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
    figure.autofmt_xdate()
    axis.set_title(title, fontsize=16, pad=14)
    axis.set_xlabel("Date")
    axis.set_ylabel("Price")
    axis.grid(axis="y", color="#CBD5E1", linewidth=0.6, alpha=0.65)
    axis.spines[["top", "right"]].set_visible(False)
    if not markers.empty:
        axis.legend(frameon=False)
    figure.tight_layout()
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(figure)
    return path
