"""
Independent XAUUSD Gold Analyst for STARKX.

Phase 2 goal:
- Deterministic, evidence-based gold analysis using a free data source.
- No MT5, no paid services, no order execution.

All outputs must separate:
- observed market data (from free source)
- derived analysis (indicators/structure/consensus)
- hypothetical trade plan (research levels only)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence
import time

import pandas as pd

from analysis.indicators import calculate_indicators
from intelligence.market_structure import detect_market_structure, detect_support_resistance
from intelligence.advanced_market_structure import analyze_advanced_market_structure
from intelligence.smart_money_concepts import analyze_smart_money_concepts
from intelligence.multi_timeframe.analyzer import analyze_timeframes
from intelligence.multi_timeframe.consensus import build_consensus
from intelligence.signal_engine import generate_signal
from intelligence.independent_gold_data import (
    IndependentGoldDataClient,
    IndependentGoldDataSettings,
    IndependentDataError,
)
from config.settings import IndependentGoldSettings as RuntimeIndependentGoldSettings


MODE = "INDEPENDENT_GOLD_ANALYSIS"
SOURCE_NAME = "independent_free_source"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _pip_size(symbol: str) -> float:
    s = (symbol or "").upper()
    if "JPY" in s:
        return 0.01
    if "XAU" in s or "GOLD" in s or "GC" in s:
        return 0.1
    return 0.0001


def _select_smc_entry_reference(
    signal: str,
    close: float,
    atr: Optional[float],
    smart_money: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Choose the nearest nearby supportive FVG/OB retest zone, if one exists."""
    if signal not in {"BUY", "SELL"}:
        return {"entry_price": close, "entry_type": "NO_TRADE", "zone_low": None, "zone_high": None, "zone_source": None}

    max_distance = (atr * 2.0) if atr is not None and atr > 0 else close * 0.005
    expected = "BULLISH" if signal == "BUY" else "BEARISH"
    candidates: List[Dict[str, Any]] = []
    smart_money = smart_money or {}
    fvg = smart_money.get("fair_value_gaps") or {}
    blocks = smart_money.get("order_blocks") or {}

    for item in (fvg.get("bullish_gaps") or []) + (fvg.get("bearish_gaps") or []):
        if item.get("direction") != expected or item.get("status") not in {"OPEN", "PARTIALLY_FILLED"}:
            continue
        lower = _safe_float(item.get("lower"))
        upper = _safe_float(item.get("upper"))
        if lower is None or upper is None or lower <= 0 or upper <= lower:
            continue
        if signal == "BUY" and lower <= close:
            distance = max(0.0, close - upper)
        elif signal == "SELL" and upper >= close:
            distance = max(0.0, lower - close)
        else:
            continue
        if distance <= max_distance:
            candidates.append({
                "distance": distance,
                "priority": 0,
                "entry_type": "FVG_RETEST_REFERENCE",
                "zone_low": lower,
                "zone_high": upper,
                "zone_source": "Fair Value Gap",
            })

    for item in (blocks.get("bullish_order_blocks") or []) + (blocks.get("bearish_order_blocks") or []):
        if item.get("direction") != expected or item.get("status") != "UNMITIGATED":
            continue
        lower = _safe_float(item.get("lower"))
        upper = _safe_float(item.get("upper"))
        if lower is None or upper is None or lower <= 0 or upper <= lower:
            continue
        if signal == "BUY" and lower <= close:
            distance = max(0.0, close - upper)
        elif signal == "SELL" and upper >= close:
            distance = max(0.0, lower - close)
        else:
            continue
        if distance <= max_distance:
            candidates.append({
                "distance": distance,
                "priority": 1,
                "entry_type": "ORDER_BLOCK_RETEST_REFERENCE",
                "zone_low": lower,
                "zone_high": upper,
                "zone_source": "Order Block",
            })

    if not candidates:
        return {
            "entry_price": close,
            "entry_type": "LATEST_CLOSE_REFERENCE",
            "zone_low": None,
            "zone_high": None,
            "zone_source": None,
        }

    selected = min(candidates, key=lambda item: (item["distance"], item["priority"]))
    selected["entry_price"] = (selected["zone_low"] + selected["zone_high"]) / 2.0
    return selected


