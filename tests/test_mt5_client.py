import time as time_module

import numpy as np
import pandas as pd
import pytest

from config.settings import MT5Settings
from intelligence.mt5_client import MT5Client


class FakeTick:
    time = 1700000000
    bid = 2000.0
    ask = 2000.2
    last = 2000.1
    volume = 10


class FakeSymbolInfo:
    name = "XAUUSDm"
    visible = True


class FakeTerminalInfo:
    connected = True


class FakeAccountInfo:
    login = 12345
    server = "Exness-MT5Trial"


class FakeMT5:
    TIMEFRAME_M15 = 15
    TIMEFRAME_H1 = 16385
    TIMEFRAME_H4 = 16388
    TIMEFRAME_D1 = 16408

    def __init__(self):
        self.initialized = False
        self.shutdown_called = False
        self.selected = []
        self._rates = None
        self._tick = FakeTick()
        self._last_error = (1, "Success")

    def initialize(self, **kwargs):
        self.init_kwargs = kwargs
        self.initialized = True
        return True

    def login(self, *a, **k):
        return True

    def shutdown(self):
        self.shutdown_called = True
        self.initialized = False

    def terminal_info(self):
        return FakeTerminalInfo() if self.initialized else None

    def account_info(self):
        return FakeAccountInfo() if self.initialized else None

    def last_error(self):
        return self._last_error

    def symbol_info(self, symbol):
        if symbol in {"XAUUSD", "XAUUSDm"}:
            return FakeSymbolInfo()
        return None

    def symbols_get(self):
        return [FakeSymbolInfo()]

    def symbol_select(self, symbol, visible):
        self.selected.append((symbol, visible))
        return True

    def symbol_info_tick(self, symbol):
        return self._tick

    def copy_rates_from_pos(self, symbol, timeframe, start, count):
        if self._rates is not None:
            return self._rates
        # return list of dicts similar to MT5
        rows = []
        ts = 1700000000
        for i in range(count):
            rows.append({
                "time": ts + i * 3600,
                "open": 100 + i,
                "high": 101 + i,
                "low": 99 + i,
                "close": 100.5 + i,
                "tick_volume": 1000 + i,
                "spread": 2,
                "real_volume": 0,
            })
        return rows


class FailingMT5(FakeMT5):
    def initialize(self, **kwargs):
        self._last_error = (100, "init failed")
        return False


class NoRatesMT5(FakeMT5):
    def copy_rates_from_pos(self, symbol, timeframe, start, count):
        self._last_error = (2, "no rates")
        return None


class FakeSymbolInfoGold:
    name = "XAUUSDm"
    visible = False


class FakeMT5ExnessSuffix(FakeMT5):
    def symbol_info(self, symbol):
        # Only the broker-suffixed symbol exists
        if symbol == "XAUUSDm":
            return FakeSymbolInfoGold()
        return None

    def symbols_get(self):
        return [FakeSymbolInfoGold()]

    def symbol_info_tick(self, symbol):
        if symbol == "XAUUSDm":
            return self._tick
        return None

    def copy_rates_from_pos(self, symbol, timeframe, start, count):
        if symbol != "XAUUSDm":
            return None
        return super().copy_rates_from_pos(symbol, timeframe, start, count)


class FakeAuthFailMT5(FakeMT5):
    def __init__(self):
        super().__init__()
        self._authorized = False

    def login(self, *a, **k):
        self._last_error = (10004, "Authorization failed")
        return False

    def account_info(self):
        # Simulate terminal initialized but not authorized/logged in
        return None if not getattr(self, "_authorized", False) else super().account_info()


class FakeStaleTickMT5(FakeMT5):
    def symbol_info_tick(self, symbol):
        t = FakeTick()
        t.time = 1700000000  # very old
        return t


