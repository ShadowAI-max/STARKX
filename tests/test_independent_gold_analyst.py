import pandas as pd

from intelligence.independent_gold_analyst import IndependentGoldAnalyst, calculate_trade_plan, compute_confidence
from intelligence.independent_gold_data import IndependentGoldDataSettings


def make_ohlcv_df(n=260, start=2000.0, step=0.2):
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


class FakeDataClient:
    def __init__(self, data_by_tf=None, errors=None, stale_tfs=None):
        self.source_name = "fake_free_source"
        self.settings = IndependentGoldDataSettings()
        self.data_by_tf = data_by_tf or {}
        self.errors = errors or {}
        self.stale_tfs = set(stale_tfs or [])

    def source_limitations(self):
        return [
            "Free public data source (test fake).",
            "Not broker spot XAUUSD.",
            "No missing data fabricated.",
        ]

    def get_rates_multi(self, symbol=None, timeframes=None, bars=None):
        data = {}
        metadata = {}
        errors = {}
        for tf in (timeframes or []):
            if tf in self.errors:
                errors[tf] = self.errors[tf]
                continue
            df = self.data_by_tf.get(tf, make_ohlcv_df(bars or 260))
            data[tf] = df
            last = df.index[-1]
            metadata[tf] = {
                "status": "OK",
                "source": self.source_name,
                "source_symbol": "GC=F",
                "display_symbol": "XAUUSD",
                "timeframe": tf,
                "bars_requested": bars,
                "bars_received": len(df),
                "last_candle_time": last.isoformat(),
                "age_seconds": 99999 if tf in self.stale_tfs else 60,
                "max_age_seconds": 3600,
                "is_stale": tf in self.stale_tfs,
                "is_live_source": False,
                "price_type": "gold_futures_proxy",
            }
        return {"status": "OK" if data else "ERROR", "data": data, "metadata": metadata, "errors": errors, "ok": bool(data)}


class TestIndependentTradePlan:
    def _make_analyzed(self):
        from analysis.indicators import calculate_indicators
        return calculate_indicators(make_ohlcv_df(260))

    def test_buy_plan_hypothetical_has_levels(self):
        df = self._make_analyzed()
        close = float(df.iloc[-1]["close"])
        plan = calculate_trade_plan({"signal": "BUY", "snapshot": {"close": close, "atr_14": float(df.iloc[-1]["ATR_14"])}}, df, "XAUUSD")
        assert plan["status"] == "OK"
        assert plan["is_hypothetical"] is True
        assert plan["stop_loss"] < plan["entry_price"] < plan["take_profit"] < plan["take_profit_2"]
        assert plan["risk_reward_1"] > 0

    def test_sell_plan_hypothetical_has_levels(self):
        df = self._make_analyzed()
        close = float(df.iloc[-1]["close"])
        plan = calculate_trade_plan({"signal": "SELL", "snapshot": {"close": close, "atr_14": float(df.iloc[-1]["ATR_14"])}}, df, "XAUUSD")
        assert plan["is_hypothetical"] is True
        assert plan["stop_loss"] > plan["entry_price"] > plan["take_profit"]

    def test_wait_plan_no_trade(self):
        df = self._make_analyzed()
        close = float(df.iloc[-1]["close"])
        plan = calculate_trade_plan({"signal": "WAIT", "snapshot": {"close": close, "atr_14": 1.0}}, df, "XAUUSD")
        assert plan["entry_type"] == "NO_TRADE"
        assert plan["stop_loss"] is None

    def test_missing_close_unavailable(self):
        df = self._make_analyzed().assign(close=float('nan'))
        plan = calculate_trade_plan({"signal": "BUY", "snapshot": {"close": None, "atr_14": None}}, df, "XAUUSD")
        assert plan["status"] == "UNAVAILABLE"


