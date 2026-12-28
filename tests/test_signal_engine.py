import numpy as np
import pandas as pd
import pytest

from intelligence.signal_engine import generate_signal
from intelligence.multi_timeframe.consensus import build_consensus


def make_ohlcv_df(n=260, seed=7, trend=0.0, start=2000.0):
    """Deterministic OHLCV dataframe (lowercase) for offline tests."""
    rng = np.random.default_rng(seed)
    steps = rng.normal(trend, 1.5, size=n)
    close = start + np.cumsum(steps)
    close = np.maximum(close, 10.0)
    open_ = close + rng.normal(0, 0.5, size=n)
    high = np.maximum(open_, close) + rng.uniform(0.1, 1.5, size=n)
    low = np.minimum(open_, close) - rng.uniform(0.1, 1.5, size=n)
    low = np.maximum(low, 1.0)
    volume = rng.integers(100, 1000, size=n).astype(float)
    df = pd.DataFrame({
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    })
    df.index = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
    return df


def make_precomputed_df(
    n=260,
    close=2000.0,
    ema20=110.0,
    ema50=100.0,
    ema200=90.0,
    rsi=60.0,
    macd=1.0,
    macd_signal=0.5,
    macd_hist=0.5,
    macd_hist_prev=0.1,
    bb_upper=2100.0,
    bb_lower=1900.0,
    atr=10.0,
):
    """Build a df that already contains indicator columns for deterministic scenarios."""
    df = make_ohlcv_df(n=n)
    # Set stable indicator values on the last two rows (prev/last used by engine)
    for col, val in [
        ("EMA_20", ema20), ("EMA_50", ema50), ("EMA_200", ema200),
        ("RSI_14", rsi), ("MACD", macd), ("MACD_SIGNAL", macd_signal),
        ("MACD_HIST", macd_hist), ("BB_UPPER", bb_upper), ("BB_LOWER", bb_lower),
        ("ATR_14", atr), ("close", close),
    ]:
        df[col] = val
    # previous histogram for momentum direction
    df.iloc[-2, df.columns.get_loc("MACD_HIST")] = macd_hist_prev
    # also keep raw OHLC close consistent-ish
    df.iloc[-1, df.columns.get_loc("close")] = close
    df.iloc[-2, df.columns.get_loc("close")] = close
    return df