class TestMT5Client:
    def test_connect_success(self):
        client = MT5Client(settings=MT5Settings(), mt5=FakeMT5())
        status = client.connect()
        assert status.connected is True
        assert status.terminal_info_available is True
        assert status.init_ok is True

    def test_connect_failure(self):
        client = MT5Client(settings=MT5Settings(), mt5=FailingMT5())
        status = client.connect()
        assert status.connected is False
        assert "init failed" in (status.last_error or "").lower() or status.last_error

    def test_auth_failure_reports_actionable_error(self):
        settings = MT5Settings(login=123, password="pw", server="Exness-Real")
        client = MT5Client(settings=settings, mt5=FakeAuthFailMT5())
        status = client.connect()
        assert status.connected is False
        assert status.terminal_info_available is True
        assert status.authorized is False
        assert status.last_error is not None
        assert "authoriz" in status.last_error.lower() or "login" in status.last_error.lower()

    def test_get_tick_returns_actual_values(self):
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=FakeMT5())
        client.connect()
        tick = client.get_tick("XAUUSD")
        assert tick["symbol"] == "XAUUSDm" or tick["symbol"] == "XAUUSD"
        assert tick["bid"] == 2000.0
        assert tick["ask"] == 2000.2
        assert tick["source"] == "mt5"
        assert tick["spread"] == pytest.approx(0.2)
        assert "timestamp" in tick
        assert "age_seconds" in tick

    def test_symbol_resolution_exness_suffix(self):
        mt5 = FakeMT5ExnessSuffix()
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=mt5)
        client.connect()
        tick = client.get_tick("XAUUSD")
        assert tick["symbol"] == "XAUUSDm"
        df = client.get_rates("XAUUSD", timeframe="H1", bars=5)
        assert len(df) == 5

    def test_stale_tick_rejected_when_max_age_configured(self):
        settings = MT5Settings(symbol="XAUUSD", max_tick_age_seconds=60)
        client = MT5Client(settings=settings, mt5=FakeStaleTickMT5())
        client.connect()
        with pytest.raises(RuntimeError) as exc:
            client.get_tick("XAUUSD")
        assert "stale" in str(exc.value).lower()

    def test_get_rates_normalizes_dataframe(self):
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=FakeMT5())
        client.connect()
        df = client.get_rates("XAUUSD", timeframe="H1", bars=10)
        assert isinstance(df, pd.DataFrame)
        assert list(df.columns)[:5] == ["open", "high", "low", "close", "volume"]
        assert len(df) == 10
        assert str(df.index.tz) == "UTC"
        assert df.index.is_monotonic_increasing
        assert df.iloc[0]["close"] == 100.5

    def test_get_rates_multi_safe_partial_failure(self):
        mt5 = FakeMT5()
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=mt5)
        client.connect()

        def side_effect(symbol, timeframe, start, count):
            if timeframe == mt5.TIMEFRAME_H4:
                mt5._last_error = (2, "no rates")
                return None
            return FakeMT5().copy_rates_from_pos(symbol, timeframe, start, count)

        mt5.copy_rates_from_pos = side_effect
        res = client.get_rates_multi_safe("XAUUSD", ["H1", "H4"], bars=5)
        assert res["ok"] is True
        assert "H1" in res["data"]
        assert "H4" in res["errors"]

    def test_no_rates_raises(self):
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=NoRatesMT5())
        client.connect()
        with pytest.raises(RuntimeError):
            client.get_rates("XAUUSD", "H1", 5)

    def test_resolve_timeframe_invalid(self):
        client = MT5Client(settings=MT5Settings(), mt5=FakeMT5())
        client.connect()
        with pytest.raises(ValueError):
            client._resolve_timeframe("BAD")

    def test_require_connected_raises(self):
        client = MT5Client(settings=MT5Settings(), mt5=FakeMT5())
        # not connected
        with pytest.raises(RuntimeError):
            client.get_tick("XAUUSD")

    def test_stale_candles_rejected_when_max_age_configured(self):
        settings = MT5Settings(symbol="XAUUSD", max_candle_age_seconds=60)
        mt5 = FakeMT5()
        # old candle timestamps (same as default generator around 2023)
        client = MT5Client(settings=settings, mt5=mt5)
        client.connect()
        with pytest.raises(RuntimeError) as exc:
            client.get_rates("XAUUSD", "H1", 5)
        assert "stale" in str(exc.value).lower()

    def test_invalid_tick_timestamp_rejected(self):
        class BadTickMT5(FakeMT5):
            def symbol_info_tick(self, symbol):
                t = FakeTick()
                t.time = 0
                return t
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=BadTickMT5())
        client.connect()
        with pytest.raises(RuntimeError) as exc:
            client.get_tick("XAUUSD")
        assert "timestamp" in str(exc.value).lower()

    def test_missing_symbol_reports_candidates(self):
        class NoSymbolMT5(FakeMT5):
            def symbol_info(self, symbol):
                return None
            def symbols_get(self):
                class S: name = "EURUSDm"
                return [S()]
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=NoSymbolMT5())
        client.connect()
        with pytest.raises(RuntimeError) as exc:
            client.ensure_symbol("XAUUSD")
        msg = str(exc.value)
        assert "XAUUSD" in msg
        assert "candidates" in msg.lower()


