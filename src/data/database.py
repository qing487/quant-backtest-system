"""SQLite schema initialization and cleaned-market-data import utilities."""

import logging
import sqlite3
import time
from pathlib import Path
from typing import Optional

import pandas as pd

from config.settings import DATABASE_PATH, PROCESSED_DATA_DIR

DB_PATH = DATABASE_PATH
PROCESSED_DIR = PROCESSED_DATA_DIR
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
ADJUST_DIRS = ["qfq", "hfq", "none"]
BATCH_SIZE = 10000

DAILY_PRICE_COLUMNS = [
    "stock_code",
    "trade_date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
    "amplitude",
    "pct_change",
    "change",
    "turnover_rate",
    "adjust_type",
]

UPSERT_DAILY_PRICE_SQL = """
INSERT INTO daily_price (
    stock_code, trade_date, open, high, low, close,
    volume, amount, amplitude, pct_change, change,
    turnover_rate, adjust_type
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (stock_code, trade_date, adjust_type)
DO UPDATE SET
    open = excluded.open,
    high = excluded.high,
    low = excluded.low,
    close = excluded.close,
    volume = excluded.volume,
    amount = excluded.amount,
    amplitude = excluded.amplitude,
    pct_change = excluded.pct_change,
    change = excluded.change,
    turnover_rate = excluded.turnover_rate
"""

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def initialize_database(conn: sqlite3.Connection) -> None:
    """Create tables and indexes from the canonical schema file."""
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()


def get_last_trade_date(
    conn: sqlite3.Connection, stock_code: str, adjust_type: str
) -> Optional[str]:
    """Return the most recent committed trade date for one symbol and adjustment."""

    row = conn.execute(
        """
        SELECT last_trade_date
        FROM data_sync_log
        WHERE stock_code = ? AND adjust_type = ?
        """,
        (stock_code, adjust_type),
    ).fetchone()
    return row[0] if row else None


def _mark_sync_started(
    conn: sqlite3.Connection, stock_code: str, adjust_type: str
) -> None:
    """Mark one symbol and adjustment stream as running."""

    conn.execute(
        """
        INSERT INTO data_sync_log (
            stock_code, adjust_type, status, started_at, updated_at
        )
        VALUES (?, ?, 'running', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        ON CONFLICT (stock_code, adjust_type)
        DO UPDATE SET
            status = 'running',
            started_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP,
            completed_at = NULL,
            error_message = NULL
        """,
        (stock_code, adjust_type),
    )
    conn.commit()


def _update_checkpoint(
    conn: sqlite3.Connection,
    stock_code: str,
    adjust_type: str,
    last_trade_date: str,
) -> None:
    """Persist the latest committed trade-date checkpoint."""

    conn.execute(
        """
        UPDATE data_sync_log
        SET last_trade_date = ?, updated_at = CURRENT_TIMESTAMP
        WHERE stock_code = ? AND adjust_type = ?
        """,
        (last_trade_date, stock_code, adjust_type),
    )


def _mark_sync_succeeded(
    conn: sqlite3.Connection, stock_code: str, adjust_type: str
) -> None:
    """Mark one data-import stream as successfully completed."""

    conn.execute(
        """
        UPDATE data_sync_log
        SET status = 'success',
            retry_count = 0,
            updated_at = CURRENT_TIMESTAMP,
            completed_at = CURRENT_TIMESTAMP,
            error_message = NULL
        WHERE stock_code = ? AND adjust_type = ?
        """,
        (stock_code, adjust_type),
    )
    conn.commit()


def _mark_sync_failed(
    conn: sqlite3.Connection,
    stock_code: str,
    adjust_type: str,
    error_message: str,
) -> None:
    """Mark one data-import stream as failed with an error message."""

    conn.execute(
        """
        UPDATE data_sync_log
        SET status = 'failed',
            retry_count = retry_count + 1,
            updated_at = CURRENT_TIMESTAMP,
            completed_at = NULL,
            error_message = ?
        WHERE stock_code = ? AND adjust_type = ?
        """,
        (error_message, stock_code, adjust_type),
    )
    conn.commit()


