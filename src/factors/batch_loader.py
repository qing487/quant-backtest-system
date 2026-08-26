"""批量抓取并写入基本面因子。

默认从 ``config/backtest_universe.txt`` 读取回测股票代码，不扫描全市场。
每只股票独立抓取、独立提交，任务中断后可以直接重跑；已经有记录的股票默认
跳过，使用 ``--force`` 可重新拉取并更新已有报告期。
"""

from __future__ import annotations

import argparse
import logging
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd

from config.settings import PROJECT_ROOT
from src.data.database import DB_PATH, initialize_database
from src.factors.factor_library import FACTOR_COLUMNS, fetch_fundamental_factors

logger = logging.getLogger(__name__)

FACTOR_VALUE_COLUMNS = ("stock_code", "report_date", *FACTOR_COLUMNS)
UPSERT_FACTOR_SQL = """
INSERT INTO factor_values (
    stock_code, report_date, pe, pb, roe, profit_growth, gross_margin
)
VALUES (?, ?, ?, ?, ?, ?, ?)
ON CONFLICT (stock_code, report_date)
DO UPDATE SET
    pe = excluded.pe,
    pb = excluded.pb,
    roe = excluded.roe,
    profit_growth = excluded.profit_growth,
    gross_margin = excluded.gross_margin
"""

FactorFetcher = Callable[[str], pd.DataFrame]
DEFAULT_UNIVERSE_PATH = PROJECT_ROOT / "config" / "backtest_universe.txt"


@dataclass
class BatchStats:
    """一次批量任务的统计结果。"""

    selected: int = 0
    loaded: int = 0
    skipped: int = 0
    empty: int = 0
    failed: int = 0
    rows_written: int = 0
    failures: list[str] = field(default_factory=list)
    empty_codes: list[str] = field(default_factory=list)


def normalize_stock_code(stock_code: str) -> str:
    """规范并校验六位 A 股代码。"""
    normalized = str(stock_code).strip()
    if normalized.isdigit() and len(normalized) < 6:
        normalized = normalized.zfill(6)
    if len(normalized) != 6 or not normalized.isdigit():
        raise ValueError(f"无效的 A 股代码: {stock_code!r}")
    return normalized


def get_stock_codes(
    conn: sqlite3.Connection,
    stock_codes: Iterable[str] | None = None,
    universe_file: str | Path | None = DEFAULT_UNIVERSE_PATH,
) -> list[str]:
    """获取待处理股票代码，默认来自回测股票池文件。

    ``conn`` 保留在签名中是为了让调用方可以在同一数据库连接内完成
    初始化和加载；股票池本身不再从行情表推断，避免误抓全市场。
    """
    del conn
    if stock_codes is not None:
        return sorted({normalize_stock_code(code) for code in stock_codes})

    if universe_file is None:
        raise ValueError("必须提供 stock_codes 或 universe_file")
    return read_stock_universe(universe_file)


def read_stock_universe(universe_file: str | Path) -> list[str]:
    """读取股票池文件，支持代码行和 ``@csi300`` 动态标记。"""
    universe_path = Path(universe_file)
    if not universe_path.is_file():
        raise FileNotFoundError(f"回测股票池文件不存在: {universe_path}")

    codes = []
    for raw_line in universe_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if line:
            if line.lower() == "@csi300":
                from src.data.data_fetcher import get_csi300_codes

                codes.extend(get_csi300_codes())
            else:
                codes.append(normalize_stock_code(line))
    return sorted(set(codes))


def _as_sql_value(value):
    """Convert pandas and NumPy values into SQLite-compatible scalars."""

    if pd.isna(value):
        return None
    return value.item() if hasattr(value, "item") else value


def upsert_fundamental_factors(conn: sqlite3.Connection, factors: pd.DataFrame) -> int:
    """将一只股票的因子 DataFrame 幂等写入 ``factor_values``。"""
    if factors.empty:
        return 0

    missing_columns = set(FACTOR_VALUE_COLUMNS) - set(factors.columns)
    if missing_columns:
        missing = ", ".join(sorted(missing_columns))
        raise ValueError(f"因子 DataFrame 缺少字段: {missing}")

    work = factors[list(FACTOR_VALUE_COLUMNS)].copy()
    work["stock_code"] = work["stock_code"].map(normalize_stock_code)
    parsed_dates = pd.to_datetime(work["report_date"], errors="coerce")
    if parsed_dates.isna().any():
        raise ValueError("因子 DataFrame 包含无法解析的 report_date")
    work["report_date"] = parsed_dates.dt.strftime("%Y-%m-%d")

    rows = [
        tuple(_as_sql_value(value) for value in row)
        for row in work.itertuples(index=False, name=None)
    ]
    conn.executemany(UPSERT_FACTOR_SQL, rows)
    conn.commit()
    return len(rows)


