import pandas as pd
import numpy as np


def calculate_indicators(df):
    """Return a copy of OHLCV data with standard descriptive indicators.

    Wilder-style smoothing is used for RSI and ATR. Values remain NaN during
    their initial lookback period so the dashboard does not display partially
    initialized readings as if they were fully warmed up.
    """
    required = {"high", "low", "close"}
    missing = required.difference(df.columns)
    if missing:
        raise KeyError(f"Missing required OHLC columns: {', '.join(sorted(missing))}")

    df = df.copy()
    for column in ("high", "low", "close"):
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df["EMA_20"] = df["close"].ewm(span=20, adjust=False).mean()
    df["EMA_50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["EMA_200"] = df["close"].ewm(span=200, adjust=False).mean()

    period = 14
    delta = df["close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    rsi = rsi.where(~(avg_gain.eq(0) & avg_loss.eq(0)), 50.0)
    rsi = rsi.where(~(avg_gain.gt(0) & avg_loss.eq(0)), 100.0)
    rsi = rsi.where(~(avg_gain.eq(0) & avg_loss.gt(0)), 0.0)
    df["RSI_14"] = rsi

    ema12 = df["close"].ewm(span=12, adjust=False).mean()
    ema26 = df["close"].ewm(span=26, adjust=False).mean()
    df["MACD"] = ema12 - ema26
    df["MACD_SIGNAL"] = df["MACD"].ewm(span=9, adjust=False).mean()
    df["MACD_HIST"] = df["MACD"] - df["MACD_SIGNAL"]

    sma20 = df["close"].rolling(20, min_periods=20).mean()
    std20 = df["close"].rolling(20, min_periods=20).std()
    df["BB_UPPER"] = sma20 + 2 * std20
    df["BB_LOWER"] = sma20 - 2 * std20

    high_low = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift()).abs()
    low_close = (df["low"] - df["close"].shift()).abs()
    true_range = pd.concat(
        [high_low, high_close, low_close], axis=1
    ).max(axis=1, skipna=True)
    df["ATR_14"] = true_range.ewm(
        alpha=1 / period, adjust=False, min_periods=period
    ).mean()

    return df
