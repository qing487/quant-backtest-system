"""从逐股每日权益 CSV 生成等权策略净值曲线。"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPORT_DIR = PROJECT_ROOT / "data" / "reports"
STRATEGIES = {
    "dual_ma": "Dual moving average",
    "momentum": "Momentum",
    "mean_reversion": "Bollinger mean reversion",
}
COLORS = {
    "Dual moving average": "#2563EB",
    "Momentum": "#DC6B3C",
    "Bollinger mean reversion": "#16835A",
}


def load_equal_weight_nav(
    path: str | Path, initial_equity: float = 1_000_000.0
) -> pd.Series:
    """将逐股账户权益聚合为等权策略净值。"""

    if initial_equity <= 0:
        raise ValueError("初始权益必须大于 0")
    frame = pd.read_csv(
        path,
        dtype={"stock_code": "string"},
        parse_dates=["trade_date"],
    )
    required = {"stock_code", "trade_date", "equity"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"每日权益 CSV 缺少字段: {', '.join(sorted(missing))}")
    if frame.empty:
        raise ValueError("每日权益 CSV 不能为空")
    if frame.duplicated(["stock_code", "trade_date"]).any():
        raise ValueError("每日权益 CSV 包含重复的股票和交易日")

    individual_nav = frame.pivot(
        index="trade_date", columns="stock_code", values="equity"
    ).sort_index()
    individual_nav = individual_nav / initial_equity
    # 尚无行情时视为现金净值 1；行情中断后沿用最近一次收盘净值。
    individual_nav = individual_nav.ffill().fillna(1.0)
    strategy_nav = individual_nav.mean(axis=1)
    strategy_nav.name = "net_value"
    return strategy_nav


def plot_equity_curves(
    curves: dict[str, pd.Series], output: str | Path, title: str
) -> None:
    """将一条或多条策略净值曲线保存为 PNG。"""

    if not curves:
        raise ValueError("至少需要一条净值曲线")
    figure, axis = plt.subplots(figsize=(12, 6.4))
    for label, curve in curves.items():
        axis.plot(
            curve.index,
            curve.values,
            label=label,
            color=COLORS[label],
            linewidth=1.5,
        )
    axis.axhline(1.0, color="#64748B", linewidth=0.8, linestyle="--", alpha=0.8)
    axis.set_title(title, fontsize=16, pad=14)
    axis.set_xlabel("Date")
    axis.set_ylabel("Net value (initial = 1.0)")
    axis.grid(axis="y", color="#CBD5E1", linewidth=0.6, alpha=0.65)
    axis.spines[["top", "right"]].set_visible(False)
    axis.legend(frameon=False, ncols=min(3, len(curves)), loc="upper left")
    figure.tight_layout()

    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(figure)


def generate_charts(report_dir: str | Path, as_of: str) -> list[Path]:
    """生成三张单策略图和一张策略对比图。"""

    report_dir = Path(report_dir)
    curves: dict[str, pd.Series] = {}
    outputs: list[Path] = []
    for strategy, label in STRATEGIES.items():
        source = report_dir / f"{strategy}_csi300_{as_of}_daily_equity.csv"
        curve = load_equal_weight_nav(source)
        curves[label] = curve
        output = report_dir / f"{strategy}_csi300_{as_of}_equity_curve.png"
        plot_equity_curves(curves={label: curve}, output=output, title=f"{label} - CSI 300 Equal-Weight Net Value")
        outputs.append(output)

    comparison = report_dir / f"strategy_comparison_csi300_{as_of}_equity_curve.png"
    plot_equity_curves(
        curves=curves,
        output=comparison,
        title="CSI 300 Strategy Net Value Comparison",
    )
    outputs.append(comparison)
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description="绘制等权策略净值曲线")
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--as-of", default="20260818")
    args = parser.parse_args()
    for output in generate_charts(args.report_dir, args.as_of):
        print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
