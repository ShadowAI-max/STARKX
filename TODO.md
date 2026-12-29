# STARKX TODO

## Reliability — current priority

- [x] Verify future-timestamp and malformed-timestamp handling with successful CI runs #17 and #18.
- [x] Verify completed-candle selection for H1/M15/H4 with passing boundary tests (runs #18, #33, #35).
- [ ] Verify D1 daily candle boundary semantics against observed Yahoo timezone/session metadata, including DST/session transitions; do not assume a daily bar is always a fixed UTC 24-hour interval without validation.
- [x] Add chart-only M5 and M10 intervals; M10 aggregates pairs of completed M5 candles and incomplete pairs are discarded. Run #27 passed.
- [x] Handle null volume arrays as unavailable and reject missing mandatory OHLC arrays with a clear error; run #35 passed (259 passed, 1 skipped).
- [x] Verify future timestamp rejection, malformed timestamp handling, UTC timezone normalization, and duplicate/out-of-order candle handling.
- [x] Verify stale preserved reports cannot be mistaken for current data; run #35 passed. Expand timeframe-specific stale-age coverage if the source audit identifies gaps.
- [x] Avoid immediate retries on explicit HTTP 429 rate limits; run #22 passed.
- [ ] Review retry/backoff behavior for network/5xx failures and add bounded retry tests. Explicit HTTP 429 no-retry behavior remains verified (run #22).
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
- No broker order placement or automated trading. `execution_enabled=False`; keep any broker data adapter read-only and isolated.
- Yahoo `GC=F` is COMEX gold futures, not exact Exness XAUUSD spot.
- Never fabricate missing prices, timestamps, candles, or backtest results.
- Free/open-source dependencies; never commit credentials.
