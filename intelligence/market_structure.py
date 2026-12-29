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
        if value is None:
            return None
        result = float(value)
        return result if np.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _prepare_swing_data(df: pd.DataFrame) -> pd.DataFrame:
    """Return finite, structurally valid candles without relying on unique indices."""
    if not isinstance(df, pd.DataFrame) or df.empty:
        return pd.DataFrame()
    if not {"high", "low"}.issubset(df.columns):
        return pd.DataFrame()
    data = df.copy()
    for column in ("high", "low"):
        data[column] = pd.to_numeric(data[column], errors="coerce")
    # Keep invalid rows in place: they are gaps, not candles to skip over.
    return data.replace([np.inf, -np.inf], np.nan)


def _valid_pivot_settings(left: int, right: int, lookback: int) -> bool:
    return all(
        isinstance(value, int) and not isinstance(value, bool) and value >= 1
        for value in (left, right, lookback)
    )


def _has_valid_latest_candle(df: pd.DataFrame) -> bool:
    if not isinstance(df, pd.DataFrame) or df.empty:
        return False
    required = {"high", "low", "close"}
    if not required.issubset(df.columns):
        return False
    latest = df.iloc[-1]
    values = []
    for column in ("high", "low", "close"):
        try:
            values.append(float(latest[column]))
        except (TypeError, ValueError, OverflowError):
            return False
    high, low, close = values
    return (
        all(np.isfinite(value) for value in values)
        and high >= low
        and low <= close <= high
    )


def _pivot_highs(df: pd.DataFrame, left: int = 3, right: int = 3) -> pd.Series:
    values = df["high"].to_numpy(dtype=float)
    lows = df["low"].to_numpy(dtype=float)
    valid = np.isfinite(values) & np.isfinite(lows) & (values >= lows)
    result = [False] * len(values)
    for i in range(left, len(values) - right):
        window = slice(i - left, i + right + 1)
        if not valid[window].all():
            continue
        center = values[i]
        neighbors = list(values[i - left:i]) + list(values[i + 1:i + right + 1])
        result[i] = bool(
            all(center >= value for value in neighbors)
            and any(center > value for value in neighbors)
        )
    return pd.Series(result, index=df.index, dtype=bool)


def _pivot_lows(df: pd.DataFrame, left: int = 3, right: int = 3) -> pd.Series:
    values = df["low"].to_numpy(dtype=float)
    highs = df["high"].to_numpy(dtype=float)
    valid = np.isfinite(values) & np.isfinite(highs) & (highs >= values)
    result = [False] * len(values)
    for i in range(left, len(values) - right):
        window = slice(i - left, i + right + 1)
        if not valid[window].all():
            continue
        center = values[i]
        neighbors = list(values[i - left:i]) + list(values[i + 1:i + right + 1])
        result[i] = bool(
            all(center <= value for value in neighbors)
            and any(center < value for value in neighbors)
        )
    return pd.Series(result, index=df.index, dtype=bool)


def find_swings(
    df: pd.DataFrame,
    left: int = 3,
    right: int = 3,
    lookback: int = 120,
) -> Dict[str, List[Dict[str, Any]]]:
    """Find recent swing highs/lows from finite, structurally valid OHLC data."""
    empty = {"swing_highs": [], "swing_lows": []}
    if not _valid_pivot_settings(left, right, lookback):
        return empty

    data = _prepare_swing_data(df)
    if data.empty:
        return empty

    data = data.tail(max(lookback, left + right + 1))
    if len(data) < left + right + 1:
        return empty

    highs_mask = _pivot_highs(data, left=left, right=right).to_numpy()
    lows_mask = _pivot_lows(data, left=left, right=right).to_numpy()

    swing_highs: List[Dict[str, Any]] = []
    swing_lows: List[Dict[str, Any]] = []
    for position, (is_high, is_low) in enumerate(zip(highs_mask, lows_mask)):
        timestamp = data.index[position]
        timestamp_text = (
            timestamp.isoformat() if hasattr(timestamp, "isoformat")
            else str(timestamp)
        )
        if is_high:
            swing_highs.append({
                "time": timestamp_text,
                "price": round(float(data.iloc[position]["high"]), 6),
                "type": "high",
            })
        if is_low:
            swing_lows.append({
                "time": timestamp_text,
                "price": round(float(data.iloc[position]["low"]), 6),
                "type": "low",
            })

    return {"swing_highs": swing_highs, "swing_lows": swing_lows}


def _cluster_levels(prices: List[float], tolerance_pct: float = 0.0015) -> List[Dict[str, Any]]:
    """Cluster nearby price levels into support/resistance zones."""
    if not np.isfinite(tolerance_pct) or tolerance_pct < 0:
        return []
    finite_prices = [float(p) for p in prices if np.isfinite(p)]
    if not finite_prices:
        return []
    sorted_prices = sorted(finite_prices)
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
    empty = {
        "supports": [],
        "resistances": [],
        "nearest_support": None,
        "nearest_resistance": None,
    }
    if (
        not _valid_pivot_settings(left, right, lookback)
        or not isinstance(max_levels, int)
        or isinstance(max_levels, bool)
        or max_levels < 1
        or not np.isfinite(tolerance_pct)
        or tolerance_pct < 0
    ):
        return empty

    if not _has_valid_latest_candle(df):
        return empty
    data = _prepare_swing_data(df)
    if data.empty or "close" not in data.columns:
        return empty
    data["close"] = pd.to_numeric(data["close"], errors="coerce")
    data = data.replace([np.inf, -np.inf], np.nan)
    if data.empty:
        return empty

    swings = find_swings(data, left=left, right=right, lookback=lookback)
    close = _safe_float(data["close"].iloc[-1])
    if close is None:
        return empty

    high_prices = [s["price"] for s in swings["swing_highs"]]
    low_prices = [s["price"] for s in swings["swing_lows"]]

    # Also include recent rolling extremes as context (actual data)
    recent = data.tail(min(lookback, len(data)))
    valid_recent = recent.loc[
        np.isfinite(recent["high"])
        & np.isfinite(recent["low"])
        & (recent["high"] >= recent["low"])
    ]
    if not valid_recent.empty:
        high_prices.append(float(valid_recent["high"].max()))
        low_prices.append(float(valid_recent["low"].min()))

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
    if not isinstance(lookback, int) or isinstance(lookback, bool) or lookback < 1:
        result["reasons"].append("Invalid lookback setting for structure analysis.")
        return result

    if not _has_valid_latest_candle(df):
        result["reasons"].append("Latest candle is missing or invalid; current structure is unavailable.")
        return result

    data = _prepare_swing_data(df)
    data["close"] = pd.to_numeric(data["close"], errors="coerce")
    data = data.replace([np.inf, -np.inf], np.nan)
    if data.empty:
        result["reasons"].append("No finite, valid OHLC candles available for structure analysis.")
        return result

    swings = find_swings(data, left=3, right=3, lookback=lookback)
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
    last = data.iloc[-1]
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
        closes = data["close"].dropna().astype(float)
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
