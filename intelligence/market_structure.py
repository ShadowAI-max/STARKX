"""
Market structure and support/resistance analysis for STARKX.

All calculations are derived from provided OHLCV data only (no fabricated prices).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd


def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _pivot_highs(df: pd.DataFrame, left: int = 3, right: int = 3) -> pd.Series:
    highs = df["high"].astype(float)
    window = left + right + 1
    if len(df) < window:
        return pd.Series([False] * len(df), index=df.index)
    rolling_max = highs.rolling(window=window, center=True).max()
    # pivot where the center is the max of the window
    is_pivot = (highs == rolling_max)
    # exclude edges where rolling is NaN
    is_pivot = is_pivot.fillna(False)
    # ensure it's strictly a center pivot by checking left/right
    result = []
    values = highs.to_numpy()
    for i in range(len(values)):
        if i < left or i + right >= len(values):
            result.append(False)
            continue
        center = values[i]
        left_ok = all(center >= values[i - j] for j in range(1, left + 1))
        right_ok = all(center >= values[i + j] for j in range(1, right + 1))
        # require at least one side strictly less to avoid flat plateaus counting too much
        strict = any(center > values[i - j] for j in range(1, left + 1)) or any(
            center > values[i + j] for j in range(1, right + 1)
        )
        result.append(bool(left_ok and right_ok and strict))
    return pd.Series(result, index=df.index)


def _pivot_lows(df: pd.DataFrame, left: int = 3, right: int = 3) -> pd.Series:
    lows = df["low"].astype(float)
    window = left + right + 1
    if len(df) < window:
        return pd.Series([False] * len(df), index=df.index)
    values = lows.to_numpy()
    result = []
    for i in range(len(values)):
        if i < left or i + right >= len(values):
            result.append(False)
            continue
        center = values[i]
        left_ok = all(center <= values[i - j] for j in range(1, left + 1))
        right_ok = all(center <= values[i + j] for j in range(1, right + 1))
        strict = any(center < values[i - j] for j in range(1, left + 1)) or any(
            center < values[i + j] for j in range(1, right + 1)
        )
        result.append(bool(left_ok and right_ok and strict))
    return pd.Series(result, index=df.index)


def find_swings(df: pd.DataFrame, left: int = 3, right: int = 3, lookback: int = 120) -> Dict[str, List[Dict[str, Any]]]:
    """Find recent swing highs/lows from actual OHLCV data."""
    if df is None or df.empty:
        return {"swing_highs": [], "swing_lows": []}
    required = {"high", "low"}
    if not required.issubset(df.columns):
        raise ValueError("df must contain high and low columns")

    data = df.tail(max(lookback, left + right + 1)).copy()
    highs_mask = _pivot_highs(data, left=left, right=right)
    lows_mask = _pivot_lows(data, left=left, right=right)

    swing_highs: List[Dict[str, Any]] = []
    for idx, is_pivot in highs_mask.items():
        if bool(is_pivot):
            swing_highs.append({
                "time": idx.isoformat() if hasattr(idx, "isoformat") else str(idx),
                "price": round(float(data.loc[idx, "high"]), 6),
                "type": "high",
            })

    swing_lows: List[Dict[str, Any]] = []
    for idx, is_pivot in lows_mask.items():
        if bool(is_pivot):
            swing_lows.append({
                "time": idx.isoformat() if hasattr(idx, "isoformat") else str(idx),
                "price": round(float(data.loc[idx, "low"]), 6),
                "type": "low",
            })

    return {"swing_highs": swing_highs, "swing_lows": swing_lows}


def _cluster_levels(prices: List[float], tolerance_pct: float = 0.0015) -> List[Dict[str, Any]]:
    """Cluster nearby price levels into support/resistance zones."""
    if not prices:
        return []
    sorted_prices = sorted(float(p) for p in prices)
    clusters: List[List[float]] = []
    current = [sorted_prices[0]]
    for price in sorted_prices[1:]:
        ref = sum(current) / len(current)
        tol = max(ref * tolerance_pct, 1e-9)
        if abs(price - ref) <= tol:
            current.append(price)
        else:
            clusters.append(current)
            current = [price]
    clusters.append(current)

    levels = []
    for cluster in clusters:
        level = sum(cluster) / len(cluster)
        levels.append({
            "price": round(level, 6),
            "touches": len(cluster),
            "min": round(min(cluster), 6),
            "max": round(max(cluster), 6),
        })
    return levels


def detect_support_resistance(
    df: pd.DataFrame,
    left: int = 3,
    right: int = 3,
    lookback: int = 120,
    tolerance_pct: float = 0.0015,
    max_levels: int = 5,
) -> Dict[str, Any]:
    """Detect support and resistance levels from swing points and recent price action."""
    if df is None or df.empty:
        return {"supports": [], "resistances": [], "nearest_support": None, "nearest_resistance": None}

    swings = find_swings(df, left=left, right=right, lookback=lookback)
    close = _safe_float(df["close"].iloc[-1])
    if close is None:
        return {"supports": [], "resistances": [], "nearest_support": None, "nearest_resistance": None}

    high_prices = [s["price"] for s in swings["swing_highs"]]
    low_prices = [s["price"] for s in swings["swing_lows"]]

    # Also include recent rolling extremes as context (actual data)
    recent = df.tail(min(lookback, len(df)))
    high_prices.append(float(recent["high"].max()))
    low_prices.append(float(recent["low"].min()))

    resistance_levels = _cluster_levels(high_prices, tolerance_pct=tolerance_pct)
    support_levels = _cluster_levels(low_prices, tolerance_pct=tolerance_pct)

    # classify by relation to current close (with small tolerance)
    tol = close * tolerance_pct
    resistances = [lvl for lvl in resistance_levels if lvl["price"] >= close - tol]
    supports = [lvl for lvl in support_levels if lvl["price"] <= close + tol]

    # If clustering put everything on one side, keep nearest from all levels too
    if not resistances:
        resistances = [lvl for lvl in resistance_levels if lvl["price"] >= close]
    if not supports:
        supports = [lvl for lvl in support_levels if lvl["price"] <= close]

    resistances = sorted(resistances, key=lambda x: (abs(x["price"] - close), -x["touches"]))[:max_levels]
    supports = sorted(supports, key=lambda x: (abs(x["price"] - close), -x["touches"]))[:max_levels]

    # nearest: closest above/below
    nearest_res = None
    above = [lvl for lvl in resistance_levels if lvl["price"] > close]
    if above:
        nearest_res = min(above, key=lambda x: x["price"] - close)
    elif resistances:
        nearest_res = resistances[0]

    nearest_sup = None
    below = [lvl for lvl in support_levels if lvl["price"] < close]
    if below:
        nearest_sup = max(below, key=lambda x: x["price"])
    elif supports:
        nearest_sup = supports[0]

    return {
        "supports": supports,
        "resistances": resistances,
        "nearest_support": nearest_sup,
        "nearest_resistance": nearest_res,
        "swing_highs_count": len(swings["swing_highs"]),
        "swing_lows_count": len(swings["swing_lows"]),
        "reference_close": round(close, 6),
    }


def detect_market_structure(df: pd.DataFrame, lookback: int = 120) -> Dict[str, Any]:
    """Classify market structure/trend from actual swing sequence and EMA alignment."""
    result: Dict[str, Any] = {
        "trend": "NEUTRAL",
        "structure": "RANGE",
        "higher_highs": False,
        "higher_lows": False,
        "lower_highs": False,
        "lower_lows": False,
        "swing_highs": [],
        "swing_lows": [],
        "reasons": [],
    }
    if df is None or df.empty:
        result["reasons"].append("No data available for structure analysis.")
        return result
    required = {"high", "low", "close"}
    if not required.issubset(df.columns):
        result["reasons"].append("Missing OHLC columns for structure analysis.")
        return result

    swings = find_swings(df, left=3, right=3, lookback=lookback)
    highs = swings["swing_highs"][-4:]
    lows = swings["swing_lows"][-4:]
    result["swing_highs"] = highs
    result["swing_lows"] = lows

    def _is_rising(points: List[Dict[str, Any]]) -> bool:
        if len(points) < 2:
            return False
        return all(points[i]["price"] > points[i - 1]["price"] for i in range(1, len(points)))

    def _is_falling(points: List[Dict[str, Any]]) -> bool:
        if len(points) < 2:
            return False
        return all(points[i]["price"] < points[i - 1]["price"] for i in range(1, len(points)))

    hh = _is_rising(highs)
    hl = _is_rising(lows)
    lh = _is_falling(highs)
    ll = _is_falling(lows)
    result["higher_highs"] = hh
    result["higher_lows"] = hl
    result["lower_highs"] = lh
    result["lower_lows"] = ll

    # EMA-based trend context when available (actual calculated values)
    ema_trend = None
    last = df.iloc[-1]
    if all(col in df.columns for col in ["EMA_20", "EMA_50", "EMA_200"]):
        ema20 = _safe_float(last.get("EMA_20"))
        ema50 = _safe_float(last.get("EMA_50"))
        ema200 = _safe_float(last.get("EMA_200"))
        if None not in (ema20, ema50, ema200):
            if ema20 > ema50 > ema200:
                ema_trend = "BULLISH"
                result["reasons"].append("EMA stack is bullish (EMA20 > EMA50 > EMA200).")
            elif ema20 < ema50 < ema200:
                ema_trend = "BEARISH"
                result["reasons"].append("EMA stack is bearish (EMA20 < EMA50 < EMA200).")
            else:
                result["reasons"].append("EMA stack is mixed.")
    else:
        # fallback: simple close vs rolling means from actual closes
        closes = df["close"].astype(float)
        if len(closes) >= 50:
            sma20 = closes.tail(20).mean()
            sma50 = closes.tail(50).mean()
            if sma20 > sma50:
                ema_trend = "BULLISH"
                result["reasons"].append("Short-term average is above medium-term average.")
            elif sma20 < sma50:
                ema_trend = "BEARISH"
                result["reasons"].append("Short-term average is below medium-term average.")

    # Determine structure
    if hh and hl:
        result["structure"] = "UPTREND"
        result["trend"] = "BULLISH"
        result["reasons"].append("Price is forming higher highs and higher lows.")
    elif lh and ll:
        result["structure"] = "DOWNTREND"
        result["trend"] = "BEARISH"
        result["reasons"].append("Price is forming lower highs and lower lows.")
    elif hh or hl:
        result["structure"] = "BULLISH_LEANING"
        result["trend"] = "BULLISH" if ema_trend != "BEARISH" else "NEUTRAL"
        result["reasons"].append("Some bullish structure is present, but not fully confirmed.")
    elif lh or ll:
        result["structure"] = "BEARISH_LEANING"
        result["trend"] = "BEARISH" if ema_trend != "BULLISH" else "NEUTRAL"
        result["reasons"].append("Some bearish structure is present, but not fully confirmed.")
    else:
        result["structure"] = "RANGE"
        result["trend"] = "NEUTRAL"
        result["reasons"].append("No clear higher-high/higher-low or lower-high/lower-low sequence detected.")

    # If EMA trend strongly disagrees with structure, mark neutral/conflicted
    if ema_trend and result["trend"] != "NEUTRAL" and ema_trend != result["trend"]:
        result["reasons"].append(f"Structure/EMA conflict: structure leans {result['trend']} but EMA trend is {ema_trend}.")
        result["trend"] = "NEUTRAL"
    elif ema_trend and result["trend"] == "NEUTRAL" and result["structure"] == "RANGE":
        # keep neutral but note EMA
        pass

    result["reasons"] = list(dict.fromkeys(result["reasons"]))
    return result