class TestGenerateSignalBasic:
    def test_returns_expected_top_level_keys(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        expected = {
            "signal", "strength", "strength_label", "bias",
            "indicator_bias", "consensus_bias",
            "bullish_score", "bearish_score",
            "reasons", "conflicts", "risk_warnings",
            "consensus", "snapshot", "components",
        }
        assert expected.issubset(result.keys())

    def test_signal_is_one_of_allowed_values(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        assert result["signal"] in {"BUY", "SELL", "WAIT"}

    def test_strength_is_bounded_int(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        assert isinstance(result["strength"], int)
        assert 0 <= result["strength"] <= 100
        assert result["strength_label"] in {"STRONG", "MODERATE", "WEAK", "VERY_WEAK"}

    def test_reasons_and_warnings_are_non_empty_lists(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        assert isinstance(result["reasons"], list)
        assert len(result["reasons"]) > 0
        assert isinstance(result["risk_warnings"], list)
        assert len(result["risk_warnings"]) > 0

    def test_no_duplicate_reasons_or_conflicts_or_warnings(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        for key in ["reasons", "conflicts", "risk_warnings"]:
            items = result[key]
            lowered = [x.lower() for x in items]
            assert len(lowered) == len(set(lowered)), f"duplicates found in {key}: {items}"

    def test_snapshot_contains_indicator_values(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        snap = result["snapshot"]
        for k in ["close", "ema_20", "ema_50", "ema_200", "rsi_14", "macd", "macd_signal", "macd_hist", "atr_14"]:
            assert k in snap
            assert snap[k] is not None

    def test_components_present(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        comps = result["components"]
        assert comps["rsi_state"] in {"bullish", "bearish", "neutral", "overbought", "oversold", "unknown"}
        assert comps["macd_state"] in {"bullish", "bearish", "neutral", "unknown"}
        assert comps["histogram_state"] in {"rising", "falling", "flat", "unknown"}

    def test_bias_values_are_valid(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        assert result["bias"] in {"BULLISH", "BEARISH", "NEUTRAL"}
        assert result["indicator_bias"] in {"BULLISH", "BEARISH", "NEUTRAL"}


class TestSignalDirections:
    def test_bullish_alignment_produces_buy(self):
        df = make_precomputed_df()  # default is strongly bullish
        consensus = {"status": "OK", "overall_bias": "BULLISH", "timeframes_checked": 4,
                     "bullish_timeframes": 3, "bearish_timeframes": 1, "neutral_timeframes": 0,
                     "agreement_percent": 75.0}
        result = generate_signal(df, multi_timeframe=consensus, use_precomputed_indicators=True)
        assert result["indicator_bias"] == "BULLISH"
        assert result["signal"] == "BUY"
        assert result["strength"] >= 40
        assert any("bullish" in r.lower() for r in result["reasons"])

    def test_bearish_alignment_produces_sell(self):
        df = make_precomputed_df(
            ema20=90, ema50=100, ema200=110,
            rsi=40, macd=-1.0, macd_signal=-0.5,
            macd_hist=-0.5, macd_hist_prev=-0.1,
        )
        consensus = {"status": "OK", "overall_bias": "BEARISH", "timeframes_checked": 4,
                     "bullish_timeframes": 1, "bearish_timeframes": 3, "neutral_timeframes": 0,
                     "agreement_percent": 75.0}
        result = generate_signal(df, multi_timeframe=consensus, use_precomputed_indicators=True)
        assert result["indicator_bias"] == "BEARISH"
        assert result["signal"] == "SELL"
        assert result["strength"] >= 40
        assert any("bearish" in r.lower() for r in result["reasons"])

    def test_neutral_indicators_produce_wait(self):
        df = make_precomputed_df(
            ema20=100, ema50=100, ema200=100,  # equal -> neutral
            rsi=50, macd=0.0, macd_signal=0.0,
            macd_hist=0.0, macd_hist_prev=0.0,
        )
        result = generate_signal(df, use_precomputed_indicators=True)
        assert result["signal"] == "WAIT"
        assert result["indicator_bias"] == "NEUTRAL"

    def test_bullish_indicators_without_consensus_can_buy(self):
        # No consensus provided: engine should still allow BUY when indicators are strong and no conflicts
        df = make_precomputed_df()
        result = generate_signal(df, use_precomputed_indicators=True)
        assert result["indicator_bias"] == "BULLISH"
        assert result["signal"] == "BUY"
        assert result["consensus"]["status"] == "NOT_PROVIDED"

    def test_bearish_indicators_without_consensus_can_sell(self):
        df = make_precomputed_df(
            ema20=90, ema50=100, ema200=110,
            rsi=40, macd=-1.0, macd_signal=-0.5,
            macd_hist=-0.5, macd_hist_prev=-0.1,
        )
        result = generate_signal(df, use_precomputed_indicators=True)
        assert result["indicator_bias"] == "BEARISH"
        assert result["signal"] == "SELL"


class TestConflictsAndConsensus:
    def test_conflicting_indicators_prevent_buy(self):
        # Bullish trend but MACD bearish + histogram falling => conflicts
        df = make_precomputed_df(
            ema20=110, ema50=100, ema200=90,  # bullish trend
            rsi=60,                             # bullish momentum
            macd=-1.0, macd_signal=-0.5,        # bearish MACD (conflict)
            macd_hist=-0.5, macd_hist_prev=-0.1, # falling
        )
        consensus = {"status": "OK", "overall_bias": "BULLISH", "timeframes_checked": 4,
                     "bullish_timeframes": 3, "bearish_timeframes": 1, "neutral_timeframes": 0,
                     "agreement_percent": 75.0}
        result = generate_signal(df, multi_timeframe=consensus, use_precomputed_indicators=True)
        assert len(result["conflicts"]) > 0
        assert result["signal"] == "WAIT"
        assert any("conflict" in c.lower() for c in result["conflicts"])

    def test_consensus_contradiction_forces_wait(self):
        df = make_precomputed_df()  # bullish indicators
        consensus = {"status": "OK", "overall_bias": "BEARISH", "timeframes_checked": 4,
                     "bullish_timeframes": 1, "bearish_timeframes": 3, "neutral_timeframes": 0,
                     "agreement_percent": 75.0}
        result = generate_signal(df, multi_timeframe=consensus, use_precomputed_indicators=True)
        assert result["indicator_bias"] == "BULLISH"
        assert result["consensus_bias"] == "BEARISH"
        assert result["signal"] == "WAIT"
        assert any("contradict" in r.lower() for r in result["reasons"])

    def test_raw_timeframe_reports_accepted(self):
        # Pass raw per-timeframe reports (not a consensus summary) - engine should normalize via build_consensus
        df = make_precomputed_df()
        raw_reports = {
            "1h": {"status": "OK", "bias": "BULLISH", "bullish": 3, "bearish": 1, "rsi": 60.0, "close": 2000.0},
            "4h": {"status": "OK", "bias": "BULLISH", "bullish": 3, "bearish": 1, "rsi": 58.0, "close": 2000.0},
            "1d": {"status": "OK", "bias": "BEARISH", "bullish": 1, "bearish": 3, "rsi": 42.0, "close": 2000.0},
        }
        result = generate_signal(df, multi_timeframe=raw_reports, use_precomputed_indicators=True)
        assert result["consensus"]["status"] == "OK"
        assert result["consensus"]["timeframes_checked"] == 3
        # overall is bullish (2 vs 1) so confirms
        assert result["consensus_bias"] == "BULLISH"

    def test_mixed_consensus_reduces_to_wait_when_not_confirmed(self):
        df = make_precomputed_df()  # bullish indicators
        consensus = {"status": "OK", "overall_bias": "MIXED", "timeframes_checked": 2,
                     "bullish_timeframes": 1, "bearish_timeframes": 1, "neutral_timeframes": 0,
                     "agreement_percent": 50.0}
        result = generate_signal(df, multi_timeframe=consensus, use_precomputed_indicators=True)
        # Mixed consensus does not confirm; engine should be cautious
        assert result["signal"] == "WAIT"

    def test_unavailable_consensus_reported(self):
        df = make_precomputed_df()
        consensus = {"status": "NO VALID TIMEFRAMES"}
        result = generate_signal(df, multi_timeframe=consensus, use_precomputed_indicators=True)
        assert result["consensus_bias"] == "NEUTRAL"
        assert any("unavailable" in w.lower() or "incomplete" in w.lower() for w in result["risk_warnings"])


class TestRiskAndSafety:
    def test_risk_warnings_always_present(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        warnings = " ".join(result["risk_warnings"]).lower()
        assert "not financial advice" in warnings
        assert "no guarantee" in warnings

    def test_elevated_volatility_warning(self):
        # ATR 5% of price => elevated
        df = make_precomputed_df(close=100.0, atr=5.0)
        result = generate_signal(df, use_precomputed_indicators=True)
        warnings = " ".join(result["risk_warnings"]).lower()
        assert "volatility" in warnings

    def test_extreme_rsi_warning(self):
        df = make_precomputed_df(rsi=75.0)
        result = generate_signal(df, use_precomputed_indicators=True)
        warnings = " ".join(result["risk_warnings"]).lower()
        assert "rsi" in warnings and "extreme" in warnings

    def test_no_profit_guarantee_language_in_source_or_output(self):
        # Output must not claim guaranteed profit
        df = make_precomputed_df()
        result = generate_signal(df, use_precomputed_indicators=True)
        text = " ".join(result["reasons"] + result["risk_warnings"]).lower()
        assert "guaranteed profit" not in text
        assert "will profit" not in text
        assert "sure win" not in text

    def test_signal_is_analysis_only_single_value(self):
        df = make_ohlcv_df()
        result = generate_signal(df)
        # Exactly one signal value, no contradictory duplicates
        assert result["signal"] in {"BUY", "SELL", "WAIT"}
        # No other keys that look like alternative signals
        assert "buy_signal" not in result
        assert "sell_signal" not in result


class TestEdgeCases:
    def test_empty_df_raises(self):
        with pytest.raises(ValueError):
            generate_signal(pd.DataFrame())

    def test_non_dataframe_raises(self):
        with pytest.raises(TypeError):
            generate_signal([1, 2, 3])  # type: ignore[arg-type]

    def test_insufficient_rows_returns_wait(self):
        df = make_ohlcv_df(n=1)
        result = generate_signal(df)
        assert result["signal"] == "WAIT"
        assert result["strength"] == 0
        assert any("insufficient" in r.lower() for r in result["reasons"])

    def test_missing_indicator_columns_with_precomputed_flag(self):
        # use_precomputed_indicators=True but columns missing => should handle gracefully
        df = make_ohlcv_df(n=10)
        # df has no indicator columns
        result = generate_signal(df, use_precomputed_indicators=True)
        # should calculate indicators itself (flag only used when indicators are present)
        assert result["signal"] in {"BUY", "SELL", "WAIT"}
        assert "snapshot" in result

    def test_indicator_calculation_failure_returns_wait(self):
        # Missing close column will break indicator calculation
        df = pd.DataFrame({"open": [1, 2, 3], "high": [1, 2, 3], "low": [1, 2, 3]})
        result = generate_signal(df)
        assert result["signal"] == "WAIT"
        assert result["strength"] == 0
        assert any("failed" in r.lower() or "missing" in r.lower() for r in result["reasons"])

    def test_nan_indicators_produce_wait(self):
        df = make_precomputed_df()
        # Force critical indicator to NaN
        df.iloc[-1, df.columns.get_loc("RSI_14")] = np.nan
        result = generate_signal(df, use_precomputed_indicators=True)
        assert result["signal"] == "WAIT"
        assert any("insufficient indicator" in r.lower() or "missing" in r.lower() for r in result["reasons"])

    def test_short_dataframe_computes_but_may_wait(self):
        # Short data (but >=2) - indicators will be NaN at the end => WAIT
        df = make_ohlcv_df(n=30)
        result = generate_signal(df)
        assert result["signal"] == "WAIT"
        # Should not crash
        assert isinstance(result["risk_warnings"], list)

    def test_deterministic_output(self):
        df = make_ohlcv_df(n=260, seed=99)
        r1 = generate_signal(df)
        r2 = generate_signal(df)
        assert r1["signal"] == r2["signal"]
        assert r1["strength"] == r2["strength"]
        assert r1["bias"] == r2["bias"]
        assert r1["reasons"] == r2["reasons"]

    def test_invalid_multi_timeframe_type_handled(self):
        df = make_precomputed_df()
        result = generate_signal(df, multi_timeframe="not-a-dict", use_precomputed_indicators=True)  # type: ignore[arg-type]
        assert result["signal"] in {"BUY", "SELL", "WAIT"}
        assert result["consensus"]["status"] == "INVALID"


class TestExplainability:
    def test_reasons_mention_indicators(self):
        df = make_precomputed_df()
        result = generate_signal(df, use_precomputed_indicators=True)
        text = " ".join(result["reasons"]).lower()
        # should reference actual indicator context
        assert "ema" in text or "rsi" in text or "macd" in text

    def test_buy_reason_is_explicit(self):
        df = make_precomputed_df()
        consensus = {"status": "OK", "overall_bias": "BULLISH", "timeframes_checked": 4,
                     "bullish_timeframes": 4, "bearish_timeframes": 0, "neutral_timeframes": 0,
                     "agreement_percent": 100.0}
        result = generate_signal(df, multi_timeframe=consensus, use_precomputed_indicators=True)
        assert result["signal"] == "BUY"
        # At least one reason explains the decision
        assert any("buy" in r.lower() for r in result["reasons"])

    def test_wait_reason_is_explicit(self):
        df = make_precomputed_df(ema20=100, ema50=100, ema200=100, rsi=50,
                                 macd=0.0, macd_signal=0.0, macd_hist=0.0, macd_hist_prev=0.0)
        result = generate_signal(df, use_precomputed_indicators=True)
        assert result["signal"] == "WAIT"
        assert any("wait" in r.lower() for r in result["reasons"])
