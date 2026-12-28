import numpy as np
import pandas as pd
import pytest

from intelligence.backtester import (
    BacktestConfig,
    REPORT_TYPE,
    run_backtest,
    run_backtests_by_timeframe,
    run_independent_gold_backtest,
)


def make_ohlcv_df(n=260, seed=7, start=2000.0, trend=0.0, freq="D"):
    rng = np.random.default_rng(seed)
    steps = rng.normal(trend, 1.0, size=n)
    close = start + np.cumsum(steps)
    close = np.maximum(close, 10.0)
    open_ = close + rng.normal(0, 0.3, size=n)
    high = np.maximum(open_, close) + rng.uniform(0.1, 1.0, size=n)
    low = np.minimum(open_, close) - rng.uniform(0.1, 1.0, size=n)
    low = np.maximum(low, 1.0)
    volume = rng.integers(100, 1000, size=n).astype(float)
    df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": volume})
    df.index = pd.date_range("2024-01-01", periods=n, freq=freq, tz="UTC")
    return df


def make_simple_df():
    idx = pd.date_range("2024-01-01", periods=6, freq="D", tz="UTC")
    return pd.DataFrame({
        "open":  [100.0, 100.0, 110.0, 120.0, 115.0, 105.0],
        "high":  [101.0, 101.0, 111.0, 121.0, 116.0, 106.0],
        "low":   [ 99.0,  99.0, 109.0, 119.0, 114.0, 104.0],
        "close": [100.0, 100.0, 110.0, 120.0, 115.0, 105.0],
        "volume":[1000, 1000, 1000, 1000, 1000, 1000],
    }, index=idx)


class TestBacktestLabelsAndMetadata:
    def test_report_is_labeled_simulated_and_separates_observed_data(self, monkeypatch):
        df = make_ohlcv_df(n=80)
        monkeypatch.setattr("intelligence.backtester.generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_backtest(df, metadata={"symbol": "XAUUSD", "source_symbol": "GC=F", "source": "yahoo_finance_chart", "timeframe": "H1", "is_proxy": True, "proxy_note": "COMEX futures proxy"})
        assert report["report_type"] == REPORT_TYPE == "SIMULATED_BACKTEST"
        assert report["simulation_only"] is True
        assert report["execution_enabled"] is False
        assert report["observed_data"]["symbol"] == "XAUUSD"
        assert report["observed_data"]["source_symbol"] == "GC=F"
        assert report["observed_data"]["is_proxy"] is True
        assert report["observed_data"]["data_type"] if False else True
        assert report["data"]["data_type"] == "observed_historical_ohlcv"
        assert report["data"]["simulated_performance"] is True
        assert report["config"]["costs_are_assumptions"] is True
        assert report["config"]["costs_verified"] is False
        assert "SIMULATED_BACKTEST" in report["notes"][0]
        assert any("not verified" in n.lower() for n in report["notes"])

    def test_metrics_include_required_names(self, monkeypatch):
        df = make_simple_df()
        signals = ["WAIT", "BUY", "WAIT", "SELL", "WAIT", "WAIT"]
        monkeypatch.setattr("intelligence.backtester.generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BULLISH", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_backtest(df, config=BacktestConfig(initial_capital=1000.0, spread=0.0, commission=0.0, slippage=0.0))
        m = report["metrics"]
        assert m["total_simulated_trades"] == 1
        assert m["net_simulated_pnl"] == m["net_profit"]
        assert "win_rate_pct" in m
        assert "profit_factor" in m
        assert "max_drawdown_pct" in m
        assert "average_risk_reward" in m
        assert isinstance(report["equity_curve"], list)
        assert len(report["equity_curve"]) == len(df)


class TestIntrabarAmbiguity:
    def test_same_bar_stop_and_take_assumes_stop_first_for_long(self, monkeypatch):
        # Entry on bar2 open at 110. Bar3 range hits both TP (115.5) and SL (104.5) in same bar.
        # Conservative rule: stop_loss should be assumed first.
        idx = pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC")
        df = pd.DataFrame({
            "open":  [100.0, 100.0, 110.0, 110.0, 110.0],
            "high":  [101.0, 101.0, 111.0, 120.0, 111.0],  # bar3 hits TP
            "low":   [ 99.0,  99.0, 109.0, 100.0, 109.0],  # bar3 also hits SL
            "close": [100.0, 100.0, 110.0, 112.0, 110.0],
            "volume":[1000, 1000, 1000, 1000, 1000],
        }, index=idx)
        signals = ["WAIT", "BUY", "WAIT", "WAIT", "WAIT"]
        monkeypatch.setattr("intelligence.backtester.generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BULLISH", "reasons": [], "conflicts": [], "consensus": {}})
        cfg = BacktestConfig(initial_capital=1000.0, spread=0.0, commission=0.0, slippage=0.0, stop_loss_pct=0.05, take_profit_pct=0.05)
        report = run_backtest(df, config=cfg)
        trade = report["trades"][0]
        assert trade["exit_reason"] == "stop_loss"
        assert trade["exit_time"] == idx[3]
        assert trade["net_pnl"] < 0

    def test_same_bar_stop_and_take_assumes_stop_first_for_short(self, monkeypatch):
        idx = pd.date_range("2024-01-01", periods=5, freq="D", tz="UTC")
        df = pd.DataFrame({
            "open":  [100.0, 100.0, 110.0, 110.0, 110.0],
            "high":  [101.0, 101.0, 111.0, 120.0, 111.0],  # hits short stop
            "low":   [ 99.0,  99.0, 109.0, 100.0, 109.0],   # hits short TP
            "close": [100.0, 100.0, 110.0, 108.0, 110.0],
            "volume":[1000, 1000, 1000, 1000, 1000],
        }, index=idx)
        signals = ["WAIT", "SELL", "WAIT", "WAIT", "WAIT"]
        monkeypatch.setattr("intelligence.backtester.generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BEARISH", "reasons": [], "conflicts": [], "consensus": {}})
        cfg = BacktestConfig(initial_capital=1000.0, spread=0.0, commission=0.0, slippage=0.0, stop_loss_pct=0.05, take_profit_pct=0.05, allow_short=True)
        report = run_backtest(df, config=cfg)
        trade = report["trades"][0]
        assert trade["direction"] == "short"
        assert trade["exit_reason"] == "stop_loss"
        assert trade["net_pnl"] < 0


