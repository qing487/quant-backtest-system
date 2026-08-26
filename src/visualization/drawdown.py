"""Drawdown calculation and visualization utilities."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd


def calculate_drawdown(nav: pd.Series) -> pd.Series:
    """Return the percentage decline from the running NAV peak."""

    curve = pd.to_numeric(nav, errors="coerce").dropna().sort_index()
    if curve.empty:
        raise ValueError("净值序列不能为空")
    if (curve <= 0).any():
        raise ValueError("净值必须大于 0")
    drawdown = curve.div(curve.cummax()).sub(1.0)
    drawdown.name = "drawdown"
    return drawdown


def plot_drawdown(
    nav: pd.Series,
    output: str | Path,
    title: str = "Strategy Drawdown",
) -> Path:
    """Save a drawdown area chart and return its output path."""

    drawdown = calculate_drawdown(nav)
    figure, axis = plt.subplots(figsize=(12, 4.8))
    axis.plot(drawdown.index, drawdown.mul(100), color="#B42318", linewidth=1.2)
    axis.fill_between(drawdown.index, drawdown.mul(100), 0, color="#F97066", alpha=0.28)
    axis.axhline(0, color="#64748B", linewidth=0.8)
    axis.set_title(title, fontsize=16, pad=14)
    axis.set_xlabel("Date")
    axis.set_ylabel("Drawdown (%)")
    axis.grid(axis="y", color="#CBD5E1", linewidth=0.6, alpha=0.65)
    axis.spines[["top", "right"]].set_visible(False)
    figure.tight_layout()

    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(figure)
    return path
