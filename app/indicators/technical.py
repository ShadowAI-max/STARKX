import pandas as pd
import ta

def calculate_indicators(data):
    df = data.copy()

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    close = df["Close"].astype(float)
    high = df["High"].astype(float)
    low = df["Low"].astype(float)

    df["EMA_20"] = ta.trend.EMAIndicator(close, 20).ema_indicator()
    df["EMA_50"] = ta.trend.EMAIndicator(close, 50).ema_indicator()
    df["EMA_200"] = ta.trend.EMAIndicator(close, 200).ema_indicator()

    df["RSI"] = ta.momentum.RSIIndicator(close, 14).rsi()

    macd = ta.trend.MACD(close)
    df["MACD"] = macd.macd()
    df["MACD_SIGNAL"] = macd.macd_signal()

    bb = ta.volatility.BollingerBands(close, 20, 2)
    df["BB_UPPER"] = bb.bollinger_hband()
    df["BB_LOWER"] = bb.bollinger_lband()

    return df
