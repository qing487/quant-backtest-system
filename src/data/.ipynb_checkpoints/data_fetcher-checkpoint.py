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
)


def _normalize_stock_code(stock_code: str) -> str:
    """将 ``000001.SZ`` 等格式转换为 AKShare 需要的六位代码。"""

    code = str(stock_code).strip().upper().split(".", maxsplit=1)[0]
    if code.endswith(".0"):
        code = code[:-2]
    code = code.zfill(6)
    if len(code) != 6 or not code.isdigit():
        raise ValueError(f"无效的 A 股代码: {stock_code!r}")
    return code


def _normalize_date(value: str | date | datetime) -> str:
    """将日期转换为 AKShare 接口要求的 ``YYYYMMDD`` 格式。"""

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
    dataframe: pd.DataFrame,
    stock_code: str,
    adjust_type: str,
) -> pd.DataFrame:
    """统一 AKShare 中文字段、列顺序和日期类型。"""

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
    """获取单只 A 股的日线行情。

    ``adjust_type`` 支持 ``qfq``（前复权）、``hfq``（后复权）和
    ``none``（不复权）。默认结束日期为上海时区的当天。
    """

    if adjust_type not in ADJUST_TYPES:
        raise ValueError(
            f"不支持的复权类型: {adjust_type}，请选择 'qfq', 'hfq' 或 'none'"
        )

    normalized_code = _normalize_stock_code(stock_code)
    normalized_start = _normalize_date(start_date)
    normalized_end = _normalize_date(
        end_date or datetime.now(SHANGHAI_TIMEZONE).date()
    )
    if normalized_start > normalized_end:
        raise ValueError("开始日期不能晚于结束日期")

    logger.info(
        "开始获取 %s 日线数据（%s），时间区间: %s -> %s",
        normalized_code,
        adjust_type,
        normalized_start,
        normalized_end,
    )
    dataframe = ak.stock_zh_a_hist(
        symbol=normalized_code,
        period="daily",
        start_date=normalized_start,
        end_date=normalized_end,
        adjust="" if adjust_type == "none" else adjust_type,
    )
    normalized = _normalize_frame(dataframe, normalized_code, adjust_type)
    logger.info(
        "成功获取 %s（%s），共 %s 条记录",
        normalized_code,
        adjust_type,
        len(normalized),
    )
    return normalized


def save_data_to_csv(
    dataframe: pd.DataFrame,
    stock_code: str,
    adjust_type: str,
    base_dir: str | Path = "data/raw",
) -> str:
    """将日线数据保存为 CSV，返回文件路径；空数据不保存。"""

    if dataframe.empty:
        logger.warning("数据为空，跳过保存")
        return ""
    if adjust_type not in ADJUST_TYPES:
        raise ValueError(f"不支持的复权类型: {adjust_type}")

    output_dir = Path(base_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    start_date = dataframe["trade_date"].min().strftime("%Y%m%d")
    end_date = dataframe["trade_date"].max().strftime("%Y%m%d")
    code = _normalize_stock_code(stock_code)
    output_path = output_dir / f"{code}_{adjust_type}_{start_date}_{end_date}.csv"
    dataframe.to_csv(output_path, index=False, encoding="utf-8-sig")
    logger.info("数据已保存至: %s", output_path)
    return str(output_path)


def fetch_all_adjustments(
    stock_code: str,
    start_date: str | date | datetime = DEFAULT_START_DATE,
    end_date: str | date | datetime | None = None,
    base_dir: str | Path = "data/raw",
    save: bool = True,
    request_interval: float = 0.2,
) -> dict[str, pd.DataFrame]:
    """获取单只股票的前复权、后复权和不复权日线数据。"""

    if request_interval < 0:
        raise ValueError("request_interval 不能为负数")

    result: dict[str, pd.DataFrame] = {}
    for index, adjust_type in enumerate(ADJUST_TYPES):
        dataframe = fetch_stock_daily(
            stock_code=stock_code,
            start_date=start_date,
            end_date=end_date,
            adjust_type=adjust_type,
        )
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


def fetch_stocks(
    stock_codes: Iterable[str] | None = None,
    start_date: str | date | datetime = DEFAULT_START_DATE,
    end_date: str | date | datetime | None = None,
    base_dir: str | Path = "data/raw",
    request_interval: float = 0.2,
) -> tuple[dict[str, dict[str, pd.DataFrame]], dict[str, str]]:
    """批量获取三种复权数据；``stock_codes=None`` 时获取全 A 股。"""

    codes = (
        get_all_a_share_codes()
        if stock_codes is None
        else list(dict.fromkeys(_normalize_stock_code(code) for code in stock_codes))
    )
    result: dict[str, dict[str, pd.DataFrame]] = {}
    failures: dict[str, str] = {}

    for index, code in enumerate(codes, start=1):
        logger.info("批量进度 %s/%s: %s", index, len(codes), code)
        try:
            result[code] = fetch_all_adjustments(
                stock_code=code,
                start_date=start_date,
                end_date=end_date,
                base_dir=base_dir,
                save=True,
                request_interval=request_interval,
            )
        except Exception as exc:
            failures[code] = str(exc)
            logger.exception("获取 %s 失败", code)
        if request_interval and index < len(codes):
            time.sleep(request_interval)

    return result, failures


def main() -> int:
    """命令行入口。省略股票代码时获取全 A 股。"""

    parser = argparse.ArgumentParser(description="使用 AKShare 获取 A 股日线行情")
    parser.add_argument("symbols", nargs="*", help="股票代码，例如 000001 600519")
    parser.add_argument("--start-date", default=DEFAULT_START_DATE)
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--output-dir", default="data/raw")
    parser.add_argument("--request-interval", type=float, default=0.2)
    args = parser.parse_args()

    _, failures = fetch_stocks(
        stock_codes=args.symbols or None,
        start_date=args.start_date,
        end_date=args.end_date,
        base_dir=args.output_dir,
        request_interval=args.request_interval,
    )
    logger.info("任务完成，失败股票数: %s", len(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
    )
    raise SystemExit(main())
