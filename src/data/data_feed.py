"""回测行情数据协议与数据喂入接口。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import List, Optional, Union

from config.settings import DATABASE_PATH

DEFAULT_DB_PATH = DATABASE_PATH
ADJUST_TYPES = {"qfq", "hfq", "none"}


@dataclass(frozen=True)
class Bar:
    """一只股票在一个交易日的标准日线行情。

    字段与 ``daily_price`` 表的市场行情字段保持一致。数据库生成的
    ``created_at`` 仅用于记录入库时间，不属于行情 Bar，因此不向策略暴露。

    Attributes:
        stock_code: 六位 A 股股票代码。
        trade_date: 交易日期，不包含时分秒。
        open: 开盘价，单位为元。
        high: 最高价，单位为元。
        low: 最低价，单位为元。
        close: 收盘价，单位为元。
        volume: 成交量，单位为手。
        amount: 成交额，单位为元。
        amplitude: 振幅；源数据缺失时为 ``None``。
        pct_change: 涨跌幅；源数据缺失时为 ``None``。
        change: 涨跌额；源数据缺失时为 ``None``。
        turnover_rate: 换手率；源数据缺失时为 ``None``。
        adjust_type: 复权类型，取 ``qfq``、``hfq`` 或 ``none``。
    """

    stock_code: str
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    amplitude: Optional[float]
    pct_change: Optional[float]
    change: Optional[float]
    turnover_rate: Optional[float]
    adjust_type: str
    technical_factors: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """校验 Bar 与数据库行情约束保持一致。"""

        normalized_code = str(self.stock_code).strip()
        if len(normalized_code) != 6 or not normalized_code.isdigit():
            raise ValueError("股票代码必须是六位数字")
        object.__setattr__(self, "stock_code", normalized_code)

        if type(self.trade_date) is not date:
            raise TypeError("交易日期必须是 datetime.date 类型")
        if self.adjust_type not in ADJUST_TYPES:
            raise ValueError("复权类型必须是 qfq、hfq 或 none")
        if any(price <= 0 for price in (self.open, self.high, self.low, self.close)):
            raise ValueError("OHLC 价格必须大于 0")
        if self.high < self.low:
            raise ValueError("最高价不能低于最低价")
        if self.high < max(self.open, self.close):
            raise ValueError("最高价不能低于开盘价或收盘价")
        if self.low > min(self.open, self.close):
            raise ValueError("最低价不能高于开盘价或收盘价")
        if self.volume < 0 or self.amount < 0:
            raise ValueError("成交量和成交额不能为负数")
        if self.amplitude is not None and self.amplitude < 0:
            raise ValueError("振幅不能为负数")
        if self.turnover_rate is not None and self.turnover_rate < 0:
            raise ValueError("换手率不能为负数")


class DataFeed:
    """从 SQLite 加载单只股票日线并逐条输出 Bar。"""

    def __init__(self, db_path: Optional[Union[str, Path]] = None) -> None:
        """初始化数据喂入器。

        Args:
            db_path: SQLite 数据库路径；默认使用项目行情数据库。

        Raises:
            FileNotFoundError: 数据库文件不存在。
        """

        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        if not self.db_path.is_file():
            raise FileNotFoundError(f"行情数据库不存在: {self.db_path}")
        self.bars: List[Bar] = []
        self.index = 0
        self.stock_code: Optional[str] = None
        self.adjust_type: Optional[str] = None

    def load_stock_data(
        self,
        stock_code: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        adjust_type: str = "qfq",
    ) -> "DataFeed":
        """加载指定股票和日期范围的日线行情。

        Args:
            stock_code: 六位 A 股代码。
            start_date: 开始日期，包含当天。
            end_date: 结束日期，包含当天。
            adjust_type: 复权类型，取 qfq、hfq 或 none。

        Returns:
            当前 DataFeed 实例，支持链式调用。

        Raises:
            TypeError: 日期参数不是 date。
            ValueError: 查询参数非法或查询结果为空。
        """

        normalized_code = _validate_stock_code(stock_code)
        _validate_date_range(start_date, end_date)
        if adjust_type not in ADJUST_TYPES:
            raise ValueError("复权类型必须是 qfq、hfq 或 none")

        clauses = ["daily_price.stock_code = ?", "daily_price.adjust_type = ?"]
        parameters = [normalized_code, adjust_type]
        if start_date is not None:
            clauses.append("daily_price.trade_date >= ?")
            parameters.append(start_date.isoformat())
        if end_date is not None:
            clauses.append("daily_price.trade_date <= ?")
            parameters.append(end_date.isoformat())

        factor_select = """
                   tf.return_20d, tf.return_60d, tf.close_to_sma_20,
                   tf.rsi_14, tf.macd, tf.macd_signal, tf.macd_hist,
                   tf.bollinger_pctb_20, tf.bollinger_bandwidth_20,
                   tf.atr_20, tf.atr_pct_20, tf.volatility_20,
                   tf.obv, tf.volume_ratio_20"""
        factor_join = """
            LEFT JOIN technical_factor_values tf
              ON tf.stock_code = daily_price.stock_code
             AND tf.trade_date = daily_price.trade_date
             AND tf.adjust_type = daily_price.adjust_type"""
        query = f"""
            SELECT daily_price.stock_code, daily_price.trade_date, daily_price.open,
                   daily_price.high, daily_price.low, daily_price.close,
                   daily_price.volume, daily_price.amount, daily_price.amplitude,
                   daily_price.pct_change, daily_price.change,
                   daily_price.turnover_rate, daily_price.adjust_type,{factor_select}
            FROM daily_price
            {factor_join}
            WHERE {' AND '.join(clauses)}
            ORDER BY daily_price.trade_date ASC
        """
        with sqlite3.connect(str(self.db_path)) as connection:
            has_factors = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='technical_factor_values'"
            ).fetchone()
            if not has_factors:
                query = query.replace(f",{factor_select}", "").replace(factor_join, "")
            rows = connection.execute(query, parameters).fetchall()

        if not rows:
            raise ValueError(f"未查询到行情: {normalized_code}, adjust_type={adjust_type}")

        self.bars = [_row_to_bar(row) for row in rows]
        self.index = 0
        self.stock_code = normalized_code
        self.adjust_type = adjust_type
        return self

    def next(self) -> Optional[Bar]:
        """返回下一根 Bar；遍历结束时返回 None。"""

        if self.index >= len(self.bars):
            return None
        bar = self.bars[self.index]
        self.index += 1
        return bar

    def reset(self) -> None:
        """将迭代位置重置到第一根 Bar。"""

        self.index = 0

    def __len__(self) -> int:
        """返回当前已加载的 Bar 数量。"""

        return len(self.bars)


def _validate_stock_code(stock_code: str) -> str:
    """校验并返回六位股票代码。"""

    normalized = str(stock_code).strip()
    if len(normalized) != 6 or not normalized.isdigit():
        raise ValueError("股票代码必须是六位数字")
    return normalized


def _validate_date_range(start_date: Optional[date], end_date: Optional[date]) -> None:
    """校验可选日期范围。"""

    for value in (start_date, end_date):
        if value is not None and type(value) is not date:
            raise TypeError("开始日期和结束日期必须是 datetime.date 类型")
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError("开始日期不能晚于结束日期")


def _row_to_bar(row: tuple) -> Bar:
    """将 SQLite 查询结果转换为不可变 Bar。"""

    return Bar(
        stock_code=row[0],
        trade_date=date.fromisoformat(row[1]),
        open=float(row[2]),
        high=float(row[3]),
        low=float(row[4]),
        close=float(row[5]),
        volume=float(row[6]),
        amount=float(row[7]),
        amplitude=None if row[8] is None else float(row[8]),
        pct_change=None if row[9] is None else float(row[9]),
        change=None if row[10] is None else float(row[10]),
        turnover_rate=None if row[11] is None else float(row[11]),
        adjust_type=row[12],
        technical_factors={
            name: float(value)
            for name, value in zip(
                (
                    "return_20d",
                    "return_60d",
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
                ),
                row[13:],
            )
            if value is not None
        },
    )
