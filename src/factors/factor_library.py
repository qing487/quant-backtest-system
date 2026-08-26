"""基本面因子库。

数据源为 AKShare 的财务指标与历史估值接口。这个模块只负责抓取和规范化数据，
数据库写入由调用方决定，便于回测、批量更新和单元测试复用同一套查询接口。
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import date
from pathlib import Path
from typing import Iterable

import akshare as ak
import pandas as pd

from src.data.database import DB_PATH

logger = logging.getLogger(__name__)

FACTOR_COLUMNS = ("pe", "pb", "roe", "profit_growth", "gross_margin")
FACTOR_VALUE_COLUMNS = ("stock_code", "report_date", *FACTOR_COLUMNS)

# AKShare 的 Sina 接口使用“日期”，而任务书示例和东方财富接口使用“报告期”。
# 保留别名可以让接口升级或切换数据源时，下游 DataFrame 的字段保持稳定。
_COLUMN_ALIASES = {
    "report_date": ("报告期", "报告日期", "日期"),
    "pe": ("市盈率", "市盈率(动态)", "市盈率（动态）", "PE"),
    "pb": ("市净率", "市净率(动态)", "市净率（动态）", "PB"),
    "roe": ("净资产收益率", "净资产收益率(%)", "净资产收益率（%）", "ROE"),
    "profit_growth": (
        "净利润同比增长率",
        "净利润同比增长率(%)",
        "净利润同比增长率（%）",
        "净利润同比增长",
        "净利润增长率",
        "净利润增长率(%)",
        "净利润增长率（%）",
    ),
    "gross_margin": (
        "销售毛利率",
        "销售毛利率(%)",
        "销售毛利率（%）",
        "毛利率",
        "毛利率(%)",
    ),
}

_GROSS_MARGIN_COST_ALIASES = (
    "主营业务成本率",
    "主营业务成本率(%)",
    "主营业务成本率（%）",
)
_VALUATION_COLUMN_ALIASES = {
    "report_date": ("数据日期", "日期", "trade_date"),
    "pe": ("PE(TTM)", "PE(静)", "市盈率", "pe"),
    "pb": ("市净率", "PB", "pb"),
}


def _find_column(columns: pd.Index, aliases: tuple[str, ...]) -> str | None:
    """返回 DataFrame 中第一个匹配的中文/英文列名。"""
    for alias in aliases:
        if alias in columns:
            return alias
    return None


def _to_numeric(series: pd.Series) -> pd.Series:
    """将 API 中可能带逗号、百分号或 ``--`` 的值转为数值。"""
    cleaned = series.astype("string").str.strip()
    cleaned = cleaned.str.replace(",", "", regex=False).str.replace(
        "%", "", regex=False
    )
    cleaned = cleaned.replace({"": pd.NA, "--": pd.NA, "-": pd.NA})
    return pd.to_numeric(cleaned, errors="coerce")


def _coalesce_numeric_columns(
    frame: pd.DataFrame, aliases: tuple[str, ...]
) -> pd.Series | None:
    """按别名优先级合并同一指标的多个候选列。"""
    result = None
    for alias in aliases:
        if alias not in frame.columns:
            continue
        values = _to_numeric(frame[alias])
        result = values if result is None else result.combine_first(values)
    return result


def _attach_valuation_factors(factor_df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
    """用报告期当日或之前最近交易日的估值补齐 PE 和 PB。"""
    needs_valuation = any(
        factor_name not in factor_df or factor_df[factor_name].isna().any()
        for factor_name in ("pe", "pb")
    )
    if not needs_valuation:
        return factor_df

    try:
        valuation_raw = ak.stock_value_em(symbol=stock_code)
    except Exception as exc:
        logger.error("获取 %s 历史估值数据失败: %s", stock_code, exc)
        return factor_df

    if valuation_raw is None or valuation_raw.empty:
        return factor_df

    date_column = _find_column(
        valuation_raw.columns, _VALUATION_COLUMN_ALIASES["report_date"]
    )
    if date_column is None:
        logger.warning("%s 历史估值数据缺少日期字段", stock_code)
        return factor_df

    valuation_df = pd.DataFrame(
        {"valuation_date": pd.to_datetime(valuation_raw[date_column], errors="coerce")}
    )
    available_factors = []
    for factor_name in ("pe", "pb"):
        values = _coalesce_numeric_columns(
            valuation_raw, _VALUATION_COLUMN_ALIASES[factor_name]
        )
        if values is not None:
            valuation_df[f"valuation_{factor_name}"] = values
            available_factors.append(factor_name)

    if not available_factors:
        return factor_df

    valuation_df = (
        valuation_df.dropna(subset=["valuation_date"])
        .sort_values("valuation_date")
        .drop_duplicates(subset=["valuation_date"], keep="last")
    )
    if valuation_df.empty:
        return factor_df

    merged = pd.merge_asof(
        factor_df.sort_values("report_date"),
        valuation_df,
        left_on="report_date",
        right_on="valuation_date",
        direction="backward",
    )
    for factor_name in available_factors:
        valuation_column = f"valuation_{factor_name}"
        if factor_name in merged:
            merged[factor_name] = merged[factor_name].combine_first(
                merged[valuation_column]
            )
        else:
            merged[factor_name] = merged[valuation_column]

    drop_columns = [
        "valuation_date",
        *(f"valuation_{name}" for name in available_factors),
    ]
    return merged.drop(columns=drop_columns)


def fetch_fundamental_factors(stock_code: str) -> pd.DataFrame:
    """获取单只股票的历史基本面因子。

    Args:
        stock_code: 六位数字股票代码，例如 ``"600519"``。

    Returns:
        按报告期降序排列的 DataFrame。字段包括 ``report_date``、可用的
        基本面因子以及 ``stock_code``。请求失败、返回空数据或缺少报告期时
        返回空 DataFrame。
    """
    stock_code = str(stock_code).strip()
    if not stock_code:
        logger.warning("股票代码为空，无法获取基本面数据")
        return pd.DataFrame()

    try:
        raw_df = ak.stock_financial_analysis_indicator(symbol=stock_code)
    except Exception as exc:  # API 网络和数据源异常都不应中断批量任务
        logger.error("获取 %s 财务数据失败: %s", stock_code, exc)
        return pd.DataFrame()

    if raw_df is None or raw_df.empty:
        return pd.DataFrame()

    report_column = _find_column(raw_df.columns, _COLUMN_ALIASES["report_date"])
    if report_column is None:
        logger.warning("%s 财务数据缺少报告期字段", stock_code)
        return pd.DataFrame()

    result_df = pd.DataFrame(
        {"report_date": pd.to_datetime(raw_df[report_column], errors="coerce")}
    )
    for factor_name in FACTOR_COLUMNS:
        values = _coalesce_numeric_columns(raw_df, _COLUMN_ALIASES[factor_name])
        if values is not None:
            result_df[factor_name] = values

    cost_rate = _coalesce_numeric_columns(raw_df, _GROSS_MARGIN_COST_ALIASES)
    if cost_rate is not None:
        calculated_margin = 100 - cost_rate
        if "gross_margin" in result_df:
            result_df["gross_margin"] = result_df["gross_margin"].combine_first(
                calculated_margin
            )
        else:
            result_df["gross_margin"] = calculated_margin

    # 无法解析的报告期没有办法与数据库主键对应，直接过滤掉。
    result_df = result_df.dropna(subset=["report_date"])
    if result_df.empty:
        return pd.DataFrame()

    result_df = _attach_valuation_factors(result_df, stock_code)
    for factor_name in FACTOR_COLUMNS:
        if factor_name not in result_df:
            result_df[factor_name] = pd.NA

    result_df["stock_code"] = stock_code
    result_df = result_df[["report_date", *FACTOR_COLUMNS, "stock_code"]]
    result_df = (
        result_df.sort_values("report_date", ascending=False)
        .drop_duplicates(subset=["report_date"], keep="first")
        .reset_index(drop=True)
    )
    return result_df


def get_latest_fundamental(stock_code: str) -> dict:
    """获取单只股票最新一条基本面因子值。"""
    df = fetch_fundamental_factors(stock_code)
    if df.empty:
        return {}

    latest = df.iloc[0]
    return {
        factor_name: (
            None if pd.isna(latest.get(factor_name)) else latest.get(factor_name)
        )
        for factor_name in FACTOR_COLUMNS
    }


def query_factor_values(
    db_path: str | Path = DB_PATH,
    stock_codes: str | Iterable[str] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    factors: str | Iterable[str] | None = None,
) -> pd.DataFrame:
    """从 ``factor_values`` 表查询因子并返回 DataFrame。

    查询结果按股票代码、报告期升序排列。``report_date`` 使用 pandas
    日期类型，``stock_code`` 使用字符串类型，以保留代码开头的零。

    Args:
        db_path: SQLite 数据库路径。
        stock_codes: 单个或多个六位股票代码；省略时查询全部股票。
        start_date: 最早报告期，包含当天。
        end_date: 最晚报告期，包含当天。
        factors: 单个或多个因子名；省略时返回全部基本面因子。

    Raises:
        FileNotFoundError: 数据库文件不存在。
        TypeError: 日期参数不是 ``datetime.date``。
        ValueError: 股票代码、日期范围或因子名非法。
    """

    path = Path(db_path)
    if not path.is_file():
        raise FileNotFoundError(f"因子数据库不存在: {path}")
    for value in (start_date, end_date):
        if value is not None and type(value) is not date:
            raise TypeError("开始日期和结束日期必须是 datetime.date 类型")
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError("开始日期不能晚于结束日期")

    selected_factors = _normalize_factor_names(factors)
    columns = ["stock_code", "report_date", *selected_factors]
    normalized_codes = _normalize_query_stock_codes(stock_codes)
    if normalized_codes == []:
        return _empty_factor_frame(columns)

    clauses: list[str] = []
    parameters: list[str] = []
    if normalized_codes is not None:
        placeholders = ", ".join("?" for _ in normalized_codes)
        clauses.append(f"stock_code IN ({placeholders})")
        parameters.extend(normalized_codes)
    if start_date is not None:
        clauses.append("report_date >= ?")
        parameters.append(start_date.isoformat())
    if end_date is not None:
        clauses.append("report_date <= ?")
        parameters.append(end_date.isoformat())

    query = f"SELECT {', '.join(columns)} FROM factor_values"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY stock_code ASC, report_date ASC"
    with sqlite3.connect(str(path)) as connection:
        result = pd.read_sql_query(query, connection, params=parameters)

    if result.empty:
        return _empty_factor_frame(columns)
    result["stock_code"] = result["stock_code"].astype("string")
    result["report_date"] = pd.to_datetime(result["report_date"])
    return result


def _normalize_factor_names(
    factors: str | Iterable[str] | None,
) -> list[str]:
    """Validate requested factor names and preserve their input order."""

    if factors is None:
        return list(FACTOR_COLUMNS)
    requested = [factors] if isinstance(factors, str) else list(factors)
    invalid = sorted(set(requested) - set(FACTOR_COLUMNS))
    if invalid:
        raise ValueError(f"不支持的因子字段: {', '.join(invalid)}")
    return list(dict.fromkeys(requested))


def _normalize_query_stock_codes(
    stock_codes: str | Iterable[str] | None,
) -> list[str] | None:
    """Normalize, validate, and deduplicate query stock codes."""

    if stock_codes is None:
        return None
    requested = [stock_codes] if isinstance(stock_codes, str) else list(stock_codes)
    normalized = []
    for raw_code in requested:
        code = str(raw_code).strip().zfill(6)
        if len(code) != 6 or not code.isdigit():
            raise ValueError(f"无效的股票代码: {raw_code}")
        normalized.append(code)
    return sorted(set(normalized))


def _empty_factor_frame(columns: list[str]) -> pd.DataFrame:
    """Return an empty factor frame with stable column dtypes."""

    data = {
        "stock_code": pd.Series(dtype="string"),
        "report_date": pd.Series(dtype="datetime64[ns]"),
    }
    data.update({column: pd.Series(dtype="float64") for column in columns[2:]})
    return pd.DataFrame(data, columns=columns)


__all__ = [
    "FACTOR_COLUMNS",
    "FACTOR_VALUE_COLUMNS",
    "fetch_fundamental_factors",
    "get_latest_fundamental",
    "query_factor_values",
]
