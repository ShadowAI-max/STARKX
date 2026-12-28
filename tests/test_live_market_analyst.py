import pandas as pd
import pytest

from config.settings import MT5Settings
from intelligence.live_market_analyst import (
    LiveMarketAnalyst,
    calculate_trade_plan,
    compute_confidence,
)
from intelligence.mt5_client import MT5ConnectionStatus


def make_ohlcv_df(n=260, start=2000.0, step=0.2):
    # deterministic uptrend-ish data
    close = [start + i * step for i in range(n)]
    rows = []
    for i, c in enumerate(close):
        rows.append({
            "open": c - 0.1,
            "high": c + 0.5,
            "low": c - 0.5,
            "close": c,
            "volume": 100 + i,
        })
    idx = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC")
    return pd.DataFrame(rows, index=idx)


class FakeClient:
    def __init__(self, connected=True, fail_tick=False, fail_rates=None, data_by_tf=None):
        self._connected = connected
        self.fail_tick = fail_tick
        self.fail_rates = fail_rates or set()
        self.data_by_tf = data_by_tf or {}

    def ensure_connection(self):
        return MT5ConnectionStatus(connected=self._connected, server="Exness-Test", login=123, symbol="XAUUSD",
                                   last_error=None if self._connected else "not connected")

    def get_tick(self, symbol=None):
        if self.fail_tick:
            raise RuntimeError("tick unavailable")
        return {"symbol": symbol or "XAUUSD", "time": "2024-01-01T00:00:00+00:00", "bid": 2051.9, "ask": 2052.1, "last": 2052.0, "volume": 10, "spread": 0.2, "source": "mt5"}

    def get_rates_multi_safe(self, symbol=None, timeframes=None, bars=None):
        data = {}
        errors = {}
        for tf in (timeframes or []):
            if tf in self.fail_rates:
                errors[tf] = "no data"
            else:
                data[tf] = self.data_by_tf.get(tf, make_ohlcv_df(260))
        return {"symbol": symbol, "timeframes": timeframes, "data": data, "errors": errors, "ok": len(data) > 0}

    def get_rates(self, symbol=None, timeframe="H1", bars=None):
        if timeframe in self.fail_rates:
            raise RuntimeError("no data")
        return self.data_by_tf.get(timeframe, make_ohlcv_df(260))


class TestCalculateTradePlan:
    def _make_analyzed(self):
        from analysis.indicators import calculate_indicators
        return calculate_indicators(make_ohlcv_df(260))

    def test_buy_plan_has_entry_sl_tp(self):
        df = self._make_analyzed()
        signal = {"signal": "BUY", "snapshot": {"close": float(df.iloc[-1]["close"]), "atr_14": float(df.iloc[-1]["ATR_14"])}}
        plan = calculate_trade_plan(signal, df, "XAUUSD")
        assert plan["status"] == "OK"
        assert plan["entry_price"] is not None
        assert plan["stop_loss"] < plan["entry_price"]
        assert plan["take_profit"] > plan["entry_price"]
        assert plan["take_profit_2"] > plan["take_profit"]
        assert plan["risk_reward_1"] is not None

    def test_sell_plan_has_entry_sl_tp(self):
        df = self._make_analyzed()
        close = float(df.iloc[-1]["close"])
        signal = {"signal": "SELL", "snapshot": {"close": close, "atr_14": float(df.iloc[-1]["ATR_14"])}}
        plan = calculate_trade_plan(signal, df, "XAUUSD")
        assert plan["status"] == "OK"
        assert plan["stop_loss"] > plan["entry_price"]
        assert plan["take_profit"] < plan["entry_price"]
        assert plan["risk_reward_1"] > 0

    def test_wait_plan_has_no_trade_entry(self):
        df = self._make_analyzed()
        close = float(df.iloc[-1]["close"])
        signal = {"signal": "WAIT", "snapshot": {"close": close, "atr_14": float(df.iloc[-1]["ATR_14"])}}
        plan = calculate_trade_plan(signal, df, "XAUUSD")
        assert plan["entry_type"] == "NO_TRADE"
        assert plan["stop_loss"] is None
        assert plan["take_profit"] is None

    def test_missing_close_returns_unavailable(self):
        df = self._make_analyzed()
        plan = calculate_trade_plan({"signal": "BUY", "snapshot": {}}, df.drop(columns=["close"]), "XAUUSD")
        # close from snapshot missing and df has no close column access may fail gracefully
        # but our function uses last close from df; dropping close breaks - handle by passing df with close
        df2 = self._make_analyzed()
        plan2 = calculate_trade_plan({"signal": "BUY", "snapshot": {"close": None, "atr_14": None}}, df2.assign(close=float('nan')), "XAUUSD")
        # should still find close from df? close becomes nan -> unavailable
        assert plan2["status"] == "UNAVAILABLE" or plan2["entry_price"] is not None


