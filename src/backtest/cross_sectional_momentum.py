"""经典横截面动量：按过去收益排名，定期等权持有强势股票。"""

from __future__ import annotations

import argparse
import csv
import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable

import pandas as pd

from config.settings import (
    DEFAULT_COMMISSION_RATE,
    DEFAULT_INITIAL_CASH,
    DEFAULT_STAMP_DUTY_RATE,
)
from src.backtest.dual_ma_runner import (
    DEFAULT_DB_PATH,
    DEFAULT_UNIVERSE_PATH,
    read_universe,
)
from src.visualization.equity_curve import (
    load_equal_weight_buy_hold_nav,
    plot_equity_curves,
)


@dataclass(frozen=True)
class CrossSectionalResult:
    """Portfolio-level result from one cross-sectional momentum run."""

    stock_count: int
    missing_codes: tuple[str, ...]
    lookback: int
    rebalance_period: int
    top_n: int
    equity_history: tuple[tuple[date, float], ...]

    @property
    def return_rate(self) -> float:
        """Return the cumulative strategy return."""

        return self.equity_history[-1][1] - 1 if self.equity_history else 0.0

    @property
    def annualized_return(self) -> float:
        """Return the 252-trading-day annualized strategy return."""

        if not self.equity_history:
            return 0.0
        return self.equity_history[-1][1] ** (252 / len(self.equity_history)) - 1

    @property
    def max_drawdown(self) -> float:
        """Return the maximum peak-to-trough loss as a positive ratio."""

        peak = 1.0
        drawdown = 0.0
        for _, value in self.equity_history:
            peak = max(peak, value)
            drawdown = max(drawdown, (peak - value) / peak)
        return drawdown

    @property
    def sharpe_ratio(self) -> float:
        """Return the annualized zero-risk-free-rate Sharpe ratio."""

        values = [value for _, value in self.equity_history]
        returns = [b / a - 1 for a, b in zip(values, values[1:]) if a > 0]
        if len(returns) < 2:
            return 0.0
        mean = sum(returns) / len(returns)
        variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
        deviation = variance**0.5
        return mean / deviation * (252**0.5) if deviation else 0.0


@dataclass(frozen=True)
class SensitivityResult:
    """单组横截面动量参数及其策略结果。"""

    result: CrossSectionalResult


def series_metrics(series: pd.Series) -> tuple[float, float, float, float]:
    """计算净值序列的收益、年化、回撤和夏普。"""

    values = [float(value) for value in series]
    if not values or values[0] <= 0:
        return 0.0, 0.0, 0.0, 0.0
    return_rate = values[-1] - 1
    annualized = values[-1] ** (252 / len(values)) - 1
    peak = values[0]
    max_drawdown = 0.0
    for value in values:
        peak = max(peak, value)
        max_drawdown = max(max_drawdown, (peak - value) / peak)
    returns = [b / a - 1 for a, b in zip(values, values[1:]) if a > 0]
    if len(returns) < 2:
        sharpe = 0.0
    else:
        mean = sum(returns) / len(returns)
        variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
        deviation = variance**0.5
        sharpe = mean / deviation * (252**0.5) if deviation else 0.0
    return return_rate, annualized, max_drawdown, sharpe


def load_close_matrix(
    db_path: str | Path,
    stock_codes: Iterable[str],
    start_date: date,
    end_date: date,
) -> tuple[pd.DataFrame, list[str]]:
    """Load an aligned close-price matrix and return missing symbols."""

    codes = sorted({str(code).zfill(6) for code in stock_codes})
    placeholders = ",".join("?" for _ in codes)
    query = f"""
        SELECT stock_code, trade_date, close
        FROM daily_price
        WHERE stock_code IN ({placeholders})
          AND trade_date BETWEEN ? AND ?
          AND adjust_type = 'qfq'
        ORDER BY trade_date, stock_code
    """
    with sqlite3.connect(Path(db_path)) as connection:
        frame = pd.read_sql_query(
            query,
            connection,
            params=[*codes, start_date.isoformat(), end_date.isoformat()],
        )
    if frame.empty:
        raise ValueError("股票池在指定区间没有行情")
    frame["stock_code"] = frame["stock_code"].astype(str).str.zfill(6)
    frame["trade_date"] = pd.to_datetime(frame["trade_date"])
    prices = frame.pivot(
        index="trade_date", columns="stock_code", values="close"
    ).sort_index()
    available = sorted(set(prices.columns))
    missing = sorted(set(codes) - set(available))
    return prices, missing


