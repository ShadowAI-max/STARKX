import numpy as np
import pandas as pd
import pytest

from analysis.indicators import calculate_indicators


REQUIRED_COLS = [
    "EMA_20", "EMA_50", "EMA_200",
    "RSI_14", "MACD", "MACD_SIGNAL", "MACD_HIST",
    "BB_UPPER", "BB_LOWER", "ATR_14",
]


class TestCalculateIndicators:
    def test_returns_dataframe_with_expected_columns(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        assert isinstance(result, pd.DataFrame)
        for col in REQUIRED_COLS:
            assert col in result.columns, f"missing column {col}"

    def test_preserves_input_columns_and_length(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        for col in ["open", "high", "low", "close", "volume"]:
            assert col in result.columns
        assert len(result) == len(ohlcv_lower)

    def test_does_not_mutate_original(self, ohlcv_lower):
        original = ohlcv_lower.copy()
        _ = calculate_indicators(ohlcv_lower)
        pd.testing.assert_frame_equal(ohlcv_lower, original)

    def test_ema_values_are_finite_after_warmup(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        # EMAs are ewm so they produce values immediately, but check tail is finite
        tail = result.iloc[50:]
        for col in ["EMA_20", "EMA_50", "EMA_200"]:
            assert np.isfinite(tail[col].to_numpy()).all()
            assert (tail[col] > 0).all()

    def test_rsi_in_valid_range(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        rsi = result["RSI_14"].dropna()
        assert len(rsi) > 0
        assert (rsi >= 0).all()
        assert (rsi <= 100).all()

    def test_macd_components_consistent(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        tail = result.iloc[50:]
        # MACD_HIST should equal MACD - MACD_SIGNAL
        diff = tail["MACD"] - tail["MACD_SIGNAL"]
        np.testing.assert_allclose(tail["MACD_HIST"].to_numpy(), diff.to_numpy(), rtol=1e-9, atol=1e-9)

    def test_bollinger_bands_order(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        tail = result.dropna(subset=["BB_UPPER", "BB_LOWER"])
        assert len(tail) > 0
        assert (tail["BB_UPPER"] >= tail["BB_LOWER"]).all()

    def test_atr_positive(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        atr = result["ATR_14"].dropna()
        assert len(atr) > 0
        assert (atr >= 0).all()

    def test_short_input_does_not_crash(self, short_ohlcv_lower):
        # Shorter than some windows - should still return a df (with NaNs in places)
        result = calculate_indicators(short_ohlcv_lower)
        assert len(result) == len(short_ohlcv_lower)
        for col in REQUIRED_COLS:
            assert col in result.columns

    def test_handles_missing_volume_column(self, ohlcv_lower):
        df = ohlcv_lower.drop(columns=["volume"])
        result = calculate_indicators(df)
        assert "EMA_20" in result.columns
        assert len(result) == len(df)

    def test_raises_on_missing_close_column(self, ohlcv_lower):
        df = ohlcv_lower.drop(columns=["close"])
        with pytest.raises(KeyError):
            calculate_indicators(df)

    def test_constant_price_does_not_produce_inf_rsi(self):
        # Constant close => zero loss/gain; RSI should not be inf
        n = 100
        df = pd.DataFrame({
            "open": [100.0] * n,
            "high": [101.0] * n,
            "low": [99.0] * n,
            "close": [100.0] * n,
            "volume": [1000.0] * n,
        })
        result = calculate_indicators(df)
        rsi = result["RSI_14"].dropna()
        # All gains/losses zero => rs is nan or inf handling; implementation uses replace(0,nan)
        # so RSI becomes nan (0/NaN) or 100 in some cases; the key is no inf
        assert not np.isinf(rsi.to_numpy()).any()

    def test_nan_in_input_propagates_safely(self, ohlcv_lower):
        df = ohlcv_lower.copy()
        df.loc[df.index[10:15], "close"] = np.nan
        result = calculate_indicators(df)
        # Should not crash and should return same length
        assert len(result) == len(df)
        # pandas ewm(skipna=True default) will bridge over NaN inputs, so EMAs can remain finite.
        # But the RSI/MACD/ATR windows will see the gap; ensure we at least get a valid df back
        # and that non-gap areas still produce finite EMA values.
        assert np.isfinite(result["EMA_20"].iloc[-1])
        assert not result["EMA_20"].dropna().empty
