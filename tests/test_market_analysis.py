import numpy as np
import pandas as pd
import pytest

from analysis.indicators import calculate_indicators
from intelligence.market_analysis import analyze_market


def make_analyzed_df(n=250):
    """Helper to produce a df with indicators calculated."""
    rng = np.random.default_rng(1)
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
    return calculate_indicators(df)


class TestAnalyzeMarket:
    def test_returns_expected_keys(self):
        df = make_analyzed_df()
        report = analyze_market(df)
        expected = {
            "bias", "bullish_signals", "bearish_signals",
            "momentum", "rsi", "macd", "atr", "close",
        }
        assert set(report.keys()) == expected

    def test_bias_is_valid(self):
        df = make_analyzed_df()
        report = analyze_market(df)
        assert report["bias"] in {"BULLISH", "BEARISH", "NEUTRAL"}

    def test_momentum_is_valid(self):
        df = make_analyzed_df()
        report = analyze_market(df)
        assert report["momentum"] in {"OVERBOUGHT", "OVERSOLD", "NORMAL"}

    def test_signal_counts_are_ints_and_consistent(self):
        df = make_analyzed_df()
        report = analyze_market(df)
        assert isinstance(report["bullish_signals"], int)
        assert isinstance(report["bearish_signals"], int)
        # 5 checks total, each goes to bull or bear (or neither for RSI middle band)
        # RSI middle band gives neither, so total <= 5
        assert 0 <= report["bullish_signals"] <= 5
        assert 0 <= report["bearish_signals"] <= 5
        assert report["bullish_signals"] + report["bearish_signals"] <= 5

    def test_numeric_fields_are_rounded_numbers(self):
        df = make_analyzed_df()
        report = analyze_market(df)
        assert isinstance(report["rsi"], float)
        assert isinstance(report["macd"], float)
        assert isinstance(report["atr"], float)
        assert isinstance(report["close"], float)
        # rounding checks
        assert report["rsi"] == round(report["rsi"], 2)
        assert report["macd"] == round(report["macd"], 4)
        assert report["atr"] == round(report["atr"], 2)
        assert report["close"] == round(report["close"], 2)

    def test_bullish_scenario(self):
        # Craft a dataframe where indicators clearly indicate bullish
        df = make_analyzed_df()
        last = df.index[-1]
        prev = df.index[-2]
        df.loc[last, "EMA_20"] = 110
        df.loc[last, "EMA_50"] = 100
        df.loc[last, "EMA_200"] = 90
        df.loc[last, "RSI_14"] = 60
        df.loc[last, "MACD"] = 1.0
        df.loc[last, "MACD_SIGNAL"] = 0.5
        df.loc[last, "MACD_HIST"] = 0.5
        df.loc[prev, "MACD_HIST"] = 0.1
        df.loc[last, "close"] = 2000.0
        df.loc[last, "ATR_14"] = 10.0
        report = analyze_market(df)
        assert report["bias"] == "BULLISH"
        assert report["bullish_signals"] == 5
        assert report["bearish_signals"] == 0
        assert report["momentum"] == "NORMAL"

    def test_bearish_scenario(self):
        df = make_analyzed_df()
        last = df.index[-1]
        prev = df.index[-2]
        df.loc[last, "EMA_20"] = 90
        df.loc[last, "EMA_50"] = 100
        df.loc[last, "EMA_200"] = 110
        df.loc[last, "RSI_14"] = 40
        df.loc[last, "MACD"] = -1.0
        df.loc[last, "MACD_SIGNAL"] = -0.5
        df.loc[last, "MACD_HIST"] = -0.5
        df.loc[prev, "MACD_HIST"] = -0.1
        df.loc[last, "close"] = 2000.0
        df.loc[last, "ATR_14"] = 10.0
        report = analyze_market(df)
        assert report["bias"] == "BEARISH"
        assert report["bullish_signals"] == 0
        assert report["bearish_signals"] == 5

    def test_overbought_and_oversold_momentum(self):
        df = make_analyzed_df()
        last = df.index[-1]
        df.loc[last, "RSI_14"] = 75
        report = analyze_market(df)
        assert report["momentum"] == "OVERBOUGHT"

        df.loc[last, "RSI_14"] = 25
        report = analyze_market(df)
        assert report["momentum"] == "OVERSOLD"

    def test_neutral_bias_when_tied(self):
        # Construct a tie: 2 bullish, 2 bearish, 1 neutral (RSI between 45-55)
        df = make_analyzed_df()
        last = df.index[-1]
        prev = df.index[-2]
        df.loc[last, "EMA_20"] = 110  # bull
        df.loc[last, "EMA_50"] = 100  # bull (EMA_50 > EMA_200?) set below
        df.loc[last, "EMA_200"] = 105 # makes EMA_50 < EMA_200 => bear
        df.loc[last, "RSI_14"] = 50    # neutral
        df.loc[last, "MACD"] = 1.0     # bull (MACD > SIGNAL)
        df.loc[last, "MACD_SIGNAL"] = 0.5
        df.loc[last, "MACD_HIST"] = 0.1
        df.loc[prev, "MACD_HIST"] = 0.5 # falling hist => bear
        df.loc[last, "close"] = 2000.0
        df.loc[last, "ATR_14"] = 10.0
        report = analyze_market(df)
        assert report["bullish_signals"] == 2
        assert report["bearish_signals"] == 2
        assert report["bias"] == "NEUTRAL"

    def test_raises_when_insufficient_rows(self):
        df = make_analyzed_df(n=10)
        # analyze_market uses iloc[-2], so 1 row should fail
        with pytest.raises(IndexError):
            analyze_market(df.iloc[:1])

    def test_raises_when_required_columns_missing(self):
        df = pd.DataFrame({"close": [1.0, 2.0]})
        with pytest.raises(KeyError):
            analyze_market(df)
