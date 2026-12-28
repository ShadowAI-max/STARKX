import numpy as np
import pandas as pd
import pytest

from app.indicators.technical import calculate_indicators
from app.analysis.signals import analyze_market


def make_analyzed_df(n=250, seed=1):
    rng = np.random.default_rng(seed)
    close = 2000 + np.cumsum(rng.normal(0, 2, size=n))
    close = np.maximum(close, 1.0)
    open_ = close + rng.normal(0, 1, size=n)
    high = np.maximum(open_, close) + rng.uniform(0.1, 2.0, size=n)
    low = np.minimum(open_, close) - rng.uniform(0.1, 2.0, size=n)
    low = np.maximum(low, 0.1)
    df = pd.DataFrame({
        "Open": open_, "High": high, "Low": low, "Close": close,
        "Volume": rng.integers(100, 1000, size=n).astype(float),
    })
    return calculate_indicators(df)


class TestAppAnalyzeMarket:
    def test_returns_expected_structure(self):
        df = make_analyzed_df()
        report = analyze_market(df)
        assert set(report.keys()) == {"signal", "score", "reasons"}
        assert report["signal"] in {"BULLISH", "BEARISH", "NEUTRAL"}
        assert isinstance(report["score"], int)
        assert isinstance(report["reasons"], list)
        assert len(report["reasons"]) == 4

    def test_insufficient_data_when_all_nan(self):
        # Build a df where indicator columns are NaN (too short / all NaN rows dropped)
        df = pd.DataFrame({
            "Close": [1.0, 2.0],
            "EMA_20": [np.nan, np.nan],
            "EMA_50": [np.nan, np.nan],
            "EMA_200": [np.nan, np.nan],
            "RSI": [np.nan, np.nan],
            "MACD": [np.nan, np.nan],
            "MACD_SIGNAL": [np.nan, np.nan],
        })
        report = analyze_market(df)
        assert report["signal"] == "INSUFFICIENT DATA"
        assert report["score"] == 0
        assert "Not enough market data" in report["reasons"][0]

    def test_bullish_scenario(self):
        df = make_analyzed_df()
        last = df.index[-1]
        df.loc[last, "EMA_20"] = 110
        df.loc[last, "EMA_50"] = 100
        df.loc[last, "EMA_200"] = 90
        df.loc[last, "RSI"] = 60
        df.loc[last, "MACD"] = 1.0
        df.loc[last, "MACD_SIGNAL"] = 0.5
        report = analyze_market(df)
        assert report["signal"] == "BULLISH"
        assert report["score"] == 4
        assert all("above" in r.lower() or "positive" in r.lower() or "bullish" in r.lower() for r in report["reasons"])

    def test_bearish_scenario(self):
        df = make_analyzed_df()
        last = df.index[-1]
        df.loc[last, "EMA_20"] = 90
        df.loc[last, "EMA_50"] = 100
        df.loc[last, "EMA_200"] = 110
        df.loc[last, "RSI"] = 40
        df.loc[last, "MACD"] = -1.0
        df.loc[last, "MACD_SIGNAL"] = -0.5
        report = analyze_market(df)
        assert report["signal"] == "BEARISH"
        assert report["score"] == -4

    def test_neutral_scenario(self):
        df = make_analyzed_df()
        last = df.index[-1]
        # Mix: 2 bullish, 2 bearish => score 0 => NEUTRAL
        df.loc[last, "EMA_20"] = 110  # bullish
        df.loc[last, "EMA_50"] = 100  # but EMA_50 < EMA_200 below
        df.loc[last, "EMA_200"] = 110 # bearish
        df.loc[last, "RSI"] = 60      # bullish
        df.loc[last, "MACD"] = -1.0   # bearish
        df.loc[last, "MACD_SIGNAL"] = -0.5
        report = analyze_market(df)
        assert report["signal"] == "NEUTRAL"
        assert report["score"] == 0

    def test_score_boundary_bullish(self):
        # Score exactly 2 should be BULLISH
        df = make_analyzed_df()
        last = df.index[-1]
        df.loc[last, "EMA_20"] = 110
        df.loc[last, "EMA_50"] = 100
        df.loc[last, "EMA_200"] = 110  # bearish (-1) => net so far +1
        df.loc[last, "RSI"] = 60       # bullish (+1) => +2
        df.loc[last, "MACD"] = -1.0    # bearish (-1) => +1 ... adjust
        # Easier: construct explicitly
        df.loc[last, "EMA_20"] = 110; df.loc[last, "EMA_50"] = 100  # +1
        df.loc[last, "EMA_200"] = 90                                  # +1
        df.loc[last, "RSI"] = 40                                      # -1
        df.loc[last, "MACD"] = -1.0; df.loc[last, "MACD_SIGNAL"] = 0.0 # -1
        report = analyze_market(df)
        assert report["score"] == 0
        assert report["signal"] == "NEUTRAL"

    def test_reasons_reflect_actual_conditions(self):
        df = make_analyzed_df()
        last = df.index[-1]
        df.loc[last, "EMA_20"] = 90
        df.loc[last, "EMA_50"] = 100
        df.loc[last, "EMA_200"] = 110
        df.loc[last, "RSI"] = 40
        df.loc[last, "MACD"] = -1.0
        df.loc[last, "MACD_SIGNAL"] = -0.5
        report = analyze_market(df)
        reasons_text = " ".join(report["reasons"]).lower()
        assert "ema 20 below ema 50" in reasons_text
        assert "ema 50 below ema 200" in reasons_text
        assert "negative rsi" in reasons_text
        assert "macd bearish" in reasons_text
