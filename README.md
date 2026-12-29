# STARKX — Gold Market Analyst

STARKX is a research dashboard for inspecting gold-market data, technical indicators, market structure, and multi-timeframe context.

## Current scope

- **Implemented market:** Gold only.
- **Independent data mode:** Yahoo Finance public chart endpoint using `GC=F` (COMEX gold futures) as a free proxy.
- **Legacy mode:** Local MetaTrader 5 data adapter for environments that already have a supported MT5 terminal.
- **Analysis:** OHLC validation, technical indicators, market structure, support/resistance observations, multi-timeframe summaries, data-quality checks, and historical charting.
- **Chart-only intervals:** M5 and M10 are available for visual inspection in Independent Gold mode. M10 is aggregated from pairs of completed M5 candles; incomplete pairs are omitted. These intervals are not inputs to the multi-timeframe analyst.
- **Execution:** Disabled. STARKX does not place orders.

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

Supported independent analysis timeframes: `M15`, `H1`, `H4`, and `D1`. Chart-only intervals: `M5` and `M10` (visualization only; not included in analysis).

MT5 configuration variables are optional and documented in `config/settings.py`. Never commit credentials or passwords to the repository. Use environment secrets in the runtime environment.

## Tests and continuous integration

Run the full mocked test suite:

```bash
python -m pytest -q tests
```

GitHub Actions runs the test suite and Python compilation checks on pushes to `main` and pull requests targeting `main`. The archive-import workflow is separate and is only for the initial source import.

## Safety and limitations

STARKX is an educational/research project, not a broker, exchange, investment service, or source of personalized financial advice. Market data and technical indicators cannot guarantee future outcomes. No order execution is implemented. Do not place credentials, account identifiers, or other secrets in source files or issue comments.
