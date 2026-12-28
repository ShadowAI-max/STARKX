import pandas as pd
import intelligence.independent_gold_data as gd
from analysis.indicators import calculate_indicators
from intelligence.independent_gold_analyst import calculate_trade_plan
from intelligence.market_structure import detect_market_structure, detect_support_resistance
from intelligence.multi_timeframe.analyzer import analyze_timeframes
from intelligence.multi_timeframe.consensus import build_consensus
from intelligence.signal_engine import generate_signal

HOURS = {"H1": 1, "H4": 4, "D1": 24}
for tf, span in {"H1": "2y", "H4": "2y", "D1": "5y"}.items():
    gd.TIMEFRAME_MAP[tf]["range"] = span
data = gd.IndependentGoldDataClient().get_rates_multi(timeframes=list(HOURS), bars=20000)["data"]
closes = {k: v.index + pd.Timedelta(hours=HOURS[k]) for k, v in data.items()}
h1 = data["H1"]

print("Building signals, this takes a few minutes...")
plans = {}
for i in range(max(200, h1.index.searchsorted(pd.Timestamp("2026-12-28", tz="UTC"))), len(h1) - 1):
    now = h1.index[i] + pd.Timedelta(hours=1)
    seen = {k: calculate_indicators(v[closes[k] <= now].tail(300))
            for k, v in data.items() if (closes[k] <= now).sum() >= 200}
    if "H1" not in seen:
        continue
    main = seen["H1"]
    sig = generate_signal(main, multi_timeframe=build_consensus(analyze_timeframes(seen)),
                          use_precomputed_indicators=True)
    if sig["signal"] in ("BUY", "SELL"):
        p = calculate_trade_plan(sig, main, "XAUUSD",
                                 structure=detect_market_structure(main),
                                 sr=detect_support_resistance(main))
        d1 = seen.get("D1")
        trend = 0 if d1 is None else (1 if d1["EMA_20"].iloc[-1] > d1["EMA_50"].iloc[-1] else -1)
        plans[i + 1] = (1 if sig["signal"] == "BUY" else -1, p["stop_loss"], p["entry_price"], trend)

def run(target=1.5, trend_only=False, hours=None, cost=0.50):
    out, trade = [], None
    for i in range(201, len(h1)):
        ts, bar = h1.index[i], h1.iloc[i]
        if trade is None and i in plans:
            s, sl, close, trend = plans[i]
            tp = close + s * abs(close - sl) * target
            entry = bar["open"]
            ok = s * (entry - sl) > 0 and s * (tp - entry) > 0
            if trend_only and trend != s:
                ok = False
            if hours and not hours[0] <= ts.hour < hours[1]:
                ok = False
            if ok:
                trade = (s, entry, sl, tp)
        if trade:
            s, entry, sl, tp = trade
            worst = bar["low"] if s == 1 else bar["high"]
            best = bar["high"] if s == 1 else bar["low"]
            price = None
            if s * (worst - sl) <= 0:
                price = min(sl, bar["open"]) if s == 1 else max(sl, bar["open"])
            elif s * (best - tp) >= 0:
                price = tp
            if price is not None:
                out.append((ts, (s * (price - entry) - cost) / abs(entry - sl)))
                trade = None
    return out

for target in (1.5, 2.0):
    r = [x for _, x in run(target=target)]
    print(f"Target {target}R: {len(r)} closed trades, {sum(r):+.1f}R")
