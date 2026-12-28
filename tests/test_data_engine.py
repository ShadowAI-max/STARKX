import pandas as pd
import pytest

from intelligence.multi_timeframe import data_engine


class FakeResponse:
    def __init__(self, payload, status_ok=True):
        self._payload = payload
        self.status_ok = status_ok
        self.status_code = 200 if status_ok else 500

    def raise_for_status(self):
        if not self.status_ok:
            raise RuntimeError("http error")

    def json(self):
        return self._payload


def _sample_points(n=5, start_ts=1700000000, step=3600):
    points = []
    price = 2000.0
    for i in range(n):
        points.append({
            "t": start_ts + i * step,
            "o": price + i,
            "h": price + i + 2,
            "l": price + i - 2,
            "c": price + i + 1,
            "v": 100 + i,
        })
    return points


class TestFetchTimeframe:
    def test_fetch_timeframe_parses_and_sorts(self, monkeypatch):
        # Provide out-of-order points with a duplicate to verify sorting/dedup
        points = _sample_points(3)
        points = [points[2], points[0], points[1], points[1]]  # scrambled + dup

        def fake_get(url, params, timeout):
            assert "xaus.com" in url
            assert params["symbol"] == "xau"
            assert params["interval"] == "1h"
            assert timeout == 30
            return FakeResponse({"points": points})

        monkeypatch.setattr(data_engine.requests, "get", fake_get)
        df = data_engine.fetch_timeframe("1h")

        assert isinstance(df, pd.DataFrame)
        assert list(df.columns) == ["open", "high", "low", "close", "volume"]
        assert len(df) == 3  # duplicate removed
        # sorted ascending by timestamp
        assert df.index.is_monotonic_increasing
        # index is UTC datetime
        assert str(df.index.tz) == "UTC"
        # values mapped correctly (first row corresponds to earliest point)
        assert df.iloc[0]["open"] == 2000.0
        assert df.iloc[-1]["close"] == 2003.0

    def test_fetch_timeframe_raises_on_empty_points(self, monkeypatch):
        def fake_get(url, params, timeout):
            return FakeResponse({"points": []})

        monkeypatch.setattr(data_engine.requests, "get", fake_get)
        with pytest.raises(ValueError, match="No candle data"):
            data_engine.fetch_timeframe("1d")

    def test_fetch_timeframe_raises_on_missing_points_key(self, monkeypatch):
        def fake_get(url, params, timeout):
            return FakeResponse({})

        monkeypatch.setattr(data_engine.requests, "get", fake_get)
        with pytest.raises(ValueError):
            data_engine.fetch_timeframe("1d")

    def test_fetch_timeframe_propagates_http_error(self, monkeypatch):
        def fake_get(url, params, timeout):
            return FakeResponse({"points": []}, status_ok=False)

        monkeypatch.setattr(data_engine.requests, "get", fake_get)
        with pytest.raises(RuntimeError, match="http error"):
            data_engine.fetch_timeframe("1d")


class TestFetchAllTimeframes:
    def test_fetch_all_timeframes_collects_successes(self, monkeypatch):
        calls = []

        def fake_fetch(interval):
            calls.append(interval)
            if interval in {"1m", "1w"}:
                raise RuntimeError("boom")
            return pd.DataFrame({"close": [1.0]})

        monkeypatch.setattr(data_engine, "fetch_timeframe", fake_fetch)
        results = data_engine.fetch_all_timeframes()

        # Should have attempted all configured timeframes
        assert calls == data_engine.TIMEFRAMES
        # Failed ones excluded
        assert "1m" not in results
        assert "1w" not in results
        # Successful ones included
        assert "5m" in results
        assert isinstance(results["1d"], pd.DataFrame)
        assert len(results) == len(data_engine.TIMEFRAMES) - 2

    def test_fetch_all_timeframes_empty_when_all_fail(self, monkeypatch):
        def fake_fetch(interval):
            raise ValueError("nope")

        monkeypatch.setattr(data_engine, "fetch_timeframe", fake_fetch)
        results = data_engine.fetch_all_timeframes()
        assert results == {}


class TestTimeframesConstant:
    def test_timeframes_list_expected(self):
        assert data_engine.TIMEFRAMES == ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w"]
