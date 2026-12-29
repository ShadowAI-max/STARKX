import json
from datetime import datetime, timezone
import urllib.error
import urllib.request

import pandas as pd
import pytest

from intelligence.independent_gold_data import (
    IndependentGoldDataClient,
    IndependentGoldDataSettings,
    IndependentDataError,
    RateLimitDataError,
    TemporaryDataError,
)


def _payload(ts, closes, symbol="GC=F"):
    # build minimal yahoo chart payload
    n = len(ts)
    opens = [c - 1 for c in closes]
    highs = [c + 2 for c in closes]
    lows = [c - 2 for c in closes]
    vols = [100 for _ in closes]
    return {
        "chart": {
            "result": [
                {
                    "meta": {
                        "symbol": symbol,
                        "currency": "USD",
                        "exchangeName": "CMX",
                        "instrumentType": "FUTURE",
                        "regularMarketPrice": closes[-1],
                        "regularMarketTime": ts[-1],
                    },
                    "timestamp": ts,
                    "indicators": {
                        "quote": [
                            {"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}
                        ]
                    },
                }
            ],
            "error": None,
        }
    }


class FakeClient(IndependentGoldDataClient):
    def __init__(self, payload, **kwargs):
        super().__init__(settings=IndependentGoldDataSettings(max_retries=0, **kwargs))
        self._payload = payload
        self.calls = []

    def _fetch_json(self, url):
        self.calls.append(url)
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class TestIndependentGoldDataClient:
    def test_get_rates_parses_valid_payload(self):
        now = int(datetime.now(timezone.utc).timestamp())
        ts = list(range(now - 3600 * 79, now + 1, 3600))
        closes = [2000 + i * 0.5 for i in range(len(ts))]
        client = FakeClient(_payload(ts, closes), symbol="GC=F", display_symbol="XAUUSD")
        res = client.get_rates(timeframe="H1", bars=80)
        df = res["df"]
        meta = res["metadata"]

        assert isinstance(df, pd.DataFrame)
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert len(df) == 79
        assert df.index.tz is not None
        assert meta["status"] == "OK"
        assert meta["data_quality_status"] == "FRESH"
        assert meta["source_symbol"] == "GC=F"
        assert meta["display_symbol"] == "XAUUSD"
        assert meta["timeframe"] == "H1"
        assert meta["is_live_source"] is False
        assert "limitations" in meta
        assert meta["bars_received"] == 79

    def test_get_rates_excludes_current_unfinished_candle(self, monkeypatch):
        from intelligence import independent_gold_data

        fixed_now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        now = int(fixed_now.timestamp())
        monkeypatch.setattr(independent_gold_data, "_utc_now", lambda: fixed_now)
        ts = list(range(now - 3600 * 60, now + 1, 3600))
        closes = [2000 + i for i in range(len(ts))]
        client = FakeClient(_payload(ts, closes))

        result = client.get_rates(timeframe="H1", bars=60)

        assert len(result["df"]) == 60
        assert result["df"].index[-1].to_pydatetime() == datetime.fromtimestamp(
            now - 3600, tz=timezone.utc
        )
        assert result["metadata"]["bars_received"] == 60

    def test_skips_malformed_timestamps_without_discarding_valid_candles(self):
        now = int(datetime.now(timezone.utc).timestamp())
        timestamps = [now - 3 * 3600, "not-a-timestamp", now - 3600]
        payload = _payload(timestamps, [2000.0, 2001.0, 2002.0])

        client = FakeClient(payload)
        df = client._parse_chart_payload(payload, "H1")

        assert len(df) == 2
        assert df["close"].tolist() == [2000.0, 2002.0]
        assert df.index.is_monotonic_increasing
        assert df.index.tz is not None

    def test_skips_missing_ohlc_rows_without_fabrication(self):
        now = int(datetime.now(timezone.utc).timestamp())
        ts = list(range(now - 3600 * 70, now, 3600))[:70]
        closes = [2000 + i for i in range(len(ts))]
        payload = _payload(ts, closes)
        # inject missing close and invalid high<low
        payload["chart"]["result"][0]["indicators"]["quote"][0]["close"][10] = None
        payload["chart"]["result"][0]["indicators"]["quote"][0]["high"][11] = 1
        payload["chart"]["result"][0]["indicators"]["quote"][0]["low"][11] = 5
        client = FakeClient(payload)
        df = client.get_rates(timeframe="H1", bars=70)["df"]
        # two bad rows removed
        assert len(df) == 68
        assert df["close"].isna().sum() == 0

    def test_stale_data_is_flagged(self):
        old = int(datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp())
        ts = list(range(old, old + 3600 * 70, 3600))
        closes = [1500 + i for i in range(len(ts))]
        client = FakeClient(_payload(ts, closes))
        meta = client.get_rates(timeframe="H1", bars=70)["metadata"]
        assert meta["is_stale"] is True
        assert meta["age_seconds"] > meta["max_age_seconds"]
        assert meta["status"] == "OK"
        assert meta["data_quality_status"] == "STALE"

    def test_materially_future_dated_candles_are_rejected(self):
        future = int(datetime.now(timezone.utc).timestamp()) + 3600
        ts = list(range(future - 3600 * 69, future + 1, 3600))
        closes = [2000 + i for i in range(len(ts))]
        client = FakeClient(_payload(ts, closes))
        with pytest.raises(IndependentDataError, match="Future candle timestamp"):
            client.get_rates(timeframe="H1", bars=70)
    def test_parser_sorts_out_of_order_candles_and_keeps_last_duplicate(self):
        now = int(datetime.now(timezone.utc).timestamp())
        timestamps = [now - 7200, now - 3600, now - 7200, now]
        payload = _payload(timestamps, [2000.0, 2001.0, 2002.0, 2003.0])

        client = FakeClient(payload)
        df = client._parse_chart_payload(payload, "H1")

        assert df.index.is_monotonic_increasing
        assert df.index.is_unique
        assert len(df) == 3
        # The provider's last occurrence for a duplicate timestamp is retained.
        assert float(df.loc[pd.Timestamp(now - 7200, unit="s", tz="UTC"), "close"]) == 2002.0

    def test_candle_closing_exactly_now_is_included_but_partial_candle_is_excluded(self, monkeypatch):
        from intelligence import independent_gold_data

        fixed_now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        now = int(fixed_now.timestamp())
        monkeypatch.setattr(independent_gold_data, "_utc_now", lambda: fixed_now)

        # Sixty completed H1 candles, including one ending exactly at now,
        # plus a newer provider row that is still forming.
        timestamps = list(range(now - 60 * 3600, now, 3600)) + [now - 1]
        closes = [2000.0 + i for i in range(len(timestamps))]
        client = FakeClient(_payload(timestamps, closes))

        result = client.get_rates(timeframe="H1", bars=60)

        assert len(result["df"]) == 60
        assert result["df"].index[-1] == pd.Timestamp(now - 3600, unit="s", tz="UTC")
        assert pd.Timestamp(now - 1, unit="s", tz="UTC") not in result["df"].index

    @pytest.mark.parametrize(("timeframe", "interval_seconds"), [("M15", 15 * 60), ("H4", 4 * 60 * 60)])
    def test_m15_and_h4_exclude_unfinished_candles(self, monkeypatch, timeframe, interval_seconds):
        from intelligence import independent_gold_data

        fixed_now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        now = int(fixed_now.timestamp())
        monkeypatch.setattr(independent_gold_data, "_utc_now", lambda: fixed_now)

        # Supply 60 fully closed intervals and one newer, still-forming candle.
        timestamps = list(range(now - interval_seconds * 60, now, interval_seconds)) + [now - 1]
        closes = [2000.0 + i for i in range(len(timestamps))]
        client = FakeClient(_payload(timestamps, closes))

        result = client.get_rates(timeframe=timeframe, bars=60)

        assert len(result["df"]) == 60
        assert result["df"].index[-1] == pd.Timestamp(
            now - interval_seconds, unit="s", tz="UTC"
        )
        assert pd.Timestamp(now - 1, unit="s", tz="UTC") not in result["df"].index

    def test_unsupported_timeframe_raises(self):
        client = FakeClient(_payload([1, 2], [1, 2]))
        with pytest.raises(IndependentDataError, match="Unsupported timeframe"):
            client.get_rates(timeframe="M1")

    def test_get_rates_m5_is_available_as_optional_analysis_input(self, monkeypatch):
        from intelligence import independent_gold_data

        fixed_now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        now = int(fixed_now.timestamp())
        monkeypatch.setattr(independent_gold_data, "_utc_now", lambda: fixed_now)
        timestamps = list(range(now - 5 * 60 * 80, now + 1, 5 * 60))
        closes = [2000.0 + i for i in range(len(timestamps))]
        client = FakeClient(_payload(timestamps, closes))

        result = client.get_rates(timeframe="M5", bars=70)

        assert len(result["df"]) == 70
        assert result["df"].index[-1] == pd.Timestamp(now - 5 * 60, unit="s", tz="UTC")
        assert result["metadata"]["timeframe"] == "M5"
        assert result["metadata"]["chart_only"] is False
        assert result["metadata"]["analysis_eligible"] is True
        assert result["metadata"]["source_interval"] == "5m"
        assert result["metadata"]["is_live_source"] is False
        assert result["metadata"]["data_quality_status"] == "FRESH"
        assert "interval=5m" in client.calls[0]

    def test_get_rates_m10_uses_only_complete_completed_m5_pairs(self, monkeypatch):
        from intelligence import independent_gold_data

        fixed_now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        now = int(fixed_now.timestamp())
        monkeypatch.setattr(independent_gold_data, "_utc_now", lambda: fixed_now)
        timestamps = list(range(now - 5 * 60 * 140, now + 1, 5 * 60))
        closes = [2000.0 + i for i in range(len(timestamps))]
        payload = _payload(timestamps, closes)

        # Remove one member of the 11:40/11:45 UTC pair.
        missing_index = timestamps.index(now - 15 * 60)
        quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
        for key in ("open", "high", "low", "close", "volume"):
            quote[key][missing_index] = None

        client = FakeClient(payload)
        result = client.get_rates(timeframe="M10", bars=60)
        df = result["df"]

        assert len(df) == 60
        assert result["metadata"]["timeframe"] == "M10"
        assert result["metadata"]["chart_only"] is False
        assert result["metadata"]["analysis_eligible"] is True
        assert result["metadata"]["source_interval"] == "5m"
        assert pd.Timestamp(now - 20 * 60, unit="s", tz="UTC") not in df.index
        assert df.index[-1] == pd.Timestamp(now - 10 * 60, unit="s", tz="UTC")

    def test_chart_only_m5_excludes_unfinished_candle(self, monkeypatch):
        from intelligence import independent_gold_data

        fixed_now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        now = int(fixed_now.timestamp())
        monkeypatch.setattr(independent_gold_data, "_utc_now", lambda: fixed_now)
        timestamps = list(range(now - 30 * 60, now + 1, 5 * 60))
        closes = [2000.0 + i for i in range(len(timestamps))]
        client = FakeClient(_payload(timestamps, closes))

        result = client.get_chart_rates(timeframe="M5", bars=100)

        assert result["metadata"]["chart_only"] is True
        assert result["metadata"]["timeframe"] == "M5"
        assert result["metadata"]["source_interval"] == "5m"
        assert result["df"].index[-1] == pd.Timestamp(now - 5 * 60, unit="s", tz="UTC")
        assert pd.Timestamp(now, unit="s", tz="UTC") not in result["df"].index

    def test_chart_only_m10_aggregates_only_complete_m5_pairs(self, monkeypatch):
        from intelligence import independent_gold_data

        fixed_now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        now = int(fixed_now.timestamp())
        monkeypatch.setattr(independent_gold_data, "_utc_now", lambda: fixed_now)
        timestamps = list(range(now - 30 * 60, now + 1, 5 * 60))
        closes = [2000.0 + i for i in range(len(timestamps))]
        payload = _payload(timestamps, closes)
        # Remove the 11:45 source candle so that its 10-minute pair is incomplete.
        missing_index = timestamps.index(now - 15 * 60)
        quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
        for key in ("open", "high", "low", "close", "volume"):
            quote[key][missing_index] = None
        client = FakeClient(payload)

        result = client.get_chart_rates(timeframe="M10", bars=100)
        df = result["df"]

        assert result["metadata"]["chart_only"] is True
        assert result["metadata"]["timeframe"] == "M10"
        assert result["metadata"]["source_interval"] == "5m"
        assert len(df) == 2
        assert pd.Timestamp(now - 10 * 60, unit="s", tz="UTC") in df.index
        assert pd.Timestamp(now - 20 * 60, unit="s", tz="UTC") not in df.index
        first = df.loc[pd.Timestamp(now - 30 * 60, unit="s", tz="UTC")]
        assert first["open"] == 1999.0
        assert first["close"] == 2001.0

    def test_chart_only_timeframe_rejects_other_intervals(self):
        client = FakeClient(_payload([1, 2], [1, 2]))
        with pytest.raises(IndependentDataError, match="M5 or M10"):
            client.get_chart_rates(timeframe="H1")


    def test_no_valid_candles_raises(self):
        now = int(datetime.now(timezone.utc).timestamp())
        ts = [now - 3600, now]
        payload = _payload(ts, [2000.0, 2001.0])
        payload["chart"]["result"][0]["indicators"]["quote"][0]["close"] = [None, None]
        client = FakeClient(payload)
        with pytest.raises(IndependentDataError):
            client.get_rates(timeframe="H1", bars=60)

    def test_latest_price_uses_last_close_only(self):
        now = int(datetime.now(timezone.utc).timestamp())
        ts = list(range(now - 3600 * 80, now - 3600 * 80 + 3600 * 80, 3600))
        closes = [3000 + i for i in range(len(ts))]
        client = FakeClient(_payload(ts, closes), display_symbol="XAUUSD")
        lp = client.get_latest_price(timeframe="H1")
        assert lp["price"] == float(closes[-1])
        assert lp["price_basis"] == "last_candle_close"
        assert lp["is_live_source"] is False
        assert lp["symbol"] == "XAUUSD"

    def test_source_error_raises(self):
        payload = {"chart": {"result": None, "error": {"code": "Bad", "description": "fail"}}}
        client = FakeClient(payload)
        with pytest.raises(IndependentDataError) as e:
            client.get_rates(timeframe="H1")
        assert "fail" in str(e.value).lower() or "bad" in str(e.value).lower()

    def test_status_reports_error_without_crash(self):
        client = FakeClient(RuntimeError("network down"))
        status = client.get_status()
        assert status["ok"] is False
        assert "network down" in status["error"]

    def test_multi_timeframe_partial_failure(self):
        now = int(datetime.now(timezone.utc).timestamp())
        ts = list(range(now - 3600 * 120, now - 3600 * 120 + 3600 * 90, 3600))
        closes = [2000 + i for i in range(len(ts))]
        good = _payload(ts, closes)

        class Partial(FakeClient):
            def get_rates(self, symbol=None, timeframe="H1", bars=None):
                if timeframe == "H4":
                    raise IndependentDataError("h4 down")
                return super().get_rates(symbol=symbol, timeframe=timeframe, bars=bars)

        client = Partial(good)
        res = client.get_rates_multi(timeframes=["H1", "H4"], bars=90)
        assert res["ok"] is True
        assert "H1" in res["data"]
        assert "H4" in res["errors"]


class FakeHttpError(urllib.error.HTTPError):
    def __init__(self, code, body=b""):
        super().__init__(url="http://x", code=code, msg="err", hdrs=None, fp=None)
        self._body = body
    def read(self):
        return self._body


def test_http_429_maps_to_rate_limit_error(monkeypatch):
    client = IndependentGoldDataClient(IndependentGoldDataSettings(max_retries=0))

    def raise_429(*args, **kwargs):
        raise FakeHttpError(429, b"Too Many Requests")

    monkeypatch.setattr(urllib.request, "urlopen", raise_429)
    with pytest.raises(RateLimitDataError):
        client.get_rates(timeframe="H1", bars=60)


def test_http_429_is_not_retried_even_when_retries_are_configured(monkeypatch):
    client = IndependentGoldDataClient(
        IndependentGoldDataSettings(max_retries=3, retry_backoff_seconds=0)
    )
    calls = []

    def raise_429(*args, **kwargs):
        calls.append(1)
        raise FakeHttpError(429, b"Too Many Requests")

    monkeypatch.setattr(urllib.request, "urlopen", raise_429)
    with pytest.raises(RateLimitDataError):
        client.get_rates(timeframe="H1", bars=60)

    assert len(calls) == 1


def test_http_503_maps_to_temporary_error(monkeypatch):
    client = IndependentGoldDataClient(IndependentGoldDataSettings(max_retries=0))

    def raise_503(*args, **kwargs):
        raise FakeHttpError(503, b"Service Unavailable")

    monkeypatch.setattr(urllib.request, "urlopen", raise_503)
    with pytest.raises(TemporaryDataError):
        client.get_rates(timeframe="H1", bars=60)


def test_rejects_candles_with_inconsistent_ohlc():
    now = int(datetime.now(timezone.utc).timestamp())
    ts = [now - 7200, now - 3600, now]
    payload = _payload(ts, [2000.0, 2001.0, 2002.0])

    quote = payload["chart"]["result"][0]["indicators"]["quote"][0]

    # Candle 2: high is below its open.
    quote["high"][1] = quote["open"][1] - 0.5

    # Candle 3: low is above its close.
    quote["low"][2] = quote["close"][2] + 0.5

    client = FakeClient(payload)
    df = client._parse_chart_payload(payload, "H1")

    assert len(df) == 1
    assert float(df.iloc[0]["close"]) == 2000.0


def test_null_volume_array_is_treated_as_missing_not_crashing():
    now = int(datetime.now(timezone.utc).timestamp())
    timestamps = [now - 7200, now - 3600, now]
    payload = _payload(timestamps, [2000.0, 2001.0, 2002.0])
    payload["chart"]["result"][0]["indicators"]["quote"][0]["volume"] = None

    client = FakeClient(payload)
    df = client._parse_chart_payload(payload, "H1")

    assert len(df) == 3
    assert df["volume"].isna().all()


def test_missing_ohlc_array_returns_clear_data_error():
    now = int(datetime.now(timezone.utc).timestamp())
    payload = _payload([now - 3600, now], [2000.0, 2001.0])
    payload["chart"]["result"][0]["indicators"]["quote"][0]["high"] = None

    client = FakeClient(payload)
    with pytest.raises(IndependentDataError, match="OHLC arrays"):
        client._parse_chart_payload(payload, "H1")


def test_missing_volume_is_not_fabricated_as_zero():
    now = int(datetime.now(timezone.utc).timestamp())
    ts = [now - 7200, now - 3600, now]
    payload = _payload(ts, [2000.0, 2001.0, 2002.0])

    quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
    quote["volume"][1] = None

    client = FakeClient(payload)
    df = client._parse_chart_payload(payload, "H1")

    assert pd.isna(df.iloc[1]["volume"])


def test_negative_volume_is_rejected():
    now = int(datetime.now(timezone.utc).timestamp())
    ts = [now - 7200, now - 3600, now]
    payload = _payload(ts, [2000.0, 2001.0, 2002.0])

    quote = payload["chart"]["result"][0]["indicators"]["quote"][0]
    quote["volume"][1] = -100

    client = FakeClient(payload)
    df = client._parse_chart_payload(payload, "H1")

    assert len(df) == 2
    assert (df["volume"].dropna() >= 0).all()



class _FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


def test_http_503_retries_with_bounded_linear_backoff(monkeypatch):
    payload = {"chart": {"result": [{"ok": True}], "error": None}}
    body = json.dumps(payload).encode("utf-8")
    client = IndependentGoldDataClient(
        IndependentGoldDataSettings(max_retries=2, retry_backoff_seconds=0.25)
    )
    calls = []
    sleeps = []

    def flaky_urlopen(*args, **kwargs):
        calls.append(1)
        if len(calls) < 3:
            raise FakeHttpError(503, b"Service Unavailable")
        return _FakeResponse(body)

    monkeypatch.setattr(urllib.request, "urlopen", flaky_urlopen)
    monkeypatch.setattr("intelligence.independent_gold_data.time.sleep", sleeps.append)

    result = client._fetch_json("https://example.invalid/chart")

    assert result == payload
    assert len(calls) == 3
    assert sleeps == [0.25, 0.5]


def test_http_503_retry_exhaustion_stops_at_configured_attempt_limit(monkeypatch):
    client = IndependentGoldDataClient(
        IndependentGoldDataSettings(max_retries=2, retry_backoff_seconds=0)
    )
    calls = []

    def always_unavailable(*args, **kwargs):
        calls.append(1)
        raise FakeHttpError(503, b"Service Unavailable")

    monkeypatch.setattr(urllib.request, "urlopen", always_unavailable)
    monkeypatch.setattr("intelligence.independent_gold_data.time.sleep", lambda _: None)

    with pytest.raises(TemporaryDataError, match="temporarily unavailable"):
        client._fetch_json("https://example.invalid/chart")

    assert len(calls) == 3


def test_network_error_retries_once_then_succeeds(monkeypatch):
    payload = {"chart": {"result": [{"ok": True}], "error": None}}
    body = json.dumps(payload).encode("utf-8")
    client = IndependentGoldDataClient(
        IndependentGoldDataSettings(max_retries=1, retry_backoff_seconds=0)
    )
    calls = []

    def flaky_urlopen(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise urllib.error.URLError("temporary network issue")
        return _FakeResponse(body)

    monkeypatch.setattr(urllib.request, "urlopen", flaky_urlopen)
    monkeypatch.setattr("intelligence.independent_gold_data.time.sleep", lambda _: None)

    assert client._fetch_json("https://example.invalid/chart") == payload
    assert len(calls) == 2



@pytest.mark.parametrize("dst_transition_date", ["2026-03-08", "2026-11-01"])
def test_d1_uses_exchange_local_calendar_day_across_dst(dst_transition_date, monkeypatch):
    from intelligence import independent_gold_data

    exchange_tz = "America/New_York"
    current_day = pd.Timestamp(dst_transition_date, tz=exchange_tz)
    next_day = current_day + pd.DateOffset(days=1)
    fixed_now = (next_day + pd.Timedelta(minutes=30)).to_pydatetime()
    monkeypatch.setattr(independent_gold_data, "_utc_now", lambda: fixed_now)

    # Sixty daily starts through the current exchange-local day, plus the
    # next day's still-forming candle. The DST day is 23h in spring / 25h in fall.
    local_starts = pd.date_range(end=next_day, periods=61, freq="D")
    timestamps = [int(ts.tz_convert("UTC").timestamp()) for ts in local_starts]
    closes = [2000.0 + i for i in range(len(timestamps))]
    payload = _payload(timestamps, closes)
    payload["chart"]["result"][0]["meta"]["timezone"] = exchange_tz

    client = FakeClient(payload)
    result = client.get_rates(timeframe="D1", bars=60)

    assert len(result["df"]) == 60
    assert result["df"].index[-1] == local_starts[-2].tz_convert("UTC")
    assert local_starts[-1].tz_convert("UTC") not in result["df"].index



@pytest.mark.parametrize("exchange_timezone", [None, "Not/A_Real_Zone"])
def test_d1_uses_conservative_utc_fallback_without_valid_timezone(exchange_timezone):
    from intelligence.independent_gold_data import _completed_candle_mask

    # During New York's spring DST transition, local midnight-to-midnight is
    # only 23 hours. Without valid timezone metadata, retain the conservative
    # 24-hour UTC rule rather than assuming the shorter local session is closed.
    index = pd.DatetimeIndex([pd.Timestamp("2026-03-08 05:00:00", tz="UTC")])
    fixed_now = datetime(2026, 3, 9, 4, 30, tzinfo=timezone.utc)

    completed = _completed_candle_mask(
        index=index,
        timeframe="D1",
        now=fixed_now,
        exchange_timezone=exchange_timezone,
    )

    assert bool(completed.iloc[0]) is False


def test_multi_timeframe_stops_after_first_provider_rate_limit():
    class RateLimited(FakeClient):
        def __init__(self):
            super().__init__(_payload([1, 2], [2000.0, 2001.0]))
            self.requested_timeframes = []

        def get_rates(self, symbol=None, timeframe="H1", bars=None):
            self.requested_timeframes.append(timeframe)
            if timeframe == "M15":
                raise RateLimitDataError("provider returned HTTP 429")
            raise AssertionError("No request should be sent after a provider rate limit")

    client = RateLimited()
    result = client.get_rates_multi(
        timeframes=["M15", "H1", "H4", "D1"],
        bars=90,
    )

    assert client.requested_timeframes == ["M15"]
    assert result["ok"] is False
    assert result["errors"]["M15"] == "provider returned HTTP 429"
    assert all(
        "Skipped because the provider rate-limited" in result["errors"][tf]
        for tf in ("H1", "H4", "D1")
    )
