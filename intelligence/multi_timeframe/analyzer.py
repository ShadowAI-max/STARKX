import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "analysis"))

from indicators import calculate_indicators

def analyze_timeframes(data):
    reports = {}

    for interval, df in data.items():
        try:
            if len(df) < 200:
                reports[interval] = {"status": "INSUFFICIENT DATA"}
                continue

            analyzed = calculate_indicators(df.copy())
            last = analyzed.iloc[-1]

            bullish = 0
            bearish = 0

            if last["EMA_20"] > last["EMA_50"]:
                bullish += 1
            else:
                bearish += 1

            if last["EMA_50"] > last["EMA_200"]:
                bullish += 1
            else:
                bearish += 1

            if last["RSI_14"] > 55:
                bullish += 1
            elif last["RSI_14"] < 45:
                bearish += 1

            if last["MACD"] > last["MACD_SIGNAL"]:
                bullish += 1
            else:
                bearish += 1

            bias = "BULLISH" if bullish > bearish else (
                "BEARISH" if bearish > bullish else "NEUTRAL"
            )

            reports[interval] = {
                "status": "OK",
                "bias": bias,
                "bullish": bullish,
                "bearish": bearish,
                "rsi": round(float(last["RSI_14"]), 2),
                "close": round(float(last["close"]), 2)
            }

        except Exception as error:
            reports[interval] = {"status": f"ERROR: {error}"}

    return reports


if __name__ == "__main__":
    from data_engine import fetch_all_timeframes

    results = analyze_timeframes(fetch_all_timeframes())

    print("\n===== SHADOW AI MULTI-TIMEFRAME INTELLIGENCE =====")

    for interval, report in results.items():
        print(f"\n{interval}: {report}")

    print("\n=================================================")
