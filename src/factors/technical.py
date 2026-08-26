"""Technical factor calculations from an OHLCV DataFrame.

The functions are deliberately source-agnostic: callers provide one stock's
history with ``trade_date`` and OHLCV columns, and receive a date-aligned
factor DataFrame. No look-ahead is introduced; rolling values use observations
available on the same row and can be shifted by the caller before trading.
"""

from __future__ import annotations

import pandas as pd


REQUIRED_COLUMNS = ("trade_date", "open", "high", "low", "close", "volume")
TECHNICAL_FACTOR_GROUPS = {
    "momentum": ("return_20d", "return_60d"),
    "trend": ("close_to_sma_20", "ema_20"),
    "rsi": ("rsi_14",),
    "macd": ("macd", "macd_signal", "macd_hist"),
    "bollinger": ("bollinger_pctb_20", "bollinger_bandwidth_20"),
    "atr": ("atr_20", "atr_pct_20"),
    "volatility": ("volatility_20",),
    "volume": ("obv", "volume_ratio_20"),
}


def compute_technical_factors(
    prices: pd.DataFrame,
    *,
    short_window: int = 5,
    medium_window: int = 20,
    long_window: int = 60,
    rsi_window: int = 14,
    volatility_window: int = 20,
    volume_window: int = 20,
) -> pd.DataFrame:
    """Compute a standard technical-factor panel for one stock.

    The input is sorted by ``trade_date``. Original columns are preserved and
    factors are appended. Insufficient history naturally produces ``NaN``.
    """

    _validate_windows(
        short_window,
        medium_window,
        long_window,
        rsi_window,
        volatility_window,
        volume_window,
    )
    missing = [column for column in REQUIRED_COLUMNS if column not in prices.columns]
    if missing:
        raise ValueError(f"技术因子计算缺少字段: {', '.join(missing)}")

    frame = prices.copy()
    frame["trade_date"] = pd.to_datetime(frame["trade_date"], errors="raise")
    frame = frame.sort_values("trade_date").reset_index(drop=True)
    close = pd.to_numeric(frame["close"], errors="coerce")
    high = pd.to_numeric(frame["high"], errors="coerce")
    low = pd.to_numeric(frame["low"], errors="coerce")
    volume = pd.to_numeric(frame["volume"], errors="coerce")

    frame[f"return_{short_window}d"] = close.pct_change(short_window)
    frame[f"return_{medium_window}d"] = close.pct_change(medium_window)
    frame[f"return_{long_window}d"] = close.pct_change(long_window)
    frame[f"sma_{short_window}"] = close.rolling(short_window).mean()
    frame[f"sma_{medium_window}"] = close.rolling(medium_window).mean()
    frame[f"sma_{long_window}"] = close.rolling(long_window).mean()
    frame[f"ema_{short_window}"] = close.ewm(span=short_window, adjust=False).mean()
    frame[f"ema_{medium_window}"] = close.ewm(span=medium_window, adjust=False).mean()
    frame[f"close_to_sma_{medium_window}"] = close / frame[f"sma_{medium_window}"] - 1

    delta = close.diff()
    gain = delta.clip(lower=0).rolling(rsi_window).mean()
    loss = (-delta.clip(upper=0)).rolling(rsi_window).mean()
    frame[f"rsi_{rsi_window}"] = 100 - 100 / (1 + gain / loss.replace(0, pd.NA))

    ema_fast = close.ewm(span=12, adjust=False).mean()
    ema_slow = close.ewm(span=26, adjust=False).mean()
    frame["macd"] = ema_fast - ema_slow
    frame["macd_signal"] = frame["macd"].ewm(span=9, adjust=False).mean()
    frame["macd_hist"] = frame["macd"] - frame["macd_signal"]
    direction = close.diff().gt(0).astype(int) - close.diff().lt(0).astype(int)
    frame["obv"] = (direction * volume.fillna(0)).cumsum()

    middle = close.rolling(medium_window).mean()
    std = close.rolling(medium_window).std(ddof=0)
    upper = middle + 2 * std
    lower = middle - 2 * std
    frame[f"bollinger_pctb_{medium_window}"] = (close - lower) / (
        upper - lower
    ).replace(0, pd.NA)
    frame[f"bollinger_bandwidth_{medium_window}"] = (upper - lower) / middle.replace(
        0, pd.NA
    )

    previous_close = close.shift()
    true_range = pd.concat(
        [high - low, (high - previous_close).abs(), (low - previous_close).abs()],
        axis=1,
    ).max(axis=1)
    frame[f"atr_{medium_window}"] = true_range.rolling(medium_window).mean()
    frame[f"atr_pct_{medium_window}"] = frame[f"atr_{medium_window}"] / close
    frame[f"volatility_{volatility_window}"] = (
        close.pct_change().rolling(volatility_window).std()
    )
    frame[f"volume_ratio_{volume_window}"] = volume / volume.rolling(
        volume_window
    ).mean().replace(0, pd.NA)
    return frame


def _validate_windows(*windows: int) -> None:
    """Require all technical-factor rolling windows to be positive integers."""

    if any(not isinstance(window, int) or window <= 0 for window in windows):
        raise ValueError("技术因子窗口必须为正整数")


__all__ = ["REQUIRED_COLUMNS", "TECHNICAL_FACTOR_GROUPS", "compute_technical_factors"]
