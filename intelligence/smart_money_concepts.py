"""Smart Money Concepts observations for STARKX.

These are deterministic OHLCV heuristics for research and education. They do
not identify actual institutional orders or prove market intent. The module
uses only candles supplied by the caller and never places orders.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


def _prepare(df: pd.DataFrame) -> Tuple[Optional[pd.DataFrame], Optional[str]]:
    required = {"open", "high", "low", "close"}
    if not isinstance(df, pd.DataFrame) or df.empty:
        return None, "No candle data available."
    missing = required.difference(df.columns)
    if missing:
        return None, f"Missing OHLC columns: {', '.join(sorted(missing))}."

    data = df.copy()
    for column in required:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    data = data.replace([np.inf, -np.inf], np.nan).dropna(subset=list(required))
    valid = (
        (data["high"] >= data["low"])
        & (data["high"] >= data["open"])
        & (data["high"] >= data["close"])
        & (data["low"] <= data["open"])
        & (data["low"] <= data["close"])
    )
    data = data.loc[valid]
    if len(data) < 3:
        return None, "At least three valid candles are required."
    return data, None


def _time_label(index: Any) -> str:
    return index.isoformat() if hasattr(index, "isoformat") else str(index)


def _atr_values(data: pd.DataFrame) -> pd.Series:
    if "ATR_14" in data.columns:
        atr = pd.to_numeric(data["ATR_14"], errors="coerce")
        if atr.notna().any():
            return atr
    previous_close = data["close"].shift(1)
    true_range = pd.concat(
        [
            data["high"] - data["low"],
            (data["high"] - previous_close).abs(),
            (data["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return true_range.rolling(14, min_periods=3).mean()


def detect_fair_value_gaps(
    df: pd.DataFrame,
    lookback: int = 120,
    min_gap_atr: float = 0.05,
) -> Dict[str, Any]:
    """Detect three-candle imbalances and classify later mitigation/inversion."""
    data, error = _prepare(df)
    if error:
        return {"status": "INSUFFICIENT_DATA", "bullish_gaps": [], "bearish_gaps": [], "warnings": [error]}
    if lookback < 3 or min_gap_atr < 0:
        return {"status": "INVALID_SETTINGS", "bullish_gaps": [], "bearish_gaps": [], "warnings": ["Invalid FVG settings."]}

    start = max(2, len(data) - lookback)
    atr = _atr_values(data)
    highs = data["high"].to_numpy(dtype=float)
    lows = data["low"].to_numpy(dtype=float)
    closes = data["close"].to_numpy(dtype=float)
    bullish: List[Dict[str, Any]] = []
    bearish: List[Dict[str, Any]] = []

    for i in range(start, len(data)):
        bullish_gap = lows[i] - highs[i - 2]
        bearish_gap = lows[i - 2] - highs[i]
        current_atr = float(atr.iloc[i]) if pd.notna(atr.iloc[i]) else 0.0
        threshold = max(0.0, current_atr * min_gap_atr)

        direction = None
        lower = upper = 0.0
        if bullish_gap > threshold:
            direction, lower, upper = "BULLISH", highs[i - 2], lows[i]
        elif bearish_gap > threshold:
            direction, lower, upper = "BEARISH", highs[i], lows[i - 2]
        if direction is None:
            continue

        future_lows = lows[i + 1 :]
        future_highs = highs[i + 1 :]
        future_closes = closes[i + 1 :]
        if direction == "BULLISH":
            if len(future_closes) and np.any(future_closes < lower):
                state = "INVERTED_BEARISH"
            elif len(future_lows) and np.any(future_lows <= lower):
                state = "FILLED"
            elif len(future_lows) and np.any(future_lows < upper):
                state = "PARTIALLY_FILLED"
            else:
                state = "OPEN"
        else:
            if len(future_closes) and np.any(future_closes > upper):
                state = "INVERTED_BULLISH"
            elif len(future_highs) and np.any(future_highs >= upper):
                state = "FILLED"
            elif len(future_highs) and np.any(future_highs > lower):
                state = "PARTIALLY_FILLED"
            else:
                state = "OPEN"

        item = {
            "direction": direction,
            "lower": round(float(lower), 6),
            "upper": round(float(upper), 6),
            "size": round(float(upper - lower), 6),
            "formed_at": _time_label(data.index[i]),
            "formed_bar": int(i),
            "age_bars": int(len(data) - 1 - i),
            "status": state,
        }
        (bullish if direction == "BULLISH" else bearish).append(item)

    bullish = bullish[-10:]
    bearish = bearish[-10:]
    inversions = sorted(
        [
            {**item, "inversion": item["status"]}
            for item in bullish + bearish
            if item["status"].startswith("INVERTED_")
        ],
        key=lambda item: item["formed_bar"],
    )
    return {
        "status": "ANALYZED",
        "bullish_gaps": bullish,
        "bearish_gaps": bearish,
        "inverse_fvgs": inversions[-10:],
        "open_count": sum(item["status"] == "OPEN" for item in bullish + bearish),
        "partially_filled_count": sum(item["status"] == "PARTIALLY_FILLED" for item in bullish + bearish),
        "warnings": [
            "FVGs are three-candle price-imbalance heuristics; they are not proof of unfilled institutional orders.",
            "Mitigation and inversion labels are derived from subsequent candles in the supplied history.",
        ],
    }


def detect_order_blocks(
    df: pd.DataFrame,
    lookback: int = 120,
    displacement_atr: float = 1.2,
    break_lookback: int = 10,
    search_opposing_candles: int = 5,
) -> Dict[str, Any]:
    """Find heuristic opposing candles preceding range-breaking displacement."""
    data, error = _prepare(df)
    if error:
        return {"status": "INSUFFICIENT_DATA", "bullish_order_blocks": [], "bearish_order_blocks": [], "warnings": [error]}
    if lookback < break_lookback + 2 or displacement_atr <= 0 or break_lookback < 2 or search_opposing_candles < 1:
        return {"status": "INVALID_SETTINGS", "bullish_order_blocks": [], "bearish_order_blocks": [], "warnings": ["Invalid order-block settings."]}

    atr = _atr_values(data)
    opens = data["open"].to_numpy(dtype=float)
    highs = data["high"].to_numpy(dtype=float)
    lows = data["low"].to_numpy(dtype=float)
    closes = data["close"].to_numpy(dtype=float)
    start = max(break_lookback, len(data) - lookback)
    bullish: List[Dict[str, Any]] = []
    bearish: List[Dict[str, Any]] = []

    for i in range(start, len(data)):
        current_atr = float(atr.iloc[i]) if pd.notna(atr.iloc[i]) else 0.0
        body = abs(closes[i] - opens[i])
        if current_atr <= 0 or body < current_atr * displacement_atr:
            continue
        prior_high = float(np.max(highs[i - break_lookback : i]))
        prior_low = float(np.min(lows[i - break_lookback : i]))

        direction = None
        opposing_index = None
        search_start = max(0, i - search_opposing_candles)
        if closes[i] > opens[i] and closes[i] > prior_high:
            direction = "BULLISH"
            candidates = [j for j in range(search_start, i) if closes[j] < opens[j]]
            opposing_index = candidates[-1] if candidates else None
        elif closes[i] < opens[i] and closes[i] < prior_low:
            direction = "BEARISH"
            candidates = [j for j in range(search_start, i) if closes[j] > opens[j]]
            opposing_index = candidates[-1] if candidates else None

        if direction is None or opposing_index is None:
            continue

        lower = float(lows[opposing_index])
        upper = float(highs[opposing_index])
        future_lows = lows[i + 1 :]
        future_highs = highs[i + 1 :]
        future_closes = closes[i + 1 :]
        if direction == "BULLISH":
            invalidated = bool(len(future_closes) and np.any(future_closes < lower))
            mitigated = bool(len(future_lows) and np.any(future_lows <= upper))
        else:
            invalidated = bool(len(future_closes) and np.any(future_closes > upper))
            mitigated = bool(len(future_highs) and np.any(future_highs >= lower))
        item = {
            "direction": direction,
            "lower": round(lower, 6),
            "upper": round(upper, 6),
            "formed_at": _time_label(data.index[opposing_index]),
            "displacement_at": _time_label(data.index[i]),
            "displacement_body_atr": round(body / current_atr, 3),
            "status": "INVALIDATED" if invalidated else ("MITIGATED" if mitigated else "UNMITIGATED"),
        }
        (bullish if direction == "BULLISH" else bearish).append(item)

    return {
        "status": "ANALYZED",
        "bullish_order_blocks": bullish[-10:],
        "bearish_order_blocks": bearish[-10:],
        "warnings": [
            "Order blocks are heuristic last-opposing-candle zones before a range-breaking displacement.",
            "They do not reveal actual institutional orders; zones can fail or be invalidated.",
        ],
    }


def calculate_premium_discount(
    df: pd.DataFrame,
    lookback: int = 50,
    equilibrium_tolerance: float = 0.05,
) -> Dict[str, Any]:
    """Locate the latest close in the recent high-low dealing range."""
    data, error = _prepare(df)
    if error:
        return {"status": "INSUFFICIENT_DATA", "warnings": [error]}
    if lookback < 3 or not 0 <= equilibrium_tolerance < 0.5:
        return {"status": "INVALID_SETTINGS", "warnings": ["Invalid premium/discount settings."]}

    window = data.tail(lookback)
    range_high = float(window["high"].max())
    range_low = float(window["low"].min())
    close = float(window["close"].iloc[-1])
    span = range_high - range_low
    if span <= 0:
        return {"status": "DATA_UNAVAILABLE", "warnings": ["The selected dealing range has no price width."]}

    equilibrium = (range_high + range_low) / 2
    position = (close - range_low) / span
    if position < 0.5 - equilibrium_tolerance:
        zone = "DISCOUNT"
    elif position > 0.5 + equilibrium_tolerance:
        zone = "PREMIUM"
    else:
        zone = "EQUILIBRIUM"

    return {
        "status": "ANALYZED",
        "range_high": round(range_high, 6),
        "range_low": round(range_low, 6),
        "equilibrium": round(equilibrium, 6),
        "latest_close": round(close, 6),
        "range_position_percent": round(position * 100, 2),
        "zone": zone,
        "lookback_candles": int(len(window)),
        "warnings": ["Premium/discount is measured against a rolling candle range, not an objectively verified institutional dealing range."],
    }


def analyze_smart_money_concepts(df: pd.DataFrame) -> Dict[str, Any]:
    """Run FVG, inverse-FVG, order-block and premium/discount observations."""
    return {
        "fair_value_gaps": detect_fair_value_gaps(df),
        "order_blocks": detect_order_blocks(df),
        "premium_discount": calculate_premium_discount(df),
        "notes": [
            "All Smart Money Concepts outputs are heuristic observations from the supplied OHLCV candles.",
            "No detection proves manipulation, institutional positioning, or a future price direction.",
        ],
    }
