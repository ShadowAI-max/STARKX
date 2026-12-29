# STARKX Progress

Updated: 2026-12-29

## Repository and verified baseline

- Active repository: `ShadowAI-max/STARKX`, branch `main` (private).
- Latest verified CI: run #55 (GitHub Actions run ID `52505489422`), Python 3.12, **274 passed, 1 skipped** in 3.50s; compileall and the full test suite succeeded.
- App: Python / Streamlit; gold-only market research dashboard.
- Independent Gold uses Yahoo Finance `GC=F` (COMEX gold futures) as a proxy. It is not exact spot XAUUSD or verified real-time Exness pricing.
- No public deployment URL or verified installable PWA exists yet.

## Completed reliability work

- Timestamp parsing, UTC normalization, malformed/future timestamp handling, sorting, and duplicate removal have regression coverage.
- Completed-candle boundaries are tested for H1, M15, H4, and D1.
- D1 uses exchange-local calendar-day boundaries when valid provider timezone metadata is available, including DST transitions. Missing or invalid timezone metadata falls back conservatively to a fixed 24-hour UTC boundary.
- Chart-only M5 and M10 are available separately from analysis inputs. M10 aggregates pairs of completed M5 candles and drops incomplete pairs.
- Missing mandatory OHLC arrays fail clearly; missing/null volume remains unavailable rather than fabricated as zero.
- HTTP 429 is not retried. Temporary HTTP 503 and network failures use bounded retry/backoff, with exhaustion tests.
- Failed refreshes cannot present a preserved old report as fresh: stale reports are marked unavailable, old signals are neutralized, and old price levels are cleared.
- CI run #41 verified the earlier data-reliability baseline: **266 passed, 1 skipped**.

## Current product work

- Added narrow-screen CSS rules to stack Streamlit columns vertically, constrain chart/table overflow, and compact metric spacing on phone widths. Source regression tests pass; real-device verification remains open.
- Added indicator regression coverage for RSI/ATR warm-up, RSI edge cases, MACD consistency, Bollinger band ordering, and missing OHLC inputs.
- Escaped provider-derived strings before inserting them into custom HTML.
- Added DEPLOYMENT.md with the Community Cloud entrypoint, Python version, private-repository permissions, and post-deploy smoke checks.
- Existing dashboard supports manual refresh, optional auto-refresh, source/freshness notices, educational market structure, multi-timeframe observations, and chart-only M5/M10.
- No manifest or service worker is present. Streamlit's responsive browser UI does not by itself establish full PWA installability.
- No live deployment has been performed or verified.

## Remaining work

1. Validate the mobile CSS against a real narrow viewport; CSS source tests are not a substitute for device/browser testing.
2. Assess a free deployment option and whether a separate PWA shell is justified. Do not promise zero-cost hosting or installability until verified.
3. Audit existing indicator calculations and backtesting for completed-candle timing, look-ahead bias, fees, spread, slippage, and out-of-sample separation.
4. Investigate a properly licensed, documented direct spot XAUUSD data source. Never relabel futures/CFD data as spot.
5. Add deployment smoke tests only after a host and live URL exist.

## Fixed scope and safety

- Educational market observations only; no personalized financial actions, trade calls, entries, stop-losses, take-profits, or position sizing.
- No broker order placement or automated trading. Execution remains disabled; any broker data adapter must remain read-only.
- Never fabricate missing prices, timestamps, candles, or backtest results.
- Free/open-source dependencies where feasible; never commit credentials or secrets.

## Verification policy

- Record exact CI run IDs and test totals; never infer success from a queued run.
- Do not claim deployment until a live URL has been smoke-tested.
- No secrets in source control.