class TestIndependentGoldAnalyst:
    def _settings(self):
        return IndependentGoldDataSettings(symbol="GC=F", display_symbol="XAUUSD", timeframes=["M15", "H1", "H4", "D1"], bars=260)

    def test_successful_report(self):
        settings = self._settings()
        data = {tf: make_ohlcv_df(260) for tf in settings.timeframes}
        analyst = IndependentGoldAnalyst(settings=settings, client=FakeDataClient(data_by_tf=data))
        report = analyst.analyze_symbol()

        assert report["status"] == "OK"
        assert report["mode"] == "INDEPENDENT_GOLD_ANALYSIS"
        assert report["source"] == "fake_free_source"
        assert report["execution_enabled"] is False
        assert report["symbol"] == "XAUUSD"
        assert report["latest_price"]["price"] is not None
        assert report["latest_price"]["price_basis"] == "last_candle_close"
        assert report["latest_price"]["is_live_source"] is False
        assert report["signal"]["signal"] in {"BUY", "SELL", "WAIT"}
        assert isinstance(report["signal"]["reasons"], list)
        assert len(report["signal"]["reasons"]) > 0
        assert "snapshot" in report["signal"]
        assert "trade_plan" in report
        assert report["trade_plan"]["is_hypothetical"] is True
        assert "evidence" in report
        assert report["evidence"]["indicator_snapshot"]
        assert report["evidence"]["signal_reasons"]
        assert "support_resistance" in report
        assert "consensus" in report
        assert "smart_money_concepts" in report
        assert report["smart_money_concepts"]["fair_value_gaps"]["status"] == "ANALYZED"
        assert report["smart_money_concepts"]["order_blocks"]["status"] == "ANALYZED"
        assert report["smart_money_concepts"]["premium_discount"]["status"] == "ANALYZED"
        assert "notes" in report
        assert any("no orders" in n.lower() for n in report["notes"])
        assert any("historical backtest" in n.lower() for n in report["notes"])

    def test_partial_timeframe_failure_still_analyzes(self):
        settings = self._settings()
        data = {"M15": make_ohlcv_df(260), "H1": make_ohlcv_df(260), "D1": make_ohlcv_df(260)}
        analyst = IndependentGoldAnalyst(settings=settings, client=FakeDataClient(data_by_tf=data, errors={"H4": "down"}))
        report = analyst.analyze_symbol()
        assert report["status"] == "OK"
        assert "H4" in report["data_quality"]["errors"]
        assert "H1" in report["data_quality"]["timeframes_received"]

    def test_stale_data_is_blocked_and_reported(self):
        settings = self._settings()
        data = {tf: make_ohlcv_df(260) for tf in settings.timeframes}
        analyst = IndependentGoldAnalyst(settings=settings, client=FakeDataClient(data_by_tf=data, stale_tfs={"H1"}))
        report = analyst.analyze_symbol()
        assert report["status"] == "DATA_UNAVAILABLE"
        assert report["market_data_status"]["is_stale"] is True
        assert "H1" in report["market_data_status"]["stale_timeframes"]
        assert any("stale" in w.lower() for w in report["warnings"])
        # Safety gate: no fresh BUY/SELL/WAIT research signal or hypothetical plan from stale data
        assert report["signal"]["signal"] == "WAIT"
        assert report["trade_plan"]["status"] == "BLOCKED_STALE_DATA"
        assert report["trade_plan"]["entry_price"] is None
        assert report["trade_plan"]["stop_loss"] is None
        assert report["trade_plan"]["take_profit"] is None
        assert any("stale" in e.lower() for e in report["errors"])

    def test_no_data_returns_error(self):
        settings = self._settings()
        analyst = IndependentGoldAnalyst(settings=settings, client=FakeDataClient(data_by_tf={}, errors={tf: "nope" for tf in settings.timeframes}))
        report = analyst.analyze_symbol()
        assert report["status"] == "ERROR"
        assert report["execution_enabled"] is False
        assert report["errors"]

    def test_insufficient_bars_rejected(self):
        settings = self._settings()
        settings.bars = 20
        analyst = IndependentGoldAnalyst(settings=settings, client=FakeDataClient(data_by_tf={}))
        report = analyst.analyze_symbol()
        assert report["status"] == "ERROR"
        assert any("insufficient bars" in e.lower() for e in report["errors"])

    def test_signal_has_evidence_for_buy_or_sell(self):
        # Force a strong uptrend to likely get BUY; if WAIT that's also valid but we check evidence shape.
        settings = self._settings()
        data = {tf: make_ohlcv_df(260, start=1000, step=1.0) for tf in settings.timeframes}
        analyst = IndependentGoldAnalyst(settings=settings, client=FakeDataClient(data_by_tf=data))
        report = analyst.analyze_symbol()
        assert report["status"] == "OK"
        sig = report["signal"]
        assert sig["signal"] in {"BUY", "SELL", "WAIT"}
        assert len(sig.get("reasons", [])) >= 1
        assert sig.get("snapshot", {}).get("close") is not None
        # evidence present
        assert report["evidence"]["indicator_snapshot"]["close"] is not None



def test_smart_money_location_adds_only_small_explainable_confluence_adjustment():
    signal = {
        "signal": "BUY",
        "strength": 60,
        "conflicts": [],
        "consensus": {"status": "OK", "agreement_percent": 80.0},
    }
    structure = {"trend": "BULLISH"}
    base = compute_confidence(signal, structure, {})
    adjusted = compute_confidence(
        signal,
        structure,
        {},
        smart_money={
            "premium_discount": {"zone": "DISCOUNT"},
            "fair_value_gaps": {"inverse_fvgs": []},
        },
    )
    assert adjusted["score"] == base["score"] + 3
    assert any("discount" in reason.lower() for reason in adjusted["reasons"])


