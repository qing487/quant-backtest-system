import pandas as pd
import pytest

from src.factors.technical import compute_technical_factors


def test_compute_technical_factors_is_sorted_and_adds_core_columns():
    prices = pd.DataFrame(
        {
            "trade_date": pd.date_range("2024-01-01", periods=70, freq="D")[::-1],
            "open": range(70, 140),
            "high": range(71, 141),
            "low": range(69, 139),
            "close": range(70, 140),
            "volume": [100 + i for i in range(70)],
        }
    )
    result = compute_technical_factors(prices)
    assert result["trade_date"].is_monotonic_increasing
    assert {"return_20d", "rsi_14", "macd_hist", "bollinger_pctb_20", "atr_20", "volatility_20", "obv", "volume_ratio_20"}.issubset(result.columns)
    assert pd.notna(result["return_20d"].iloc[20])


def test_compute_technical_factors_validates_input():
    with pytest.raises(ValueError, match="缺少字段"):
        compute_technical_factors(pd.DataFrame({"close": [1, 2]}))
    with pytest.raises(ValueError, match="正整数"):
        compute_technical_factors(pd.DataFrame(), medium_window=0)
