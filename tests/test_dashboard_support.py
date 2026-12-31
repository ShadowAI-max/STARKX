from app.dashboard_support import (
    get_market_registry,
    get_mode_options,
    format_age_seconds,
    freshness_label,
    normalize_report_for_display,
    build_signal_display_payload,
    make_refresh_state_key,
    default_refresh_state,
    can_start_refresh,
    classify_refresh_error,
    mark_report_stale,
    age_seconds_from_iso,
)


def test_market_registry_contains_planned_and_implemented():
    reg = get_market_registry()
    keys = {m.key for m in reg}
    assert {"gold", "forex", "silver", "indices", "commodities", "crypto"}.issubset(keys)
    gold = next(m for m in reg if m.key == "gold")
    assert gold.implemented is True
    assert any(i.implemented for i in gold.instruments)
    forex = next(m for m in reg if m.key == "forex")
    assert forex.implemented is False


def test_mode_options_include_independent_and_legacy():
    modes = get_mode_options()
    keys = {m["key"] for m in modes}
    assert "independent_gold" in keys
    assert "legacy_mt5" in keys


def test_format_age_and_freshness():
    assert format_age_seconds(65) == "1m 5s"
    assert "STALE" in freshness_label(True, 120, 60)
    assert "FRESH" in freshness_label(False, 30, 60)
    assert freshness_label(None) == "UNKNOWN"


def test_normalize_independent_report_display():
    report = {
        "mode": "INDEPENDENT_GOLD_ANALYSIS",
        "source": "yahoo_finance_chart",
        "live_price": 2000.5,
        "latest_price": {"price_time": "2026-01-01T00:00:00Z"},
        "market_data_status": {"is_stale": True, "age_seconds": 999, "last_candle_time": "2026-01-01T00:00:00Z"},
        "status": "OK",
        "errors": [],
    }
    out = normalize_report_for_display(report, "independent_gold")
    assert out["display_mode"] == "INDEPENDENT_GOLD"
    assert out["display_is_stale"] is True
    assert out["display_last_candle_time"] == "2026-01-01T00:00:00Z"


def test_refresh_state_key_and_defaults():
    key = make_refresh_state_key("independent_gold", "gold", "xauusd_independent")
    assert key == "independent_gold::gold::xauusd_independent"
    state = default_refresh_state()
    assert state["last_successful_report"] is None
    assert state["refresh_inflight"] is False
    assert "last_refresh_error" in state


def test_can_start_refresh_blocks_inflight_and_cooldown():
    state = default_refresh_state()
    state["refresh_inflight"] = True
    ok, reason = can_start_refresh(state, min_interval_seconds=30, now_ts=1000.0)
    assert ok is False
    assert "in progress" in reason.lower()

    state = default_refresh_state()
    state["last_refresh_attempt_at"] = "2026-01-01T00:00:00+00:00"
    ok, reason = can_start_refresh(state, min_interval_seconds=30, now_ts=__import__("datetime").datetime(2026,1,1,0,0,10,tzinfo=__import__("datetime").timezone.utc).timestamp())
    assert ok is False
    assert "cooldown" in reason.lower()


def test_classify_refresh_error_and_mark_stale():
    assert classify_refresh_error(Exception("HTTP 429 too many requests")) == "RATE_LIMIT"
    assert classify_refresh_error(TimeoutError("timed out")) == "TEMPORARY_PROVIDER_FAILURE"
    stale = mark_report_stale({
        "status": "OK",
        "live_price": 2000.0,
        "market_data_status": {"is_stale": False},
        "signal": {"signal": "BUY", "snapshot": {"close": 2000.0}},
        "trade_plan": {"status": "OK", "entry_price": 2000.0, "entry_zone_low": 1999.0, "entry_zone_high": 2001.0, "entry_zone_source": "Fair Value Gap", "entry_type": "FVG_RETEST_REFERENCE", "stop_loss": 1990.0, "take_profit": 2020.0},
        "confidence": {"score": 80},
        "warnings": [],
    }, "old")
    assert stale["status"] == "DATA_UNAVAILABLE"
    assert stale["market_data_status"]["is_stale"] is True
    assert stale["signal"]["signal"] == "WAIT"
    assert stale["signal"]["snapshot"] == {}
    assert stale["trade_plan"]["status"] == "BLOCKED_STALE_DATA"
    assert stale["trade_plan"]["entry_price"] is None
    assert stale["trade_plan"]["stop_loss"] is None
    assert stale["trade_plan"]["take_profit"] is None
    assert stale["confidence"]["label"] == "UNAVAILABLE"
    assert "old" in stale["warnings"]


