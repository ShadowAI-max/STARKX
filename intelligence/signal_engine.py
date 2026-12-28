"""
Signal intelligence engine for STARKX.

Combines single-timeframe technical indicators with optional multi-timeframe
consensus to produce an explainable BUY/SELL/WAIT analysis.

This module is analysis-only. It does not place trades, connect to brokers,
or fetch market data.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import pandas as pd

from analysis.indicators import calculate_indicators
from intelligence.multi_timeframe.consensus import build_consensus


_SIGNAL_BUY = "BUY"
_SIGNAL_SELL = "SELL"
_SIGNAL_WAIT = "WAIT"

_BIAS_BULLISH = "BULLISH"
_BIAS_BEARISH = "BEARISH"
_BIAS_NEUTRAL = "NEUTRAL"

# Minimum agreement/strength needed to move from WAIT to BUY/SELL.
_MIN_DIRECTIONAL_SCORE = 3
_MIN_STRENGTH_FOR_ACTION = 40
_MIN_CONSENSUS_FOR_ACTION = 50.0


def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _dedupe(items: List[str]) -> List[str]:
    """Preserve order while removing duplicate/empty messages."""
    seen = set()
    result: List[str] = []
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def _indicator_snapshot(df: pd.DataFrame) -> Dict[str, Any]:
    last = df.iloc[-1]
    prev = df.iloc[-2] if len(df) > 1 else last
    return {
        "close": _safe_float(last.get("close")),
        "ema_20": _safe_float(last.get("EMA_20")),
        "ema_50": _safe_float(last.get("EMA_50")),
        "ema_200": _safe_float(last.get("EMA_200")),
        "rsi_14": _safe_float(last.get("RSI_14")),
        "macd": _safe_float(last.get("MACD")),
        "macd_signal": _safe_float(last.get("MACD_SIGNAL")),
        "macd_hist": _safe_float(last.get("MACD_HIST")),
        "macd_hist_prev": _safe_float(prev.get("MACD_HIST")),
        "bb_upper": _safe_float(last.get("BB_UPPER")),
        "bb_lower": _safe_float(last.get("BB_LOWER")),
        "atr_14": _safe_float(last.get("ATR_14")),
    }


def _has_required_indicators(df: pd.DataFrame) -> bool:
    required = {
        "close", "EMA_20", "EMA_50", "EMA_200",
        "RSI_14", "MACD", "MACD_SIGNAL", "MACD_HIST",
        "BB_UPPER", "BB_LOWER", "ATR_14",
    }
    return required.issubset(set(df.columns))


def _evaluate_indicators(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    bullish: List[str] = []
    bearish: List[str] = []
    neutral: List[str] = []
    conflicts: List[str] = []
    reasons: List[str] = []

    ema20 = snapshot["ema_20"]
    ema50 = snapshot["ema_50"]
    ema200 = snapshot["ema_200"]
    rsi = snapshot["rsi_14"]
    macd = snapshot["macd"]
    macd_signal = snapshot["macd_signal"]
    macd_hist = snapshot["macd_hist"]
    macd_hist_prev = snapshot["macd_hist_prev"]
    close = snapshot["close"]
    bb_upper = snapshot["bb_upper"]
    bb_lower = snapshot["bb_lower"]

    # Trend: EMA 20 vs EMA 50
    if ema20 is not None and ema50 is not None:
        if ema20 > ema50:
            bullish.append("EMA 20 is above EMA 50 (short-term trend bullish).")
        elif ema20 < ema50:
            bearish.append("EMA 20 is below EMA 50 (short-term trend bearish).")
        else:
            neutral.append("EMA 20 equals EMA 50 (short-term trend neutral).")

    # Trend: EMA 50 vs EMA 200
    if ema50 is not None and ema200 is not None:
        if ema50 > ema200:
            bullish.append("EMA 50 is above EMA 200 (long-term trend bullish).")
        elif ema50 < ema200:
            bearish.append("EMA 50 is below EMA 200 (long-term trend bearish).")
        else:
            neutral.append("EMA 50 equals EMA 200 (long-term trend neutral).")

    # Momentum: RSI
    rsi_state = "unknown"
    if rsi is not None:
        if rsi >= 70:
            rsi_state = "overbought"
            bearish.append(f"RSI is overbought ({rsi:.2f} >= 70), which can limit upside.")
        elif rsi <= 30:
            rsi_state = "oversold"
            bullish.append(f"RSI is oversold ({rsi:.2f} <= 30), which can limit downside.")
        elif rsi > 55:
            rsi_state = "bullish"
            bullish.append(f"RSI is above 55 ({rsi:.2f}), showing bullish momentum.")
        elif rsi < 45:
            rsi_state = "bearish"
            bearish.append(f"RSI is below 45 ({rsi:.2f}), showing bearish momentum.")
        else:
            rsi_state = "neutral"
            neutral.append(f"RSI is neutral ({rsi:.2f}), showing no clear momentum edge.")

    # MACD line vs signal
    macd_state = "unknown"
    if macd is not None and macd_signal is not None:
        if macd > macd_signal:
            macd_state = "bullish"
            bullish.append("MACD is above its signal line (bullish momentum).")
        elif macd < macd_signal:
            macd_state = "bearish"
            bearish.append("MACD is below its signal line (bearish momentum).")
        else:
            macd_state = "neutral"
            neutral.append("MACD equals its signal line (momentum neutral).")

    # MACD histogram direction
    hist_state = "unknown"
    if macd_hist is not None and macd_hist_prev is not None:
        if macd_hist > macd_hist_prev:
            hist_state = "rising"
            bullish.append("MACD histogram is rising (momentum improving).")
        elif macd_hist < macd_hist_prev:
            hist_state = "falling"
            bearish.append("MACD histogram is falling (momentum weakening).")
        else:
            hist_state = "flat"
            neutral.append("MACD histogram is flat (momentum unchanged).")

    # Bollinger context (not a directional vote, but useful context/conflict)
    bb_state = "unknown"
    if close is not None and bb_upper is not None and bb_lower is not None:
        if close > bb_upper:
            bb_state = "above_upper"
            neutral.append("Price is above the upper Bollinger Band (extension risk).")
        elif close < bb_lower:
            bb_state = "below_lower"
            neutral.append("Price is below the lower Bollinger Band (extension risk).")
        else:
            bb_state = "inside"
            neutral.append("Price is within Bollinger Bands (no volatility breakout extreme).")

    # Conflicts
    trend_bullish = ema20 is not None and ema50 is not None and ema200 is not None and ema20 > ema50 > ema200
    trend_bearish = ema20 is not None and ema50 is not None and ema200 is not None and ema20 < ema50 < ema200

    if trend_bullish and macd_state == "bearish":
        conflicts.append("Conflict: EMA trend is bullish but MACD momentum is bearish.")
    if trend_bearish and macd_state == "bullish":
        conflicts.append("Conflict: EMA trend is bearish but MACD momentum is bullish.")
    if trend_bullish and rsi_state == "overbought":
        conflicts.append("Conflict: bullish trend but RSI is overbought (pullback risk).")
    if trend_bearish and rsi_state == "oversold":
        conflicts.append("Conflict: bearish trend but RSI is oversold (bounce risk).")
    if macd_state == "bullish" and hist_state == "falling":
        conflicts.append("Conflict: MACD is bullish but histogram is falling (momentum fading).")
    if macd_state == "bearish" and hist_state == "rising":
        conflicts.append("Conflict: MACD is bearish but histogram is rising (downside momentum fading).")
    if bb_state == "above_upper" and rsi_state in {"overbought", "bullish"}:
        conflicts.append("Conflict: price is extended above upper Bollinger Band while momentum is elevated.")
    if bb_state == "below_lower" and rsi_state in {"oversold", "bearish"}:
        conflicts.append("Conflict: price is extended below lower Bollinger Band while momentum is weak.")

    # Human-readable reasons (directional first, then context)
    reasons.extend(bullish)
    reasons.extend(bearish)
    # include neutral/context only when it adds information not already captured
    reasons.extend([n for n in neutral if "Bollinger" in n or "neutral" in n.lower()])

    bullish_score = len(bullish)
    bearish_score = len(bearish)

    if bullish_score > bearish_score:
        bias = _BIAS_BULLISH
    elif bearish_score > bullish_score:
        bias = _BIAS_BEARISH
    else:
        bias = _BIAS_NEUTRAL

    return {
        "bias": bias,
        "bullish_score": bullish_score,
        "bearish_score": bearish_score,
        "bullish_reasons": _dedupe(bullish),
        "bearish_reasons": _dedupe(bearish),
        "neutral_reasons": _dedupe(neutral),
        "conflicts": _dedupe(conflicts),
        "reasons": _dedupe(reasons),
        "rsi_state": rsi_state,
        "macd_state": macd_state,
        "histogram_state": hist_state,
        "bollinger_state": bb_state,
    }


def _normalize_consensus(multi_timeframe: Any) -> Dict[str, Any]:
    """Accept either a consensus summary dict or raw timeframe reports dict."""
    if multi_timeframe is None:
        return {"status": "NOT_PROVIDED"}

    if not isinstance(multi_timeframe, dict):
        return {"status": "INVALID", "error": "multi_timeframe must be a dict"}

    # If it looks like a consensus summary already, use it.
    summary_keys = {"overall_bias", "timeframes_checked", "bullish_timeframes", "bearish_timeframes"}
    if summary_keys.issubset(set(multi_timeframe.keys())):
        summary = dict(multi_timeframe)
        summary.setdefault("status", "OK")
        return summary

    # Otherwise treat it as raw per-timeframe reports.
    try:
        return build_consensus(multi_timeframe)
    except Exception as exc:  # defensive: never crash caller
        return {"status": "ERROR", "error": str(exc)}


def _consensus_direction(summary: Dict[str, Any]) -> str:
    status = summary.get("status")
    if status != "OK":
        return _BIAS_NEUTRAL
    bias = str(summary.get("overall_bias", "MIXED")).upper()
    if bias == "BULLISH":
        return _BIAS_BULLISH
    if bias == "BEARISH":
        return _BIAS_BEARISH
    return _BIAS_NEUTRAL


def _build_risk_warnings(
    snapshot: Dict[str, Any],
    indicator_eval: Dict[str, Any],
    consensus: Dict[str, Any],
) -> List[str]:
    warnings: List[str] = []

    warnings.append("Analysis only: not financial advice and not a trade instruction.")
    warnings.append("No guarantee of profit; markets can move against any signal.")

    atr = snapshot.get("atr_14")
    close = snapshot.get("close")
    if atr is not None and close is not None and close > 0:
        atr_pct = (atr / close) * 100
        if atr_pct >= 2.0:
            warnings.append(f"Elevated volatility (ATR is {atr_pct:.2f}% of price); risk is higher.")

    rsi = snapshot.get("rsi_14")
    if rsi is not None and (rsi >= 70 or rsi <= 30):
        warnings.append("RSI is extreme; reversals or whipsaws are possible.")

    if indicator_eval["conflicts"]:
        warnings.append("Conflicting indicators detected; wait for clearer alignment.")

    consensus_status = consensus.get("status")
    if consensus_status != "OK":
        warnings.append("Multi-timeframe consensus is unavailable or incomplete; confidence is reduced.")
    else:
        agreement = float(consensus.get("agreement_percent", 0.0) or 0.0)
        total = int(consensus.get("timeframes_checked", 0) or 0)
        if total > 0 and agreement < 60.0:
            warnings.append("Multi-timeframe agreement is weak; signal reliability is lower.")
        if str(consensus.get("overall_bias", "")).upper() == "MIXED":
            warnings.append("Timeframes are mixed; avoid forcing a directional trade.")

    if snapshot.get("close") is None:
        warnings.append("Latest close price is missing; treat this result as invalid for decisions.")

    return _dedupe(warnings)


def _determine_signal(
    indicator_eval: Dict[str, Any],
    consensus: Dict[str, Any],
) -> Dict[str, Any]:
    indicator_bias = indicator_eval["bias"]
    consensus_bias = _consensus_direction(consensus)
    conflicts = indicator_eval["conflicts"]

    bullish_score = indicator_eval["bullish_score"]
    bearish_score = indicator_eval["bearish_score"]
    directional_score = abs(bullish_score - bearish_score)

    # Consensus contribution (small, explainable)
    consensus_bonus = 0
    consensus_note = None
    consensus_status = consensus.get("status")
    if consensus_status == "OK":
        agreement = float(consensus.get("agreement_percent", 0.0) or 0.0)
        if consensus_bias == _BIAS_BULLISH:
            consensus_bonus = 1
            consensus_note = f"Multi-timeframe consensus supports bullish bias ({agreement:.1f}% agreement)."
        elif consensus_bias == _BIAS_BEARISH:
            consensus_bonus = 1
            consensus_note = f"Multi-timeframe consensus supports bearish bias ({agreement:.1f}% agreement)."
        else:
            consensus_note = "Multi-timeframe consensus is mixed/neutral; no directional confirmation."
    else:
        consensus_note = "Multi-timeframe consensus not used (unavailable or not provided)."

    # Base strength from indicator separation (0-100)
    # 5 directional checks max in this engine => scale by 5.
    base_strength = int(round((directional_score / 5.0) * 100))
    base_strength = max(0, min(100, base_strength))

    # Agreement adjustment
    agreement = float(consensus.get("agreement_percent", 0.0) or 0.0) if consensus_status == "OK" else 0.0
    if consensus_status == "OK" and consensus_bias in {_BIAS_BULLISH, _BIAS_BEARISH}:
        if indicator_bias == consensus_bias:
            strength = int(round(base_strength * 0.7 + agreement * 0.3))
        elif indicator_bias == _BIAS_NEUTRAL:
            strength = int(round(base_strength * 0.5 + agreement * 0.3))
        else:
            # Direct disagreement
            strength = int(round(base_strength * 0.4))
    else:
        strength = base_strength

    # Penalize conflicts and weak data
    if conflicts:
        strength -= min(25, 5 * len(conflicts))
    if consensus_status != "OK":
        strength -= 10
    strength = max(0, min(100, strength))

    reasons: List[str] = []
    # Signal selection: require alignment and minimum strength; otherwise WAIT.
    signal = _SIGNAL_WAIT
    signal_reason = "Conditions are not aligned enough for a directional signal; WAIT."

    strong_indicator_bias = directional_score >= _MIN_DIRECTIONAL_SCORE
    consensus_confirms = (
        consensus_status == "OK"
        and consensus_bias == indicator_bias
        and agreement >= _MIN_CONSENSUS_FOR_ACTION
    )
    consensus_contradicts = (
        consensus_status == "OK"
        and consensus_bias in {_BIAS_BULLISH, _BIAS_BEARISH}
        and indicator_bias in {_BIAS_BULLISH, _BIAS_BEARISH}
        and consensus_bias != indicator_bias
    )

    if indicator_bias == _BIAS_BULLISH:
        if consensus_contradicts:
            signal = _SIGNAL_WAIT
            signal_reason = "Indicators lean bullish but multi-timeframe consensus contradicts them; WAIT."
        elif strong_indicator_bias and strength >= _MIN_STRENGTH_FOR_ACTION and not conflicts and (consensus_confirms or consensus_status != "OK"):
            signal = _SIGNAL_BUY
            signal_reason = "Bullish indicator alignment is strong enough for a BUY analysis signal."
        elif strong_indicator_bias and strength >= _MIN_STRENGTH_FOR_ACTION and consensus_confirms:
            # conflicts present but consensus confirms - still cautious
            signal = _SIGNAL_WAIT
            signal_reason = "Bullish bias exists, but conflicts reduce confidence; WAIT for confirmation."
        else:
            signal = _SIGNAL_WAIT
            signal_reason = "Bullish bias is present but not strong/confirmed enough; WAIT."
    elif indicator_bias == _BIAS_BEARISH:
        if consensus_contradicts:
            signal = _SIGNAL_WAIT
            signal_reason = "Indicators lean bearish but multi-timeframe consensus contradicts them; WAIT."
        elif strong_indicator_bias and strength >= _MIN_STRENGTH_FOR_ACTION and not conflicts and (consensus_confirms or consensus_status != "OK"):
            signal = _SIGNAL_SELL
            signal_reason = "Bearish indicator alignment is strong enough for a SELL analysis signal."
        elif strong_indicator_bias and strength >= _MIN_STRENGTH_FOR_ACTION and consensus_confirms:
            signal = _SIGNAL_WAIT
            signal_reason = "Bearish bias exists, but conflicts reduce confidence; WAIT for confirmation."
        else:
            signal = _SIGNAL_WAIT
            signal_reason = "Bearish bias is present but not strong/confirmed enough; WAIT."
    else:
        signal = _SIGNAL_WAIT
        signal_reason = "Indicators are neutral/mixed; WAIT for a clearer edge."

    reasons.append(signal_reason)
    if consensus_note:
        reasons.append(consensus_note)
    if conflicts:
        reasons.append("Conflicts were detected and prevented a stronger directional signal.")

    # Strength label
    if strength >= 75:
        strength_label = "STRONG"
    elif strength >= 50:
        strength_label = "MODERATE"
    elif strength >= 25:
        strength_label = "WEAK"
    else:
        strength_label = "VERY_WEAK"

    return {
        "signal": signal,
        "signal_reason": signal_reason,
        "strength": strength,
        "strength_label": strength_label,
        "indicator_bias": indicator_bias,
        "consensus_bias": consensus_bias,
        "consensus_note": consensus_note,
        "consensus_confirms": consensus_confirms,
        "consensus_contradicts": consensus_contradicts,
        "reasons": _dedupe(reasons),
    }


def generate_signal(
    df: pd.DataFrame,
    multi_timeframe: Optional[Dict[str, Any]] = None,
    use_precomputed_indicators: bool = False,
) -> Dict[str, Any]:
    """
    Generate an explainable trading-analysis signal from OHLCV data.

    Args:
        df: OHLCV DataFrame (lowercase columns: open, high, low, close, volume).
            Must contain enough rows for indicator calculation.
        multi_timeframe: Optional multi-timeframe input. Either:
            - a consensus summary (from build_consensus), or
            - a raw per-timeframe report dict (passed to build_consensus).
        use_precomputed_indicators: If True, treat `df` as already containing
            indicator columns (EMA_20/50/200, RSI_14, MACD, MACD_SIGNAL,
            MACD_HIST, BB_UPPER/LOWER, ATR_14). Otherwise indicators are calculated.

    Returns:
        A dict with signal, strength, bias, reasons, conflicts, consensus,
        snapshot, and risk warnings. Never places trades.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    if df.empty:
        raise ValueError("df must not be empty")

    # Validate minimum data
    min_rows = 2
    if len(df) < min_rows:
        return {
            "signal": _SIGNAL_WAIT,
            "strength": 0,
            "strength_label": "VERY_WEAK",
            "bias": _BIAS_NEUTRAL,
            "reasons": ["Insufficient data: at least 2 rows are required."],
            "conflicts": [],
            "risk_warnings": _dedupe([
                "Analysis only: not financial advice and not a trade instruction.",
                "No guarantee of profit; markets can move against any signal.",
                "Insufficient data; no signal can be generated.",
            ]),
            "consensus": {"status": "NOT_PROVIDED"},
            "snapshot": {},
        }

    # Compute indicators if needed
    try:
        analyzed = df if (use_precomputed_indicators and _has_required_indicators(df)) else calculate_indicators(df)
    except Exception as exc:
        return {
            "signal": _SIGNAL_WAIT,
            "strength": 0,
            "strength_label": "VERY_WEAK",
            "bias": _BIAS_NEUTRAL,
            "reasons": [f"Indicator calculation failed: {exc}"],
            "conflicts": [],
            "risk_warnings": _dedupe([
                "Analysis only: not financial advice and not a trade instruction.",
                "No guarantee of profit; markets can move against any signal.",
                "Indicator calculation failed; result is not reliable.",
            ]),
            "consensus": _normalize_consensus(multi_timeframe),
            "snapshot": {},
        }

    if not _has_required_indicators(analyzed):
        return {
            "signal": _SIGNAL_WAIT,
            "strength": 0,
            "strength_label": "VERY_WEAK",
            "bias": _BIAS_NEUTRAL,
            "reasons": ["Required indicator columns are missing; cannot generate signal."],
            "conflicts": [],
            "risk_warnings": _dedupe([
                "Analysis only: not financial advice and not a trade instruction.",
                "No guarantee of profit; markets can move against any signal.",
                "Missing indicators; result is not reliable.",
            ]),
            "consensus": _normalize_consensus(multi_timeframe),
            "snapshot": {},
        }

    # If latest row has critical NaNs, do not emit a directional signal.
    snapshot = _indicator_snapshot(analyzed)
    critical = ["close", "ema_20", "ema_50", "ema_200", "rsi_14", "macd", "macd_signal", "macd_hist"]
    missing_critical = [k for k in critical if snapshot.get(k) is None or pd.isna(snapshot.get(k))]
    consensus = _normalize_consensus(multi_timeframe)

    if missing_critical:
        return {
            "signal": _SIGNAL_WAIT,
            "strength": 0,
            "strength_label": "VERY_WEAK",
            "bias": _BIAS_NEUTRAL,
            "reasons": [f"Insufficient indicator data (missing: {', '.join(missing_critical)}); WAIT."],
            "conflicts": [],
            "risk_warnings": _dedupe([
                "Analysis only: not financial advice and not a trade instruction.",
                "No guarantee of profit; markets can move against any signal.",
                "Indicators are incomplete; do not act on this signal.",
            ]),
            "consensus": consensus,
            "snapshot": snapshot,
        }

    indicator_eval = _evaluate_indicators(snapshot)
    decision = _determine_signal(indicator_eval, consensus)
    risk_warnings = _build_risk_warnings(snapshot, indicator_eval, consensus)

    # Compose reasons: decision reasons + indicator reasons (deduped, ordered)
    reasons = _dedupe(decision["reasons"] + indicator_eval["reasons"])

    # Ensure no contradictory duplicate signal: single signal field only.
    # (By construction we emit exactly one of BUY/SELL/WAIT.)
    return {
        "signal": decision["signal"],
        "strength": decision["strength"],
        "strength_label": decision["strength_label"],
        "bias": indicator_eval["bias"],
        "indicator_bias": decision["indicator_bias"],
        "consensus_bias": decision["consensus_bias"],
        "bullish_score": indicator_eval["bullish_score"],
        "bearish_score": indicator_eval["bearish_score"],
        "reasons": reasons,
        "conflicts": indicator_eval["conflicts"],
        "risk_warnings": risk_warnings,
        "consensus": consensus,
        "snapshot": snapshot,
        "components": {
            "rsi_state": indicator_eval["rsi_state"],
            "macd_state": indicator_eval["macd_state"],
            "histogram_state": indicator_eval["histogram_state"],
            "bollinger_state": indicator_eval["bollinger_state"],
        },
    }


__all__ = ["generate_signal", "build_consensus"]