def run_cross_sectional_momentum(
    stock_codes: Iterable[str],
    start_date: date,
    end_date: date,
    db_path: str | Path = DEFAULT_DB_PATH,
    lookback: int = 20,
    rebalance_period: int = 20,
    top_n: int = 50,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    commission_rate: float = DEFAULT_COMMISSION_RATE,
    stamp_duty_rate: float = DEFAULT_STAMP_DUTY_RATE,
) -> CrossSectionalResult:
    """运行横截面动量，信号使用前一交易日收盘，调仓在当日收盘近似成交。"""

    if lookback <= 0 or rebalance_period <= 0 or top_n <= 0:
        raise ValueError("回看期、调仓周期和持仓数量必须为正整数")
    if not 0 <= commission_rate < 1 or not 0 <= stamp_duty_rate < 1:
        raise ValueError("交易费率必须在 0 和 1 之间")
    prices, missing = load_close_matrix(db_path, stock_codes, start_date, end_date)
    return run_cross_sectional_momentum_from_prices(
        prices,
        missing,
        lookback=lookback,
        rebalance_period=rebalance_period,
        top_n=top_n,
        initial_cash=initial_cash,
        commission_rate=commission_rate,
        stamp_duty_rate=stamp_duty_rate,
    )


def run_cross_sectional_momentum_from_prices(
    prices: pd.DataFrame,
    missing_codes: Iterable[str] = (),
    lookback: int = 20,
    rebalance_period: int = 20,
    top_n: int = 50,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    commission_rate: float = DEFAULT_COMMISSION_RATE,
    stamp_duty_rate: float = DEFAULT_STAMP_DUTY_RATE,
) -> CrossSectionalResult:
    """在已加载的价格矩阵上运行一组参数。"""

    if lookback <= 0 or rebalance_period <= 0 or top_n <= 0:
        raise ValueError("回看期、调仓周期和持仓数量必须为正整数")
    if not 0 <= commission_rate < 1 or not 0 <= stamp_duty_rate < 1:
        raise ValueError("交易费率必须在 0 和 1 之间")
    prices = prices.ffill()
    dates = list(prices.index)
    cash = float(initial_cash)
    shares = pd.Series(0.0, index=prices.columns)
    equity_history: list[tuple[date, float]] = []
    for index, trade_date in enumerate(dates):
        current = prices.iloc[index]
        current_value = cash + float((shares * current).sum())
        if index > lookback and (index - lookback - 1) % rebalance_period == 0:
            signal_prices = prices.iloc[index - 1]
            past_prices = prices.iloc[index - lookback - 1]
            momentum = signal_prices / past_prices - 1
            ranked = momentum.dropna().sort_values(ascending=False)
            selected = ranked.head(min(top_n, len(ranked))).index
            target_value = current_value / len(selected) if len(selected) else 0.0
            target_shares = pd.Series(0.0, index=prices.columns)
            target_shares.loc[selected] = target_value / current.loc[selected]
            sell_value = float(((shares - target_shares).clip(lower=0) * current).sum())
            buy_value = float(((target_shares - shares).clip(lower=0) * current).sum())
            fees = (
                sell_value * (commission_rate + stamp_duty_rate)
                + buy_value * commission_rate
            )
            current_value = max(0.0, current_value - fees)
            cash = 0.0
            shares = target_shares * (
                current_value / (float((target_shares * current).sum()) or 1.0)
            )
        equity = cash + float((shares * current).sum())
        if index == 0 and not shares.any():
            equity = initial_cash
        equity_history.append((trade_date.date(), equity / initial_cash))
    return CrossSectionalResult(
        len(prices.columns),
        tuple(sorted(str(code).zfill(6) for code in missing_codes)),
        lookback,
        rebalance_period,
        top_n,
        tuple(equity_history),
    )