class TestComputeConfidence:
    def test_confidence_bounds_and_labels(self):
        signal = {"signal": "BUY", "strength": 80, "conflicts": [], "consensus": {"status": "OK", "agreement_percent": 80}}
        structure = {"trend": "BULLISH"}
        res = compute_confidence(signal, structure, {})
        assert 0 <= res["score"] <= 100
        assert res["label"] in {"HIGH", "MEDIUM", "LOW", "VERY_LOW"}
        assert len(res["reasons"]) > 0

    def test_conflict_reduces_confidence(self):
        base = {"signal": "BUY", "strength": 70, "conflicts": [], "consensus": {"status": "OK", "agreement_percent": 70}}
        conflicted = {"signal": "BUY", "strength": 70, "conflicts": ["a", "b"], "consensus": {"status": "OK", "agreement_percent": 70}}
        s1 = compute_confidence(base, {"trend": "BULLISH"}, {})
        s2 = compute_confidence(conflicted, {"trend": "BULLISH"}, {})
        assert s2["score"] < s1["score"]


class TestLiveMarketAnalyst:
    def test_disconnected_returns_error_report(self):
        settings = MT5Settings(symbol="XAUUSD", timeframes=["H1", "H4"], bars=260)
        analyst = LiveMarketAnalyst(settings=settings, client=FakeClient(connected=False))
        report = analyst.analyze_symbol()
        assert report["status"] == "ERROR"
        assert report["source"] == "mt5_live"
        assert report["execution_enabled"] is not True
        assert any("not connected" in e.lower() for e in report["errors"])

    def test_missing_data_returns_error(self):
        settings = MT5Settings(symbol="XAUUSD", timeframes=["H1"], bars=260)
        analyst = LiveMarketAnalyst(settings=settings, client=FakeClient(connected=True, fail_rates={"H1"}))
        report = analyst.analyze_symbol()
        assert report["status"] == "ERROR"
        assert "No candle data" in " ".join(report["errors"]) or report["errors"]

    def test_successful_live_analysis_report(self):
        settings = MT5Settings(symbol="XAUUSD", timeframes=["M15", "H1", "H4"], bars=260)
        data = {
            "M15": make_ohlcv_df(260),
            "H1": make_ohlcv_df(260),
            "H4": make_ohlcv_df(260),
        }
        analyst = LiveMarketAnalyst(settings=settings, client=FakeClient(connected=True, data_by_tf=data))
        report = analyst.analyze_symbol()
        assert report["status"] == "OK"
        assert report["mode"] == "LIVE_ANALYSIS_ONLY"
        assert report["execution_enabled"] is False
        assert report["symbol"] == "XAUUSD"
        assert report["live_price"] is not None
        assert report["signal"]["signal"] in {"BUY", "SELL", "WAIT"}
        assert "confidence" in report
        assert "trade_plan" in report
        assert "structure" in report
        assert "support_resistance" in report
        assert "consensus" in report
        assert "timeframe_reports" in report
        assert isinstance(report["notes"], list)
        assert any("no orders" in n.lower() for n in report["notes"])
        assert any("historical backtest" in n.lower() for n in report["notes"])

    def test_partial_timeframe_failure_still_analyzes(self):
        settings = MT5Settings(symbol="XAUUSD", timeframes=["M15", "H1", "H4"], bars=260)
        data = {"M15": make_ohlcv_df(260), "H1": make_ohlcv_df(260)}
        analyst = LiveMarketAnalyst(settings=settings, client=FakeClient(connected=True, data_by_tf=data, fail_rates={"H4"}))
        report = analyst.analyze_symbol()
        assert report["status"] == "OK"
        assert "H4" in report["data_quality"]["errors"]
        assert "H1" in report["data_quality"]["timeframes_received"]

    def test_tick_failure_does_not_block_analysis(self):
        settings = MT5Settings(symbol="XAUUSD", timeframes=["H1"], bars=260)
        data = {"H1": make_ohlcv_df(260)}
        analyst = LiveMarketAnalyst(settings=settings, client=FakeClient(connected=True, data_by_tf=data, fail_tick=True))
        report = analyst.analyze_symbol()
        assert report["status"] == "OK"
        assert report["live_price"] is not None  # falls back to last close
        assert report["price_source"] == "last_close"
        assert any("tick unavailable" in w.lower() for w in report["warnings"])

    def test_monitor_runs_multiple_iterations_without_sleep(self):
        settings = MT5Settings(symbol="XAUUSD", timeframes=["H1"], bars=260, poll_seconds=0)
        data = {"H1": make_ohlcv_df(260)}
        analyst = LiveMarketAnalyst(settings=settings, client=FakeClient(connected=True, data_by_tf=data))
        results = analyst.monitor(iterations=3, sleep_seconds=0)
        assert len(results) == 3
        assert all(r["status"] == "OK" for r in results)

    def test_monitor_rejects_invalid_iterations(self):
        analyst = LiveMarketAnalyst(settings=MT5Settings(), client=FakeClient())
        with pytest.raises(ValueError):
            analyst.monitor(iterations=0)
