# STARKX TODO

## Reliability — current priority

- [x] Verify future-timestamp and malformed-timestamp handling with successful CI runs #17 and #18.
- [ ] Audit completed-candle selection: exclude an unfinished current interval consistently across M15/H1/H4/D1.
- [x] Verify future timestamp rejection, malformed timestamp handling, UTC timezone normalization, and duplicate/out-of-order candle handling.
- [ ] Verify stale data at every timeframe produces a clearly blocked/unavailable report; confirm stale preserved reports cannot be mistaken for current data.
- [ ] Review retry/backoff and rate-limit behavior; avoid retry storms.
- [ ] Investigate a free direct spot XAUUSD source. Do not relabel futures or CFD data as spot; document licensing, uptime, delay, and limitations before adoption.

## Analysis and research

- [ ] Audit existing EMA, RSI, MACD, ATR, Bollinger, ADX, support/resistance, structure, and multi-timeframe calculations before adding anything.
- [ ] Add session-hours context as descriptive metadata only, with timezone/DST tests.
- [ ] Audit backtests for look-ahead bias, candle-close timing, spread, slippage, fees, and out-of-sample separation.
- [ ] Report drawdowns and losing periods honestly; do not imply profitability.

## Product

- [ ] Improve mobile dashboard layout and accessibility.
- [ ] Evaluate free PWA-capable deployment path; Streamlit alone may not meet the full installable-PWA requirement.
- [ ] Evaluate secure authentication and deployment secrets management.
- [ ] Evaluate non-trading data/status alerts.
- [ ] Add deployment smoke tests and document the live URL once deployed.

## Fixed scope constraints

- Educational market context only; no personalized buy/sell calls, entry/stop-loss/take-profit instructions, or position-sizing recommendations.
- No order placement or automated trading. `execution_enabled=False`.
- Yahoo `GC=F` is COMEX gold futures, not exact Exness XAUUSD spot.
- Never fabricate missing prices, timestamps, candles, or backtest results.
- Free/open-source dependencies; never commit credentials.
