"""Tests for the immutable daily-bar protocol."""

from dataclasses import FrozenInstanceError
from datetime import date, datetime

import pytest

from src.data.data_feed import Bar


def make_bar(**overrides) -> Bar:
    """Build a valid daily bar for protocol tests."""

    values = {
        "stock_code": "600519",
        "trade_date": date(2024, 1, 2),
        "open": 1680.0,
        "high": 1710.0,
        "low": 1675.0,
        "close": 1700.0,
        "volume": 32500.0,
        "amount": 5510000000.0,
        "amplitude": 2.08,
        "pct_change": 1.2,
        "change": 20.0,
        "turnover_rate": 0.35,
        "adjust_type": "qfq",
    }
    values.update(overrides)
    return Bar(**values)


def test_bar_uses_date_and_is_immutable():
    """A Bar should use a calendar date and reject mutation."""

    bar = make_bar()

    assert bar.trade_date == date(2024, 1, 2)
    with pytest.raises(TypeError, match="datetime.date"):
        make_bar(trade_date=datetime(2024, 1, 2))
    with pytest.raises(FrozenInstanceError):
        bar.close = 1710.0


def test_bar_rejects_invalid_market_data():
    """A Bar should enforce the daily_price market-data constraints."""

    with pytest.raises(ValueError, match="复权类型"):
        make_bar(adjust_type="invalid")
    with pytest.raises(ValueError, match="最高价"):
        make_bar(high=1670.0)
    with pytest.raises(ValueError, match="成交量"):
        make_bar(volume=-1.0)
