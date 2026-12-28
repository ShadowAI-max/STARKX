# STARKX Progress

Updated: 2026-12-29

## Repository and verified baseline

- Active connected repository: `ShadowAI-max/STARKX`, branch `main`.
- This is the connected GitHub repository. The local Codespaces path named in an older handoff (`/workspaces/shadow-ai-trader-`) is not directly mounted in this session.
- Previous verified CI baseline: Python 3.12, **246 passed, 1 skipped** (run #8).
- App: Python / Streamlit; gold-only analysis; Yahoo Finance `GC=F` futures proxy, not broker spot XAUUSD.
- Order execution must remain disabled.

## Completed in this session

1. Read the existing dashboard, report-normalization helpers, independent data client, analyst, settings, tests, and CI workflow before editing.
2. Fixed a data-quality edge case: candles more than 60 seconds in the future are now rejected instead of being clamped to age zero and potentially labeled fresh.
3. Added a regression test for materially future-dated candles.
4. GitHub Actions started automatically for both commits; latest run is #10 and was queued at last check. Do not count this change as verified until the run finishes successfully.

## Current status

- Step 1 — data reliability: **in progress**. Future timestamp validation added. Still requires full review of closed-candle handling, per-timeframe freshness, stale report propagation, retry behavior, and source diagnostics.
- Step 2 — educational indicators and market context: existing code already includes EMA, RSI, MACD, Bollinger Bands, ATR, support/resistance, market structure, and multi-timeframe analysis. Audit ADX, session context, and whether indicator inputs use completed candles before adding duplicates.
- Step 3 — personalized BUY/SELL calls, entry/SL/TP instructions: **not in scope**. Keep output educational and non-actionable.
- Step 4 — lot sizing and trading-risk instructions: **not in scope**. Keep execution disabled.
- Step 5 — non-actionable research journal, transparent historical evaluation, and backtesting: audit existing backtester before extending; disclose spread/slippage assumptions and out-of-sample limitations.
- Step 6 — mobile layout, PWA/installability, login, alerts, and deployment: not yet complete. Streamlit's mobile browser experience is not itself a complete installable PWA; assess a small free wrapper/front-end only after data reliability is complete.

## Verification policy

- Record exact CI run IDs and test totals; never infer test success from a queued run.
- Do not claim deployment until a public app URL is live and tested.
- No secrets in source control.