def run_parameter_sensitivity(
    stock_codes: Iterable[str],
    start_date: date,
    end_date: date,
    db_path: str | Path = DEFAULT_DB_PATH,
    lookbacks: Iterable[int] = (20, 60, 120),
    top_ns: Iterable[int] = (20, 50, 100),
    rebalance_period: int = 20,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    commission_rate: float = DEFAULT_COMMISSION_RATE,
    stamp_duty_rate: float = DEFAULT_STAMP_DUTY_RATE,
) -> list[SensitivityResult]:
    """一次加载行情并运行回看期和持仓数的参数网格。"""

    lookbacks = tuple(lookbacks)
    top_ns = tuple(top_ns)
    if not lookbacks or not top_ns:
        raise ValueError("参数网格不能为空")
    prices, missing = load_close_matrix(db_path, stock_codes, start_date, end_date)
    return [
        SensitivityResult(
            run_cross_sectional_momentum_from_prices(
                prices,
                missing,
                lookback=lookback,
                rebalance_period=rebalance_period,
                top_n=top_n,
                initial_cash=initial_cash,
                commission_rate=commission_rate,
                stamp_duty_rate=stamp_duty_rate,
            )
        )
        for lookback in lookbacks
        for top_n in top_ns
    ]


def write_result(result: CrossSectionalResult, output: str | Path) -> None:
    """Write one cross-sectional momentum result to CSV."""

    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "stocks",
                "missing_codes",
                "lookback",
                "rebalance_period",
                "top_n",
                "return_rate",
                "annualized_return",
                "max_drawdown",
                "sharpe_ratio",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "stocks": result.stock_count,
                "missing_codes": ";".join(result.missing_codes),
                "lookback": result.lookback,
                "rebalance_period": result.rebalance_period,
                "top_n": result.top_n,
                "return_rate": round(result.return_rate, 6),
                "annualized_return": round(result.annualized_return, 6),
                "max_drawdown": round(result.max_drawdown, 6),
                "sharpe_ratio": round(result.sharpe_ratio, 6),
            }
        )


def write_benchmark_comparison(
    result: CrossSectionalResult,
    benchmark: pd.Series,
    output: str | Path,
) -> None:
    """写出横截面动量与等权买入持有基准的对比。"""

    strategy = pd.Series(dict(result.equity_history), dtype=float)
    strategy.index = pd.to_datetime(strategy.index)
    benchmark = benchmark.reindex(strategy.index).ffill().fillna(1.0)
    strategy_metrics = series_metrics(strategy)
    benchmark_metrics = series_metrics(benchmark)
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "stocks",
                "missing_codes",
                "lookback",
                "rebalance_period",
                "top_n",
                "strategy_return_rate",
                "strategy_annualized_return",
                "strategy_max_drawdown",
                "strategy_sharpe_ratio",
                "benchmark_return_rate",
                "benchmark_annualized_return",
                "benchmark_max_drawdown",
                "benchmark_sharpe_ratio",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "stocks": result.stock_count,
                "missing_codes": ";".join(result.missing_codes),
                "lookback": result.lookback,
                "rebalance_period": result.rebalance_period,
                "top_n": result.top_n,
                "strategy_return_rate": round(strategy_metrics[0], 6),
                "strategy_annualized_return": round(strategy_metrics[1], 6),
                "strategy_max_drawdown": round(strategy_metrics[2], 6),
                "strategy_sharpe_ratio": round(strategy_metrics[3], 6),
                "benchmark_return_rate": round(benchmark_metrics[0], 6),
                "benchmark_annualized_return": round(benchmark_metrics[1], 6),
                "benchmark_max_drawdown": round(benchmark_metrics[2], 6),
                "benchmark_sharpe_ratio": round(benchmark_metrics[3], 6),
            }
        )


