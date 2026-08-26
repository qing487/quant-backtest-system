"""从逐股每日权益 CSV 生成等权策略净值曲线。"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd

from config.settings import (
    DATABASE_PATH,
    DEFAULT_COMMISSION_RATE,
    DEFAULT_INITIAL_CASH,
    DEFAULT_STAMP_DUTY_RATE,
    PROJECT_ROOT,
    REPORT_DIR,
)

DEFAULT_DB_PATH = DATABASE_PATH
DEFAULT_REPORT_DIR = REPORT_DIR
STRATEGIES = {
    "dual_ma": "Dual moving average",
    "momentum": "Momentum",
    "mean_reversion": "Bollinger mean reversion",
}
BENCHMARK_LABEL = "CSI 300 Equal-Weight Buy & Hold"
COLORS = {
    "Strategy": "#2563EB",
    "Dual moving average": "#2563EB",
    "Momentum": "#DC6B3C",
    "Bollinger mean reversion": "#16835A",
    BENCHMARK_LABEL: "#7C3AED",
    "CSI 500 Equal-Weight Buy & Hold": "#9333EA",
    "Cross-sectional Momentum": "#EA580C",
}


def load_equal_weight_nav(
    path: str | Path, initial_equity: float = DEFAULT_INITIAL_CASH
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


def load_equal_weight_buy_hold_nav(
    db_path: str | Path,
    stock_codes: list[str],
    start_date: str | pd.Timestamp,
    end_date: str | pd.Timestamp,
    adjust_type: str = "qfq",
    commission_rate: float = DEFAULT_COMMISSION_RATE,
    stamp_duty_rate: float = DEFAULT_STAMP_DUTY_RATE,
) -> pd.Series:
    """从行情库计算含建仓佣金和期末印花税的等权买入持有净值。

    为保持控制变量，基准只在建仓时扣一次佣金，并在期末按最后市值扣一次
    卖出印花税；不模拟调仓、滑点和最低佣金。
    """

    codes = sorted({str(code).zfill(6) for code in stock_codes})
    if not codes:
        raise ValueError("基准股票池不能为空")
    if adjust_type not in {"qfq", "hfq", "none"}:
        raise ValueError("复权类型必须是 qfq、hfq 或 none")
    if commission_rate < 0 or stamp_duty_rate < 0:
        raise ValueError("佣金率和印花税率不能为负数")
    if commission_rate >= 1 or stamp_duty_rate >= 1:
        raise ValueError("佣金率和印花税率必须小于 1")

    placeholders = ",".join("?" for _ in codes)
    query = f"""
        SELECT stock_code, trade_date, close
        FROM daily_price
        WHERE stock_code IN ({placeholders})
          AND trade_date BETWEEN ? AND ?
          AND adjust_type = ?
        ORDER BY trade_date, stock_code
    """
    with sqlite3.connect(Path(db_path)) as connection:
        frame = pd.read_sql_query(
            query,
            connection,
            params=[
                *codes,
                str(pd.Timestamp(start_date).date()),
                str(pd.Timestamp(end_date).date()),
                adjust_type,
            ],
        )
    if frame.empty:
        raise ValueError("基准股票池在指定区间没有行情")

    frame["stock_code"] = frame["stock_code"].astype(str).str.zfill(6)
    frame["trade_date"] = pd.to_datetime(frame["trade_date"])
    prices = frame.pivot(index="trade_date", columns="stock_code", values="close")
    prices = prices.reindex(columns=codes).sort_index()
    # 每只股票以区间内首次可用收盘价建仓，未上市期间资金保持现金。
    nav = prices / prices.ffill().bfill().iloc[0]
    nav = nav.ffill().fillna(1.0)
    nav = nav * (1 - commission_rate)
    nav.iloc[-1] = nav.iloc[-1] * (1 - stamp_duty_rate)
    benchmark = nav.mean(axis=1)
    benchmark.name = "net_value"
    return benchmark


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


def generate_charts(
    report_dir: str | Path,
    as_of: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    universe_path: str | Path | None = None,
) -> list[Path]:
    """生成三张单策略图和一张策略对比图。"""

    from src.backtest.dual_ma_runner import read_universe

    report_dir = Path(report_dir)
    curves: dict[str, pd.Series] = {}
    outputs: list[Path] = []
    for strategy, label in STRATEGIES.items():
        source = report_dir / f"{strategy}_csi300_{as_of}_daily_equity.csv"
        curve = load_equal_weight_nav(source)
        curves[label] = curve
        output = report_dir / f"{strategy}_csi300_{as_of}_equity_curve.png"
        plot_equity_curves(
            curves={label: curve},
            output=output,
            title=f"{label} - CSI 300 Equal-Weight Net Value",
        )
        outputs.append(output)

    comparison = report_dir / f"strategy_comparison_csi300_{as_of}_equity_curve.png"
    first_curve = next(iter(curves.values()))
    benchmark_codes = read_universe(
        universe_path or (PROJECT_ROOT / "config" / "universes" / f"csi300_{as_of}.txt")
    )
    benchmark = load_equal_weight_buy_hold_nav(
        db_path,
        benchmark_codes,
        first_curve.index.min(),
        first_curve.index.max(),
    )
    curves[BENCHMARK_LABEL] = benchmark
    plot_equity_curves(
        curves=curves,
        output=comparison,
        title="CSI 300 Strategy Net Value Comparison",
    )
    outputs.append(comparison)
    return outputs


def main() -> int:
    """Generate equity-curve charts from command-line arguments."""

    parser = argparse.ArgumentParser(description="绘制等权策略净值曲线")
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument("--as-of", default="20260818")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--universe-file", type=Path)
    args = parser.parse_args()
    for output in generate_charts(
        args.report_dir, args.as_of, args.db_path, args.universe_file
    ):
        print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
