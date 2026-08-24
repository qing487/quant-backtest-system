"""Tests for AKShare data fetching."""

from datetime import date

import pandas as pd
import pytest

from src.data.data_fetcher import (
    ADJUST_TYPES,
    _normalize_stock_code,
    fetch_all_adjustments,
    fetch_stock_daily,
    fetch_stocks,
    get_csi300_codes,
    get_csi500_codes,
)


@pytest.fixture
def akshare_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "日期": ["2015-01-06", "2015-01-05"],
            "股票代码": ["000001", "000001"],
            "开盘": [10.1, 10.0],
            "收盘": [10.2, 10.1],
            "最高": [10.3, 10.2],
            "最低": [9.9, 9.8],
            "成交量": [100, 90],
            "成交额": [1020, 909],
            "振幅": [4.0, 4.1],
            "涨跌幅": [1.0, 0.5],
            "涨跌额": [0.1, 0.05],
            "换手率": [2.0, 1.8],
        }
    )


def test_fetch_daily_calls_akshare_and_normalizes(monkeypatch, akshare_frame):
    captured = {}

    def fake_hist(**kwargs):
        captured.update(kwargs)
        return akshare_frame

    monkeypatch.setattr("src.data.data_fetcher.ak.stock_zh_a_hist", fake_hist)
    result = fetch_stock_daily(
        "1", adjust_type="qfq", start_date="2015-01-01", end_date=date(2015, 1, 6)
    )

    assert captured == {
        "symbol": "000001",
        "period": "daily",
        "start_date": "20150101",
        "end_date": "20150106",
        "adjust": "qfq",
    }
    assert result["trade_date"].dt.date.tolist() == [date(2015, 1, 5), date(2015, 1, 6)]
    assert result["stock_code"].tolist() == ["000001", "000001"]
    assert result["adjust_type"].tolist() == ["qfq", "qfq"]


def test_fetch_all_adjustments_saves_separate_files(
    monkeypatch, tmp_path, akshare_frame
):
    calls = []

    def fake_hist(**kwargs):
        calls.append(kwargs["adjust"])
        return akshare_frame

    monkeypatch.setattr("src.data.data_fetcher.ak.stock_zh_a_hist", fake_hist)
    results = fetch_all_adjustments(
        "000001", end_date="2015-01-06", base_dir=tmp_path, request_interval=0
    )

    assert calls == ["qfq", "hfq", ""]
    assert set(results) == set(ADJUST_TYPES)
    assert len(list(tmp_path.glob("000001_*.csv"))) == 3


def test_fetch_many_continues_after_symbol_failure(
    monkeypatch, tmp_path, akshare_frame
):
    def fake_hist(**kwargs):
        if kwargs["symbol"] == "000002":
            raise RuntimeError("network error")
        return akshare_frame

    monkeypatch.setattr("src.data.data_fetcher.ak.stock_zh_a_hist", fake_hist)
    results, failures = fetch_stocks(
        ["000001", "000002"],
        end_date="2015-01-06",
        base_dir=tmp_path,
        request_interval=0,
    )

    assert set(results["000001"]) == set(ADJUST_TYPES)
    assert failures == {"000002": "network error"}


def test_get_csi300_codes_uses_component_code_column(monkeypatch):
    monkeypatch.setattr(
        "src.data.data_fetcher.ak.index_stock_cons_csindex",
        lambda **kwargs: pd.DataFrame({"成分券代码": ["600519", "000001", "600519"]}),
    )

    assert get_csi300_codes() == ["000001", "600519"]


def test_get_csi500_codes_uses_component_code_column(monkeypatch):
    monkeypatch.setattr(
        "src.data.data_fetcher.ak.index_stock_cons_csindex",
        lambda **kwargs: pd.DataFrame({"成分券代码": ["000009", "600519", "000009"]}),
    )

    assert get_csi500_codes() == ["000009", "600519"]


@pytest.mark.parametrize("symbol", ["abc", "1234567", ""])
def test_invalid_symbol_is_rejected(symbol):
    with pytest.raises(ValueError, match="无效的 A 股代码"):
        _normalize_stock_code(symbol)