def write_sensitivity_report(
    results: Iterable[SensitivityResult],
    benchmark: pd.Series,
    output: str | Path,
) -> None:
    """写出参数敏感性及相对基准指标。"""

    benchmark_metrics = series_metrics(benchmark)
    fields = [
        "lookback",
        "rebalance_period",
        "top_n",
        "stocks",
        "missing_codes",
        "return_rate",
        "annualized_return",
        "max_drawdown",
        "sharpe_ratio",
        "benchmark_return_rate",
        "benchmark_annualized_return",
        "benchmark_max_drawdown",
        "benchmark_sharpe_ratio",
        "annualized_excess",
        "sharpe_excess",
    ]
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for item in results:
            result = item.result
            writer.writerow(
                {
                    "lookback": result.lookback,
                    "rebalance_period": result.rebalance_period,
                    "top_n": result.top_n,
                    "stocks": result.stock_count,
                    "missing_codes": ";".join(result.missing_codes),
                    "return_rate": round(result.return_rate, 6),
                    "annualized_return": round(result.annualized_return, 6),
                    "max_drawdown": round(result.max_drawdown, 6),
                    "sharpe_ratio": round(result.sharpe_ratio, 6),
                    "benchmark_return_rate": round(benchmark_metrics[0], 6),
                    "benchmark_annualized_return": round(benchmark_metrics[1], 6),
                    "benchmark_max_drawdown": round(benchmark_metrics[2], 6),
                    "benchmark_sharpe_ratio": round(benchmark_metrics[3], 6),
                    "annualized_excess": round(
                        result.annualized_return - benchmark_metrics[1], 6
                    ),
                    "sharpe_excess": round(
                        result.sharpe_ratio - benchmark_metrics[3], 6
                    ),
                }
            )


def write_sensitivity_conclusion(
    results: Iterable[SensitivityResult],
    benchmark: pd.Series,
    output: str | Path,
) -> None:
    """将敏感性分析结论写成简短 Markdown 报告。"""

    items = list(results)
    if not items:
        raise ValueError("敏感性结果不能为空")
    benchmark_metrics = series_metrics(benchmark)
    best_return = max(items, key=lambda item: item.result.annualized_return).result
    best_sharpe = max(items, key=lambda item: item.result.sharpe_ratio).result
    beating = [
        item.result
        for item in items
        if item.result.annualized_return > benchmark_metrics[1]
    ]
    drawdowns = [item.result.max_drawdown for item in items]
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# 中证500横截面动量参数敏感性结论\n\n"
        "测试固定调仓周期为 20 个交易日，组合按动量排名等权持有。\n\n"
        f"- 参数网格：回看期 `{sorted({item.result.lookback for item in items})}` 日，持仓数 `{sorted({item.result.top_n for item in items})}` 只。\n"
        f"- 基准年化收益率：`{benchmark_metrics[1]:.2%}`；基准最大回撤：`{benchmark_metrics[2]:.2%}`。\n"
        f"- 9 组参数中跑赢基准年化收益的组合：`{len(beating)}/{len(items)}`。\n"
        f"- 最高年化收益组合：回看 `{best_return.lookback}` 日、持仓 `{best_return.top_n}` 只，年化 `{best_return.annualized_return:.2%}`，最大回撤 `{best_return.max_drawdown:.2%}`。\n"
        f"- 最高夏普组合：回看 `{best_sharpe.lookback}` 日、持仓 `{best_sharpe.top_n}` 只，夏普 `{best_sharpe.sharpe_ratio:.3f}`，年化 `{best_sharpe.annualized_return:.2%}`。\n"
        f"- 参数组合最大回撤范围：`{min(drawdowns):.2%}` 至 `{max(drawdowns):.2%}`。\n\n"
        "## 结论\n\n"
        + (
            "在这组参数范围内，横截面动量没有稳定跑赢买入持有基准；应将其定位为风险控制或择时增强候选，而不是已验证的超额收益策略。\n"
            if not beating
            else "部分参数组合跑赢了买入持有基准，但需要样本外区间和滚动验证确认，不能把网格中最高值直接视为可实现收益。\n"
        )
        + "参数变化对结果有实质影响，尤其要同时关注年化收益、最大回撤和夏普，避免只挑选单一最高收益组合。\n\n"
        "## 为什么不能直接照搬美股结论\n\n"
        "经典横截面动量主要在美股等市场形成经验。A股的涨跌停、停牌、较高换手和交易成本，会削弱高频调仓的可实现收益；"
        "同时，A股散户交易占比较高、情绪和政策驱动更明显，风格轮动与快速反转可能更频繁，过去一段时间的强势股不一定延续强势。"
        "这些是对结果的市场机制解释，而不是本次回测单独识别出的因果关系。当前回测还使用了截至 2026 年的中证500成分股快照回溯历史，"
        "存在幸存者偏差，且仅有 499 只股票具备完整本地行情。因此，本次结果更准确的表述是：在当前A股股票池、成本口径和样本区间下，"
        "未观察到稳健的截面动量超额收益；这不等价于证明该方法在所有A股时期都无效。\n",
        encoding="utf-8",
    )


