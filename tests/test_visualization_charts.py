from datetime import datetime

import pandas as pd
import pytest

from src.engine.trade import OrderSide, Trade
from src.visualization import (
    calculate_drawdown,
    calculate_monthly_returns,
    plot_drawdown,
    plot_factor_values,
    plot_monthly_returns,
    plot_trade_markers,
)


def test_calculate_drawdown_uses_running_peak():
    nav = pd.Series(
        [1.0, 1.2, 0.9, 1.3, 1.04], index=pd.date_range("2024-01-01", periods=5)
    )

    result = calculate_drawdown(nav)

    assert result.tolist() == pytest.approx([0, 0, -0.25, 0, -0.2])
    assert result.name == "drawdown"


def test_calculate_monthly_returns_uses_month_end_nav():
    nav = pd.Series(
        [1.0, 1.1, 1.21, 1.089],
        index=pd.to_datetime(["2024-01-02", "2024-01-31", "2024-02-15", "2024-03-29"]),
    )

    result = calculate_monthly_returns(nav)

    assert [str(index) for index in result.index] == ["2024-02", "2024-03"]
    assert result.tolist() == pytest.approx([0.1, -0.1])


def test_performance_charts_create_png_files(tmp_path):
    nav = pd.Series(
        [1.0, 1.1, 1.05, 1.2],
        index=pd.to_datetime(["2024-01-02", "2024-01-31", "2024-02-29", "2024-03-29"]),
    )

    outputs = [
        plot_drawdown(nav, tmp_path / "drawdown.png"),
        plot_monthly_returns(nav, tmp_path / "monthly_heatmap.png"),
        plot_monthly_returns(nav, tmp_path / "monthly_bar.png", chart_type="bar"),
    ]

    assert all(path.exists() and path.stat().st_size > 0 for path in outputs)


def test_plot_trade_markers_accepts_engine_trade_objects(tmp_path):
    prices = pd.DataFrame(
        {
            "trade_date": pd.date_range("2024-01-01", periods=3),
            "open": [10, 10.5, 10.2],
            "high": [10.8, 10.7, 11.1],
            "low": [9.8, 10.0, 10.1],
            "close": [10.5, 10.2, 10.9],
        }
    )
    trades = [
        Trade(
            "buy-1", "000001", OrderSide.BUY, 100, 10.5, traded_at=datetime(2024, 1, 1)
        ),
        Trade(
            "sell-1",
            "000001",
            OrderSide.SELL,
            100,
            10.9,
            traded_at=datetime(2024, 1, 3),
        ),
    ]

    output = plot_trade_markers(prices, trades, tmp_path / "trades.png")

    assert output.exists() and output.stat().st_size > 0


def test_plot_trade_markers_rejects_invalid_ohlc(tmp_path):
    prices = pd.DataFrame(
        {
            "trade_date": ["2024-01-01"],
            "open": [10],
            "high": [9],
            "low": [8],
            "close": [10],
        }
    )

    with pytest.raises(ValueError, match="high/low"):
        plot_trade_markers(prices, [], tmp_path / "invalid.png")


def test_plot_trade_markers_allows_no_trades(tmp_path):
    prices = pd.DataFrame(
        {
            "trade_date": ["2024-01-01"],
            "open": [10],
            "high": [11],
            "low": [9],
            "close": [10.5],
        }
    )

    output = plot_trade_markers(prices, [], tmp_path / "no_trades.png")

    assert output.exists() and output.stat().st_size > 0


def test_plot_factor_values_supports_series_and_dataframe(tmp_path):
    factor = pd.Series(
        [1.0, None, 2.5, 2.0],
        index=pd.date_range("2024-01-01", periods=4),
        name="momentum",
    )
    frame = pd.DataFrame(
        {"report_date": pd.date_range("2024-01-01", periods=4), "roe": [10, 11, 12, 13]}
    )

    outputs = [
        plot_factor_values(factor, tmp_path / "factor_both.png"),
        plot_factor_values(
            frame,
            tmp_path / "factor_hist.png",
            factor_name="roe",
            date_column="report_date",
            chart_type="histogram",
        ),
    ]

    assert all(path.exists() and path.stat().st_size > 0 for path in outputs)


def test_plot_factor_values_rejects_empty_factor(tmp_path):
    with pytest.raises(ValueError, match="不能为空"):
        plot_factor_values(pd.Series([None, float("nan")]), tmp_path / "empty.png")
