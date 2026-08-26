"""Migrate the legacy stock database to the constrained v2 schema."""

import argparse
import sqlite3
from pathlib import Path

from config.settings import DATABASE_PATH
from typing import Optional


DEFAULT_DB_PATH = DATABASE_PATH

VALID_ROW_SQL = """
    stock_code IS NOT NULL
    AND length(stock_code) BETWEEN 1 AND 6
    AND stock_code NOT GLOB '*[^0-9]*'
    AND trade_date IS NOT NULL
    AND length(trade_date) = 10
    AND substr(trade_date, 5, 1) = '-'
    AND substr(trade_date, 8, 1) = '-'
    AND trade_date NOT GLOB '*[^0-9-]*'
    AND open IS NOT NULL AND open > 0
    AND high IS NOT NULL AND high > 0
    AND low IS NOT NULL AND low > 0
    AND close IS NOT NULL AND close > 0
    AND volume IS NOT NULL AND volume >= 0
    AND amount IS NOT NULL AND amount >= 0
    AND (amplitude IS NULL OR amplitude >= 0)
    AND (turnover_rate IS NULL OR turnover_rate >= 0)
    AND adjust_type IN ('qfq', 'hfq', 'none')
    AND high >= low
    AND high >= open AND high >= close
    AND low <= open AND low <= close
"""

CREATE_DAILY_PRICE_V2_SQL = """
CREATE TABLE daily_price_v2 (
    stock_code TEXT NOT NULL
        CHECK (
            length(stock_code) = 6
            AND stock_code NOT GLOB '*[^0-9]*'
        ),
    trade_date TEXT NOT NULL
        CHECK (
            length(trade_date) = 10
            AND substr(trade_date, 5, 1) = '-'
            AND substr(trade_date, 8, 1) = '-'
            AND trade_date NOT GLOB '*[^0-9-]*'
        ),
    open REAL NOT NULL CHECK (open > 0),
    high REAL NOT NULL CHECK (high > 0),
    low REAL NOT NULL CHECK (low > 0),
    close REAL NOT NULL CHECK (close > 0),
    volume REAL NOT NULL CHECK (volume >= 0),
    amount REAL NOT NULL CHECK (amount >= 0),
    amplitude REAL CHECK (amplitude IS NULL OR amplitude >= 0),
    pct_change REAL,
    change REAL,
    turnover_rate REAL CHECK (turnover_rate IS NULL OR turnover_rate >= 0),
    adjust_type TEXT NOT NULL CHECK (adjust_type IN ('qfq', 'hfq', 'none')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (stock_code, trade_date, adjust_type),
    CHECK (high >= low),
    CHECK (high >= open AND high >= close),
    CHECK (low <= open AND low <= close)
)
"""

CREATE_SYNC_LOG_SQL = """
CREATE TABLE IF NOT EXISTS data_sync_log (
    sync_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stock_code TEXT NOT NULL
        CHECK (
            length(stock_code) = 6
            AND stock_code NOT GLOB '*[^0-9]*'
        ),
    adjust_type TEXT NOT NULL CHECK (adjust_type IN ('qfq', 'hfq', 'none')),
    last_trade_date TEXT CHECK (
        last_trade_date IS NULL
        OR (
            length(last_trade_date) = 10
            AND substr(last_trade_date, 5, 1) = '-'
            AND substr(last_trade_date, 8, 1) = '-'
            AND last_trade_date NOT GLOB '*[^0-9-]*'
        )
    ),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'success', 'failed')),
    retry_count INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
    started_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT,
    error_message TEXT,
    UNIQUE (stock_code, adjust_type)
)
"""

CREATE_REJECTED_SQL = """
CREATE TABLE IF NOT EXISTS daily_price_rejected (
    stock_code TEXT,
    trade_date TEXT,
    open REAL,
    high REAL,
    low REAL,
    close REAL,
    volume REAL,
    amount REAL,
    amplitude REAL,
    pct_change REAL,
    change REAL,
    turnover_rate REAL,
    adjust_type TEXT,
    rejection_reason TEXT NOT NULL,
    rejected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (stock_code, trade_date, adjust_type)
)
"""