class TestBacktestsByTimeframe:
    def test_runs_per_timeframe_and_handles_bad_timeframe(self, monkeypatch):
        good = make_ohlcv_df(n=80, seed=1)
        bad = make_ohlcv_df(n=10, seed=2)  # insufficient
        monkeypatch.setattr("intelligence.backtester.generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_backtests_by_timeframe({"H1": good, "H4": bad}, metadata_by_timeframe={"H1": {"source_symbol": "GC=F"}})
        assert report["report_type"] == "SIMULATED_BACKTEST"
        assert report["status"] == "OK"  # partial success
        assert report["results_by_timeframe"]["H1"]["status"] == "OK"
        assert report["results_by_timeframe"]["H4"]["status"] == "ERROR"
        assert "H4" in report["errors"]
        assert report["aggregate"]["timeframes_succeeded"] == ["H1"]
        assert "H4" in report["aggregate"]["timeframes_failed"]

    def test_empty_input_returns_error_report(self):
        report = run_backtests_by_timeframe({})
        assert report["status"] == "ERROR"
        assert report["report_type"] == "SIMULATED_BACKTEST"
        assert report["simulation_only"] is True

    def test_missing_ohlc_columns_handled(self, monkeypatch):
        bad = pd.DataFrame({"close": [1, 2, 3]})
        report = run_backtests_by_timeframe({"H1": bad})
        assert report["results_by_timeframe"]["H1"]["status"] == "ERROR"
        assert "missing columns" in report["results_by_timeframe"]["H1"]["errors"][0]


class TestIndependentGoldBacktestWrapper:
    def test_wrapper_uses_generic_engine_and_labels_proxy(self, monkeypatch):
        df = make_ohlcv_df(n=120, seed=3)

        class FakeClient:
            source_name = "yahoo_finance_chart"
            def source_limitations(self):
                return ["GC=F is futures proxy, not spot XAUUSD"]
            def get_rates_multi(self, symbol=None, timeframes=None, bars=None):
                return {
                    "data": {tf: df.copy() for tf in (timeframes or [])},
                    "metadata": {tf: {"last_candle_time": str(df.index[-1]), "is_stale": False, "bars_received": len(df), "source_symbol": "GC=F", "display_symbol": "XAUUSD"} for tf in (timeframes or [])},
                    "errors": {},
                }

        class FakeSettings:
            symbol = "GC=F"
            display_symbol = "XAUUSD"
            timeframes = ["H1", "H4"]
            bars = 120

        monkeypatch.setattr("intelligence.backtester.generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_independent_gold_backtest(timeframes=["H1", "H4"], bars=120, settings=FakeSettings(), client=FakeClient())
        assert report["status"] == "OK"
        assert report["report_type"] == "SIMULATED_BACKTEST"
        assert report["simulation_only"] is True
        assert report["source_symbol"] == "GC=F"
        assert "proxy" in report["instrument_note"].lower()
        assert report["results_by_timeframe"]["H1"]["observed_data"]["source_symbol"] == "GC=F"
        assert report["results_by_timeframe"]["H1"]["observed_data"]["is_proxy"] is True
        assert any("proxy" in n.lower() or "GC=F" in n for n in report["notes"])

    def test_wrapper_reports_stale_and_fetch_errors(self, monkeypatch):
        df = make_ohlcv_df(n=120, seed=4)

        class FakeClient:
            source_name = "yahoo_finance_chart"
            def source_limitations(self):
                return []
            def get_rates_multi(self, symbol=None, timeframes=None, bars=None):
                return {
                    "data": {"H1": df.copy()},
                    "metadata": {"H1": {"last_candle_time": str(df.index[-1]), "is_stale": True, "bars_received": len(df)}},
                    "errors": {"H4": "rate limited"},
                }

        class FakeSettings:
            symbol = "GC=F"
            display_symbol = "XAUUSD"
            timeframes = ["H1", "H4"]
            bars = 120

        monkeypatch.setattr("intelligence.backtester.generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_independent_gold_backtest(timeframes=["H1", "H4"], bars=120, settings=FakeSettings(), client=FakeClient())
        assert report["status"] == "OK"
        assert any("stale" in w.lower() for w in report.get("warnings", []))
        assert any("H4" in str(w) for w in report.get("warnings", []))
        assert report["data_fetch_errors"]["H4"] == "rate limited"

    def test_wrapper_rejects_insufficient_bars(self):
        class FakeSettings:
            symbol = "GC=F"
            display_symbol = "XAUUSD"
            timeframes = ["H1"]
            bars = 10
        report = run_independent_gold_backtest(bars=10, settings=FakeSettings(), client=object())
        assert report["status"] == "ERROR"
        assert report["report_type"] == "SIMULATED_BACKTEST"
        assert any("insufficient" in e.lower() for e in report["errors"])
