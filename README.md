# STARKX — Gold Market Analyst

STARKX is a research dashboard for inspecting gold-market data, technical indicators, market structure, and multi-timeframe context.

## Current scope

- **Implemented market:** Gold only.
- **Independent data mode:** Yahoo Finance public chart endpoint using `GC=F` (COMEX gold futures) as a free proxy.
- **Legacy mode:** Local MetaTrader 5 data adapter for environments that already have a supported MT5 terminal.
- **Analysis and signal labels:** OHLC validation, technical indicators, market structure, support/resistance observations, multi-timeframe summaries, data-quality checks, and explainable BUY/SELL/WAIT research signals.
- **Hypothetical trade plans:** Entry references use a nearby supportive FVG or unmitigated order-block retest zone when available within two ATRs; otherwise they fall back to the latest observed close. SL/TP references use ATR and observed support/resistance. These are not executable orders or personalized instructions.
- **Smart Money Concepts (heuristic):** Three-candle FVG/inverse-FVG observations, displacement-based order-block candidates, rolling-range premium/discount location, liquidity-sweep observations, and estimated candle-based Volume Profile. These are descriptive heuristics, not proof of institutional activity.
- **Optional analysis intervals:** M5 and M10 can be added to the Independent Gold timeframe list. M5 uses Yahoo's 5-minute candles; M10 is aggregated only from pairs of completed M5 candles, and incomplete pairs are omitted. They are not enabled by default to limit requests to the unofficial free provider.
- **Separate chart views:** M5 and M10 remain available as chart-only visual requests, independent of the analysis timeframe selection.
- **Historical simulation:** Optional dashboard panel with baseline signals and an experimental SMC conflict filter. Entries are simulated on the next bar open with user-configured-in-code spread, commission and slippage assumptions; results are hypothetical. Multi-timeframe historical consensus only includes candles whose full duration has elapsed by the primary candle close, treating source timestamps as candle-open times.
- **Chronological validation:** Final contiguous out-of-sample holdout plus expanding-window walk-forward folds, with configurable embargo bars, disjoint test windows, causal prefix replay, boundary-crossing trade exclusions, test-only metrics, and small-sample warnings. This replays the fixed rule engine; it does not train or tune a model. Validation is exposed in the dashboard and `intelligence/validation.py`.
- **Execution:** Disabled. STARKX does not connect to a broker for order placement or place orders.

## Important data limitations

The independent feed is **GC=F futures data, not broker spot XAUUSD**. Quotes can differ from a broker's spot feed and may be delayed, incomplete, rate-limited, or unavailable. The Yahoo Finance chart endpoint is an unofficial public interface and may change. STARKX must show unavailable or stale states rather than inventing prices.

The Legacy MT5 adapter is intended for a local environment with a compatible MT5 terminal. It is not the cloud deployment path.

## Run locally

Python 3.12 is the tested runtime.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
streamlit run app/main.py
```

On Windows, activate the environment with `.venv\\Scripts\\activate`.

The dashboard opens in a browser at the local Streamlit address printed in the terminal. In the sidebar, select **Independent Gold** to use the free public feed. Click **Run analysis / Refresh now** to request a fresh analysis. Auto-refresh is optional and off by default.

## Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for the Streamlit Community Cloud setup, private-repository permissions, Python 3.12 configuration, and post-deploy smoke checks. Deployment still requires an authorized account holder to complete the external GitHub/Streamlit authorization and verify the generated live URL.

## Configuration

Optional environment variables for the independent feed:

| Variable | Purpose | Default |
| --- | --- | --- |
| `INDEPENDENT_GOLD_SYMBOL` | Yahoo Finance source symbol | `GC=F` |
| `INDEPENDENT_GOLD_DISPLAY_SYMBOL` | Dashboard display label | `XAUUSD` |
| `INDEPENDENT_GOLD_TIMEFRAMES` | Comma-separated supported timeframes | `M15,H1,H4,D1` |
| `INDEPENDENT_GOLD_BARS` | Requested bars per timeframe | `300` |
| `INDEPENDENT_GOLD_TIMEOUT_SECONDS` | Request timeout | `15` |
| `INDEPENDENT_GOLD_MAX_RETRIES` | Retry count | `2` |
| `INDEPENDENT_GOLD_POLL_SECONDS` | Refresh interval default | `30` |

Supported independent analysis timeframes: `M5`, `M10`, `M15`, `H1`, `H4`, and `D1`. M5/M10 are optional and excluded from the default request list to reduce free-provider traffic.

MT5 configuration variables are optional and documented in `config/settings.py`. Never commit credentials or passwords to the repository. Use environment secrets in the runtime environment.

## Tests and continuous integration

Run the full mocked test suite:

```bash
python -m pytest -q tests
```

GitHub Actions runs the test suite and Python compilation checks on pushes to `main` and pull requests targeting `main`. The archive-import workflow is separate and is only for the initial source import.

## Safety and limitations

STARKX is an educational/research project, not a broker, exchange, investment service, or source of personalized financial advice. Directional signal labels, confluence scores, and hypothetical entry/SL/TP references are heuristic observations, not win probabilities or guarantees. Historical simulation does not establish future performance. No broker order execution is implemented. Do not place credentials, account identifiers, or other secrets in source files or issue comments.