def _already_loaded(conn: sqlite3.Connection, stock_code: str) -> bool:
    """Return whether any fundamental factors exist for a stock code."""

    row = conn.execute(
        "SELECT 1 FROM factor_values WHERE stock_code = ? LIMIT 1", (stock_code,)
    ).fetchone()
    return row is not None


def load_fundamental_factors(
    db_path: str | Path = DB_PATH,
    stock_codes: Iterable[str] | None = None,
    universe_file: str | Path | None = DEFAULT_UNIVERSE_PATH,
    limit: int | None = None,
    delay: float = 1.0,
    force: bool = False,
    fetcher: FactorFetcher | None = None,
) -> BatchStats:
    """批量抓取并写入基本面因子。

    Args:
        db_path: SQLite 数据库路径。
        stock_codes: 指定代码；省略时从 ``universe_file`` 读取。
        universe_file: 回测股票池文件，每行一个六位股票代码。
        limit: 只处理前 N 只股票，适合先做小规模验证。
        delay: 两只股票请求之间的等待秒数，避免触发数据源限流。
        force: 是否重新抓取已经有记录的股票。
        fetcher: 可注入的抓取函数，主要用于测试。
    """
    if limit is not None and limit <= 0:
        raise ValueError("limit 必须为正整数")
    if delay < 0:
        raise ValueError("delay 不能为负数")

    fetch = fetcher or fetch_fundamental_factors
    stats = BatchStats()
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(str(db_path)) as conn:
        initialize_database(conn)
        codes = get_stock_codes(conn, stock_codes, universe_file)
        if limit is not None:
            codes = codes[:limit]
        stats.selected = len(codes)

        for index, stock_code in enumerate(codes, start=1):
            if not force and _already_loaded(conn, stock_code):
                stats.skipped += 1
                logger.info("[%s/%s] 跳过已入库: %s", index, len(codes), stock_code)
                continue

            logger.info("[%s/%s] 抓取基本面因子: %s", index, len(codes), stock_code)
            try:
                factors = fetch(stock_code)
                rows_written = upsert_fundamental_factors(conn, factors)
            except Exception as exc:
                stats.failed += 1
                stats.failures.append(stock_code)
                logger.exception("%s 入库失败: %s", stock_code, exc)
            else:
                if rows_written == 0:
                    stats.empty += 1
                    stats.empty_codes.append(stock_code)
                    logger.warning("%s 未返回可写入的因子数据", stock_code)
                else:
                    stats.loaded += 1
                    stats.rows_written += rows_written
                    logger.info("%s 写入 %s 条报告期", stock_code, rows_written)

            if delay and index < len(codes):
                time.sleep(delay)

    return stats


def _build_parser() -> argparse.ArgumentParser:
    """Build the fundamental-factor loader command-line parser."""

    parser = argparse.ArgumentParser(description="批量入库基本面因子")
    parser.add_argument("--db-path", type=Path, default=DB_PATH)
    parser.add_argument(
        "--stock-code",
        dest="stock_codes",
        action="append",
        help="指定股票代码，可重复传入；省略时读取回测股票池文件",
    )
    parser.add_argument(
        "--universe-file",
        type=Path,
        default=DEFAULT_UNIVERSE_PATH,
        help="回测股票池文件，每行一个六位代码",
    )
    parser.add_argument("--limit", type=int, help="只处理前 N 只股票")
    parser.add_argument("--delay", type=float, default=1.0, help="请求间隔秒数")
    parser.add_argument("--force", action="store_true", help="重新抓取已经存在因子记录的股票")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
    )
    return parser


def main() -> int:
    """Run the fundamental-factor loading command-line workflow."""

    parser = _build_parser()
    args = parser.parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s - %(levelname)s - %(message)s",
    )

    try:
        stats = load_fundamental_factors(
            db_path=args.db_path,
            stock_codes=args.stock_codes,
            universe_file=args.universe_file,
            limit=args.limit,
            delay=args.delay,
            force=args.force,
        )
    except ValueError as exc:
        parser.error(str(exc))

    logger.info(
        "批量完成: selected=%s loaded=%s skipped=%s empty=%s failed=%s rows=%s",
        stats.selected,
        stats.loaded,
        stats.skipped,
        stats.empty,
        stats.failed,
        stats.rows_written,
    )
    if stats.failures:
        logger.error("失败代码: %s", ", ".join(stats.failures))
    if stats.empty_codes:
        logger.warning("无数据代码: %s", ", ".join(stats.empty_codes))
    return 1 if stats.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