class FakeSymbolInfoNamed:
    def __init__(self, name, visible=True):
        self.name = name
        self.visible = visible


class BrokerSymbolMT5(FakeMT5):
    """MT5 fake exposing a configurable broker symbol catalog."""

    def __init__(self, names, visible=True):
        super().__init__()
        self._names = list(names)
        self._visible = visible
        self.info_calls = []

    def symbol_info(self, symbol):
        self.info_calls.append(symbol)
        for name in self._names:
            if name == symbol:
                return FakeSymbolInfoNamed(name, self._visible)
        return None

    def symbols_get(self):
        return [FakeSymbolInfoNamed(name, self._visible) for name in self._names]

    def symbol_info_tick(self, symbol):
        return self._tick if symbol in self._names else None

    def copy_rates_from_pos(self, symbol, timeframe, start, count):
        if symbol not in self._names:
            return None
        return super().copy_rates_from_pos(symbol, timeframe, start, count)


class TestExnessSymbolDetection:
    @pytest.mark.parametrize("broker_symbol", [
        "XAUUSD", "XAUUSDm", "XAUUSD.", "XAUUSD.a", "XAUUSD.pro",
        "XAUUSDm.pro", "XAUUSD_m", "GOLD", "GOLDm",
    ])
    def test_xauusd_variants(self, broker_symbol):
        mt5 = BrokerSymbolMT5([broker_symbol])
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=mt5)
        client.connect()
        assert client.ensure_symbol("XAUUSD") == broker_symbol
        tick = client.get_tick("XAUUSD")
        assert tick["symbol"] == broker_symbol
        assert tick["bid"] == 2000.0

    @pytest.mark.parametrize("requested", ["XAUUSDm", "XAUUSD.a", "GOLD", "GOLDm"])
    def test_suffixed_or_alias_request_resolves_to_broker_symbol(self, requested):
        mt5 = BrokerSymbolMT5(["XAUUSDm"])
        client = MT5Client(settings=MT5Settings(), mt5=mt5)
        client.connect()
        assert client.ensure_symbol(requested) == "XAUUSDm"

    def test_unknown_broker_suffix_discovered_from_catalog(self):
        # Arbitrary separator-delimited suffix not present in hardcoded candidates.
        mt5 = BrokerSymbolMT5(["XAUUSD.xyz"])
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=mt5)
        client.connect()
        assert client.ensure_symbol("XAUUSD") == "XAUUSD.xyz"
        assert len(client.get_rates("XAUUSD", "H1", 5)) == 5

    def test_hidden_exness_symbol_is_selected(self):
        mt5 = FakeMT5ExnessSuffix()
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=mt5)
        client.connect()
        assert client.ensure_symbol("XAUUSD") == "XAUUSDm"
        assert ("XAUUSDm", True) in mt5.selected

    def test_different_instrument_not_matched(self):
        # EURUSDJPYm must never be mistaken for EURUSD.
        mt5 = BrokerSymbolMT5(["EURUSDJPYm", "XAUUSDm"])
        client = MT5Client(settings=MT5Settings(), mt5=mt5)
        client.connect()
        with pytest.raises(RuntimeError, match="Symbol not found"):
            client.ensure_symbol("EURUSD")

    def test_visible_symbol_preferred_over_hidden(self):
        # Neither name is in the hardcoded candidate list, so catalog scan decides.
        class MixedVisibilityMT5(BrokerSymbolMT5):
            def symbol_info(self, symbol):
                for name in self._names:
                    if symbol == name:
                        return FakeSymbolInfoNamed(name, visible=name == "XAUUSD.yyy")
                return None

        mt5 = MixedVisibilityMT5(["XAUUSD.zzz", "XAUUSD.yyy"])
        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=mt5)
        client.connect()
        assert client.ensure_symbol("XAUUSD") == "XAUUSD.yyy"


