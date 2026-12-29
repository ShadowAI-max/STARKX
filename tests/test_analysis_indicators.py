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

    def test_rsi_respects_full_initial_lookback(self):
        close = np.arange(100.0, 130.0)
        df = pd.DataFrame({"high": close + 1, "low": close - 1, "close": close})
        result = calculate_indicators(df)
        assert result["RSI_14"].iloc[:14].isna().all()
        assert result["RSI_14"].iloc[14] == pytest.approx(100.0)

    @pytest.mark.parametrize("step, expected", [(0.0, 50.0), (1.0, 100.0), (-1.0, 0.0)])
    def test_rsi_handles_flat_and_one_directional_series(self, step, expected):
        close = 100.0 + np.arange(40) * step
        df = pd.DataFrame({"high": close + 1, "low": close - 1, "close": close})
        result = calculate_indicators(df)
        assert result["RSI_14"].iloc[-1] == pytest.approx(expected)

    def test_macd_components_consistent(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        tail = result.iloc[50:]
        diff = tail["MACD"] - tail["MACD_SIGNAL"]
        np.testing.assert_allclose(tail["MACD_HIST"].to_numpy(), diff.to_numpy(), rtol=1e-9, atol=1e-9)

    def test_bollinger_bands_order_and_warmup(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        assert result["BB_UPPER"].iloc[:19].isna().all()
        tail = result.dropna(subset=["BB_UPPER", "BB_LOWER"])
        assert len(tail) > 0
        assert (tail["BB_UPPER"] >= tail["BB_LOWER"]).all()

    def test_atr_respects_initial_lookback(self, ohlcv_lower):
        result = calculate_indicators(ohlcv_lower)
        assert result["ATR_14"].iloc[:13].isna().all()
        atr = result["ATR_14"].dropna()
        assert len(atr) > 0
        assert (atr >= 0).all()

    def test_short_input_does_not_crash(self, short_ohlcv_lower):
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

    @pytest.mark.parametrize("missing", ["high", "low"])
    def test_raises_on_missing_required_ohlc_column(self, ohlcv_lower, missing):
        df = ohlcv_lower.drop(columns=[missing])
        with pytest.raises(KeyError, match="Missing required OHLC columns"):
            calculate_indicators(df)

    def test_nan_in_input_propagates_safely(self, ohlcv_lower):
        df = ohlcv_lower.copy()
        df.loc[df.index[10:15], "close"] = np.nan
        result = calculate_indicators(df)
        assert len(result) == len(df)
        assert not result["EMA_20"].dropna().empty
