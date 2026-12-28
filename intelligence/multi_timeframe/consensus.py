def build_consensus(reports):
    valid = {
        tf: r for tf, r in reports.items()
        if r.get("status") == "OK"
    }

    if not valid:
        return {"status": "NO VALID TIMEFRAMES"}

    bullish = sum(r["bias"] == "BULLISH" for r in valid.values())
    bearish = sum(r["bias"] == "BEARISH" for r in valid.values())
    neutral = sum(r["bias"] == "NEUTRAL" for r in valid.values())

    total = len(valid)

    if bullish > bearish:
        bias = "BULLISH"
    elif bearish > bullish:
        bias = "BEARISH"
    else:
        bias = "MIXED"

    return {
        "status": "OK",
        "overall_bias": bias,
        "timeframes_checked": total,
        "bullish_timeframes": bullish,
        "bearish_timeframes": bearish,
        "neutral_timeframes": neutral,
        "agreement_percent": round(max(bullish, bearish) / total * 100, 1)
    }
