import pandas as pd
import numpy as np

def calculate_indicators(df):
    df = df.copy()

    df["EMA_20"] = df["close"].ewm(span=20, adjust=False).mean()
    df["EMA_50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["EMA_200"] = df["close"].ewm(span=200, adjust=False).mean()

    delta = df["close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/14, adjust=False).mean()
    # Wilder RSI: handle edge cases without producing all-NaN series.
    # - avg_loss == 0 and avg_gain == 0 => RSI neutral (50)
    # - avg_loss == 0 and avg_gain > 0  => RSI 100 (pure up-move)
    # - avg_gain == 0 and avg_loss > 0  => RSI 0   (pure down-move)
    # - otherwise standard RSI formula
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

    sma20 = df["close"].rolling(20).mean()
    std20 = df["close"].rolling(20).std()
    df["BB_UPPER"] = sma20 + 2 * std20
    df["BB_LOWER"] = sma20 - 2 * std20

    high_low = df["high"] - df["low"]
    high_close = abs(df["high"] - df["close"].shift())
    low_close = abs(df["low"] - df["close"].shift())
    true_range = pd.concat(
        [high_low, high_close, low_close], axis=1
    ).max(axis=1)
    df["ATR_14"] = true_range.ewm(
        alpha=1/14, adjust=False
    ).mean()

    return df
