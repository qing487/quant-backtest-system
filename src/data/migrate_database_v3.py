"""Add the database-generated daily_price.created_at column."""

import argparse
import sqlite3
from pathlib import Path

from config.settings import DATABASE_PATH


DEFAULT_DB_PATH = DATABASE_PATH

CREATE_DAILY_PRICE_V3_SQL = """
CREATE TABLE daily_price_v3 (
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


def _table_sql(conn: sqlite3.Connection, table_name: str) -> str | None:
    """Return the CREATE TABLE SQL for a SQLite table when present."""

    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row[0] if row else None


def _has_created_at(conn: sqlite3.Connection) -> bool:
    """Return whether daily_price already contains the v3 audit column."""

    return any(
        row[1] == "created_at"
        for row in conn.execute("PRAGMA table_info('daily_price')")
    )


def _ensure_indexes(conn: sqlite3.Connection) -> None:
    """Create the canonical daily-price indexes after migration."""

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


def migrate_database(db_path: Path) -> dict[str, int | bool]:
    """Rebuild daily_price with created_at and return migration statistics."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise FileNotFoundError(f"数据库不存在: {db_path}")

    with sqlite3.connect(str(db_path)) as conn:
        if not _table_sql(conn, "daily_price"):
            raise RuntimeError("缺少 daily_price 表")

        source_rows = conn.execute("SELECT COUNT(*) FROM daily_price").fetchone()[0]
        if _has_created_at(conn):
            _ensure_indexes(conn)
            return {
                "already_v3": True,
                "source_rows": source_rows,
                "migrated_rows": source_rows,
            }

        # Rebuilding is required because SQLite cannot add a NOT NULL column
        # with a CURRENT_TIMESTAMP default using ALTER TABLE.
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

        {CREATE_DAILY_PRICE_V3_SQL};

        INSERT INTO daily_price_v3 (
            stock_code, trade_date, open, high, low, close,
            volume, amount, amplitude, pct_change, change,
            turnover_rate, adjust_type, created_at
        )
        SELECT
            stock_code, trade_date, open, high, low, close,
            volume, amount, amplitude, pct_change, change,
            turnover_rate, adjust_type, CURRENT_TIMESTAMP
        FROM daily_price;

        ALTER TABLE daily_price RENAME TO daily_price_legacy;
        ALTER TABLE daily_price_v3 RENAME TO daily_price;
        DROP TABLE daily_price_legacy;

        PRAGMA user_version = 3;
        COMMIT;
        """
        try:
            conn.executescript(migration_sql)
        except Exception:
            conn.rollback()
            raise

        _ensure_indexes(conn)
        migrated_rows = conn.execute("SELECT COUNT(*) FROM daily_price").fetchone()[0]
        if migrated_rows != source_rows:
            raise RuntimeError(
                f"迁移行数不一致: source={source_rows}, migrated={migrated_rows}"
            )

        return {
            "already_v3": False,
            "source_rows": source_rows,
            "migrated_rows": migrated_rows,
        }


def main() -> None:
    """Run the v3 database migration command-line workflow."""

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
        f"already_v3={result['already_v3']}"
    )


if __name__ == "__main__":
    main()
