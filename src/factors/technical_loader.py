"""计算并批量写入日频技术面因子。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from src.data.database import initialize_database
from src.factors.technical import compute_technical_factors

FACTOR_COLUMNS = (
    "return_5d",
    "return_20d",
    "return_60d",
    "sma_5",
    "sma_20",
    "sma_60",
    "ema_5",
    "ema_20",
    "close_to_sma_20",
    "rsi_14",
    "macd",
    "macd_signal",
    "macd_hist",
    "bollinger_pctb_20",
    "bollinger_bandwidth_20",
    "atr_20",
    "atr_pct_20",
    "volatility_20",
    "obv",
    "volume_ratio_20",
)


@dataclass
class TechnicalLoadStats:
    """Counters and failed symbols from one technical-factor loading run."""

    stocks_processed: int = 0
    rows_written: int = 0
    failures: list[str] = field(default_factory=list)


def load_stock_technical_factors(
    conn: sqlite3.Connection,
    stock_code: str,
    start_date: date | None = None,
    end_date: date | None = None,
    adjust_type: str = "qfq",
) -> int:
    """Calculate and upsert technical factors for one symbol."""

    query = "SELECT trade_date, open, high, low, close, volume FROM daily_price WHERE stock_code = ? AND adjust_type = ?"
    params: list[object] = [str(stock_code).zfill(6), adjust_type]
    if start_date is not None:
        query += " AND trade_date >= ?"
        params.append(start_date.isoformat())
    if end_date is not None:
        query += " AND trade_date <= ?"
        params.append(end_date.isoformat())
    query += " ORDER BY trade_date"
    prices = pd.read_sql_query(query, conn, params=params)
    if prices.empty:
        return 0
    factors = compute_technical_factors(prices)
    rows = factors[["trade_date", *FACTOR_COLUMNS]].copy()
    rows["stock_code"] = str(stock_code).zfill(6)
    rows["adjust_type"] = adjust_type
    rows["trade_date"] = rows["trade_date"].dt.strftime("%Y-%m-%d")
    rows = rows[["stock_code", "trade_date", "adjust_type", *FACTOR_COLUMNS]]
    placeholders = ",".join("?" for _ in rows.columns)
    conn.executemany(
        f"INSERT OR REPLACE INTO technical_factor_values ({','.join(rows.columns)}) VALUES ({placeholders})",
        [
            tuple(None if pd.isna(v) else v for v in row)
            for row in rows.itertuples(index=False, name=None)
        ],
    )
    return len(rows)


def load_technical_factors(
    db_path: str | Path,
    stock_codes: list[str] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    adjust_type: str = "qfq",
) -> TechnicalLoadStats:
    """Calculate and persist technical factors for a symbol list or database."""

    conn = sqlite3.connect(db_path)
    initialize_database(conn)
    codes = stock_codes or [
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT stock_code FROM daily_price ORDER BY stock_code"
        )
    ]
    stats = TechnicalLoadStats()
    try:
        for code in codes:
            try:
                stats.rows_written += load_stock_technical_factors(
                    conn, code, start_date, end_date, adjust_type
                )
                stats.stocks_processed += 1
            except Exception:
                stats.failures.append(str(code).zfill(6))
        conn.commit()
    finally:
        conn.close()
    return stats


__all__ = [
    "FACTOR_COLUMNS",
    "TechnicalLoadStats",
    "load_stock_technical_factors",
    "load_technical_factors",
]
