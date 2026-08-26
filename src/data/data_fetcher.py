"""使用 AKShare 获取 A 股日线行情数据。"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import date, datetime
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo

import akshare as ak
import pandas as pd

logger = logging.getLogger(__name__)

DEFAULT_START_DATE = "2015-01-01"
CSI300_INDEX_SYMBOL = "000300"
CSI500_INDEX_SYMBOL = "000905"
ADJUST_TYPES = ("qfq", "hfq", "none")
SHANGHAI_TIMEZONE = ZoneInfo("Asia/Shanghai")

COLUMN_MAP = {
    "日期": "trade_date",
    "股票代码": "stock_code",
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
OUTPUT_COLUMNS = (
    "trade_date",
    "stock_code",
    "open",
    "close",
    "high",
    "low",
    "volume",
    "amount",
    "amplitude",
    "pct_change",
    "change",
    "turnover_rate",
    "adjust_type",
)


def _normalize_stock_code(stock_code: str) -> str:
    """Normalize and validate a six-digit A-share stock code."""

    code = str(stock_code).strip().upper().split(".", maxsplit=1)[0]
    if code.endswith(".0"):
        code = code[:-2]
    if not code or not code.isdigit():
        raise ValueError(f"无效的 A 股代码: {stock_code!r}")
    code = code.zfill(6)
    if len(code) != 6 or code == "000000":
        raise ValueError(f"无效的 A 股代码: {stock_code!r}")
    return code


def _normalize_date(value: str | date | datetime) -> str:
    """Normalize a date-like input to the provider's compact date format."""

    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.strftime("%Y%m%d")

    compact = str(value).replace("-", "")
    try:
        datetime.strptime(compact, "%Y%m%d")
    except ValueError as exc:
        raise ValueError(f"无效日期: {value!r}，请使用 YYYY-MM-DD 或 YYYYMMDD") from exc
    return compact


def _normalize_frame(
    dataframe: pd.DataFrame, stock_code: str, adjust_type: str
) -> pd.DataFrame:
    """Normalize an AKShare response to canonical daily-price columns."""

    if dataframe.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    normalized = dataframe.rename(columns=COLUMN_MAP).copy()
    if "trade_date" not in normalized.columns:
        raise ValueError("AKShare 返回数据缺少“日期”列")
    normalized["trade_date"] = pd.to_datetime(normalized["trade_date"])
    normalized["stock_code"] = stock_code
    normalized["adjust_type"] = adjust_type
    for column in OUTPUT_COLUMNS:
        if column not in normalized.columns:
            normalized[column] = pd.NA
    return (
        normalized.loc[:, OUTPUT_COLUMNS]
        .sort_values("trade_date")
        .reset_index(drop=True)
    )


def fetch_stock_daily(
    stock_code: str,
    start_date: str | date | datetime = DEFAULT_START_DATE,
    end_date: str | date | datetime | None = None,
    adjust_type: str = "qfq",
) -> pd.DataFrame:
    """获取单只股票的一套日线行情。"""
    if adjust_type not in ADJUST_TYPES:
        raise ValueError(f"不支持的复权类型: {adjust_type}")

    normalized_code = _normalize_stock_code(stock_code)
    normalized_start = _normalize_date(start_date)
    normalized_end = _normalize_date(end_date or datetime.now(SHANGHAI_TIMEZONE).date())
    if normalized_start > normalized_end:
        raise ValueError("开始日期不能晚于结束日期")

    dataframe = ak.stock_zh_a_hist(
        symbol=normalized_code,
        period="daily",
        start_date=normalized_start,
        end_date=normalized_end,
        adjust="" if adjust_type == "none" else adjust_type,
    )
    return _normalize_frame(dataframe, normalized_code, adjust_type)


