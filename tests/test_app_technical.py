import numpy as np
import pandas as pd
import pytest

from app.indicators.technical import calculate_indicators


REQUIRED_COLS = [
    "EMA_20", "EMA_50", "EMA_200",
    "RSI", "MACD", "MACD_SIGNAL",
    "BB_UPPER", "BB_LOWER",
]


class TestAppCalculateIndicators:
    def test_returns_dataframe_with_expected_columns(self, ohlcv_upper):
        result = calculate_indicators(ohlcv_upper)
        assert isinstance(result, pd.DataFrame)
        for col in REQUIRED_COLS:
            assert col in result.columns

    def test_preserves_input_columns(self, ohlcv_upper):
        result = calculate_indicators(ohlcv_upper)
        for col in ["Open", "High", "Low", "Close", "Volume"]:
            assert col in result.columns
        assert len(result) == len(ohlcv_upper)

    def test_does_not_mutate_original(self, ohlcv_upper):
        original = ohlcv_upper.copy()
        _ = calculate_indicators(ohlcv_upper)
        pd.testing.assert_frame_equal(ohlcv_upper, original)

    def test_ema_values_finite_after_warmup(self, ohlcv_upper):
        result = calculate_indicators(ohlcv_upper)
        # ta's EMAIndicator needs at least `window` periods; EMA_200 needs ~200 rows.
        tail = result.iloc[210:]
        assert len(tail) > 0
        for col in ["EMA_20", "EMA_50", "EMA_200"]:
            vals = tail[col].to_numpy()
            assert np.isfinite(vals).all(), f"{col} has non-finite values after warmup"

    def test_rsi_in_valid_range(self, ohlcv_upper):
        result = calculate_indicators(ohlcv_upper)
        rsi = result["RSI"].dropna()
        assert len(rsi) > 0
        assert (rsi >= 0).all()
        assert (rsi <= 100).all()

    def test_bollinger_bands_order(self, ohlcv_upper):
        result = calculate_indicators(ohlcv_upper)
        tail = result.dropna(subset=["BB_UPPER", "BB_LOWER"])
        assert len(tail) > 0
        assert (tail["BB_UPPER"] >= tail["BB_LOWER"]).all()

    def test_handles_multiindex_columns(self, ohlcv_upper):
        # yfinance sometimes returns MultiIndex columns; the function should flatten
        df = ohlcv_upper.copy()
        df.columns = pd.MultiIndex.from_product([df.columns, ["XAUUSD"]])
        result = calculate_indicators(df)
        for col in REQUIRED_COLS:
            assert col in result.columns
        # Flattened columns should be simple strings
        assert not isinstance(result.columns, pd.MultiIndex)

    def test_short_input_does_not_crash(self, short_ohlcv_upper):
        result = calculate_indicators(short_ohlcv_upper)
        assert len(result) == len(short_ohlcv_upper)
        for col in REQUIRED_COLS:
            assert col in result.columns

    def test_raises_on_missing_close_column(self, ohlcv_upper):
        df = ohlcv_upper.drop(columns=["Close"])
        with pytest.raises(KeyError):
            calculate_indicators(df)
