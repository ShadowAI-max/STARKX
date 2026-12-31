# STARKX Progress

Updated: 2026-12-31

## Repository and verified baseline

- Active repository: `ShadowAI-max/STARKX` (public).
- Current implementation branch: `feature/starkx-signal-dashboard`; draft PR #8 targets `main`. Main has not been modified by this feature branch.
- Latest verified GitHub Actions CI: run #85, Python 3.12, **304 passed, 1 skipped**; Python compileall and the full pytest suite succeeded.
- App: Python / Streamlit, with responsive layout rules for desktop and narrow phone widths. Real-device verification remains open.
- Independent Gold uses Yahoo Finance `GC=F` (COMEX gold futures) as a free proxy. It is not exact spot XAUUSD or verified real-time broker pricing.
- No public deployment URL or verified installable PWA exists yet.

## Completed signal and research work

- Dashboard now displays explainable BUY/SELL/WAIT analysis labels, signal strength, confluence score, evidence, conflicts, and risk/data warnings.
- Signal display safety validation suppresses directional labels and price levels when the report is stale or unavailable; invalid/non-finite or misordered levels are not shown.
- Hypothetical trade-plan references include entry, stop-loss, and two take-profit levels. A nearby supportive FVG or unmitigated order-block zone within two ATRs can supply a retest-entry reference; otherwise the latest observed close is used.
- Added Smart Money Concepts observations: three-candle bullish/bearish FVGs, partial-fill/fill/inversion states, inverse FVGs, displacement-based order-block candidates, rolling-range premium/discount/equilibrium, and liquidity-sweep context.
- SMC observations make small explainable confluence-score adjustments; they do not independently create or reverse a live BUY/SELL label.
- Added an optional historical simulation panel with baseline and experimental SMC conflict-filter modes. Signals are generated from history through each bar, entries/exits use next-bar simulation rules, and spread/commission/slippage are assumptions rather than verified broker costs.
- The SMC backtest filter is off by default; its experimental mode can withhold a BUY in premium, a SELL in discount, or a signal contradicted by the latest inverse FVG.
- No broker order execution or automated real-money trading is implemented. The existing freshness gate remains strict.
- Latest CI run #85: **304 passed, 1 skipped**. Earlier CI runs also validated the dashboard and SMC additions.

## Data limitations

- The independent feed is **GC=F COMEX gold futures, not broker spot XAUUSD**. Quotes may differ from a spot broker feed and may be delayed, incomplete, rate-limited, or unavailable.
- Volume Profile is estimated from candle OHLCV ranges; it is not tick-level exchange volume or order-book data.
- FVG, iFVG, order-block, accumulation/distribution, and liquidity-sweep classifications are deterministic heuristics. They do not prove institutional orders or deliberate manipulation.
- Historical performance is simulated on the selected sample and depends on assumptions for costs, fills, and market data quality.

## Remaining work

1. Complete strategy research with chronological train/test separation, walk-forward checks, regime splits, and cost sensitivity. Do not optimize only for one historical period.
2. Run a longer forward simulation and review the actual signal frequency, missed setups, false positives, drawdowns, and data interruptions.
3. Investigate a properly licensed, documented direct spot XAUUSD data source. Never relabel futures/CFD data as spot.
4. Validate mobile layout on an actual phone/browser viewport; source CSS tests are not a substitute for device testing.
5. Evaluate free deployment options and verify a live URL only after authorized deployment and smoke tests.
6. Evaluate PWA installability separately; Streamlit's responsive browser UI alone does not establish a full installable PWA.
7. Audit ADX, support/resistance, market structure, multi-timeframe calculations, and the relationship between confluence scores and observed outcomes.

## Fixed scope and safety

- Educational market observations only. Directional labels and hypothetical entry/SL/TP references are not personalized instructions or guarantees.
- No broker order placement or automated real-money execution. Any future broker data adapter must remain read-only unless a separate, explicitly approved project phase changes scope.
- Never fabricate missing prices, timestamps, candles, or backtest results.
- Keep costs explicitly labeled as assumptions unless verified from a specific broker/venue.
- Free/open-source dependencies where feasible; never commit credentials or secrets.

## Verification policy

- Record exact CI run IDs and test totals; never infer success from a queued run.
- Do not claim deployment until a live URL has been smoke-tested.
- Do not claim strategy profitability from a backtest alone.
- No secrets in source control.
