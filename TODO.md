# STARKX TODO

## Signal and Smart Money Concepts

- [x] Display explainable BUY/SELL/WAIT research labels, strength, confluence score, evidence, conflicts, and risk warnings (PR #8).
- [x] Add display-safety validation for stale/unavailable reports and invalid hypothetical levels (PR #8).
- [x] Detect bullish/bearish three-candle FVGs and track open, partial-fill, filled, and inverse-FVG states (PR #8).
- [x] Detect displacement-based order-block candidates and mark mitigation/invalidation heuristically (PR #8).
- [x] Add rolling-range premium/discount/equilibrium context (PR #8).
- [x] Integrate liquidity-sweep observations and small explainable SMC confluence adjustments (PR #8).
- [x] Use nearby supportive FVG/order-block retest zones as hypothetical entry references; fall back to latest close if no nearby zone qualifies (PR #8).
- [x] Validate and display entry-zone metadata; hide invalid or stale plan levels (PR #8).
- [ ] Validate signal quality and SMC heuristics across multiple gold market regimes and independent data sources.

## Historical simulation and strategy validation

- [x] Preserve no-lookahead signal generation: each historical signal receives candles only through its current bar.
- [x] Simulate entries and scheduled exits on next-bar opens, with conservative stop-gap handling.
- [x] Add optional SMC conflict-filter mode to historical backtests; default remains off (PR #8).
- [x] Add dashboard controls for baseline and experimental SMC-filter historical simulation (PR #8).
- [x] Report simulated return, drawdown, win rate, trade count, profit factor, signal counts, and equity curve (PR #8).
- [ ] Run longer chronological train/test and walk-forward evaluations with cost sensitivity.
- [ ] Review trade samples manually and record false positives, missed opportunities, drawdown periods, and data outages.
- [ ] Forward-test with simulated trades before considering any live data/broker integration.
- [ ] Do not claim profitability from historical results alone.

## Data reliability

- [x] Verify future/malformed timestamps, UTC normalization, sorting, and duplicate handling (earlier CI runs).
- [x] Verify completed-candle selection for H1, M15, H4, and D1 (earlier CI runs).
- [x] Verify D1 exchange-local daily boundaries across DST transitions and conservative fallback (earlier CI runs).
- [x] Add optional M5/M10 analysis inputs; keep them out of default requests (earlier CI runs).
- [x] Treat missing volume as unavailable and reject missing mandatory OHLC arrays clearly (earlier CI runs).
- [x] Prevent stale preserved reports from appearing current; clear old signal/price levels on unavailable data (earlier CI runs).
- [x] Do not retry explicit HTTP 429 rate limits; add bounded retry/backoff for temporary provider/network failures (earlier CI runs).
- [ ] Investigate a free, properly licensed direct spot XAUUSD source; document symbol semantics, delay, uptime, and licensing before adoption.
- [ ] Audit estimated candle-based Volume Profile versus available exchange/provider volume semantics.

## Product and release

- [x] Add narrow-screen CSS layout rules and source regression coverage; real-device verification remains open.
- [x] Document Streamlit Community Cloud deployment prerequisites in DEPLOYMENT.md.
- [ ] Verify the mobile layout on an actual phone/browser viewport and check chart/table usability.
- [ ] Evaluate PWA installability separately; Streamlit alone is not a verified installable PWA.
- [ ] Complete deployment, secure secrets configuration, and smoke-test a live URL before claiming availability.
- [ ] Add non-trading data/status alerts if useful.

## Fixed scope constraints

- Educational market observations only. Directional labels and hypothetical entry/SL/TP references are not personalized instructions or guarantees.
- No broker order placement or automated real-money execution. Any future broker data adapter must remain read-only unless a separately approved phase changes scope.
- Yahoo `GC=F` is COMEX gold futures, not exact spot XAUUSD.
- Never fabricate missing prices, timestamps, candles, or backtest results.
- Historical simulation cost inputs are assumptions unless verified for a specific venue.
- Free/open-source dependencies where feasible; never commit credentials or secrets.
