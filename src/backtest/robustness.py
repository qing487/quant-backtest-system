"""技术策略的极端收益股票剔除稳健性分析。"""

from __future__ import annotations

import argparse
import csv
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable

from config.settings import DEFAULT_INITIAL_CASH
from src.backtest.dual_ma_runner import (
    DEFAULT_DB_PATH,
    DEFAULT_UNIVERSE_PATH,
    read_universe,
    run_dual_ma,
)
from src.backtest.technical_strategy_runner import run_technical_strategy
from src.visualization.equity_curve import load_equal_weight_buy_hold_nav


@dataclass(frozen=True)
class RobustnessResult:
    """Metrics for one extreme-return exclusion scenario."""

    strategy: str
    exclusion: str
    excluded_count: int
    excluded_codes: tuple[str, ...]
    stocks: int
    failures: int
    average_return_rate: float
    average_annualized_return: float
    average_max_drawdown: float
    average_sharpe_ratio: float


@dataclass(frozen=True)
class MomentumBenchmarkComparison:
    """Momentum and benchmark metrics after excluding top-return symbols."""

    excluded_codes: tuple[str, ...]
    stocks: int
    strategy_average_return_rate: float
    strategy_average_annualized_return: float
    strategy_average_max_drawdown: float
    strategy_average_sharpe_ratio: float
    benchmark_return_rate: float
    benchmark_annualized_return: float
    benchmark_max_drawdown: float
    benchmark_sharpe_ratio: float


def _run_strategy(
    stock_codes: Iterable[str],
    start_date: date,
    end_date: date,
    strategy: str,
    db_path: str | Path,
    initial_cash: float,
    short_window: int,
    long_window: int,
):
    """统一运行双均线和技术策略，保证剔除规则使用同一回测口径。"""

    if strategy == "dual_ma":
        return run_dual_ma(
            stock_codes,
            start_date,
            end_date,
            db_path=db_path,
            short_window=short_window,
            long_window=long_window,
            initial_cash=initial_cash,
        )
    if strategy in {"momentum", "mean_reversion"}:
        return run_technical_strategy(
            stock_codes,
            start_date,
            end_date,
            strategy,
            db_path,
            initial_cash,
        )
    raise ValueError(f"不支持的稳健性分析策略: {strategy}")


def analyze_top_return_exclusions(
    stock_codes: Iterable[str],
    start_date: date,
    end_date: date,
    strategy: str,
    db_path: str | Path = DEFAULT_DB_PATH,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    short_window: int = 5,
    long_window: int = 20,
) -> tuple[list[RobustnessResult], list[str]]:
    """剔除基准回测中收益最高股票后，重新运行策略。"""

    codes = sorted({str(code).zfill(6) for code in stock_codes})
    baseline, baseline_failures = _run_strategy(
        codes,
        start_date,
        end_date,
        strategy,
        db_path,
        initial_cash,
        short_window,
        long_window,
    )
    ranked = sorted(baseline, key=lambda item: item.return_rate, reverse=True)
    scenarios = [
        ("top_10_percent", max(1, math.ceil(len(ranked) * 0.10))),
        ("top_5", 5),
        ("top_1", 1),
    ]
    results: list[RobustnessResult] = []
    for label, count in scenarios:
        excluded = tuple(item.stock_code for item in ranked[: min(count, len(ranked))])
        remaining = [code for code in codes if code not in excluded]
        rerun, failures = _run_strategy(
            remaining,
            start_date,
            end_date,
            strategy,
            db_path,
            initial_cash,
            short_window,
            long_window,
        )
        if rerun:
            results.append(
                RobustnessResult(
                    strategy,
                    label,
                    len(excluded),
                    excluded,
                    len(rerun),
                    len(failures),
                    sum(item.return_rate for item in rerun) / len(rerun),
                    sum(item.annualized_return for item in rerun) / len(rerun),
                    sum(item.max_drawdown for item in rerun) / len(rerun),
                    sum(item.sharpe_ratio for item in rerun) / len(rerun),
                )
            )
    return results, baseline_failures


def write_robustness_report(
    results: Iterable[RobustnessResult], output: str | Path
) -> None:
    """Write robustness scenario metrics to CSV."""

    fields = [
        "strategy",
        "exclusion",
        "excluded_count",
        "excluded_codes",
        "stocks",
        "failures",
        "average_return_rate",
        "average_annualized_return",
        "average_max_drawdown",
        "average_sharpe_ratio",
    ]
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for result in results:
            writer.writerow(
                {
                    "strategy": result.strategy,
                    "exclusion": result.exclusion,
                    "excluded_count": result.excluded_count,
                    "excluded_codes": ";".join(result.excluded_codes),
                    "stocks": result.stocks,
                    "failures": result.failures,
                    "average_return_rate": round(result.average_return_rate, 6),
                    "average_annualized_return": round(
                        result.average_annualized_return, 6
                    ),
                    "average_max_drawdown": round(result.average_max_drawdown, 6),
                    "average_sharpe_ratio": round(result.average_sharpe_ratio, 6),
                }
            )


def _series_metrics(series) -> tuple[float, float, float, float]:
    """Calculate return, annualized return, drawdown, and Sharpe for a series."""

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
    returns = [
        current / previous - 1
        for previous, current in zip(values, values[1:])
        if previous > 0
    ]
    if len(returns) < 2:
        sharpe = 0.0
    else:
        mean = sum(returns) / len(returns)
        variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
        deviation = variance**0.5
        sharpe = mean / deviation * (252**0.5) if deviation else 0.0
    return return_rate, annualized, max_drawdown, sharpe


