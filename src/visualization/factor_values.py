"""Factor time-series and distribution charts."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd


def plot_factor_values(
    data: pd.Series | pd.DataFrame,
    output: str | Path,
    factor_name: str | None = None,
    date_column: str = "trade_date",
    chart_type: str = "both",
    bins: int = 30,
    title: str | None = None,
) -> Path:
    """Save a factor time series, histogram, or both in one figure."""

    if chart_type not in {"time_series", "histogram", "both"}:
        raise ValueError("chart_type 必须是 time_series、histogram 或 both")
    if bins <= 0:
        raise ValueError("bins 必须大于 0")
    if isinstance(data, pd.Series):
        values = pd.to_numeric(data, errors="coerce")
        dates = pd.to_datetime(data.index, errors="coerce")
        label = factor_name or data.name or "Factor"
    else:
        if factor_name is None or factor_name not in data:
            raise ValueError("DataFrame 必须指定有效的 factor_name")
        values = pd.to_numeric(data[factor_name], errors="coerce")
        dates = pd.to_datetime(
            data[date_column] if date_column in data else data.index, errors="coerce"
        )
        label = factor_name
    clean = pd.DataFrame({"date": dates, "value": values.to_numpy()}).dropna(
        subset=["value"]
    )
    if clean.empty:
        raise ValueError("因子值不能为空")

    panel_count = 2 if chart_type == "both" else 1
    figure, axes = plt.subplots(
        panel_count, 1, figsize=(12, 4.3 * panel_count), squeeze=False
    )
    axes = axes[:, 0]
    position = 0
    if chart_type in {"time_series", "both"}:
        series_data = clean.dropna(subset=["date"]).sort_values("date")
        if series_data.empty:
            raise ValueError("时序图需要可解析的日期")
        axis = axes[position]
        axis.plot(
            series_data["date"], series_data["value"], color="#2563EB", linewidth=1.2
        )
        axis.axhline(
            series_data["value"].mean(),
            color="#F79009",
            linewidth=1,
            linestyle="--",
            label="Mean",
        )
        axis.set_xlabel("Date")
        axis.set_ylabel(label)
        axis.legend(frameon=False)
        position += 1
    if chart_type in {"histogram", "both"}:
        axis = axes[position]
        axis.hist(
            clean["value"], bins=bins, color="#16835A", alpha=0.82, edgecolor="white"
        )
        axis.axvline(
            clean["value"].mean(),
            color="#F79009",
            linewidth=1,
            linestyle="--",
            label="Mean",
        )
        axis.set_xlabel(label)
        axis.set_ylabel("Frequency")
        axis.legend(frameon=False)
    for axis in axes:
        axis.grid(axis="y", color="#CBD5E1", linewidth=0.6, alpha=0.65)
        axis.spines[["top", "right"]].set_visible(False)
    figure.suptitle(title or f"{label} Analysis", fontsize=16)
    figure.tight_layout()
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(figure)
    return path
