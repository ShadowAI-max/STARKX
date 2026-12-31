"""
Dashboard support helpers for STARKX.

Keeps UI-facing mode/market selection reusable so additional markets can be
added later without rewriting the dashboard. This module contains no execution
logic and no broker/data-source side effects beyond formatting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import time


@dataclass(frozen=True)
class InstrumentOption:
    key: str
    label: str
    symbol: str
    implemented: bool = False
    note: str = ""


@dataclass(frozen=True)
class MarketOption:
    key: str
    label: str
    instruments: List[InstrumentOption] = field(default_factory=list)
    implemented: bool = False
    note: str = ""


def get_market_registry() -> List[MarketOption]:
    """Return the dashboard market registry.

    Only Gold / Independent Gold is implemented in this phase.
    Other markets are visible as planned placeholders for architecture only.
    """
    return [
        MarketOption(
            key="gold",
            label="Gold",
            implemented=True,
            note="Implemented: Independent free-source analysis (GC=F proxy).",
            instruments=[
                InstrumentOption(
                    key="xauusd_independent",
                    label="XAUUSD (Independent, GC=F proxy)",
                    symbol="XAUUSD",
                    implemented=True,
                    note="Uses Yahoo Finance public chart endpoint GC=F as a futures proxy. Not exact spot XAUUSD.",
                ),
                InstrumentOption(
                    key="xauusd_mt5_legacy",
                    label="XAUUSD (Legacy MT5)",
                    symbol="XAUUSD",
                    implemented=True,
                    note="Legacy MT5 live-analysis mode (requires local MT5 terminal/credentials).",
                ),
            ],
        ),
        MarketOption(key="forex", label="Forex", implemented=False, note="Planned - not implemented.", instruments=[
            InstrumentOption(key="eurusd", label="EURUSD", symbol="EURUSD", note="Planned - not implemented.")
        ]),
        MarketOption(key="silver", label="Silver", implemented=False, note="Planned - not implemented.", instruments=[
            InstrumentOption(key="xagusd", label="XAGUSD", symbol="XAGUSD", note="Planned - not implemented.")
        ]),
        MarketOption(key="indices", label="Indices", implemented=False, note="Planned - not implemented.", instruments=[
            InstrumentOption(key="us30", label="US30", symbol="US30", note="Planned - not implemented.")
        ]),
        MarketOption(key="commodities", label="Commodities", implemented=False, note="Planned - not implemented.", instruments=[
            InstrumentOption(key="oil", label="Crude Oil", symbol="USOIL", note="Planned - not implemented.")
        ]),
        MarketOption(key="crypto", label="Crypto", implemented=False, note="Planned - not implemented.", instruments=[
            InstrumentOption(key="btcusd", label="BTCUSD", symbol="BTCUSD", note="Planned - not implemented.")
        ]),
    ]


def get_mode_options() -> List[Dict[str, str]]:
    """Dashboard analysis modes. Both implemented; no execution in either mode."""
    return [
        {
            "key": "independent_gold",
            "label": "Independent Gold (Free Source)",
            "description": "Free public data source (Yahoo Finance GC=F proxy). No MT5. Research-only.",
        },
        {
            "key": "legacy_mt5",
            "label": "Legacy MT5 (Local Terminal)",
            "description": "Existing MT5 live-analysis mode. Requires local MT5 terminal/credentials. Research-only.",
        },
    ]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso_datetime(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def age_seconds_from_iso(value: Any, now: Optional[datetime] = None) -> Optional[float]:
    dt = parse_iso_datetime(value)
    if dt is None:
        return None
    now_dt = now or datetime.now(timezone.utc)
    age = (now_dt - dt).total_seconds()
    return age if age >= 0 else 0.0


def format_age_seconds(age_seconds: Any) -> str:
    if age_seconds is None:
        return "N/A"
    try:
        age = float(age_seconds)
    except (TypeError, ValueError):
        return "N/A"
    if age < 0:
        return "N/A"
    mins = int(age // 60)
    secs = int(age % 60)
    if mins < 60:
        return f"{mins}m {secs}s"
    hours = mins // 60
    rem_mins = mins % 60
    return f"{hours}h {rem_mins}m"


def freshness_label(is_stale: Any, age_seconds: Any = None, max_age_seconds: Any = None) -> str:
    if is_stale is True:
        age = format_age_seconds(age_seconds)
        max_age = format_age_seconds(max_age_seconds)
        return f"STALE (age {age}, limit {max_age})"
    if is_stale is False:
        age = format_age_seconds(age_seconds)
        return f"FRESH (age {age})"
    return "UNKNOWN"


def signal_badge(signal: str) -> str:
    signal = (signal or "N/A").upper()
    colors = {"BUY": "#20c997", "SELL": "#ff6b6b", "WAIT": "#f2c94c"}
    return colors.get(signal, "#e7e7e7")


def safe_get(d: Any, *keys: str, default: Any = None) -> Any:
    cur = d
    for key in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(key)
    return default if cur is None else cur


def make_refresh_state_key(mode: str, market: str, instrument: str) -> str:
    """Session-state key for per-mode/market/instrument refresh state."""
    return f"{mode}::{market}::{instrument}"


def default_refresh_state() -> Dict[str, Any]:
    return {
        "last_report": None,
        "last_successful_report": None,
        "last_successful_update_at": None,
        "last_refresh_attempt_at": None,
        "last_refresh_error": None,
        "last_refresh_error_type": None,
        "refresh_inflight": False,
        "next_scheduled_refresh_at": None,
        "last_mode": None,
    }


def can_start_refresh(state: Dict[str, Any], min_interval_seconds: int, now_ts: Optional[float] = None) -> tuple[bool, str]:
    """Prevent duplicate/concurrent refreshes and enforce cooldown."""
    now_ts = time.time() if now_ts is None else now_ts
    if state.get("refresh_inflight"):
        return False, "Refresh already in progress."
    last_attempt = state.get("last_refresh_attempt_at")
    last_attempt_dt = parse_iso_datetime(last_attempt)
    if last_attempt_dt is not None:
        elapsed = now_ts - last_attempt_dt.timestamp()
        if elapsed < max(0, int(min_interval_seconds)):
            remaining = int(max(0, int(min_interval_seconds) - elapsed))
            return False, f"Cooldown active ({remaining}s remaining)."
    return True, "OK"


def next_scheduled_refresh_iso(state: Dict[str, Any], interval_seconds: int) -> Optional[str]:
    last_success = parse_iso_datetime(state.get("last_successful_update_at"))
    if last_success is None:
        last_success = parse_iso_datetime(state.get("last_refresh_attempt_at"))
    if last_success is None:
        return None
    ts = last_success.timestamp() + max(1, int(interval_seconds))
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def classify_refresh_error(exc: Exception) -> str:
    name = exc.__class__.__name__.lower()
    msg = str(exc).lower()
    if "ratelimit" in name or "429" in msg or "rate limit" in msg or "too many requests" in msg:
        return "RATE_LIMIT"
    if "temporary" in name or "timeout" in msg or "timed out" in msg or "503" in msg or "502" in msg or "504" in msg or "unavailable" in msg:
        return "TEMPORARY_PROVIDER_FAILURE"
    if "insufficient" in msg or "invalid" in msg or "missing" in msg:
        return "DATA_INVALID"
    return "REFRESH_ERROR"


def mark_report_stale(report: Dict[str, Any], reason: str) -> Dict[str, Any]:
    """Mark a preserved report unavailable so old observations cannot look current."""
    out = dict(report or {})
    mds = dict(out.get("market_data_status") or {})
    mds["is_stale"] = True
    mds["data_quality_status"] = "STALE"
    mds["stale_reason"] = reason
    out["market_data_status"] = mds

    # A preserved snapshot is context only. Never leave its prior success state
    # or derived signal/plan visible as if it were a current result.
    out["status"] = "DATA_UNAVAILABLE"
    out["display_is_stale"] = True
    out["signal"] = {
        "signal": "WAIT",
        "bias": "NEUTRAL",
        "strength": 0,
        "confidence": 0,
        "reasons": [reason],
        "conflicts": ["Preserved report is stale; no current interpretation is available."],
        "risk_warnings": ["Do not treat preserved data as current market information."],
        "snapshot": {},
    }
    out["trade_plan"] = {
        "status": "BLOCKED_STALE_DATA",
        "signal": "WAIT",
        "entry_type": "NO_TRADE",
        "entry_price": None,
        "stop_loss": None,
        "take_profit": None,
        "take_profit_2": None,
        "risk_reward_1": None,
        "risk_reward_2": None,
        "notes": [reason],
    }
    out["confidence"] = {"score": 0, "label": "UNAVAILABLE", "reasons": [reason]}

    warnings = list(out.get("warnings") or [])
    if reason not in warnings:
        warnings.append(reason)
    out["warnings"] = warnings
    return out


def build_signal_display_payload(report: Dict[str, Any]) -> Dict[str, Any]:
    """Return a validated, display-safe signal payload; never revive stale signals."""
    report = report if isinstance(report, dict) else {}
    signal_data = report.get("signal") if isinstance(report.get("signal"), dict) else {}
    plan = report.get("trade_plan") if isinstance(report.get("trade_plan"), dict) else {}
    confidence = report.get("confidence") if isinstance(report.get("confidence"), dict) else {}
    market_data = report.get("market_data_status") if isinstance(report.get("market_data_status"), dict) else {}

    signal = str(signal_data.get("signal", "WAIT") or "WAIT").upper()
    blocked = report.get("status") != "OK" or market_data.get("is_stale") is True
    if blocked or signal not in {"BUY", "SELL", "WAIT"}:
        signal = "WAIT"

    def finite_number(value: Any) -> Optional[float]:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if number != number or number in (float("inf"), float("-inf")):
            return None
        return number

    strength = finite_number(signal_data.get("strength"))
    confidence_score = finite_number(confidence.get("score"))
    if strength is not None and not 0 <= strength <= 100:
        strength = None
    if confidence_score is not None and not 0 <= confidence_score <= 100:
        confidence_score = None
    if blocked:
        strength = None
        confidence_score = None

    entry = finite_number(plan.get("entry_price"))
    stop = finite_number(plan.get("stop_loss"))
    target = finite_number(plan.get("take_profit"))
    target_2 = finite_number(plan.get("take_profit_2"))
    risk_reward_1 = finite_number(plan.get("risk_reward_1"))
    risk_reward_2 = finite_number(plan.get("risk_reward_2"))
    zone_low = finite_number(plan.get("entry_zone_low"))
    zone_high = finite_number(plan.get("entry_zone_high"))
    zone_valid = zone_low is not None and zone_high is not None and zone_low > 0 and zone_high >= zone_low and entry is not None and zone_low <= entry <= zone_high
    prices_positive = all(value is None or value > 0 for value in (entry, stop, target, target_2))
    targets_ordered = (
        target_2 is None
        or (signal == "BUY" and target is not None and target_2 > target)
        or (signal == "SELL" and target is not None and target_2 < target)
    )
    rewards_valid = all(value is None or value > 0 for value in (risk_reward_1, risk_reward_2))

    ordered_plan = (
        plan.get("status") == "OK"
        and signal in {"BUY", "SELL"}
        and entry is not None and stop is not None and target is not None
        and prices_positive and targets_ordered and rewards_valid
        and ((signal == "BUY" and stop < entry < target)
             or (signal == "SELL" and stop > entry > target))
    )
    reasons = (
        ["Current data is unavailable or stale; no current directional signal is displayed."]
        if blocked else [str(item) for item in (signal_data.get("reasons") or []) if item]
    )
    return {
        "signal": signal,
        "blocked": blocked,
        "strength": strength,
        "confidence_score": confidence_score,
        "confidence_label": str(confidence.get("label") or "NOT_REPORTED"),
        "reasons": reasons,
        "conflicts": [str(item) for item in (signal_data.get("conflicts") or []) if item],
        "risk_warnings": [str(item) for item in (signal_data.get("risk_warnings") or []) if item],
        "plan_available": bool(ordered_plan and not blocked),
        "entry_price": entry if ordered_plan and not blocked else None,
        "entry_type": str(plan.get("entry_type") or "NOT_REPORTED") if ordered_plan and not blocked else None,
        "entry_zone_low": zone_low if ordered_plan and not blocked and zone_valid else None,
        "entry_zone_high": zone_high if ordered_plan and not blocked and zone_valid else None,
        "entry_zone_source": str(plan.get("entry_zone_source")) if ordered_plan and not blocked and zone_valid and plan.get("entry_zone_source") else None,
        "plan_basis": str(plan.get("basis") or "") if ordered_plan and not blocked else "",
        "stop_loss": stop if ordered_plan and not blocked else None,
        "take_profit": target if ordered_plan and not blocked else None,
        "take_profit_2": target_2 if ordered_plan and not blocked else None,
        "risk_reward_1": risk_reward_1 if ordered_plan and not blocked else None,
        "risk_reward_2": risk_reward_2 if ordered_plan and not blocked else None,
        "plan_notes": [str(item) for item in (plan.get("notes") or []) if item],
    }


def normalize_report_for_display(report: Dict[str, Any], mode: str) -> Dict[str, Any]:
    """Normalize common display fields across legacy MT5 and independent reports.

    Does not invent data; only maps existing fields.
    """
    mode = mode or report.get("mode", "")
    out = dict(report)
    if mode == "independent_gold" or report.get("mode") == "INDEPENDENT_GOLD_ANALYSIS":
        out["display_mode"] = "INDEPENDENT_GOLD"
        out["display_source"] = report.get("source", "independent_free_source")
        out["display_price"] = report.get("live_price")
        out["display_price_time"] = safe_get(report, "latest_price", "price_time")
        out["display_is_stale"] = safe_get(report, "market_data_status", "is_stale")
        out["display_data_quality_status"] = safe_get(report, "market_data_status", "data_quality_status")
        out["display_age_seconds"] = safe_get(report, "market_data_status", "age_seconds")
        out["display_last_candle_time"] = safe_get(report, "market_data_status", "last_candle_time")
        out["display_connection_label"] = "Source"
        out["display_connection_value"] = "DATA_UNAVAILABLE" if report.get("status") == "DATA_UNAVAILABLE" else ("OK" if report.get("status") == "OK" else "ERROR")
        out["display_source_kind"] = "Delayed/free-source proxy (not verified real-time broker data)"
    else:
        conn = report.get("connection", {}) or {}
        out["display_mode"] = report.get("mode", "LIVE_ANALYSIS_ONLY")
        out["display_source"] = report.get("source", "mt5_live")
        out["display_price"] = report.get("live_price")
        out["display_price_time"] = safe_get(report, "tick", "time")
        out["display_is_stale"] = None
        out["display_age_seconds"] = None
        out["display_last_candle_time"] = None
        out["display_connection_label"] = "MT5 Connected"
        out["display_connection_value"] = "YES" if conn.get("connected") else "NO"
        out["display_source_kind"] = "Local MT5 terminal feed (not independently verified by STARKX)"
    return out