def main() -> int:
    """Run the cross-sectional momentum command-line workflow."""

    parser = argparse.ArgumentParser(description="运行中证500横截面动量策略")
    parser.add_argument("--universe-file", type=Path, default=DEFAULT_UNIVERSE_PATH)
    parser.add_argument(
        "--start-date", type=date.fromisoformat, default=date(2015, 1, 1)
    )
    parser.add_argument("--end-date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--lookback", type=int, default=20)
    parser.add_argument("--rebalance-period", type=int, default=20)
    parser.add_argument("--top-n", type=int, default=50)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plot-output", type=Path)
    parser.add_argument("--comparison-output", type=Path)
    parser.add_argument("--sensitivity-output", type=Path)
    parser.add_argument("--sensitivity-conclusion", type=Path)
    args = parser.parse_args()
    codes = read_universe(args.universe_file)
    result = run_cross_sectional_momentum(
        codes,
        args.start_date,
        args.end_date,
        args.db_path,
        args.lookback,
        args.rebalance_period,
        args.top_n,
    )
    write_result(result, args.output)
    if args.plot_output:
        strategy = pd.Series(dict(result.equity_history), dtype=float)
        strategy.index = pd.to_datetime(strategy.index)
        benchmark = (
            load_equal_weight_buy_hold_nav(
                args.db_path,
                [code for code in codes if code not in result.missing_codes],
                strategy.index.min(),
                strategy.index.max(),
            )
            .reindex(strategy.index)
            .ffill()
            .fillna(1.0)
        )
        if args.comparison_output:
            write_benchmark_comparison(result, benchmark, args.comparison_output)
        plot_equity_curves(
            {
                "Cross-sectional Momentum": strategy,
                "CSI 500 Equal-Weight Buy & Hold": benchmark,
            },
            args.plot_output,
            "CSI 500 Cross-sectional Momentum vs Equal-Weight Buy & Hold",
        )
    elif args.comparison_output:
        strategy = pd.Series(dict(result.equity_history), dtype=float)
        strategy.index = pd.to_datetime(strategy.index)
        benchmark = load_equal_weight_buy_hold_nav(
            args.db_path,
            [code for code in codes if code not in result.missing_codes],
            strategy.index.min(),
            strategy.index.max(),
        )
        write_benchmark_comparison(result, benchmark, args.comparison_output)
    if args.sensitivity_output or args.sensitivity_conclusion:
        sensitivity = run_parameter_sensitivity(
            codes,
            args.start_date,
            args.end_date,
            args.db_path,
            lookbacks=(20, 60, 120),
            top_ns=(20, 50, 100),
            rebalance_period=args.rebalance_period
            if hasattr(args, "rebalance_period")
            else 20,
        )
        first_history = sensitivity[0].result.equity_history
        sensitivity_benchmark = load_equal_weight_buy_hold_nav(
            args.db_path,
            [code for code in codes if code not in sensitivity[0].result.missing_codes],
            first_history[0][0],
            first_history[-1][0],
        )
        if args.sensitivity_output:
            write_sensitivity_report(
                sensitivity, sensitivity_benchmark, args.sensitivity_output
            )
        if args.sensitivity_conclusion:
            write_sensitivity_conclusion(
                sensitivity, sensitivity_benchmark, args.sensitivity_conclusion
            )
    print(f"成功: {result.stock_count} 只，缺失/无数据: {len(result.missing_codes)} 只")
    return 1 if result.missing_codes else 0


if __name__ == "__main__":
    raise SystemExit(main())