def test_age_seconds_from_iso():
    age = age_seconds_from_iso("2026-01-01T00:00:00+00:00", now=__import__("datetime").datetime(2026,1,1,0,1,0,tzinfo=__import__("datetime").timezone.utc))
    assert age == 60.0


def test_signal_display_payload_exposes_only_valid_directional_plan():
    report = {
        "status": "OK",
        "market_data_status": {"is_stale": False},
        "signal": {
            "signal": "BUY", "strength": 78,
            "reasons": ["Bullish structure", "Timeframes aligned"],
            "conflicts": [], "risk_warnings": ["Research only"],
        },
        "confidence": {"score": 82, "label": "HIGH"},
        "trade_plan": {
            "status": "OK", "entry_price": 2000.0,
            "entry_zone_low": 1999.0, "entry_zone_high": 2001.0,
            "entry_zone_source": "Fair Value Gap", "entry_type": "FVG_RETEST_REFERENCE",
            "stop_loss": 1990.0,
            "take_profit": 2015.0, "take_profit_2": 2020.0,
            "risk_reward_1": 1.5, "risk_reward_2": 2.0,
            "notes": ["Hypothetical levels"],
        },
    }
    payload = build_signal_display_payload(report)
    assert payload["signal"] == "BUY"
    assert payload["plan_available"] is True
    assert payload["entry_price"] == 2000.0
    assert payload["entry_zone_low"] == 1999.0
    assert payload["entry_zone_high"] == 2001.0
    assert payload["entry_zone_source"] == "Fair Value Gap"
    assert payload["stop_loss"] == 1990.0
    assert payload["take_profit"] == 2015.0
    assert payload["strength"] == 78
    assert payload["confidence_score"] == 82


def test_signal_display_payload_blocks_stale_directional_signal_and_levels():
    report = {
        "status": "DATA_UNAVAILABLE",
        "market_data_status": {"is_stale": True},
        "signal": {"signal": "SELL", "strength": 91, "reasons": ["Old signal"]},
        "confidence": {"score": 90, "label": "HIGH"},
        "trade_plan": {
            "status": "OK", "entry_price": 2000.0, "stop_loss": 2010.0,
            "take_profit": 1985.0,
        },
    }
    payload = build_signal_display_payload(report)
    assert payload["signal"] == "WAIT"
    assert payload["blocked"] is True
    assert payload["plan_available"] is False
    assert payload["entry_price"] is None
    assert payload["stop_loss"] is None
    assert payload["confidence_score"] is None
    assert "stale" in payload["reasons"][0].lower()


def test_signal_display_payload_rejects_misordered_or_nonfinite_plan():
    report = {
        "status": "OK",
        "signal": {"signal": "BUY", "strength": 60},
        "confidence": {"score": 55, "label": "MEDIUM"},
        "trade_plan": {
            "status": "OK", "entry_price": 2000.0, "stop_loss": 2005.0,
            "take_profit": float("nan"),
        },
    }
    payload = build_signal_display_payload(report)
    assert payload["signal"] == "BUY"
    assert payload["plan_available"] is False
    assert payload["entry_price"] is None



def test_signal_display_payload_rejects_second_target_on_wrong_side():
    report = {
        "status": "OK",
        "signal": {"signal": "BUY", "strength": 60},
        "trade_plan": {
            "status": "OK", "entry_price": 2000.0, "stop_loss": 1990.0,
            "take_profit": 2015.0, "take_profit_2": 2010.0,
        },
    }
    payload = build_signal_display_payload(report)
    assert payload["plan_available"] is False
    assert payload["entry_price"] is None
