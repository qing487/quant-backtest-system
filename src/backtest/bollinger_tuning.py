"""布林带均值回归策略参数网格调优。"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import date
from itertools import product
from pathlib import Path
from typing import Iterable

from config.settings import DEFAULT_INITIAL_CASH
from src.backtest.dual_ma_runner import (
    DEFAULT_DB_PATH,
    DEFAULT_UNIVERSE_PATH,
    read_universe,
)
from src.backtest.technical_strategy_runner import run_technical_strategy
from src.strategy.mean_reversion import MeanReversionStrategy


@dataclass(frozen=True)
class BollingerTuningResult:
    """Aggregated metrics for one Bollinger parameter combination."""

    window: int
    num_std: float
    stocks: int
    avg_return_rate: float
    avg_max_drawdown: float
    avg_sharpe_ratio: float
    total_trades: int


def tune_bollinger_strategy(
    stock_codes: Iterable[str],
    start_date: date,
    end_date: date,
    db_path: str | Path = DEFAULT_DB_PATH,
    windows: Iterable[int] = (10, 20, 30),
    std_multipliers: Iterable[float] = (1.5, 2.0, 2.5),
    initial_cash: float = DEFAULT_INITIAL_CASH,
) -> tuple[list[BollingerTuningResult], dict[tuple[int, float], list[str]]]:
    """运行布林带参数网格，并返回每组参数的横截面汇总指标。"""

    windows = tuple(windows)
    std_multipliers = tuple(std_multipliers)
    if not windows or any(window < 2 for window in windows):
        raise ValueError("布林带窗口必须至少为 2")
    if not std_multipliers or any(multiplier <= 0 for multiplier in std_multipliers):
        raise ValueError("布林带标准差倍数必须大于 0")

    results: list[BollingerTuningResult] = []
    failures: dict[tuple[int, float], list[str]] = {}
    for window, num_std in product(windows, std_multipliers):
        run_results, run_failures = run_technical_strategy(
            stock_codes,
            start_date,
            end_date,
            strategy=lambda window=window, num_std=num_std: MeanReversionStrategy(
                window=window, num_std=num_std
            ),
            db_path=db_path,
            initial_cash=initial_cash,
        )
        failures[(window, num_std)] = run_failures
        count = len(run_results)
        if count == 0:
            continue
        results.append(
            BollingerTuningResult(
                window=window,
                num_std=num_std,
                stocks=count,
                avg_return_rate=sum(item.return_rate for item in run_results) / count,
                avg_max_drawdown=sum(item.max_drawdown for item in run_results) / count,
                avg_sharpe_ratio=sum(item.sharpe_ratio for item in run_results) / count,
                total_trades=sum(item.trades for item in run_results),
            )
        )
    return results, failures


def write_tuning_report(
    results: Iterable[BollingerTuningResult], output: str | Path
) -> None:
    """Write Bollinger parameter-grid results to CSV."""

    fields = [
        "window",
        "num_std",
        "stocks",
        "avg_return_rate",
        "avg_max_drawdown",
        "avg_sharpe_ratio",
        "total_trades",
    ]
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for result in results:
            writer.writerow(
                {
                    "window": result.window,
                    "num_std": result.num_std,
                    "stocks": result.stocks,
                    "avg_return_rate": round(result.avg_return_rate, 6),
                    "avg_max_drawdown": round(result.avg_max_drawdown, 6),
                    "avg_sharpe_ratio": round(result.avg_sharpe_ratio, 6),
                    "total_trades": result.total_trades,
                }
            )


def main() -> int:
    """Run the Bollinger parameter-tuning command-line workflow."""

    parser = argparse.ArgumentParser(description="调优布林带均值回归策略参数")
    parser.add_argument("--universe-file", type=Path, default=DEFAULT_UNIVERSE_PATH)
    parser.add_argument(
        "--start-date", type=date.fromisoformat, default=date(2015, 1, 1)
    )
    parser.add_argument("--end-date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--window", type=int, action="append", dest="windows")
    parser.add_argument(
        "--num-std", type=float, action="append", dest="std_multipliers"
    )
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    codes = read_universe(args.universe_file)
    if args.limit is not None:
        if args.limit <= 0:
            raise SystemExit("--limit 必须为正整数")
        codes = codes[: args.limit]
    results, failures = tune_bollinger_strategy(
        codes,
        args.start_date,
        args.end_date,
        args.db_path,
        windows=args.windows or (10, 20, 30),
        std_multipliers=args.std_multipliers or (1.5, 2.0, 2.5),
    )
    write_tuning_report(results, args.output)
    print(f"完成 {len(results)} 组参数，失败代码总数: {sum(map(len, failures.values()))}")
    return 1 if any(failures.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
