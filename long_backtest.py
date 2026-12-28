import pandas as pd
from analysis.indicators import calculate_indicators
from intelligence.independent_gold_data import IndependentGoldDataClient
from intelligence.independent_gold_analyst import calculate_trade_plan
from intelligence.market_structure import detect_market_structure, detect_support_resistance
from intelligence.multi_timeframe.analyzer import analyze_timeframes
from intelligence.multi_timeframe.consensus import build_consensus
from intelligence.signal_engine import generate_signal

import intelligence.independent_gold_data as gd
for tf, span in {"H1": "2y", "H4": "2y", "D1": "5y"}.items():
    gd.TIMEFRAME_MAP[tf]["range"] = span
COST = 0.50  # assumed spread + slippage per trade, in dollars per ounce
HOURS = {"H1": 1, "H4": 4, "D1": 24}

res = IndependentGoldDataClient().get_rates_multi(timeframes=list(HOURS), bars=20000)
data = res["data"]
if "H1" not in data:
    raise SystemExit(f"No H1 data: {res['errors']}")
print("Candles:", {k: len(v) for k, v in data.items()}, "Errors:", res["errors"])
# time each candle CLOSES, so unfinished candles are never used
closes = {k: v.index + pd.Timedelta(hours=HOURS[k]) for k, v in data.items()}

h1 = data["H1"]
trades, trade, plan = [], None, None
for i in range(200, len(h1)):
    ts, bar = h1.index[i], h1.iloc[i]
    if plan:  # enter at this candle's open
        side = 1 if plan["signal"] == "BUY" else -1
        entry, sl, tp = bar["open"], plan["stop_loss"], plan["take_profit"]
        if side * (entry - sl) > 0 and side * (tp - entry) > 0:
            trade = dict(time=ts, side=plan["signal"], s=side, entry=entry, sl=sl, tp=tp)
        plan = None
    if trade:
        s, sl, tp = trade["s"], trade["sl"], trade["tp"]
        worst = bar["low"] if s == 1 else bar["high"]
        best = bar["high"] if s == 1 else bar["low"]
        exit_price = None
        if s * (worst - sl) <= 0:  # stop first; a gap fills at the open
            exit_price = min(sl, bar["open"]) if s == 1 else max(sl, bar["open"])
        elif s * (best - tp) >= 0:
            exit_price = tp
        if exit_price is not None:
            risk = abs(trade["entry"] - sl)
            trade["exit"] = exit_price
            trade["R"] = (s * (exit_price - trade["entry"]) - COST) / risk
            trades.append(trade)
            trade = None
    if trade is None:
        now = ts + pd.Timedelta(hours=1)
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
            plan = p if p.get("stop_loss") else None

def report(name, rows):
    if not rows:
        print(f"{name}: no trades")
        return
    r = pd.Series([t["R"] for t in rows])
    equity = pd.concat([pd.Series([0.0]), r.cumsum()])
    print(f"{name}: trades={len(r)} win={100*(r>0).mean():.0f}% total={r.sum():.1f}R "
          f"avg={r.mean():.2f}R maxDD={(equity.cummax()-equity).max():.1f}R")

print("Period:", h1.index[min(200, len(h1)-1)], "to", h1.index[-1])
report("ALL", trades)
report("BUY", [t for t in trades if t["side"] == "BUY"])
report("SELL", [t for t in trades if t["side"] == "SELL"])
report("First half", trades[:len(trades)//2])
report("Second half", trades[len(trades)//2:])
pd.DataFrame(trades).drop(columns="s", errors="ignore").to_csv("backtest_trades.csv", index=False)