def save_data_to_csv(
    dataframe: pd.DataFrame,
    stock_code: str,
    adjust_type: str,
    base_dir: str | Path = "data/raw",
) -> str:
    """保存一套行情 CSV，返回路径；空数据不保存。"""
    if dataframe.empty:
        return ""
    output_dir = Path(base_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    code = _normalize_stock_code(stock_code)
    start_date = dataframe["trade_date"].min().strftime("%Y%m%d")
    end_date = dataframe["trade_date"].max().strftime("%Y%m%d")
    output_path = output_dir / f"{code}_{adjust_type}_{start_date}_{end_date}.csv"
    dataframe.to_csv(output_path, index=False, encoding="utf-8-sig")
    return str(output_path)


def fetch_all_adjustments(
    stock_code: str,
    start_date: str | date | datetime = DEFAULT_START_DATE,
    end_date: str | date | datetime | None = None,
    base_dir: str | Path = "data/raw",
    save: bool = True,
    request_interval: float = 0.2,
) -> dict[str, pd.DataFrame]:
    """获取单只股票的前复权、后复权和不复权数据。"""
    if request_interval < 0:
        raise ValueError("request_interval 不能为负数")

    result = {}
    for index, adjust_type in enumerate(ADJUST_TYPES):
        dataframe = fetch_stock_daily(stock_code, start_date, end_date, adjust_type)
        result[adjust_type] = dataframe
        if save:
            save_data_to_csv(dataframe, stock_code, adjust_type, base_dir)
        if request_interval and index < len(ADJUST_TYPES) - 1:
            time.sleep(request_interval)
    return result


def get_all_a_share_codes() -> list[str]:
    """获取 AKShare 当前提供的全部 A 股代码。"""
    dataframe = ak.stock_zh_a_spot_em()
    if "代码" not in dataframe.columns:
        raise ValueError("AKShare 返回数据缺少“代码”列")
    return sorted({_normalize_stock_code(code) for code in dataframe["代码"].dropna()})


def get_csi300_codes() -> list[str]:
    """获取当前沪深 300 成分股代码。"""
    # 中证接口包含成分日期和交易所字段，返回当前 300 个唯一成分股。
    dataframe = ak.index_stock_cons_csindex(symbol=CSI300_INDEX_SYMBOL)
    code_column = next(
        (column for column in ("成分券代码", "品种代码", "代码") if column in dataframe),
        None,
    )
    if code_column is None:
        raise ValueError("AKShare 返回数据缺少沪深 300 成分股代码列")
    return sorted(
        {_normalize_stock_code(code) for code in dataframe[code_column].dropna()}
    )


def get_csi500_codes() -> list[str]:
    """获取当前中证 500 成分股代码。"""

    dataframe = ak.index_stock_cons_csindex(symbol=CSI500_INDEX_SYMBOL)
    code_column = next(
        (column for column in ("成分券代码", "品种代码", "代码") if column in dataframe),
        None,
    )
    if code_column is None:
        raise ValueError("AKShare 返回数据缺少中证 500 成分股代码列")
    return sorted(
        {_normalize_stock_code(code) for code in dataframe[code_column].dropna()}
    )


def fetch_stocks(
    stock_codes: Iterable[str] | None = None,
    start_date: str | date | datetime = DEFAULT_START_DATE,
    end_date: str | date | datetime | None = None,
    base_dir: str | Path = "data/raw",
    request_interval: float = 0.2,
    universe: str = "csi300",
    limit: int | None = None,
) -> tuple[dict[str, dict[str, pd.DataFrame]], dict[str, str]]:
    """批量获取行情；省略代码时默认获取沪深 300。"""
    if universe not in {"csi300", "all"}:
        raise ValueError("universe 必须是 csi300 或 all")
    if stock_codes is None:
        codes = get_csi300_codes() if universe == "csi300" else get_all_a_share_codes()
    else:
        codes = list(dict.fromkeys(_normalize_stock_code(code) for code in stock_codes))
    if limit is not None:
        if limit <= 0:
            raise ValueError("limit 必须为正整数")
        codes = codes[:limit]

    result: dict[str, dict[str, pd.DataFrame]] = {}
    failures: dict[str, str] = {}
    for index, code in enumerate(codes, start=1):
        logger.info("批量进度 %s/%s: %s", index, len(codes), code)
        try:
            result[code] = fetch_all_adjustments(
                code, start_date, end_date, base_dir, True, request_interval
            )
        except Exception as exc:
            failures[code] = str(exc)
            logger.exception("获取 %s 失败", code)
        if request_interval and index < len(codes):
            time.sleep(request_interval)
    return result, failures


def main() -> int:
    """Run the market-data download command-line workflow."""

    parser = argparse.ArgumentParser(description="获取沪深 300 日线行情")
    parser.add_argument("symbols", nargs="*", help="股票代码，例如 000001 600519")
    parser.add_argument("--start-date", default=DEFAULT_START_DATE)
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--output-dir", default="data/raw")
    parser.add_argument("--request-interval", type=float, default=0.2)
    parser.add_argument("--limit", type=int, help="只处理股票池前 N 只股票")
    parser.add_argument(
        "--universe",
        choices=("csi300", "all"),
        default="csi300",
        help="未指定股票代码时使用的股票池，默认 csi300",
    )
    args = parser.parse_args()
    _, failures = fetch_stocks(
        stock_codes=args.symbols or None,
        start_date=args.start_date,
        end_date=args.end_date,
        base_dir=args.output_dir,
        request_interval=args.request_interval,
        universe=args.universe,
        limit=args.limit,
    )
    logger.info("任务完成，失败股票数: %s", len(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
    )
    raise SystemExit(main())
