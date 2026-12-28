"""
Optional real-connection smoke test for Exness/MT5.

DISABLED BY DEFAULT.

This test only runs when:
  STARKX_RUN_MT5_SMOKE=1

It performs DATA-ONLY checks (no order placement):
- connect / status / authorization
- symbol resolution (XAUUSD and Exness suffix variants)
- tick fetch (timestamp/price sanity, optional freshness)
- candle fetch (OHLCV shape/freshness as configured)

Run manually on a machine with MT5 terminal installed and logged in:
  STARKX_RUN_MT5_SMOKE=1 MT5_SYMBOL=XAUUSD python -m pytest -q tests/test_mt5_real_connection_smoke.py

Optional freshness guards (disabled unless set, in seconds):
  MT5_MAX_TICK_AGE_SECONDS=120 MT5_MAX_CANDLE_AGE_SECONDS=7200
"""

from __future__ import annotations

import os

import pandas as pd
import pytest

from config.settings import MT5Settings
from intelligence.mt5_client import MT5Client


RUN_SMOKE = os.getenv("STARKX_RUN_MT5_SMOKE", "").strip() == "1"


@pytest.mark.skipif(not RUN_SMOKE, reason="Real MT5 smoke test disabled by default (set STARKX_RUN_MT5_SMOKE=1)")
def test_real_mt5_connection_smoke_data_only():
    settings = MT5Settings.from_env()
    client = MT5Client(settings=settings)

    # Data-only client: no trading/order methods are exposed.
    assert not hasattr(client, "order_send")
    assert not hasattr(client, "order_open")

    if not client.is_available():
        pytest.skip("MetaTrader5 package/terminal not available on this platform")

    try:
        status = client.ensure_connection()
        assert status.connected is True, f"MT5 not connected: {status.last_error}"
        assert status.terminal_info_available is True
        if settings.login is not None:
            assert status.authorized is True, f"MT5 account not authorized: {status.last_error}"
        assert status.login_error is None, f"Explicit MT5 login failed: {status.login_error}"

        # Symbol resolution (handles Exness suffix variants like XAUUSDm, XAUUSD.a, GOLD).
        resolved = client.ensure_symbol(settings.symbol)
        assert isinstance(resolved, str) and resolved

        # Tick (actual market data only)
        tick = client.get_tick(resolved)
        assert tick["symbol"]
        assert tick["time"] is not None
        assert tick["bid"] is not None or tick["ask"] is not None or tick["last"] is not None
        ts = pd.Timestamp(tick["time"])
        assert ts.tz is not None
        if settings.max_tick_age_seconds:
            assert tick["age_seconds"] <= settings.max_tick_age_seconds

        # Candles (actual market data only)
        tf = settings.timeframes[0] if settings.timeframes else "H1"
        df = client.get_rates(resolved, timeframe=tf, bars=min(settings.bars, 100))
        assert isinstance(df, pd.DataFrame)
        assert len(df) > 0
        for col in ["open", "high", "low", "close", "volume"]:
            assert col in df.columns
        assert df.index.is_monotonic_increasing
        last_ts = df.index[-1]
        assert isinstance(last_ts, pd.Timestamp)
        # sanity: last candle should not be wildly in the future
        age_seconds = (pd.Timestamp.now(tz="UTC") - last_ts.tz_convert("UTC")).total_seconds()
        assert age_seconds > -300
        if settings.max_candle_age_seconds:
            assert age_seconds <= settings.max_candle_age_seconds

        # no order placement actions exist in this test
    finally:
        client.shutdown()