def _as_sql_value(value):
    """Convert pandas and NumPy scalar values to SQLite-compatible values."""

    if pd.isna(value):
        return None
    return value.item() if hasattr(value, "item") else value


def _batch_rows(batch: pd.DataFrame):
    """Convert a normalized DataFrame batch into SQLite parameter tuples."""

    return [
        tuple(_as_sql_value(value) for value in row)
        for row in batch[DAILY_PRICE_COLUMNS].itertuples(index=False, name=None)
    ]


def import_single_file(
    conn: sqlite3.Connection,
    csv_path: Path,
    adjust_type: str,
    force: bool = False,
) -> Optional[int]:
    """Import one normalized CSV and return inserted rows, or ``None`` on failure."""

    stock_code = csv_path.stem.zfill(6)
    _mark_sync_started(conn, stock_code, adjust_type)

    try:
        df = pd.read_csv(
            csv_path,
            dtype={
                "stock_code": "string",
                "trade_date": "string",
                "adjust_type": "string",
            },
        )
        if df.empty:
            _mark_sync_succeeded(conn, stock_code, adjust_type)
            return 0

        missing_columns = set(DAILY_PRICE_COLUMNS) - set(df.columns)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise ValueError(f"CSV 缺少字段: {missing}")

        df = df[DAILY_PRICE_COLUMNS].copy()
        df["stock_code"] = df["stock_code"].str.zfill(6)
        df["adjust_type"] = adjust_type
        df = df.sort_values("trade_date")

        last_trade_date = get_last_trade_date(conn, stock_code, adjust_type)
        if last_trade_date and not force:
            df = df[df["trade_date"] > last_trade_date]

        if df.empty:
            _mark_sync_succeeded(conn, stock_code, adjust_type)
            return 0

        inserted = 0
        for start in range(0, len(df), BATCH_SIZE):
            batch = df.iloc[start : start + BATCH_SIZE]
            checkpoint = str(batch["trade_date"].iloc[-1])
            try:
                conn.execute("BEGIN")
                conn.executemany(UPSERT_DAILY_PRICE_SQL, _batch_rows(batch))
                _update_checkpoint(conn, stock_code, adjust_type, checkpoint)
                conn.commit()
                inserted += len(batch)
            except Exception:
                conn.rollback()
                raise

        _mark_sync_succeeded(conn, stock_code, adjust_type)
        return inserted
    except Exception as exc:
        conn.rollback()
        _mark_sync_failed(conn, stock_code, adjust_type, str(exc))
        logger.error("导入失败: %s, %s", csv_path.name, exc)
        return None


def import_all(limit: int | None = None, force: bool = False) -> None:
    """Import all normalized CSV files into the configured SQLite database."""

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    total_files = 0
    total_rows = 0
    skipped = 0
    failed = 0

    with sqlite3.connect(str(DB_PATH)) as conn:
        initialize_database(conn)
        for adjust_type in ADJUST_DIRS:
            folder = PROCESSED_DIR / adjust_type
            if not folder.exists():
                continue

            csv_files = sorted(folder.glob("*.csv"))
            logger.info("开始导入 %s 目录，共 %s 个文件", adjust_type, len(csv_files))
            for idx, csv_path in enumerate(csv_files, 1):
                if limit and idx > limit:
                    logger.info("达到测试上限 %s，停止导入此目录", limit)
                    break

                logger.info(
                    "[%s/%s] 正在导入: %s (%s)",
                    idx,
                    len(csv_files),
                    csv_path.stem,
                    adjust_type,
                )
                rows = import_single_file(conn, csv_path, adjust_type, force=force)
                if rows is None:
                    failed += 1
                elif rows == 0:
                    skipped += 1
                else:
                    total_rows += rows
                    total_files += 1
                    logger.info("导入成功: %s 行", rows)
                time.sleep(0.05)

    logger.info(
        "完成！成功: %s, 无新增: %s, 失败: %s, 总行数: %s",
        total_files,
        skipped,
        failed,
        total_rows,
    )


if __name__ == "__main__":
    import_all()
