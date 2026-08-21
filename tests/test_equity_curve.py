import pandas as pd
import pytest

from src.visualization.equity_curve import load_equal_weight_nav


def test_load_equal_weight_nav_fills_missing_history_as_cash(tmp_path):
    source = tmp_path / "daily_equity.csv"
    pd.DataFrame(
        {
            "stock_code": ["000001", "000001", "000002"],
            "trade_date": ["2024-01-01", "2024-01-02", "2024-01-02"],
            "equity": [1_000_000, 1_100_000, 1_200_000],
        }
    ).to_csv(source, index=False)

    nav = load_equal_weight_nav(source)

    assert nav.loc["2024-01-01"] == pytest.approx(1.0)
    assert nav.loc["2024-01-02"] == pytest.approx(1.15)


def test_load_equal_weight_nav_rejects_duplicate_dates(tmp_path):
    source = tmp_path / "daily_equity.csv"
    pd.DataFrame(
        {
            "stock_code": ["000001", "000001"],
            "trade_date": ["2024-01-01", "2024-01-01"],
            "equity": [1_000_000, 1_100_000],
        }
    ).to_csv(source, index=False)

    with pytest.raises(ValueError, match="重复"):
        load_equal_weight_nav(source)