def test_opposing_inverse_fvg_reduces_confidence_without_changing_signal():
    signal = {
        "signal": "BUY",
        "strength": 60,
        "conflicts": [],
        "consensus": {"status": "OK", "agreement_percent": 80.0},
    }
    adjusted = compute_confidence(
        signal,
        {"trend": "BULLISH"},
        {},
        smart_money={
            "premium_discount": {"zone": "EQUILIBRIUM"},
            "fair_value_gaps": {
                "inverse_fvgs": [{"inversion": "INVERTED_BEARISH", "formed_bar": 20}]
            },
        },
    )
    assert adjusted["score"] < compute_confidence(signal, {"trend": "BULLISH"}, {})["score"]
    assert any("inverse fvg is bearish" in reason.lower() for reason in adjusted["reasons"])



def test_fvg_and_order_block_confluence_adjust_score_but_do_not_change_signal():
    signal = {
        "signal": "BUY",
        "strength": 60,
        "conflicts": [],
        "consensus": {"status": "OK", "agreement_percent": 80.0},
    }
    structure = {"trend": "BULLISH"}
    base = compute_confidence(signal, structure, {})
    adjusted = compute_confidence(
        signal,
        structure,
        {},
        smart_money={
            "premium_discount": {"zone": "EQUILIBRIUM"},
            "fair_value_gaps": {
                "bullish_gaps": [{"direction": "BULLISH", "status": "OPEN", "formed_bar": 25}],
                "bearish_gaps": [],
                "inverse_fvgs": [],
            },
            "order_blocks": {
                "bullish_order_blocks": [{"direction": "BULLISH", "status": "UNMITIGATED"}],
                "bearish_order_blocks": [],
            },
        },
    )
    assert adjusted["score"] == base["score"] + 4
    assert signal["signal"] == "BUY"
    assert any("fvg supports" in reason.lower() for reason in adjusted["reasons"])
    assert any("order-block candidate supports" in reason.lower() for reason in adjusted["reasons"])



def test_directional_liquidity_sweep_adds_small_confluence_adjustment():
    signal = {
        "signal": "BUY",
        "strength": 60,
        "conflicts": [],
        "consensus": {"status": "OK", "agreement_percent": 80.0},
    }
    base = compute_confidence(signal, {"trend": "BULLISH"}, {})
    adjusted = compute_confidence(
        signal,
        {"trend": "BULLISH"},
        {},
        smart_money={
            "liquidity_sweeps": {
                "classification": "POTENTIAL_DOWNSIDE_LIQUIDITY_SWEEP"
            }
        },
    )
    assert adjusted["score"] == base["score"] + 3
    assert any("downside liquidity sweep" in reason.lower() for reason in adjusted["reasons"])



def test_buy_trade_plan_prefers_nearby_bullish_fvg_retest_zone():
    df = TestIndependentTradePlan()._make_analyzed()
    close = float(df.iloc[-1]["close"])
    atr = float(df.iloc[-1]["ATR_14"])
    zone_high = close - max(0.5, atr * 0.25)
    zone_low = zone_high - 0.5
    plan = calculate_trade_plan(
        {"signal": "BUY", "snapshot": {"close": close, "atr_14": atr}},
        df,
        "XAUUSD",
        smart_money={
            "fair_value_gaps": {
                "bullish_gaps": [{
                    "direction": "BULLISH", "status": "OPEN",
                    "lower": zone_low, "upper": zone_high, "formed_bar": 250,
                }],
                "bearish_gaps": [],
            },
            "order_blocks": {"bullish_order_blocks": [], "bearish_order_blocks": []},
        },
    )
    assert plan["entry_type"] == "FVG_RETEST_REFERENCE"
    assert plan["entry_zone_low"] == zone_low
    assert plan["entry_zone_high"] == zone_high
    assert plan["entry_zone_low"] <= plan["entry_price"] <= plan["entry_zone_high"]
    assert plan["stop_loss"] < plan["entry_price"] < plan["take_profit"]


def test_trade_plan_falls_back_to_latest_close_when_no_nearby_smc_zone():
    df = TestIndependentTradePlan()._make_analyzed()
    close = float(df.iloc[-1]["close"])
    atr = float(df.iloc[-1]["ATR_14"])
    plan = calculate_trade_plan(
        {"signal": "BUY", "snapshot": {"close": close, "atr_14": atr}},
        df,
        "XAUUSD",
        smart_money={
            "fair_value_gaps": {"bullish_gaps": [], "bearish_gaps": []},
            "order_blocks": {"bullish_order_blocks": [], "bearish_order_blocks": []},
        },
    )
    assert plan["entry_type"] == "LATEST_CLOSE_REFERENCE"
    assert plan["entry_price"] == close
    assert plan["entry_zone_low"] is None
    assert plan["entry_zone_high"] is None
