import numpy as np
import pandas as pd
import pytest

from intelligence.multi_timeframe.analyzer import analyze_timeframes


def make_ohlcv_df(n=250, seed=42):
    rng = np.random.default_rng(seed)
    close = 2000 + np.cumsum(rng.normal(0, 2, size=n))
    close = np.maximum(close, 1.0)
    open_ = close + rng.normal(0, 1, size=n)
    high = np.maximum(open_, close) + rng.uniform(0.1, 2.0, size=n)
    low = np.minimum(open_, close) - rng.uniform(0.1, 2.0, size=n)
    low = np.maximum(low, 0.1)
    df = pd.DataFrame({
        "open": open_, "high": high, "low": low, "close": close,
        "volume": rng.integers(100, 1000, size=n).astype(float),
    })
    df.index = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
    return df


class TestAnalyzeTimeframes:
    def test_returns_report_per_timeframe(self):
        data = {"1h": make_ohlcv_df(250, seed=1), "4h": make_ohlcv_df(250, seed=2)}
        reports = analyze_timeframes(data)
        assert set(reports.keys()) == {"1h", "4h"}

    def test_ok_report_has_expected_fields(self):
        data = {"1d": make_ohlcv_df(250)}
        reports = analyze_timeframes(data)
        r = reports["1d"]
        assert r["status"] == "OK"
        assert r["bias"] in {"BULLISH", "BEARISH", "NEUTRAL"}
        assert isinstance(r["bullish"], int)
        assert isinstance(r["bearish"], int)
        assert isinstance(r["rsi"], float)
        assert isinstance(r["close"], float)
        # rsi should be in a sane range
        assert 0 <= r["rsi"] <= 100

    def test_insufficient_data_when_too_short(self):
        data = {"1m": make_ohlcv_df(50)}
        reports = analyze_timeframes(data)
        assert reports["1m"]["status"] == "INSUFFICIENT DATA"

    def test_exactly_199_rows_is_insufficient(self):
        data = {"5m": make_ohlcv_df(199)}
        reports = analyze_timeframes(data)
        assert reports["5m"]["status"] == "INSUFFICIENT DATA"

    def test_exactly_200_rows_is_ok(self):
        data = {"5m": make_ohlcv_df(200)}
        reports = analyze_timeframes(data)
        assert reports["5m"]["status"] == "OK"

    def test_mixed_valid_and_insufficient(self):
        data = {
            "1m": make_ohlcv_df(30),
            "1h": make_ohlcv_df(250),
        }
        reports = analyze_timeframes(data)
        assert reports["1m"]["status"] == "INSUFFICIENT DATA"
        assert reports["1h"]["status"] == "OK"

    def test_error_is_captured_not_raised(self):
        # Missing required columns will cause calculate_indicators to fail
        bad_df = pd.DataFrame({"foo": [1, 2, 3]})
        # make it long enough to pass the length check
        bad_df = pd.concat([bad_df] * 100, ignore_index=True)
        data = {"bad": bad_df}
        reports = analyze_timeframes(data)
        assert reports["bad"]["status"].startswith("ERROR:")

    def test_empty_input_returns_empty_dict(self):
        assert analyze_timeframes({}) == {}

    def test_bias_reflects_indicator_logic(self):
        # Build a strongly bullish df by forcing a rising trend
        n = 250
        close = np.linspace(100, 200, n)  # steady uptrend
        df = pd.DataFrame({
            "open": close - 0.5,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": [1000.0] * n,
        })
        df.index = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
        reports = analyze_timeframes({"1h": df})
        r = reports["1h"]
        assert r["status"] == "OK"
        assert r["bias"] == "BULLISH"
        assert r["bullish"] > r["bearish"]

    def test_flat_market_is_neutral_not_bearish(self):
        n = 250
        close = np.full(n, 2000.0)
        df = pd.DataFrame({
            "open": close,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": np.full(n, 100.0),
        })
        df.index = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")

        report = analyze_timeframes({"1h": df})["1h"]

        assert report["status"] == "OK"
        assert report["bias"] == "NEUTRAL"
        assert report["bullish"] == 0
        assert report["bearish"] == 0
        assert report["neutral"] == 4

    def test_non_finite_latest_candle_does_not_create_directional_bias(self):
        df = make_ohlcv_df(250)
        df.loc[df.index[-1], "close"] = np.nan

        report = analyze_timeframes({"1h": df})["1h"]

        assert report["status"] == "INSUFFICIENT DATA"
        assert "non-finite" in report["reason"]
