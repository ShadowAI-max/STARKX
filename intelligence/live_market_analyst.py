"""
Live market analyst for STARKX.

Orchestrates live MT5 market data with existing STARKX intelligence modules:
- analysis.indicators.calculate_indicators
- intelligence.market_analysis.analyze_market
- intelligence.multi_timeframe.analyzer.analyze_timeframes
- intelligence.multi_timeframe.consensus.build_consensus
- intelligence.signal_engine.generate_signal

This module is ANALYSIS-ONLY. It does not execute orders.
It uses actual market data supplied by MT5 (or injected data for tests).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence
import time

import pandas as pd

from analysis.indicators import calculate_indicators
from config.settings import MT5Settings
from intelligence.market_analysis import analyze_market
from intelligence.market_structure import detect_market_structure, detect_support_resistance
from intelligence.multi_timeframe.analyzer import analyze_timeframes
from intelligence.multi_timeframe.consensus import build_consensus
from intelligence.signal_engine import generate_signal
from intelligence.mt5_client import MT5Client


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
    # Simple heuristic; real execution systems should use symbol_info.point/digits.
    if "JPY" in s:
        return 0.01
    if "XAU" in s or "GOLD" in s:
        return 0.1
    if "BTC" in s or "ETH" in s:
        return 1.0
    return 0.0001


def calculate_trade_plan(
    signal_result: Dict[str, Any],
    analyzed_df: pd.DataFrame,
    symbol: str,
    structure: Optional[Dict[str, Any]] = None,
    sr: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Calculate hypothetical entry/SL/TP levels from actual analyzed data.

    This is analysis guidance only (no order placement).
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
        }

    pip = _pip_size(symbol)
    # ATR-based risk distance with a minimum floor; never uses fabricated prices.
    risk_distance = atr if (atr is not None and atr > 0) else close * 0.002
    risk_distance = max(risk_distance, pip)

    nearest_support = (sr or {}).get("nearest_support", {}) or {}
    nearest_resistance = (sr or {}).get("nearest_resistance", {}) or {}
    support_price = _safe_float(nearest_support.get("price"))
    resistance_price = _safe_float(nearest_resistance.get("price"))

    plan: Dict[str, Any] = {
        "status": "OK",
        "signal": signal,
        "entry_type": "MARKET_ON_CONFIRMATION",
        "entry_price": round(close, 6),
        "risk_distance": round(risk_distance, 6),
        "stop_loss": None,
        "take_profit": None,
        "take_profit_2": None,
        "risk_reward_1": None,
        "risk_reward_2": None,
        "atr_14": round(atr, 6) if atr is not None else None,
        "notes": [],
    }

    if signal == "BUY":
        # SL below support when sensible, else ATR-based.
        sl_candidate = close - (risk_distance * 1.2)
        if support_price is not None and support_price < close:
            sl_candidate = min(sl_candidate, support_price - (pip * 0.5))
        # ensure SL is below entry
        if sl_candidate >= close:
            sl_candidate = close - risk_distance
        risk = close - sl_candidate
        tp1 = close + (risk * 1.5)
        tp2 = close + (risk * 2.0)
        # if resistance is nearby, note it (don't fabricate beyond it as guarantee)
        if resistance_price is not None and resistance_price > close:
            plan["notes"].append(f"Nearest resistance from data: {resistance_price:.6f}.")
        plan["stop_loss"] = round(sl_candidate, 6)
        plan["take_profit"] = round(tp1, 6)
        plan["take_profit_2"] = round(tp2, 6)
        plan["risk_reward_1"] = round((tp1 - close) / risk, 3) if risk > 0 else None
        plan["risk_reward_2"] = round((tp2 - close) / risk, 3) if risk > 0 else None
        plan["notes"].append("BUY plan uses ATR/support-based invalidation. Confirm with live price action before any execution.")
    elif signal == "SELL":
        sl_candidate = close + (risk_distance * 1.2)
        if resistance_price is not None and resistance_price > close:
            sl_candidate = max(sl_candidate, resistance_price + (pip * 0.5))
        if sl_candidate <= close:
            sl_candidate = close + risk_distance
        risk = sl_candidate - close
        tp1 = close - (risk * 1.5)
        tp2 = close - (risk * 2.0)
        if support_price is not None and support_price < close:
            plan["notes"].append(f"Nearest support from data: {support_price:.6f}.")
        plan["stop_loss"] = round(sl_candidate, 6)
        plan["take_profit"] = round(tp1, 6)
        plan["take_profit_2"] = round(tp2, 6)
        plan["risk_reward_1"] = round((close - tp1) / risk, 3) if risk > 0 else None
        plan["risk_reward_2"] = round((close - tp2) / risk, 3) if risk > 0 else None
        plan["notes"].append("SELL plan uses ATR/resistance-based invalidation. Confirm with live price action before any execution.")
    else:
        plan["entry_type"] = "NO_TRADE"
        plan["notes"].append("WAIT signal: no entry. Stand aside until directional alignment improves.")
        if support_price is not None:
            plan["notes"].append(f"Watch support: {support_price:.6f}.")
        if resistance_price is not None:
            plan["notes"].append(f"Watch resistance: {resistance_price:.6f}.")

    plan["notes"].append("Hypothetical levels for analysis only. Not an order. No profit is guaranteed.")
    return plan


def compute_confidence(signal_result: Dict[str, Any], structure: Dict[str, Any], sr: Dict[str, Any]) -> Dict[str, Any]:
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


class LiveMarketAnalyst:
    def __init__(self, settings: Optional[MT5Settings] = None, client: Optional[MT5Client] = None):
        self.settings = settings or MT5Settings.from_env()
        self.client = client or MT5Client(self.settings)

    def analyze_symbol(self, symbol: Optional[str] = None, timeframes: Optional[Sequence[str]] = None, bars: Optional[int] = None) -> Dict[str, Any]:
        """Run live analysis for a symbol. Uses actual MT5 data only."""
        sym = symbol or self.settings.symbol
        tfs = list(timeframes or self.settings.timeframes)
        count = int(bars or self.settings.bars)
        report: Dict[str, Any] = {
            "status": "ERROR",
            "timestamp": _now_iso(),
            "source": "mt5_live",
            "mode": "LIVE_ANALYSIS_ONLY",
            "execution_enabled": False,
            "symbol": sym,
            "timeframes": tfs,
            "warnings": [],
            "errors": [],
        }

        # Sensible minimums: indicators (EMA200/ATR/RSI warm-up + BB window) need enough history.
        min_bars_required = 60
        if count < min_bars_required:
            report["errors"].append(
                f"Insufficient bars requested ({count}); minimum required is {min_bars_required}."
            )
            report["data_quality"] = {
                "timeframes_requested": tfs,
                "timeframes_received": [],
                "errors": {},
                "bars_requested": count,
                "min_bars_required": min_bars_required,
            }
            return report

        try:
            conn = self.client.ensure_connection()
        except Exception as exc:
            report["errors"].append(f"Connection error: {exc}")
            report["connection"] = {"connected": False, "last_error": str(exc)}
            return report

        report["connection"] = conn.__dict__
        if not conn.connected:
            report["errors"].append(f"MT5 not connected: {conn.last_error}")
            return report

        # Live tick (actual)
        try:
            tick = self.client.get_tick(sym)
            report["tick"] = tick
        except Exception as exc:
            tick = None
            report["tick"] = None
            report["warnings"].append(f"Tick unavailable: {exc}")

        # Multi-timeframe candles (actual)
        mtf = self.client.get_rates_multi_safe(symbol=sym, timeframes=tfs, bars=count)
        report["data_quality"] = {
            "timeframes_requested": tfs,
            "timeframes_received": list(mtf.get("data", {}).keys()),
            "errors": mtf.get("errors", {}),
            "bars_requested": count,
            "min_bars_required": min_bars_required,
        }
        if not mtf.get("ok"):
            report["errors"].append("No candle data received from MT5.")
            report["mtf_errors"] = mtf.get("errors", {})
            return report

        data_by_tf: Dict[str, pd.DataFrame] = mtf["data"]
        errors_by_tf: Dict[str, str] = mtf.get("errors", {})
        if errors_by_tf:
            report["warnings"].append(f"Some timeframes unavailable: {errors_by_tf}")

        # Choose primary timeframe (prefer H1, else first available in requested order)
        primary_tf = "H1" if "H1" in data_by_tf else next((tf for tf in tfs if tf in data_by_tf), list(data_by_tf.keys())[0])
        primary_df = data_by_tf[primary_tf]

        # Per-timeframe analysis using existing modules
        analyzed_by_tf: Dict[str, pd.DataFrame] = {}
        for tf, df in data_by_tf.items():
            try:
                if len(df) < min_bars_required:
                    errors_by_tf[tf] = f"insufficient_bars:{len(df)}<{min_bars_required}"
                    continue
                analyzed_by_tf[tf] = calculate_indicators(df.copy())
            except Exception as exc:
                errors_by_tf[tf] = f"indicator_error: {exc}"
        if primary_tf not in analyzed_by_tf:
            report["errors"].append(f"Primary timeframe {primary_tf} could not be analyzed.")
            report["mtf_errors"] = errors_by_tf
            return report

        timeframe_reports = analyze_timeframes(analyzed_by_tf)
        consensus = build_consensus(timeframe_reports)

        primary_analyzed = analyzed_by_tf[primary_tf]

        # Validate indicator readiness on primary timeframe (handles NaN warm-up gracefully).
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
            report["mtf_errors"] = errors_by_tf
            return report

        latest = primary_analyzed.iloc[-1]
        prev = primary_analyzed.iloc[-2] if len(primary_analyzed) > 1 else latest
        # RSI/MACD histogram momentum check needs current and previous; others need current only.
        required_current = [
            "close", "EMA_20", "EMA_50", "EMA_200",
            "RSI_14", "MACD", "MACD_SIGNAL", "MACD_HIST",
            "BB_UPPER", "BB_LOWER", "ATR_14",
        ]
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
            report["mtf_errors"] = errors_by_tf
            return report

        market_summary = None
        try:
            market_summary = analyze_market(primary_analyzed)
        except Exception as exc:
            report["warnings"].append(f"Market summary unavailable: {exc}")

        structure = detect_market_structure(primary_analyzed)
        sr = detect_support_resistance(primary_analyzed)
        signal_result = generate_signal(primary_analyzed, multi_timeframe=consensus, use_precomputed_indicators=True)
        trade_plan = calculate_trade_plan(signal_result, primary_analyzed, sym, structure=structure, sr=sr)
        confidence = compute_confidence(signal_result, structure, sr)

        # Current/live price display (prefer tick, fallback to last close - actual data only)
        last_close = _safe_float(primary_analyzed.iloc[-1].get("close"))
        live_price = _safe_float((tick or {}).get("bid")) or _safe_float((tick or {}).get("last")) or last_close
        price_source = "tick" if tick and (_safe_float(tick.get("bid")) or _safe_float(tick.get("last"))) else "last_close"

        chart_df = primary_analyzed[["open", "high", "low", "close"]].copy()
        if "volume" in primary_analyzed.columns:
            chart_df["volume"] = primary_analyzed["volume"]
        report.update({
            "status": "OK",
            "mode": "LIVE_ANALYSIS_ONLY",
            "execution_enabled": False,
            "primary_timeframe": primary_tf,
            "live_price": live_price,
            "price_source": price_source,
            "market_summary": market_summary,
            "structure": structure,
            "support_resistance": sr,
            "timeframe_reports": timeframe_reports,
            "consensus": consensus,
            "signal": signal_result,
            "confidence": confidence,
            "trade_plan": trade_plan,
            "latest_candle": {
                "time": primary_analyzed.index[-1].isoformat() if hasattr(primary_analyzed.index[-1], "isoformat") else str(primary_analyzed.index[-1]),
                "open": _safe_float(primary_analyzed.iloc[-1].get("open")),
                "high": _safe_float(primary_analyzed.iloc[-1].get("high")),
                "low": _safe_float(primary_analyzed.iloc[-1].get("low")),
                "close": _safe_float(primary_analyzed.iloc[-1].get("close")),
                "volume": _safe_float(primary_analyzed.iloc[-1].get("volume")),
            },
            "chart": {
                "timeframe": primary_tf,
                "candles": chart_df,
                "source": "mt5",
                "source_symbol": symbol,
            },
            "mtf_errors": errors_by_tf,
            "notes": [
                "Live analysis only. No orders are executed.",
                "Prices/candles are sourced from MT5 when connected; no fabricated market data.",
                "Historical backtest results are separate from live analysis.",
            ],
        })
        return report

    def monitor(self, iterations: int = 1, sleep_seconds: Optional[int] = None) -> List[Dict[str, Any]]:
        """Run continuous monitoring loop (analysis only)."""
        if iterations < 1:
            raise ValueError("iterations must be >= 1")
        pause = self.settings.poll_seconds if sleep_seconds is None else max(0, int(sleep_seconds))
        results: List[Dict[str, Any]] = []
        for i in range(iterations):
            results.append(self.analyze_symbol())
            if i < iterations - 1 and pause > 0:
                time.sleep(pause)
        return results
