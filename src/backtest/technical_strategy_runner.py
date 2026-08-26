"""通用技术策略批量回测入口。"""

from __future__ import annotations

import argparse
import csv
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

from config.settings import DEFAULT_COMMISSION_RATE, DEFAULT_INITIAL_CASH, REPORT_DIR
from src.backtest.dual_ma_runner import (
    DEFAULT_DB_PATH,
    DEFAULT_UNIVERSE_PATH,
    read_universe,
)
from src.backtest.reporting import write_daily_equity_report, write_html_backtest_report
from src.data.data_feed import DataFeed
from src.engine.engine import BacktestConfig, BacktestEngine
from src.engine.trade import Trade
from src.strategy.base import BaseStrategy
from src.strategy.mean_reversion import MeanReversionStrategy
from src.strategy.momentum import MomentumStrategy

StrategyFactory = Callable[[], BaseStrategy]


@dataclass(frozen=True)
class TechnicalStrategyResult:
    """Per-symbol result produced by a technical-strategy backtest."""

    stock_code: str
    bars: int
    trades: int
    initial_equity: float
    final_equity: float
    equity_history: tuple[tuple[date, float], ...] = ()
    trade_history: tuple[Trade, ...] = ()

    @property
    def return_rate(self) -> float:
        """Return the cumulative account return."""

        return self.final_equity / self.initial_equity - 1

    @property
    def annualized_return(self) -> float:
        """按 252 个交易日折算的年化收益率。"""

        if not self.equity_history or self.initial_equity <= 0:
            return 0.0
        return (self.final_equity / self.initial_equity) ** (
            252 / len(self.equity_history)
        ) - 1

    @property
    def max_drawdown(self) -> float:
        """Return the maximum peak-to-trough loss as a positive ratio."""

        if not self.equity_history:
            return 0.0
        peak = self.equity_history[0][1]
        drawdown = 0.0
        for _, equity in self.equity_history:
            peak = max(peak, equity)
            drawdown = max(drawdown, (peak - equity) / peak)
        return drawdown

    @property
    def sharpe_ratio(self) -> float:
        """Return the annualized zero-risk-free-rate Sharpe ratio."""

        equities = [equity for _, equity in self.equity_history]
        returns = [
            current / previous - 1
            for previous, current in zip(equities, equities[1:])
            if previous > 0
        ]
        if len(returns) < 2:
            return 0.0
        mean = sum(returns) / len(returns)
        variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
        deviation = math.sqrt(variance)
        return mean / deviation * math.sqrt(252) if deviation else 0.0


def build_strategy(name: str, **kwargs: object) -> BaseStrategy:
    """按名称构造内置技术策略。"""
    factories: dict[str, type[BaseStrategy]] = {
        "momentum": MomentumStrategy,
        "mean_reversion": MeanReversionStrategy,
    }
    try:
        return factories[name.lower()](**kwargs)
    except KeyError as exc:
        raise ValueError(f"不支持的技术策略: {name}") from exc


def run_technical_strategy(
    stock_codes: Iterable[str],
    start_date: date,
    end_date: date,
    strategy: str | StrategyFactory,
    db_path: str | Path = DEFAULT_DB_PATH,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    adjust_type: str = "qfq",
    slippage_rate: float = 0.0,
    stamp_duty_rate: float = 0.0,
    minimum_commission: float = 0.0,
    enforce_price_limits: bool = False,
) -> tuple[list[TechnicalStrategyResult], list[str]]:
    """在股票池上逐股运行指定技术策略。"""
    config = BacktestConfig(
        start_date=start_date,
        end_date=end_date,
        initial_cash=initial_cash,
        slippage_rate=slippage_rate,
        stamp_duty_rate=stamp_duty_rate,
        minimum_commission=minimum_commission,
        enforce_price_limits=enforce_price_limits,
    )
    results: list[TechnicalStrategyResult] = []
    failures: list[str] = []
    for raw_code in sorted(set(stock_codes)):
        code = str(raw_code).zfill(6)
        try:
            feed = DataFeed(db_path).load_stock_data(
                code, start_date, end_date, adjust_type
            )
            instance = strategy() if callable(strategy) else build_strategy(strategy)
            engine = BacktestEngine(config=config, strategy=instance, data_feed=feed)
            engine.run()
            results.append(
                TechnicalStrategyResult(
                    code,
                    len(feed),
                    len(engine.trades),
                    initial_cash,
                    engine.portfolio.total_equity,
                    tuple(engine.equity_history),
                    tuple(engine.trades),
                )
            )
        except (ValueError, FileNotFoundError):
            failures.append(code)
    return results, failures


