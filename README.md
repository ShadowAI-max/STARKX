# shadow-ai-trader-

## MT5 live data readiness (data-only)

`intelligence.mt5_client.MT5Client` is a data-only MetaTrader5 adapter: it connects,
resolves broker symbols, and returns real ticks/candles. It does not place orders.

Environment variables (all optional):

| Variable | Purpose |
| --- | --- |
| `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER` | Exness account credentials |
| `MT5_PATH` | Path to `terminal64.exe` (if not auto-detected) |
| `MT5_TIMEOUT_MS`, `MT5_PORTABLE`, `MT5_MAX_RETRIES`, `MT5_RETRY_BACKOFF_SECONDS` | Connection behavior |
| `MT5_SYMBOL` | Requested symbol (default `XAUUSD`; resolves `XAUUSDm`, `XAUUSD.`, `XAUUSD.a`, `GOLD`, etc.) |
| `MT5_TIMEFRAMES`, `MT5_BARS` | Candle requests |
| `MT5_MAX_TICK_AGE_SECONDS`, `MT5_MAX_CANDLE_AGE_SECONDS` | Optional freshness limits (disabled by default) |

Run the full mocked test suite:

```bash
python -m pytest -q
```

Optional real-connection smoke test (disabled by default; requires the `MetaTrader5`
package and a running, authorized Exness MT5 terminal on a supported platform):

```bash
STARKX_RUN_MT5_SMOKE=1 MT5_SYMBOL=XAUUSD python -m pytest -q tests/test_mt5_real_connection_smoke.py
```
