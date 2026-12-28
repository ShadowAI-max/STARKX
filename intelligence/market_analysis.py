def analyze_market(df):
    latest = df.iloc[-1]
    previous = df.iloc[-2]

    bullish = 0
    bearish = 0

    if latest["EMA_20"] > latest["EMA_50"]:
        bullish += 1
    else:
        bearish += 1

    if latest["EMA_50"] > latest["EMA_200"]:
        bullish += 1
    else:
        bearish += 1

    if latest["RSI_14"] > 55:
        bullish += 1
    elif latest["RSI_14"] < 45:
        bearish += 1

    if latest["MACD"] > latest["MACD_SIGNAL"]:
        bullish += 1
    else:
        bearish += 1

    if latest["MACD_HIST"] > previous["MACD_HIST"]:
        bullish += 1
    else:
        bearish += 1

    if bullish > bearish:
        bias = "BULLISH"
    elif bearish > bullish:
        bias = "BEARISH"
    else:
        bias = "NEUTRAL"

    if latest["RSI_14"] >= 70:
        momentum = "OVERBOUGHT"
    elif latest["RSI_14"] <= 30:
        momentum = "OVERSOLD"
    else:
        momentum = "NORMAL"

    return {
        "bias": bias,
        "bullish_signals": bullish,
        "bearish_signals": bearish,
        "momentum": momentum,
        "rsi": round(float(latest["RSI_14"]), 2),
        "macd": round(float(latest["MACD"]), 4),
        "atr": round(float(latest["ATR_14"]), 2),
        "close": round(float(latest["close"]), 2)
    }