def write_report(
    results: Iterable[TechnicalStrategyResult], output: str | Path
) -> None:
    """Write per-symbol technical-strategy metrics to CSV."""

    fields = [
        "stock_code",
        "bars",
        "trades",
        "initial_equity",
        "final_equity",
        "return_rate",
        "annualized_return",
        "max_drawdown",
        "sharpe_ratio",
    ]
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for item in results:
            writer.writerow(
                {
                    "stock_code": item.stock_code,
                    "bars": item.bars,
                    "trades": item.trades,
                    "initial_equity": round(item.initial_equity, 2),
                    "final_equity": round(item.final_equity, 2),
                    "return_rate": round(item.return_rate, 6),
                    "annualized_return": round(item.annualized_return, 6),
                    "max_drawdown": round(item.max_drawdown, 6),
                    "sharpe_ratio": round(item.sharpe_ratio, 6),
                }
            )


def _build_parser() -> argparse.ArgumentParser:
    """Build the technical-strategy command-line parser."""

    parser = argparse.ArgumentParser(description="批量回测动量或均值回归策略")
    parser.add_argument("strategy", choices=("momentum", "mean_reversion"))
    parser.add_argument("--universe-file", type=Path, default=DEFAULT_UNIVERSE_PATH)
    parser.add_argument("--stock-code", action="append", dest="stock_codes")
    parser.add_argument(
        "--start-date", type=date.fromisoformat, default=date(2015, 1, 1)
    )
    parser.add_argument("--end-date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--equity-output", type=Path)
    parser.add_argument("--html-report", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--slippage-rate", type=float, default=0.0)
    parser.add_argument("--stamp-duty-rate", type=float, default=0.0)
    parser.add_argument("--minimum-commission", type=float, default=0.0)
    parser.add_argument("--enforce-price-limits", action="store_true")
    return parser


def main() -> int:
    """Run the technical-strategy command-line workflow."""

    args = _build_parser().parse_args()
    codes = args.stock_codes or read_universe(args.universe_file)
    if args.limit is not None:
        if args.limit <= 0:
            raise SystemExit("--limit 必须为正整数")
        codes = codes[: args.limit]
    results, failures = run_technical_strategy(
        codes,
        args.start_date,
        args.end_date,
        args.strategy,
        args.db_path,
        slippage_rate=args.slippage_rate,
        stamp_duty_rate=args.stamp_duty_rate,
        minimum_commission=args.minimum_commission,
        enforce_price_limits=args.enforce_price_limits,
    )
    if args.output:
        write_report(results, args.output)
    if args.equity_output:
        write_daily_equity_report(results, args.equity_output)
    report_path = args.html_report or (
        REPORT_DIR / f"{args.strategy}_backtest_{args.end_date:%Y%m%d}.html"
    )
    if results:
        write_html_backtest_report(
            results,
            report_path,
            strategy_name=args.strategy.replace("_", " ").title(),
            parameters={
                "Start date": args.start_date,
                "End date": args.end_date,
                "Strategy": args.strategy,
                "Stocks requested": len(codes),
                "Initial cash": DEFAULT_INITIAL_CASH,
                "Commission rate": DEFAULT_COMMISSION_RATE,
                "Adjust type": "qfq",
                "Slippage rate": args.slippage_rate,
                "Stamp duty rate": args.stamp_duty_rate,
                "Minimum commission": args.minimum_commission,
                "Enforce price limits": args.enforce_price_limits,
            },
        )
        print(f"HTML report: {report_path}")
    print(f"成功: {len(results)} 只，失败/无数据: {len(failures)} 只")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