def compare_momentum_after_top5(
    stock_codes: Iterable[str],
    start_date: date,
    end_date: date,
    db_path: str | Path = DEFAULT_DB_PATH,
    initial_cash: float = DEFAULT_INITIAL_CASH,
) -> tuple[MomentumBenchmarkComparison, list[str]]:
    """在剔除动量收益最高五只股票后，对比动量与含成本基准。"""

    codes = sorted({str(code).zfill(6) for code in stock_codes})
    baseline, baseline_failures = run_technical_strategy(
        codes, start_date, end_date, "momentum", db_path, initial_cash
    )
    ranked = sorted(baseline, key=lambda item: item.return_rate, reverse=True)
    excluded = tuple(item.stock_code for item in ranked[:5])
    remaining = [code for code in codes if code not in excluded]
    strategy_results, rerun_failures = run_technical_strategy(
        remaining, start_date, end_date, "momentum", db_path, initial_cash
    )
    if not strategy_results:
        raise ValueError("剔除 top5 后没有可用的动量回测结果")
    start = min(
        item.equity_history[0][0] for item in strategy_results if item.equity_history
    )
    end = max(
        item.equity_history[-1][0] for item in strategy_results if item.equity_history
    )
    benchmark = load_equal_weight_buy_hold_nav(db_path, remaining, start, end)
    benchmark_metrics = _series_metrics(benchmark)
    comparison = MomentumBenchmarkComparison(
        excluded_codes=excluded,
        stocks=len(strategy_results),
        strategy_average_return_rate=sum(item.return_rate for item in strategy_results)
        / len(strategy_results),
        strategy_average_annualized_return=sum(
            item.annualized_return for item in strategy_results
        )
        / len(strategy_results),
        strategy_average_max_drawdown=sum(
            item.max_drawdown for item in strategy_results
        )
        / len(strategy_results),
        strategy_average_sharpe_ratio=sum(
            item.sharpe_ratio for item in strategy_results
        )
        / len(strategy_results),
        benchmark_return_rate=benchmark_metrics[0],
        benchmark_annualized_return=benchmark_metrics[1],
        benchmark_max_drawdown=benchmark_metrics[2],
        benchmark_sharpe_ratio=benchmark_metrics[3],
    )
    return comparison, baseline_failures + rerun_failures


def write_momentum_benchmark_comparison(
    comparison: MomentumBenchmarkComparison, output: str | Path
) -> None:
    """写出剔除 top5 后动量与基准的对比报告。"""

    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "excluded_codes",
                "stocks",
                "strategy_average_return_rate",
                "strategy_average_annualized_return",
                "strategy_average_max_drawdown",
                "strategy_average_sharpe_ratio",
                "benchmark_return_rate",
                "benchmark_annualized_return",
                "benchmark_max_drawdown",
                "benchmark_sharpe_ratio",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "excluded_codes": ";".join(comparison.excluded_codes),
                "stocks": comparison.stocks,
                "strategy_average_return_rate": round(
                    comparison.strategy_average_return_rate, 6
                ),
                "strategy_average_annualized_return": round(
                    comparison.strategy_average_annualized_return, 6
                ),
                "strategy_average_max_drawdown": round(
                    comparison.strategy_average_max_drawdown, 6
                ),
                "strategy_average_sharpe_ratio": round(
                    comparison.strategy_average_sharpe_ratio, 6
                ),
                "benchmark_return_rate": round(comparison.benchmark_return_rate, 6),
                "benchmark_annualized_return": round(
                    comparison.benchmark_annualized_return, 6
                ),
                "benchmark_max_drawdown": round(comparison.benchmark_max_drawdown, 6),
                "benchmark_sharpe_ratio": round(comparison.benchmark_sharpe_ratio, 6),
            }
        )


def main() -> int:
    """Run the robustness-analysis command-line workflow."""

    parser = argparse.ArgumentParser(description="分析剔除极端收益股票后的策略稳健性")
    parser.add_argument("strategy", choices=("dual_ma", "momentum", "mean_reversion"))
    parser.add_argument("--universe-file", type=Path, default=DEFAULT_UNIVERSE_PATH)
    parser.add_argument(
        "--start-date", type=date.fromisoformat, default=date(2015, 1, 1)
    )
    parser.add_argument("--end-date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--short-window", type=int, default=5)
    parser.add_argument("--long-window", type=int, default=20)
    parser.add_argument("--momentum-benchmark-output", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    results, failures = analyze_top_return_exclusions(
        read_universe(args.universe_file),
        args.start_date,
        args.end_date,
        args.strategy,
        args.db_path,
        short_window=args.short_window,
        long_window=args.long_window,
    )
    write_robustness_report(results, args.output)
    if args.momentum_benchmark_output:
        if args.strategy != "momentum":
            raise SystemExit("--momentum-benchmark-output 只适用于 momentum")
        comparison, comparison_failures = compare_momentum_after_top5(
            read_universe(args.universe_file),
            args.start_date,
            args.end_date,
            args.db_path,
        )
        write_momentum_benchmark_comparison(comparison, args.momentum_benchmark_output)
        failures.extend(comparison_failures)
    print(f"完成: {len(results)} 个场景，基准失败 {len(failures)} 只")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