class TestTimestampAndFreshnessValidation:
    def test_millisecond_tick_timestamp_normalized(self):
        now_s = int(time_module.time())

        class MsTickMT5(FakeMT5):
            def symbol_info_tick(self, symbol):
                t = FakeTick()
                t.time = now_s * 1000 + 123
                return t

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD", max_tick_age_seconds=60), mt5=MsTickMT5())
        client.connect()
        tick = client.get_tick("XAUUSD")
        assert tick["timestamp"] == now_s
        assert tick["age_seconds"] < 60

    def test_time_msc_fallback_when_time_missing(self):
        now_ms = int(time_module.time() * 1000)

        class MscTick:
            time_msc = now_ms
            bid = 2000.0
            ask = 2000.2

        class MscTickMT5(FakeMT5):
            def symbol_info_tick(self, symbol):
                return MscTick()

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=MscTickMT5())
        client.connect()
        assert client.get_tick("XAUUSD")["bid"] == 2000.0

    @pytest.mark.parametrize("bad_time", [float("nan"), float("inf"), -1, 10**30])
    def test_non_finite_or_invalid_tick_timestamp_rejected(self, bad_time):
        class BadTimestampMT5(FakeMT5):
            def symbol_info_tick(self, symbol):
                t = FakeTick()
                t.time = bad_time
                return t

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=BadTimestampMT5())
        client.connect()
        with pytest.raises(RuntimeError, match="timestamp"):
            client.get_tick("XAUUSD")

    def test_future_tick_timestamp_rejected(self):
        class FutureTickMT5(FakeMT5):
            def symbol_info_tick(self, symbol):
                t = FakeTick()
                t.time = int(time_module.time()) + 3600
                return t

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=FutureTickMT5())
        client.connect()
        with pytest.raises(RuntimeError, match="future"):
            client.get_tick("XAUUSD")

    def test_non_finite_tick_price_rejected(self):
        class BadPriceMT5(FakeMT5):
            def symbol_info_tick(self, symbol):
                t = FakeTick()
                t.time = int(time_module.time())
                t.bid = float("nan")
                return t

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=BadPriceMT5())
        client.connect()
        with pytest.raises(RuntimeError, match="invalid bid"):
            client.get_tick("XAUUSD")

    def _fresh_rates(self, now_ts, count=5, unit_seconds=3600):
        return [
            {
                "time": now_ts - (count - 1 - i) * unit_seconds,
                "open": 100 + i,
                "high": 101 + i,
                "low": 99 + i,
                "close": 100.5 + i,
                "tick_volume": 1000 + i,
                "spread": 2,
                "real_volume": 0,
            }
            for i in range(count)
        ]

    def test_fresh_candles_pass_freshness_check(self):
        now_ts = int(time_module.time())
        rows = self._fresh_rates(now_ts, count=5)

        class FreshRatesMT5(FakeMT5):
            def copy_rates_from_pos(self, symbol, timeframe, start, count):
                return rows

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD", max_candle_age_seconds=600), mt5=FreshRatesMT5())
        client.connect()
        df = client.get_rates("XAUUSD", "H1", 5)
        assert len(df) == 5

    def test_millisecond_candle_timestamps_normalized(self):
        now_ms = int(time_module.time() * 1000)
        rows = self._fresh_rates(now_ms, count=3, unit_seconds=3600 * 1000)

        class MsRatesMT5(FakeMT5):
            def copy_rates_from_pos(self, symbol, timeframe, start, count):
                return rows

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD", max_candle_age_seconds=600), mt5=MsRatesMT5())
        client.connect()
        df = client.get_rates("XAUUSD", "H1", 3)
        assert len(df) == 3
        assert str(df.index.tz) == "UTC"

    def test_future_candle_timestamp_rejected(self):
        now_ts = int(time_module.time()) + 3600
        rows = self._fresh_rates(now_ts, count=3)

        class FutureRatesMT5(FakeMT5):
            def copy_rates_from_pos(self, symbol, timeframe, start, count):
                return rows

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=FutureRatesMT5())
        client.connect()
        with pytest.raises(RuntimeError, match="future"):
            client.get_rates("XAUUSD", "H1", 3)

    def test_invalid_ohlc_values_rejected(self):
        now_ts = int(time_module.time())
        rows = self._fresh_rates(now_ts, count=3)
        rows[0]["high"] = rows[0]["low"] - 1

        class BadOhlcMT5(FakeMT5):
            def copy_rates_from_pos(self, symbol, timeframe, start, count):
                return rows

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=BadOhlcMT5())
        client.connect()
        with pytest.raises(RuntimeError, match="invalid OHLC"):
            client.get_rates("XAUUSD", "H1", 3)

    def test_all_invalid_candle_rows_rejected(self):
        class EmptyValidRatesMT5(FakeMT5):
            def copy_rates_from_pos(self, symbol, timeframe, start, count):
                return [{"time": 1700000000, "open": np.nan, "high": np.nan, "low": np.nan, "close": np.nan}]

        client = MT5Client(settings=MT5Settings(symbol="XAUUSD"), mt5=EmptyValidRatesMT5())
        client.connect()
        with pytest.raises(RuntimeError, match="No valid candle rows"):
            client.get_rates("XAUUSD", "H1", 1)