def _table_sql(conn: sqlite3.Connection, table_name: str) -> Optional[str]:
    """Return the CREATE TABLE SQL for a SQLite table when present."""

    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row[0] if row else None


def _is_v2(conn: sqlite3.Connection) -> bool:
    """Return whether the database already uses the constrained v2 schema."""

    daily_price_sql = _table_sql(conn, "daily_price") or ""
    return "CHECK (open > 0)" in daily_price_sql and bool(
        _table_sql(conn, "data_sync_log")
    )


def _ensure_no_normalization_collisions(conn: sqlite3.Connection) -> None:
    """Reject rows that would collide after stock-code normalization."""

    collision = conn.execute(
        """
        WITH codes AS (
            SELECT DISTINCT stock_code FROM daily_price
        ),
        normalized AS (
            SELECT stock_code, printf('%06d', CAST(stock_code AS INTEGER)) AS code
            FROM codes
            WHERE length(stock_code) < 6
              AND stock_code NOT GLOB '*[^0-9]*'
        )
        SELECT normalized.stock_code, normalized.code
        FROM normalized
        JOIN codes ON codes.stock_code = normalized.code
        LIMIT 1
        """
    ).fetchone()
    if collision:
        raise RuntimeError("股票代码补零后与现有代码冲突: " f"{collision[0]} -> {collision[1]}")


def _ensure_indexes(conn: sqlite3.Connection) -> None:
    """Create the canonical v2 query indexes."""

    conn.executescript(
        """
        DROP INDEX IF EXISTS idx_stock_code;
        DROP INDEX IF EXISTS idx_trade_date;
        DROP INDEX IF EXISTS idx_adjust_type;
        CREATE INDEX IF NOT EXISTS idx_date_stock
            ON daily_price(trade_date, stock_code);
        CREATE INDEX IF NOT EXISTS idx_stock_date
            ON daily_price(stock_code, trade_date);
        """
    )
    conn.commit()


