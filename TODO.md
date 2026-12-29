# STARKX TODO

## Data reliability

- [x] Verify future/malformed timestamps, UTC normalization, sorting, and duplicate handling (runs #17/#18 and later full-suite runs).
- [x] Verify completed-candle selection for H1, M15, and H4 (runs #18, #33, #35).
- [x] Verify D1 exchange-local daily boundaries across DST transitions (run #40).
- [x] Verify conservative 24-hour UTC fallback when D1 provider timezone metadata is missing or invalid (run #41).
- [x] Add chart-only M5/M10; M10 aggregates completed M5 pairs and discards incomplete pairs (run #27).
- [x] Treat null/missing volume as unavailable and reject missing mandatory OHLC arrays clearly (run #35 and later).
- [x] Prevent stale preserved reports from appearing current; clear old signal/price levels on unavailable data (run #35 and later).
- [x] Do not retry explicit HTTP 429 rate limits (run #22).
- [x] Add bounded retry/backoff tests for temporary HTTP 503 and network failures (run #36).
- [ ] Investigate a free, properly licensed direct spot XAUUSD source; document symbol semantics, delay, uptime, and licensing before adoption.

## Analysis and research

- [x] Add deterministic RSI/ATR warm-up, flat/rising/falling RSI edge cases, MACD consistency, Bollinger ordering, and mandatory OHLC validation tests (CI run #51).\n- [ ] Complete a broader audit of ADX, support/resistance, market structure, and multi-timeframe calculations before extending.
- [ ] Add session-hours context as descriptive metadata only, with timezone/DST regression tests.
- [ ] Audit backtests for look-ahead bias, candle-close timing, spread, slippage, fees, and out-of-sample separation.
- [ ] Report drawdowns and losing periods honestly; do not imply profitability.

## Product and release

- [x] Add narrow-screen CSS layout rules and source regression coverage (CI run #51); real-device verification remains open.
- [ ] Verify the mobile layout on an actual phone/browser viewport and check chart/table usability.
- [x] Document Streamlit Community Cloud deployment prerequisites and smoke checks in DEPLOYMENT.md. Actual deployment and live URL verification remain open.\n- [ ] Evaluate PWA installability separately; Streamlit alone is not a verified installable PWA.
- [ ] Evaluate secure authentication and deployment secrets management.
- [ ] Evaluate non-trading data/status alerts.\n- [x] Escape provider/report-derived text before rendering it in custom dashboard HTML (CI run #51).
- [ ] Add deployment smoke tests and document the live URL only after deployment.

## Fixed scope constraints

- Educational market observations only; no personalized financial actions, trade calls, entries, stop-losses, take-profits, or position sizing.
- No broker order placement or automated trading. Execution remains disabled; any broker data adapter must remain read-only.
- Yahoo `GC=F` is COMEX gold futures, not exact spot XAUUSD.
- Never fabricate missing prices, timestamps, candles, or backtest results.
- Free/open-source dependencies where feasible; never commit credentials or secrets.
