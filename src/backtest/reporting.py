"""批量回测报告的共享写出工具。"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Iterable, Protocol


class HasEquityHistory(Protocol):
    stock_code: str
    equity_history: tuple[tuple[date, float], ...]


def write_daily_equity_report(
    results: Iterable[HasEquityHistory], output: str | Path
) -> None:
    """逐行写出每只股票在每个交易日收盘时的账户权益。"""

    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["stock_code", "trade_date", "equity"]
        )
        writer.writeheader()
        for result in results:
            for trade_date, equity in result.equity_history:
                writer.writerow(
                    {
                        "stock_code": result.stock_code,
                        "trade_date": trade_date.isoformat(),
                        "equity": round(equity, 2),
                    }
                )
