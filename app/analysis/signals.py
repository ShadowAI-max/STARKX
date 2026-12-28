def analyze_market(data):
    clean = data.dropna()

    if clean.empty:
        return {
            "signal": "INSUFFICIENT DATA",
            "score": 0,
            "reasons": ["Not enough market data to calculate indicators."]
        }

    latest = clean.iloc[-1]
    score = 0
    reasons = []

    if latest["EMA_20"] > latest["EMA_50"]:
        score += 1
        reasons.append("EMA 20 above EMA 50")
    else:
        score -= 1
        reasons.append("EMA 20 below EMA 50")

    if latest["EMA_50"] > latest["EMA_200"]:
        score += 1
        reasons.append("EMA 50 above EMA 200")
    else:
        score -= 1
        reasons.append("EMA 50 below EMA 200")

    if latest["RSI"] > 50:
        score += 1
        reasons.append("Positive RSI momentum")
    else:
        score -= 1
        reasons.append("Negative RSI momentum")

    if latest["MACD"] > latest["MACD_SIGNAL"]:
        score += 1
        reasons.append("MACD bullish")
    else:
        score -= 1
        reasons.append("MACD bearish")

    signal = "BULLISH" if score >= 2 else "BEARISH" if score <= -2 else "NEUTRAL"

    return {"signal": signal, "score": score, "reasons": reasons}