class TestConnectionErrorReporting:
    def test_error_code_and_hints_reported_without_password_leak(self):
        class AuthCodeMT5(FakeMT5):
            def initialize(self, **kwargs):
                self._last_error = (10004, "Authorization failed")
                return False

        settings = MT5Settings(login=123, password="super-secret", server="Exness-Real")
        client = MT5Client(settings=settings, mt5=AuthCodeMT5())
        status = client.connect()
        assert status.connected is False
        assert status.error_code == 10004
        assert "authoriz" in status.last_error.lower()
        assert "MT5_LOGIN" in status.last_error
        assert status.last_error.count("Hints:") == 1
        assert "super-secret" not in status.last_error

    def test_terminal_not_connected_has_actionable_hint(self):
        class NoTerminalMT5(FakeMT5):
            def initialize(self, **kwargs):
                self.initialized = False
                self._last_error = (1, "Success")
                return True

            def terminal_info(self):
                return None

        client = MT5Client(settings=MT5Settings(), mt5=NoTerminalMT5())
        status = client.connect()
        assert status.connected is False
        assert status.terminal_info_available is False
        assert "terminal" in status.last_error.lower()
        assert "Hints:" in status.last_error

    def test_login_failure_detail_recorded_even_if_existing_session_authorized(self):
        class AlreadyAuthorizedLoginFailMT5(FakeMT5):
            def login(self, *a, **k):
                self._last_error = (10004, "Authorization failed")
                return False

        settings = MT5Settings(login=123, password="pw", server="Exness-Real")
        client = MT5Client(settings=settings, mt5=AlreadyAuthorizedLoginFailMT5())
        status = client.connect()
        assert status.connected is True
        assert status.authorized is True
        assert status.login_attempted is True
        assert status.login_ok is False
        assert status.login_error is not None
        assert "10004" in status.login_error
        assert "pw" not in status.login_error
