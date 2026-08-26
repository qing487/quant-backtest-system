"""在股票池上批量运行双均线策略。

每只股票独立使用一份账户，避免把不同股票的现金和持仓混在一起。
股票池可以是逐行代码的快照文件，也可以使用 ``@csi300`` 动态标记。
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable
import math

from config.settings import (
    DATABASE_PATH,
    DEFAULT_COMMISSION_RATE,
    DEFAULT_INITIAL_CASH,
    REPORT_DIR,
    UNIVERSE_PATH,
)
from src.data.data_feed import DataFeed
from src.data.data_fetcher import get_csi300_codes, get_csi500_codes
from src.engine.engine import BacktestConfig, BacktestEngine
from src.engine.trade import Trade
from src.strategy.dual_ma import DualMovingAverageStrategy
from src.backtest.reporting import write_daily_equity_report, write_html_backtest_report

DEFAULT_DB_PATH = DATABASE_PATH
DEFAULT_UNIVERSE_PATH = UNIVERSE_PATH


@dataclass(frozen=True)
class DualMAResult:
    """单只股票的双均线回测摘要。"""

    stock_code: str
    bars: int
    trades: int
    initial_equity: float
    final_equity: float
    equity_curve: tuple[float, ...] = ()
    equity_history: tuple[tuple[date, float], ...] = ()
    trade_history: tuple[Trade, ...] = ()

    @property
    def return_rate(self) -> float:
        """Return the cumulative account return."""

        return self.final_equity / self.initial_equity - 1

    @property
    def annualized_return(self) -> float:
        """Return the 252-trading-day annualized account return."""

        if len(self.equity_curve) < 1 or self.initial_equity <= 0:
            return 0.0
        return (self.final_equity / self.initial_equity) ** (
            252 / len(self.equity_curve)
        ) - 1

    @property
    def max_drawdown(self) -> float:
        """Return the maximum peak-to-trough loss as a positive ratio."""

        if not self.equity_curve:
            return 0.0
        peak = self.equity_curve[0]
        drawdown = 0.0
        for equity in self.equity_curve:
            peak = max(peak, equity)
            drawdown = max(drawdown, (peak - equity) / peak)
        return drawdown

    @property
    def sharpe_ratio(self) -> float:
        """Return the annualized zero-risk-free-rate Sharpe ratio."""

        if len(self.equity_curve) < 2:
            return 0.0
        returns = [
            current / previous - 1
            for previous, current in zip(self.equity_curve, self.equity_curve[1:])
            if previous > 0
        ]
        if len(returns) < 2:
            return 0.0
        mean = sum(returns) / len(returns)
        variance = sum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
        deviation = math.sqrt(variance)
        return mean / deviation * math.sqrt(252) if deviation else 0.0


def read_universe(path: str | Path = DEFAULT_UNIVERSE_PATH) -> list[str]:
    """读取股票池；支持 ``@csi300``、``@csi500`` 和注释。"""

    codes: list[str] = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.lower() == "@csi300":
            codes.extend(get_csi300_codes())
        elif line.lower() == "@csi500":
            codes.extend(get_csi500_codes())
        else:
            code = line.zfill(6)
            if len(code) != 6 or not code.isdigit():
                raise ValueError(f"无效的股票代码: {line}")
            codes.append(code)
    return sorted(set(codes))


def run_dual_ma(
    stock_codes: Iterable[str],
    start_date: date,
    end_date: date,
    db_path: str | Path = DEFAULT_DB_PATH,
    short_window: int = 5,
    long_window: int = 20,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    adjust_type: str = "qfq",
    slippage_rate: float = 0.0,
    stamp_duty_rate: float = 0.0,
    minimum_commission: float = 0.0,
    enforce_price_limits: bool = False,
) -> tuple[list[DualMAResult], list[str]]:
    """逐只回测股票池，返回成功结果和失败代码。"""

    results: list[DualMAResult] = []
    failures: list[str] = []
    config = BacktestConfig(
        start_date=start_date,
        end_date=end_date,
        initial_cash=initial_cash,
        slippage_rate=slippage_rate,
        stamp_duty_rate=stamp_duty_rate,
        minimum_commission=minimum_commission,
        enforce_price_limits=enforce_price_limits,
    )
    for raw_code in sorted(set(stock_codes)):
        code = str(raw_code).zfill(6)
        try:
            feed = DataFeed(db_path).load_stock_data(
                code, start_date, end_date, adjust_type
            )
            engine = BacktestEngine(
                config=config,
                strategy=DualMovingAverageStrategy(short_window, long_window),
                data_feed=feed,
            )
            engine.run()
            results.append(
                DualMAResult(
                    code,
                    len(feed),
                    len(engine.trades),
                    initial_cash,
                    engine.portfolio.total_equity,
                    tuple(engine.equity_curve),
                    tuple(engine.equity_history),
                    tuple(engine.trades),
                )
            )
        except (ValueError, FileNotFoundError):
            failures.append(code)
    return results, failures


def _build_parser() -> argparse.ArgumentParser:
    """Build the dual-moving-average command-line parser."""

    parser = argparse.ArgumentParser(description="在股票池上回测双均线策略")
    parser.add_argument("--universe-file", type=Path, default=DEFAULT_UNIVERSE_PATH)
    parser.add_argument("--stock-code", action="append", dest="stock_codes")
    parser.add_argument(
        "--start-date", type=date.fromisoformat, default=date(2015, 1, 1)
    )
    parser.add_argument("--end-date", type=date.fromisoformat, default=date.today())
    parser.add_argument("--short-window", type=int, default=5)
    parser.add_argument("--long-window", type=int, default=20)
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
    """Run the dual-moving-average command-line workflow."""

    args = _build_parser().parse_args()
    codes = args.stock_codes or read_universe(args.universe_file)
    if args.limit is not None:
        if args.limit <= 0:
            raise SystemExit("--limit 必须为正整数")
        codes = codes[: args.limit]
    results, failures = run_dual_ma(
        codes,
        args.start_date,
        args.end_date,
        args.db_path,
        args.short_window,
        args.long_window,
        slippage_rate=args.slippage_rate,
        stamp_duty_rate=args.stamp_duty_rate,
        minimum_commission=args.minimum_commission,
        enforce_price_limits=args.enforce_price_limits,
    )
    rows = [
        {
            "stock_code": r.stock_code,
            "bars": r.bars,
            "trades": r.trades,
            "initial_equity": round(r.initial_equity, 2),
            "final_equity": round(r.final_equity, 2),
            "return_rate": round(r.return_rate, 6),
            "annualized_return": round(r.annualized_return, 6),
            "max_drawdown": round(r.max_drawdown, 6),
            "sharpe_ratio": round(r.sharpe_ratio, 6),
        }
        for r in results
    ]
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "stock_code",
                    "bars",
                    "trades",
                    "initial_equity",
                    "final_equity",
                    "return_rate",
                    "annualized_return",
                    "max_drawdown",
                    "sharpe_ratio",
                ],
            )
            writer.writeheader()
            writer.writerows(rows)
    if args.equity_output:
        write_daily_equity_report(results, args.equity_output)
    report_path = args.html_report or (
        REPORT_DIR / f"dual_ma_backtest_{args.end_date:%Y%m%d}.html"
    )
    if results:
        write_html_backtest_report(
            results,
            report_path,
            strategy_name="Dual Moving Average",
            parameters={
                "Start date": args.start_date,
                "End date": args.end_date,
                "Short window": args.short_window,
                "Long window": args.long_window,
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
    if results:
        avg_return = sum(r.return_rate for r in results) / len(results)
        print(f"平均收益率: {avg_return:.2%}，总交易次数: {sum(r.trades for r in results)}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
