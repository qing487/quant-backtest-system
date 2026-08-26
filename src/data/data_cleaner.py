"""Clean A-share daily CSV files with a pure pandas workflow.

The cleaner never opens a database.  It writes one normalized file per
``(stock_code, adjust_type)`` to ``data/processed/{adjust_type}``.
"""

from __future__ import annotations

import argparse
import logging
import re
from pathlib import Path
from typing import Optional

import pandas as pd

from config.settings import PROCESSED_DATA_DIR, RAW_DATA_DIR

RAW_DIR = RAW_DATA_DIR
PROCESSED_DIR = PROCESSED_DATA_DIR
ADJUST_TYPES = ("qfq", "hfq", "none")

OUTPUT_COLUMNS = [
    "trade_date",
    "stock_code",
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
NUMERIC_COLUMNS = [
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
]
REQUIRED_COLUMNS = ("trade_date", "close")

_COLUMN_MAP = {
    "日期": "trade_date",
    "date": "trade_date",
    "Date": "trade_date",
    "交易日期": "trade_date",
    "股票代码": "stock_code",
    "代码": "stock_code",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "成交量": "volume",
    "成交额": "amount",
    "振幅": "amplitude",
    "涨跌幅": "pct_change",
    "涨跌额": "change",
    "换手率": "turnover_rate",
}

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


def extract_stock_code_and_adjust_type(
    filename: str,
) -> tuple[Optional[str], Optional[str]]:
    """Extract a six-digit code and adjustment type from a raw filename."""
    match = re.search(r"(?:sh|sz|bj)?(\d{6})_(qfq|hfq|none)(?:_|\.)", filename.lower())
    if not match:
        return None, None
    return match.group(1), match.group(2)


def normalize_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Map common AKShare/English headers and add the standard columns."""
    renamed = frame.rename(columns=_COLUMN_MAP).copy()
    for column in OUTPUT_COLUMNS:
        if column not in renamed:
            renamed[column] = pd.NA
    return renamed[OUTPUT_COLUMNS].copy()


def _normalize_stock_code(value: object, fallback: str) -> str:
    """Normalize a stock code, using the filename fallback when absent."""

    if value is None or pd.isna(value) or str(value).strip() in ("", "<NA>"):
        return fallback
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text.zfill(6)


def fill_derived_fields(frame: pd.DataFrame) -> pd.DataFrame:
    """Fill missing amplitude, pct_change and change values in date order.

    Values supplied by the source are retained.  The first row or a row whose
    previous close is zero has no meaningful previous-close-based values and
    remains NA.
    """
    result = frame.copy()
    result["trade_date"] = pd.to_datetime(result["trade_date"], errors="coerce")
    for column in NUMERIC_COLUMNS:
        result[column] = pd.to_numeric(result[column], errors="coerce")
    result = result.sort_values("trade_date", kind="stable").reset_index(drop=True)

    previous_close = result["close"].shift(1)
    valid_previous = previous_close.notna() & previous_close.ne(0)
    calculated = {
        "change": result["close"].sub(previous_close).where(valid_previous),
        "pct_change": result["close"]
        .sub(previous_close)
        .div(previous_close)
        .mul(100)
        .where(valid_previous),
        "amplitude": result["high"]
        .sub(result["low"])
        .div(previous_close)
        .mul(100)
        .where(valid_previous),
    }
    for column, values in calculated.items():
        result[column] = result[column].where(result[column].notna(), values)

    return result


def clean_frame(frame: pd.DataFrame, stock_code: str, adjust_type: str) -> pd.DataFrame:
    """Normalize, validate minimally, deduplicate and derive fields."""
    result = normalize_columns(frame)
    result["stock_code"] = result["stock_code"].map(
        lambda value: _normalize_stock_code(value, stock_code)
    )
    result["adjust_type"] = adjust_type
    result["trade_date"] = pd.to_datetime(result["trade_date"], errors="coerce")
    for column in NUMERIC_COLUMNS:
        result[column] = pd.to_numeric(result[column], errors="coerce")

    # A row without a date or close cannot participate in a time series.
    result = result.dropna(subset=list(REQUIRED_COLUMNS))
    result = result.sort_values("trade_date", kind="stable")
    result = result.drop_duplicates(subset=["trade_date"], keep="last")
    result = fill_derived_fields(result)
    result["trade_date"] = result["trade_date"].dt.strftime("%Y-%m-%d")
    return result[OUTPUT_COLUMNS]


def clean_single_file(file_path: Path, output_dir: Path = PROCESSED_DIR) -> Path:
    """Clean one raw CSV and return the normalized output path."""

    stock_code, adjust_type = extract_stock_code_and_adjust_type(file_path.name)
    if stock_code is None or adjust_type is None:
        raise ValueError(f"无法从文件名识别股票代码/复权类型: {file_path.name}")
    frame = pd.read_csv(file_path, encoding="utf-8-sig")
    cleaned = clean_frame(frame, stock_code, adjust_type)
    if cleaned.empty:
        raise ValueError(f"清洗后没有有效数据: {file_path.name}")
    target_dir = output_dir / adjust_type
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{stock_code}.csv"
    cleaned.to_csv(target, index=False, encoding="utf-8-sig")
    return target


def run_cleaning(
    raw_dir: Path = RAW_DIR,
    output_dir: Path = PROCESSED_DIR,
    limit: Optional[int] = None,
    force: bool = False,
) -> dict[str, int]:
    """Clean raw CSV files and return counts of processed/skipped/failed files."""
    files = sorted(raw_dir.glob("*.csv"))
    if limit is not None:
        files = files[:limit]
    counts = {"processed": 0, "skipped": 0, "failed": 0}
    for file_path in files:
        stock_code, adjust_type = extract_stock_code_and_adjust_type(file_path.name)
        if stock_code is None or adjust_type is None:
            counts["skipped"] += 1
            continue
        target = output_dir / adjust_type / f"{stock_code}.csv"
        if target.exists() and not force:
            counts["skipped"] += 1
            continue
        try:
            clean_single_file(file_path, output_dir)
            counts["processed"] += 1
        except (OSError, ValueError, pd.errors.ParserError) as exc:
            logger.error("清洗失败 %s: %s", file_path.name, exc)
            counts["failed"] += 1
    logger.info("清洗完成: %s", counts)
    return counts


def main() -> None:
    """Run the data-cleaning command-line workflow."""

    parser = argparse.ArgumentParser(description="使用 pandas 清洗行情 CSV 并补齐衍生字段")
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR)
    parser.add_argument("--output-dir", type=Path, default=PROCESSED_DIR)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--force", action="store_true", help="覆盖已存在的 processed 文件")
    args = parser.parse_args()
    run_cleaning(args.raw_dir, args.output_dir, args.limit, args.force)


if __name__ == "__main__":
    main()