def calculate_trade_plan(
    signal_result: Dict[str, Any],
    analyzed_df: pd.DataFrame,
    symbol: str,
    structure: Optional[Dict[str, Any]] = None,
    sr: Optional[Dict[str, Any]] = None,
    smart_money: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Calculate hypothetical entry/SL/TP references from observed OHLCV data.

    A nearby supportive FVG or unmitigated order-block zone may be used as a
    retest reference. Otherwise the latest close is used. Research only; no execution.
    """
    signal = signal_result.get("signal", "WAIT")
    snapshot = signal_result.get("snapshot", {}) or {}
    last = analyzed_df.iloc[-1]
    close = _safe_float(snapshot.get("close")) or _safe_float(last.get("close"))
    atr = _safe_float(snapshot.get("atr_14")) or _safe_float(last.get("ATR_14"))
    if close is None:
        return {
            "status": "UNAVAILABLE",
            "reason": "Missing close price from actual market data.",
            "signal": signal,
            "is_hypothetical": True,
        }

    pip = _pip_size(symbol)
    risk_distance = atr if (atr is not None and atr > 0) else close * 0.002
    risk_distance = max(risk_distance, pip)
    entry_reference = _select_smc_entry_reference(signal, close, atr, smart_money)
    entry = _safe_float(entry_reference.get("entry_price")) or close
    zone_low = _safe_float(entry_reference.get("zone_low"))
    zone_high = _safe_float(entry_reference.get("zone_high"))

    nearest_support = (sr or {}).get("nearest_support", {}) or {}
    nearest_resistance = (sr or {}).get("nearest_resistance", {}) or {}
    support_price = _safe_float(nearest_support.get("price"))
    resistance_price = _safe_float(nearest_resistance.get("price"))

    plan: Dict[str, Any] = {
        "status": "OK",
        "signal": signal,
        "is_hypothetical": True,
        "entry_type": entry_reference["entry_type"],
        "entry_price": round(entry, 6),
        "entry_zone_low": round(zone_low, 6) if zone_low is not None else None,
        "entry_zone_high": round(zone_high, 6) if zone_high is not None else None,
        "entry_zone_source": entry_reference.get("zone_source"),
        "risk_distance": round(risk_distance, 6),
        "stop_loss": None,
        "take_profit": None,
        "take_profit_2": None,
        "risk_reward_1": None,
        "risk_reward_2": None,
        "atr_14": round(atr, 6) if atr is not None else None,
        "basis": (
            "Nearest nearby supportive FVG/order-block retest zone, ATR(14), and observed support/resistance."
            if zone_low is not None
            else "Latest observed candle close, ATR(14), and observed support/resistance; no nearby supportive SMC zone qualified."
        ),
        "notes": [],
    }

    if signal == "BUY":
        sl_candidate = entry - (risk_distance * 1.2)
        if zone_low is not None:
            sl_candidate = min(sl_candidate, zone_low - max(pip * 0.5, risk_distance * 0.1))
        if support_price is not None and support_price < entry:
            sl_candidate = min(sl_candidate, support_price - (pip * 0.5))
        if sl_candidate >= entry:
            sl_candidate = entry - risk_distance
        risk = entry - sl_candidate
        tp1 = entry + (risk * 1.5)
        tp2 = entry + (risk * 2.0)
        if resistance_price is not None and resistance_price > entry:
            plan["notes"].append(f"Nearest observed resistance: {resistance_price:.6f}.")
        plan["stop_loss"] = round(sl_candidate, 6)
        plan["take_profit"] = round(tp1, 6)
        plan["take_profit_2"] = round(tp2, 6)
        plan["risk_reward_1"] = round((tp1 - entry) / risk, 3) if risk > 0 else None
        plan["risk_reward_2"] = round((tp2 - entry) / risk, 3) if risk > 0 else None
        plan["notes"].append("BUY plan is hypothetical; wait for the referenced zone retest/confirmation when an SMC zone is shown.")
    elif signal == "SELL":
        sl_candidate = entry + (risk_distance * 1.2)
        if zone_high is not None:
            sl_candidate = max(sl_candidate, zone_high + max(pip * 0.5, risk_distance * 0.1))
        if resistance_price is not None and resistance_price > entry:
            sl_candidate = max(sl_candidate, resistance_price + (pip * 0.5))
        if sl_candidate <= entry:
            sl_candidate = entry + risk_distance
        risk = sl_candidate - entry
        tp1 = entry - (risk * 1.5)
        tp2 = entry - (risk * 2.0)
        if support_price is not None and support_price < entry:
            plan["notes"].append(f"Nearest observed support: {support_price:.6f}.")
        plan["stop_loss"] = round(sl_candidate, 6)
        plan["take_profit"] = round(tp1, 6)
        plan["take_profit_2"] = round(tp2, 6)
        plan["risk_reward_1"] = round((entry - tp1) / risk, 3) if risk > 0 else None
        plan["risk_reward_2"] = round((entry - tp2) / risk, 3) if risk > 0 else None
        plan["notes"].append("SELL plan is hypothetical; wait for the referenced zone retest/confirmation when an SMC zone is shown.")
    else:
        plan["entry_type"] = "NO_TRADE"
        plan["notes"].append("WAIT signal: no trade plan. Stand aside until evidence aligns.")
        if support_price is not None:
            plan["notes"].append(f"Watch observed support: {support_price:.6f}.")
        if resistance_price is not None:
            plan["notes"].append(f"Watch observed resistance: {resistance_price:.6f}.")

    if zone_low is not None and zone_high is not None:
        plan["notes"].append(
            f"{entry_reference.get('zone_source')} retest reference zone: {zone_low:.6f}–{zone_high:.6f}."
        )
    plan["notes"].append("Hypothetical research levels only. No execution. No profit guarantee.")
    return plan


def compute_confidence(signal_result: Dict[str, Any], structure: Dict[str, Any], sr: Dict[str, Any], smart_money: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Compute a 0-100 confidence score from actual signal/structure context."""
    score = float(signal_result.get("strength", 0) or 0)
    reasons: List[str] = [f"Base signal strength: {int(score)}."]

    signal = signal_result.get("signal", "WAIT")
    trend = (structure or {}).get("trend", "NEUTRAL")
    conflicts = signal_result.get("conflicts", []) or []

    if signal == "BUY" and trend == "BULLISH":
        score += 10
        reasons.append("Market structure supports bullish bias.")
    elif signal == "SELL" and trend == "BEARISH":
        score += 10
        reasons.append("Market structure supports bearish bias.")
    elif signal in {"BUY", "SELL"} and trend == "NEUTRAL":
        score -= 5
        reasons.append("Market structure is neutral; confidence reduced.")
    elif signal == "BUY" and trend == "BEARISH":
        score -= 15
        reasons.append("Market structure conflicts with BUY signal.")
    elif signal == "SELL" and trend == "BULLISH":
        score -= 15
        reasons.append("Market structure conflicts with SELL signal.")

    consensus = signal_result.get("consensus", {}) or {}
    if consensus.get("status") == "OK":
        agreement = float(consensus.get("agreement_percent", 0) or 0)
        score += min(10.0, agreement / 20.0)
        reasons.append(f"Multi-timeframe consensus agreement: {agreement:.1f}%.")
    else:
        score -= 10
        reasons.append("Multi-timeframe consensus unavailable; confidence reduced.")

    if conflicts:
        score -= min(20.0, 5.0 * len(conflicts))
        reasons.append(f"Conflicts detected ({len(conflicts)}).")

    # Small, transparent SMC confluence adjustment. These observations never
    # create a BUY/SELL signal by themselves and are not outcome probabilities.
    smart_money = smart_money or {}
    location = (smart_money.get("premium_discount") or {}).get("zone")
    if signal == "BUY" and location == "DISCOUNT":
        score += 3
        reasons.append("Price is in the measured discount half of the recent range (SMC confluence).")
    elif signal == "SELL" and location == "PREMIUM":
        score += 3
        reasons.append("Price is in the measured premium half of the recent range (SMC confluence).")
    elif signal == "BUY" and location == "PREMIUM":
        score -= 3
        reasons.append("Price is in the measured premium half of the recent range; BUY confluence reduced.")
    elif signal == "SELL" and location == "DISCOUNT":
        score -= 3
        reasons.append("Price is in the measured discount half of the recent range; SELL confluence reduced.")

    fvg_data = smart_money.get("fair_value_gaps") or {}
    inversions = fvg_data.get("inverse_fvgs") or []
    if signal in {"BUY", "SELL"} and inversions:
        latest_inversion = inversions[-1]
        inversion = latest_inversion.get("inversion")
        if signal == "BUY" and inversion == "INVERTED_BEARISH":
            score -= 5
            reasons.append("Latest detected inverse FVG is bearish; BUY confluence reduced.")
        elif signal == "SELL" and inversion == "INVERTED_BULLISH":
            score -= 5
            reasons.append("Latest detected inverse FVG is bullish; SELL confluence reduced.")

    # Unmitigated/partially mitigated zones contribute only small confluence
    # adjustments; they never create or reverse the underlying signal.
    expected_direction = "BULLISH" if signal == "BUY" else "BEARISH"
    active_fvgs = [
        item for item in (fvg_data.get("bullish_gaps") or []) + (fvg_data.get("bearish_gaps") or [])
        if item.get("status") in {"OPEN", "PARTIALLY_FILLED"}
    ]
    if signal in {"BUY", "SELL"} and active_fvgs:
        latest_fvg = max(active_fvgs, key=lambda item: item.get("formed_bar", -1))
        if latest_fvg.get("direction") == expected_direction:
            score += 2
            reasons.append(f"Latest active {expected_direction.lower()} FVG supports directional confluence.")
        else:
            score -= 2
            reasons.append(f"Latest active {latest_fvg.get('direction', 'opposing').lower()} FVG conflicts with directional confluence.")

    ob_data = smart_money.get("order_blocks") or {}
    active_blocks = [
        item for item in (ob_data.get("bullish_order_blocks") or []) + (ob_data.get("bearish_order_blocks") or [])
        if item.get("status") in {"UNMITIGATED", "MITIGATED"}
    ]
    if signal in {"BUY", "SELL"} and active_blocks:
        latest_block = max(active_blocks, key=lambda item: item.get("displacement_at", ""))
        if latest_block.get("direction") == expected_direction:
            score += 2
            reasons.append(f"Latest active {expected_direction.lower()} order-block candidate supports confluence.")
        else:
            score -= 2
            reasons.append(f"Latest active {latest_block.get('direction', 'opposing').lower()} order-block candidate conflicts with confluence.")

    sweep = smart_money.get("liquidity_sweeps") or {}
    sweep_class = sweep.get("classification")
    if signal == "BUY" and sweep_class == "POTENTIAL_DOWNSIDE_LIQUIDITY_SWEEP":
        score += 3
        reasons.append("Potential downside liquidity sweep supports bullish reversal context.")
    elif signal == "SELL" and sweep_class == "POTENTIAL_UPSIDE_LIQUIDITY_SWEEP":
        score += 3
        reasons.append("Potential upside liquidity sweep supports bearish reversal context.")
    elif signal == "BUY" and sweep_class == "POTENTIAL_UPSIDE_LIQUIDITY_SWEEP":
        score -= 3
        reasons.append("Potential upside liquidity sweep conflicts with bullish confluence.")
    elif signal == "SELL" and sweep_class == "POTENTIAL_DOWNSIDE_LIQUIDITY_SWEEP":
        score -= 3
        reasons.append("Potential downside liquidity sweep conflicts with bearish confluence.")

    score = max(0, min(100, int(round(score))))
    if score >= 75:
        label = "HIGH"
    elif score >= 50:
        label = "MEDIUM"
    elif score >= 25:
        label = "LOW"
    else:
        label = "VERY_LOW"

    return {"score": score, "label": label, "reasons": reasons}


class IndependentGoldAnalyst:
    """Deterministic XAUUSD analyst using free market data (no MT5)."""

    def __init__(self, settings: Optional[Any] = None, client: Optional[IndependentGoldDataClient] = None):
        self.settings = settings or RuntimeIndependentGoldSettings.from_env()
        self.client = client or IndependentGoldDataClient(self.settings)

    def _error_report(self, *, symbol: str, timeframes: List[str], bars: int, errors: List[str], warnings: Optional[List[str]] = None, data_quality: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {
            "status": "ERROR",
            "timestamp": _now_iso(),
            "source": self.client.source_name,
            "mode": MODE,
            "execution_enabled": False,
            "symbol": symbol,
            "requested_symbol": symbol,
            "source_symbol": self.settings.source_symbol,
            "timeframes": timeframes,
            "bars_requested": bars,
            "warnings": warnings or [],
            "errors": errors,
            "data_quality": data_quality or {},
            "notes": [
                "Independent Gold mode uses a free public data source and does not execute trades.",
                "No price data was fabricated or interpolated.",
            ],
            "limitations": self.client.source_limitations(),
        }

    def analyze_symbol(self, symbol: Optional[str] = None, timeframes: Optional[Sequence[str]] = None, bars: Optional[int] = None) -> Dict[str, Any]:
        display_symbol = (symbol or self.settings.display_symbol or "XAUUSD").strip().upper()
        # Source symbol is controlled by settings/client (default GC=F). We keep user-facing symbol separate.
        tfs = [str(tf).upper().strip() for tf in (timeframes or self.settings.timeframes) if str(tf).strip()]
        count = int(bars or self.settings.bars)
        report: Dict[str, Any] = {
            "status": "ERROR",
            "timestamp": _now_iso(),
            "source": self.client.source_name,
            "mode": MODE,
            "execution_enabled": False,
            "symbol": display_symbol,
            "requested_symbol": display_symbol,
            "source_symbol": self.settings.source_symbol,
            "timeframes": tfs,
            "bars_requested": count,
            "warnings": [],
            "errors": [],
            "limitations": self.client.source_limitations(),
        }

        min_bars_required = 60
        if count < min_bars_required:
            report["errors"].append(f"Insufficient bars requested ({count}); minimum required is {min_bars_required}.")
            report["data_quality"] = {"timeframes_requested": tfs, "timeframes_received": [], "errors": {}, "bars_requested": count, "min_bars_required": min_bars_required}
            return report

        try:
            mtf = self.client.get_rates_multi(symbol=self.settings.source_symbol, timeframes=tfs, bars=count)
        except IndependentDataError as exc:
            report["errors"].append(f"Data source error: {exc}")
            report["data_quality"] = {"timeframes_requested": tfs, "timeframes_received": [], "errors": {"source": str(exc)}, "bars_requested": count, "min_bars_required": min_bars_required}
            return report
        except Exception as exc:
            report["errors"].append(f"Unexpected data error: {exc}")
            report["data_quality"] = {"timeframes_requested": tfs, "timeframes_received": [], "errors": {"source": str(exc)}, "bars_requested": count, "min_bars_required": min_bars_required}
            return report

        data_by_tf: Dict[str, pd.DataFrame] = mtf.get("data", {})
        metadata_by_tf: Dict[str, Dict[str, Any]] = mtf.get("metadata", {})
        errors_by_tf: Dict[str, str] = dict(mtf.get("errors", {}) or {})
        error_text = " ".join(str(v).lower() for v in errors_by_tf.values())

        if any(term in error_text for term in ("http 429", "rate-limit", "rate limited", "too many requests")):
            diagnostic_type = "RATE_LIMITED"
        elif any(term in error_text for term in ("http 500", "http 502", "http 503", "http 504", "temporarily unavailable")):
            diagnostic_type = "PROVIDER_UNAVAILABLE"
        elif any(term in error_text for term in ("network error", "timed out", "timeout", "urlerror")):
            diagnostic_type = "NETWORK_FAILURE"
        elif errors_by_tf:
            diagnostic_type = "PARTIAL_DATA_ERRORS"
        else:
            diagnostic_type = "NO_PROVIDER_ERROR_DETECTED"

        report["source_diagnostics"] = {
            "type": diagnostic_type,
            "details": errors_by_tf,
            "market_closed_confirmed": False,
            "note": "Stale candles alone cannot confirm that the market is closed."
        }

        report["data_quality"] = {
            "timeframes_requested": tfs,
            "timeframes_received": list(data_by_tf.keys()),
            "errors": errors_by_tf,
            "bars_requested": count,
            "min_bars_required": min_bars_required,
            "source_symbol": self.settings.source_symbol,
            "display_symbol": display_symbol,
        }
        report["source_metadata"] = metadata_by_tf

        if not data_by_tf:
            report["errors"].append("No candle data received from free data source.")
            return report
        if errors_by_tf:
            report["warnings"].append(f"Some timeframes unavailable: {errors_by_tf}")

        # Choose primary timeframe (prefer H1, then first available in requested order)
        primary_tf = "H1" if "H1" in data_by_tf else next((tf for tf in tfs if tf in data_by_tf), list(data_by_tf.keys())[0])

        analyzed_by_tf: Dict[str, pd.DataFrame] = {}
        for tf, df in data_by_tf.items():
            try:
                if len(df) < min_bars_required:
                    errors_by_tf[tf] = f"insufficient_bars:{len(df)}<{min_bars_required}"
                    continue
                analyzed_by_tf[tf] = calculate_indicators(df.copy())
            except Exception as exc:
                errors_by_tf[tf] = f"indicator_error:{exc}"

        report["data_quality"]["errors"] = errors_by_tf
        report["data_quality"]["timeframes_analyzed"] = list(analyzed_by_tf.keys())

        if primary_tf not in analyzed_by_tf:
            report["errors"].append(f"Primary timeframe {primary_tf} could not be analyzed.")
            return report

        timeframe_reports = analyze_timeframes(analyzed_by_tf)
        consensus = build_consensus(timeframe_reports)
        primary_analyzed = analyzed_by_tf[primary_tf]

        required_cols = [
            "close", "EMA_20", "EMA_50", "EMA_200",
            "RSI_14", "MACD", "MACD_SIGNAL", "MACD_HIST",
            "BB_UPPER", "BB_LOWER", "ATR_14",
        ]
        missing_cols = [c for c in required_cols if c not in primary_analyzed.columns]
        if missing_cols:
            report["errors"].append(f"Missing indicator columns on primary timeframe: {missing_cols}")
            report["timeframe_reports"] = timeframe_reports
            report["consensus"] = consensus
            return report

        latest = primary_analyzed.iloc[-1]
        prev = primary_analyzed.iloc[-2] if len(primary_analyzed) > 1 else latest
        required_current = required_cols
        required_prev = ["MACD_HIST"]
        nan_current = [c for c in required_current if pd.isna(latest.get(c))]
        nan_prev = [c for c in required_prev if pd.isna(prev.get(c))]
        if nan_current or nan_prev:
            report["errors"].append("Insufficient analyzed candle data on primary timeframe (indicator warm-up incomplete).")
            report["indicator_readiness"] = {
                "primary_timeframe": primary_tf,
                "bars_received": int(len(primary_analyzed)),
                "nan_current": nan_current,
                "nan_previous": nan_prev,
                "min_bars_required": min_bars_required,
            }
            report["timeframe_reports"] = timeframe_reports
            report["consensus"] = consensus
            return report

        structure = detect_market_structure(primary_analyzed)
        sr = detect_support_resistance(primary_analyzed)
        advanced_structure = analyze_advanced_market_structure(primary_analyzed)
        smart_money_concepts = analyze_smart_money_concepts(primary_analyzed)
        smart_money_concepts["liquidity_sweeps"] = advanced_structure.get("liquidity_sweeps", {})
        signal_result = generate_signal(primary_analyzed, multi_timeframe=consensus, use_precomputed_indicators=True)
        trade_plan = calculate_trade_plan(signal_result, primary_analyzed, display_symbol, structure=structure, sr=sr, smart_money=smart_money_concepts)
        confidence = compute_confidence(signal_result, structure, sr, smart_money=smart_money_concepts)

        # Latest observed price comes from latest candle close only (no fake tick).
        last_close = _safe_float(primary_analyzed.iloc[-1].get("close"))
        primary_meta = metadata_by_tf.get(primary_tf, {})
        latest_price = {
            "price": last_close,
            "price_time": primary_meta.get("last_candle_time"),
            "source": self.client.source_name,
            "source_symbol": primary_meta.get("source_symbol", self.settings.source_symbol),
            "display_symbol": display_symbol,
            "timeframe": primary_tf,
            "is_stale": bool(primary_meta.get("is_stale", False)),
            "age_seconds": primary_meta.get("age_seconds"),
            "max_age_seconds": primary_meta.get("max_age_seconds"),
            "price_basis": "last_candle_close",
            "is_live_source": False,
        }

        stale_timeframes = [tf for tf, m in metadata_by_tf.items() if m.get("is_stale")]
        stale_details = []
        for tf in stale_timeframes:
            m = metadata_by_tf.get(tf, {})
            stale_details.append({
                "timeframe": tf,
                "age_seconds": m.get("age_seconds"),
                "max_age_seconds": m.get("max_age_seconds"),
                "last_candle_time": m.get("last_candle_time"),
            })
        if stale_timeframes:
            report["warnings"].append(
                "Stale data detected for: " + ", ".join(stale_timeframes) + ". Freshness gate will block new BUY/SELL/WAIT research signals."
            )

        # Freshness/safety gate: never generate fresh trade signal from stale/invalid data.
        if stale_timeframes:
            blocked_reason = "Stale or delayed candle data detected; refusing to generate a fresh research signal."
            report.update({
                "status": "DATA_UNAVAILABLE",
                "primary_timeframe": primary_tf,
                "analyzed_at": _now_iso(),
                "market_data_status": {
                    "source": self.client.source_name,
                    "is_stale": True,
"data_quality_status": "STALE",
"stale_timeframes": stale_timeframes,
                    "stale_details": stale_details,
                    "last_candle_time": primary_meta.get("last_candle_time"),
                    "age_seconds": metadata_by_tf[stale_timeframes[0]].get("age_seconds"),
                    "max_age_seconds": metadata_by_tf[stale_timeframes[0]].get("max_age_seconds"),
                },
                "latest_price": latest_price,
                "live_price": last_close,
                "price_source": "last_candle_close",
                "timeframe_reports": timeframe_reports,
                "consensus": consensus,
                "structure": structure,
                "advanced_market_structure": advanced_structure,
                "smart_money_concepts": smart_money_concepts,
                "support_resistance": sr,
                "signal": {
                    "signal": "WAIT",
                    "bias": "NEUTRAL",
                    "strength": 0,
                    "confidence": 0,
                    "reasons": [blocked_reason],
                    "conflicts": [f"Stale timeframe(s): {', '.join(stale_timeframes)}"],
                    "risk_warnings": ["Do not use stale/delayed data as a fresh trading signal.", "Data source is a free proxy and not verified real-time broker data."],
                    "snapshot": {},
                    "consensus": consensus,
                },
                "confidence": {"score": 0, "label": "UNAVAILABLE", "reasons": [blocked_reason]},
                "trade_plan": {
                    "status": "BLOCKED_STALE_DATA",
                    "signal": "WAIT",
                    "is_hypothetical": True,
                    "entry_type": "NO_TRADE",
                    "entry_price": None,
                    "stop_loss": None,
                    "take_profit": None,
                    "take_profit_2": None,
                    "risk_reward_1": None,
                    "risk_reward_2": None,
                    "notes": [blocked_reason, "No hypothetical trade levels are generated from stale data."],
                },
                "evidence": {
                    "price_basis": latest_price,
                    "stale_timeframes": stale_timeframes,
                    "stale_details": stale_details,
                    "note": "Evidence snapshot withheld as a fresh signal because data freshness validation failed.",
                },
                "errors": [blocked_reason],
                "notes": [
                    "Independent Gold mode: free public data source, no MT5, no broker connection.",
                    "Freshness/safety gate blocked a fresh signal because stale data was detected.",
                    "No orders are executed. Execution is disabled.",
                    "Historical backtest results are separate from live/independent signal generation.",
                ],
            })
            return report

        # Evidence bundle (every signal must be backed by this)
        evidence = {
            "price_basis": latest_price,
            "indicator_snapshot": signal_result.get("snapshot", {}),
            "signal_reasons": signal_result.get("reasons", []),
            "signal_conflicts": signal_result.get("conflicts", []),
            "structure": {
                "trend": structure.get("trend"),
                "structure": structure.get("structure"),
                "reasons": structure.get("reasons", []),
            },
            "support_resistance": {
                "nearest_support": sr.get("nearest_support"),
                "nearest_resistance": sr.get("nearest_resistance"),
            },
            "smart_money_concepts": {
                "fair_value_gaps": smart_money_concepts.get("fair_value_gaps"),
                "order_blocks": smart_money_concepts.get("order_blocks"),
                "premium_discount": smart_money_concepts.get("premium_discount"),
            },
            "consensus": {
                "overall_bias": consensus.get("overall_bias"),
                "agreement_percent": consensus.get("agreement_percent"),
                "bullish_timeframes": consensus.get("bullish_timeframes"),
                "bearish_timeframes": consensus.get("bearish_timeframes"),
                "neutral_timeframes": consensus.get("neutral_timeframes"),
            },
        }

        chart_df = primary_analyzed[["open", "high", "low", "close"]].copy()
        if "volume" in primary_analyzed.columns:
            chart_df["volume"] = primary_analyzed["volume"]
        report.update({
            "status": "OK",
            "primary_timeframe": primary_tf,
            "analyzed_at": _now_iso(),
            "market_data_status": {
                "source": self.client.source_name,
                "is_stale": False,
"data_quality_status": "FRESH",
"stale_timeframes": stale_timeframes,
                "stale_details": stale_details,
                "last_candle_time": primary_meta.get("last_candle_time"),
                "age_seconds": primary_meta.get("age_seconds"),
                "max_age_seconds": primary_meta.get("max_age_seconds"),
            },
            "latest_price": latest_price,
            "live_price": last_close,  # backward-compatible key name for dashboard; value is last observed close
            "price_source": "last_candle_close",
            "timeframe_reports": timeframe_reports,
            "consensus": consensus,
            "structure": structure,
            "advanced_market_structure": advanced_structure,
            "smart_money_concepts": smart_money_concepts,
            "support_resistance": sr,
            "signal": signal_result,
            "confidence": confidence,
            "trade_plan": trade_plan,
            "evidence": evidence,
            "chart": {
                "timeframe": primary_tf,
                "candles": chart_df,
                "source": self.client.source_name,
                "source_symbol": self.settings.source_symbol,
            },
            "notes": [
                "Independent Gold mode: free public data source, no MT5, no broker connection.",
                "No orders are executed. Execution is disabled.",
                "Signal and trade plan are analysis-only and hypothetical.",
                "Historical backtest results are separate from live/independent signal generation.",
            ],
        })

        # Safety checks: never emit BUY/SELL without evidence
        if report["signal"].get("signal") in {"BUY", "SELL"}:
            reasons = report["signal"].get("reasons") or []
            snapshot = report["signal"].get("snapshot") or {}
            if not reasons or not snapshot.get("close"):
                report["status"] = "ERROR"
                report["errors"].append("Signal generation missing required evidence; refusing to emit unsupported trade signal.")

        return report

    def monitor(self, symbol: Optional[str] = None, timeframes: Optional[Sequence[str]] = None, bars: Optional[int] = None, iterations: int = 1, sleep_seconds: Optional[int] = None) -> List[Dict[str, Any]]:
        """Run analysis repeatedly (manual/CLI use). No execution side effects."""
        if iterations < 1:
            raise ValueError("iterations must be >= 1")
        delay = self.settings.poll_seconds if hasattr(self.settings, "poll_seconds") else 15
        if sleep_seconds is not None:
            delay = max(0, int(sleep_seconds))
        # Independent settings has no poll_seconds; default 15s for optional monitor use.
        if not isinstance(delay, int):
            delay = 15
        results: List[Dict[str, Any]] = []
        for i in range(iterations):
            results.append(self.analyze_symbol(symbol=symbol, timeframes=timeframes, bars=bars))
            if i < iterations - 1 and delay > 0:
                time.sleep(delay)
        return results