def migrate_database(db_path: Path) -> dict:
    """Migrate one database in place and return row-count statistics."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise FileNotFoundError(f"数据库不存在: {db_path}")

    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        if _is_v2(conn):
            _ensure_indexes(conn)
            return {
                "already_v2": True,
                "source_rows": conn.execute(
                    "SELECT COUNT(*) FROM daily_price"
                ).fetchone()[0],
                "migrated_rows": conn.execute(
                    "SELECT COUNT(*) FROM daily_price"
                ).fetchone()[0],
                "rejected_rows": conn.execute(
                    "SELECT COUNT(*) FROM daily_price_rejected"
                ).fetchone()[0]
                if _table_sql(conn, "daily_price_rejected")
                else 0,
            }

        if not _table_sql(conn, "daily_price"):
            raise RuntimeError("缺少 daily_price 表")

        _ensure_no_normalization_collisions(conn)
        source_rows = conn.execute("SELECT COUNT(*) FROM daily_price").fetchone()[0]

        # Dropping legacy indexes first lets SQLite reuse their pages during the copy.
        conn.executescript(
            """
            DROP INDEX IF EXISTS idx_stock_code;
            DROP INDEX IF EXISTS idx_trade_date;
            DROP INDEX IF EXISTS idx_adjust_type;
            DROP INDEX IF EXISTS idx_date_stock;
            DROP INDEX IF EXISTS idx_stock_date;
            """
        )
        conn.commit()

        migration_sql = f"""
        BEGIN IMMEDIATE;

        {CREATE_REJECTED_SQL};

        INSERT OR IGNORE INTO daily_price_rejected (
            stock_code, trade_date, open, high, low, close,
            volume, amount, amplitude, pct_change, change,
            turnover_rate, adjust_type, rejection_reason
        )
        SELECT
            stock_code, trade_date, open, high, low, close,
            volume, amount, amplitude, pct_change, change,
            turnover_rate, adjust_type,
            CASE
                WHEN stock_code IS NULL
                  OR length(stock_code) NOT BETWEEN 1 AND 6
                  OR stock_code GLOB '*[^0-9]*'
                    THEN 'invalid_stock_code'
                WHEN trade_date IS NULL
                  OR length(trade_date) <> 10
                  OR substr(trade_date, 5, 1) <> '-'
                  OR substr(trade_date, 8, 1) <> '-'
                  OR trade_date GLOB '*[^0-9-]*'
                    THEN 'invalid_trade_date'
                WHEN open IS NULL OR open <= 0
                  OR high IS NULL OR high <= 0
                  OR low IS NULL OR low <= 0
                  OR close IS NULL OR close <= 0
                    THEN 'invalid_ohlc_price'
                WHEN high < low OR high < open OR high < close
                  OR low > open OR low > close
                    THEN 'invalid_ohlc_relation'
                WHEN volume IS NULL OR volume < 0
                  OR amount IS NULL OR amount < 0
                    THEN 'invalid_volume_or_amount'
                WHEN (amplitude IS NOT NULL AND amplitude < 0)
                  OR (turnover_rate IS NOT NULL AND turnover_rate < 0)
                    THEN 'invalid_optional_nonnegative'
                ELSE 'invalid_adjust_type'
            END
        FROM daily_price
        WHERE NOT ({VALID_ROW_SQL});

        {CREATE_DAILY_PRICE_V2_SQL};

        INSERT INTO daily_price_v2 (
            stock_code, trade_date, open, high, low, close,
            volume, amount, amplitude, pct_change, change,
            turnover_rate, adjust_type
        )
        SELECT
            printf('%06d', CAST(stock_code AS INTEGER)),
            trade_date, open, high, low, close,
            volume, amount, amplitude, pct_change, change,
            turnover_rate, adjust_type
        FROM daily_price
        WHERE {VALID_ROW_SQL};

        ALTER TABLE daily_price RENAME TO daily_price_legacy;
        ALTER TABLE daily_price_v2 RENAME TO daily_price;
        DROP TABLE daily_price_legacy;

        {CREATE_SYNC_LOG_SQL};

        INSERT INTO data_sync_log (
            stock_code, adjust_type, last_trade_date, status,
            started_at, updated_at, completed_at, error_message
        )
        SELECT
            stock_code,
            adjust_type,
            MAX(trade_date),
            'success',
            CURRENT_TIMESTAMP,
            CURRENT_TIMESTAMP,
            CURRENT_TIMESTAMP,
            NULL
        FROM daily_price
        GROUP BY stock_code, adjust_type
        ON CONFLICT (stock_code, adjust_type) DO UPDATE SET
            last_trade_date = excluded.last_trade_date,
            status = 'success',
            updated_at = CURRENT_TIMESTAMP,
            completed_at = CURRENT_TIMESTAMP,
            error_message = NULL;

        PRAGMA user_version = 2;
        COMMIT;
        """

        try:
            conn.executescript(migration_sql)
        except Exception:
            conn.rollback()
            raise

        _ensure_indexes(conn)
        migrated_rows = conn.execute("SELECT COUNT(*) FROM daily_price").fetchone()[0]
        rejected_rows = conn.execute(
            "SELECT COUNT(*) FROM daily_price_rejected"
        ).fetchone()[0]
        if migrated_rows + rejected_rows != source_rows:
            raise RuntimeError(
                "迁移行数不一致: "
                f"source={source_rows}, migrated={migrated_rows}, rejected={rejected_rows}"
            )

        return {
            "already_v2": False,
            "source_rows": source_rows,
            "migrated_rows": migrated_rows,
            "rejected_rows": rejected_rows,
        }


def main() -> None:
    """Run the v2 database migration command-line workflow."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "database",
        nargs="?",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path (default: {DEFAULT_DB_PATH})",
    )
    args = parser.parse_args()
    result = migrate_database(args.database)
    print(
        "迁移完成: "
        f"source={result['source_rows']}, "
        f"migrated={result['migrated_rows']}, "
        f"rejected={result['rejected_rows']}, "
        f"already_v2={result['already_v2']}"
    )


if __name__ == "__main__":
    main()
