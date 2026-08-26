"""Monthly return aggregation and charts."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

MONTH_LABELS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


def calculate_monthly_returns(nav: pd.Series) -> pd.Series:
    """Return month-end returns from a daily NAV series."""

    curve = pd.to_numeric(nav, errors="coerce").dropna().copy()
    if curve.empty:
        raise ValueError("净值序列不能为空")
    if (curve <= 0).any():
        raise ValueError("净值必须大于 0")
    try:
        curve.index = pd.to_datetime(curve.index)
    except (TypeError, ValueError) as exc:
        raise ValueError("净值索引必须是可解析的日期") from exc
    curve = curve.groupby(level=0).last().sort_index()
    monthly_nav = curve.groupby(curve.index.to_period("M")).last()
    returns = monthly_nav.pct_change().dropna()
    returns.name = "monthly_return"
    return returns


def plot_monthly_returns(
    nav: pd.Series,
    output: str | Path,
    chart_type: str = "heatmap",
    title: str = "Monthly Returns",
) -> Path:
    """Save monthly returns as a year/month heatmap or a bar chart."""

    returns = calculate_monthly_returns(nav)
    if returns.empty:
        raise ValueError("至少需要跨越两个自然月的净值数据")
    if chart_type not in {"heatmap", "bar"}:
        raise ValueError("chart_type 必须是 heatmap 或 bar")

    if chart_type == "bar":
        figure, axis = plt.subplots(figsize=(12, 5.2))
        values = returns.mul(100)
        colors = np.where(values >= 0, "#16835A", "#B42318")
        labels = [str(period) for period in returns.index]
        axis.bar(labels, values, color=colors, width=0.72)
        axis.axhline(0, color="#64748B", linewidth=0.8)
        axis.tick_params(axis="x", rotation=45)
        axis.set_xlabel("Month")
        axis.set_ylabel("Return (%)")
        axis.grid(axis="y", color="#CBD5E1", linewidth=0.6, alpha=0.65)
    else:
        table = pd.DataFrame(
            {
                "year": returns.index.year,
                "month": returns.index.month,
                "value": returns.values,
            }
        ).pivot(index="year", columns="month", values="value")
        table = table.reindex(columns=range(1, 13))
        values = table.to_numpy(dtype=float) * 100
        limit = max(float(np.nanmax(np.abs(values))), 1.0)
        figure, axis = plt.subplots(figsize=(12, max(3.2, 0.55 * len(table) + 2)))
        image = axis.imshow(
            values, cmap="RdYlGn", vmin=-limit, vmax=limit, aspect="auto"
        )
        axis.set_xticks(range(12), MONTH_LABELS)
        axis.set_yticks(range(len(table)), table.index.astype(str))
        axis.set_xlabel("Month")
        axis.set_ylabel("Year")
        for row in range(values.shape[0]):
            for column in range(values.shape[1]):
                if not np.isnan(values[row, column]):
                    text_color = (
                        "white"
                        if abs(values[row, column]) >= limit * 0.6
                        else "#101828"
                    )
                    axis.text(
                        column,
                        row,
                        f"{values[row, column]:.1f}%",
                        ha="center",
                        va="center",
                        fontsize=8,
                        color=text_color,
                    )
        figure.colorbar(image, ax=axis, label="Return (%)", shrink=0.82)

    axis.set_title(title, fontsize=16, pad=14)
    axis.spines[["top", "right"]].set_visible(False)
    figure.tight_layout()
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(figure)
    return path
