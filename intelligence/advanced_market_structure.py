"""Educational market-structure pattern analysis.

This module identifies possible accumulation, liquidity-sweep, volume-profile,
and distribution patterns. These are descriptive heuristics, not proof of
market intent or predictions of future price movement.

Volume profile is approximated from candle OHLCV data. It is not tick-level
or exchange order-book volume.
"""

from __future__ import annotations

from typing import Any, Dict

import numpy as np
import pandas as pd


def _empty_result(status: str, message: str) -> Dict[str, Any]:
    return {
        "status": status,
        "classification": status,
        "confidence_score": 0,
        "evidence": [],
        "warnings": [message] if message else [],
    }


def _prepare(df: pd.DataFrame, minimum: int = 1):
    required = ["open", "high", "low", "close"]

    if not isinstance(df, pd.DataFrame) or df.empty:
        return None, "No candle data available."

    if not all(column in df.columns for column in required):
        return None, "Required OHLC columns are missing."

    data = df.copy()

    for column in required:
        data[column] = pd.to_numeric(data[column], errors="coerce")

    data = data.replace([np.inf, -np.inf], np.nan)
    data = data.dropna(subset=required)

    valid = (
        (data["high"] >= data["low"])
        & (data["high"] >= data["open"])
        & (data["high"] >= data["close"])
        & (data["low"] <= data["open"])
        & (data["low"] <= data["close"])
    )
    data = data.loc[valid]

    if len(data) < minimum:
        return None, f"Insufficient valid candles; need at least {minimum}."

    return data, None


def detect_accumulation(
    df: pd.DataFrame,
    lookback: int = 40,
) -> Dict[str, Any]:
    data, error = _prepare(df, minimum=lookback)

    if error:
        return _empty_result("INSUFFICIENT_DATA", error)

    window = data.tail(lookback)
    midpoint = (window["high"] + window["low"]) / 2
    price_range = float(window["high"].max() - window["low"].min())

    average_price = float(window["close"].mean())

    if average_price <= 0:
        return _empty_result("DATA_UNAVAILABLE", "Invalid average price.")

    range_pct = price_range / average_price * 100
    first_half = window.iloc[: lookback // 2]
    second_half = window.iloc[lookback // 2:]

    evidence = []

    if range_pct <= 4:
        evidence.append("Price remained within a relatively narrow range.")

    if len(first_half) and len(second_half):
        first_low = float(first_half["low"].min())
        second_low = float(second_half["low"].min())

        if second_low >= first_low * 0.995:
            evidence.append("Recent lows did not extend materially lower.")

    if window["close"].iloc[-1] >= midpoint.iloc[-1]:
        evidence.append("Latest close is in the upper half of its candle.")

    detected = len(evidence) >= 2

    return {
        "status": "ANALYZED",
        "classification": (
            "POTENTIAL_ACCUMULATION" if detected else "NOT_DETECTED"
        ),
        "confidence_score": min(100, len(evidence) * 30),
        "evidence": evidence,
        "warnings": [
            "A narrow range does not prove institutional accumulation."
        ],
        "lookback_candles": lookback,
        "range_percent": round(range_pct, 3),
    }


def detect_liquidity_sweeps(
    df: pd.DataFrame,
    lookback: int = 20,
) -> Dict[str, Any]:
    data, error = _prepare(df, minimum=lookback + 1)

    if error:
        return _empty_result("INSUFFICIENT_DATA", error)

    previous = data.iloc[-lookback - 1:-1]
    latest = data.iloc[-1]

    previous_high = float(previous["high"].max())
    previous_low = float(previous["low"].min())

    swept_high = (
        float(latest["high"]) > previous_high
        and float(latest["close"]) < previous_high
    )

    swept_low = (
        float(latest["low"]) < previous_low
        and float(latest["close"]) > previous_low
    )

    evidence = []

    if swept_high:
        evidence.append(
            "Price moved above the previous range high and closed back below it."
        )

    if swept_low:
        evidence.append(
            "Price moved below the previous range low and closed back above it."
        )

    if swept_high and swept_low:
        classification = "BOTH_BOUNDARIES_SWEPT"
    elif swept_high:
        classification = "POTENTIAL_UPSIDE_LIQUIDITY_SWEEP"
    elif swept_low:
        classification = "POTENTIAL_DOWNSIDE_LIQUIDITY_SWEEP"
    else:
        classification = "NOT_DETECTED"

    return {
        "status": "ANALYZED",
        "classification": classification,
        "confidence_score": 50 if evidence else 0,
        "evidence": evidence,
        "warnings": [
            "A failed range breakout is not proof of deliberate manipulation."
        ],
        "lookback_candles": lookback,
    }


def calculate_volume_profile(
    df: pd.DataFrame,
    bins: int = 24,
    value_area_pct: float = 0.70,
) -> Dict[str, Any]:
    data, error = _prepare(df, minimum=2)

    if error:
        return _empty_result("INSUFFICIENT_DATA", error)

    if "volume" not in data.columns:
        return _empty_result(
            "DATA_UNAVAILABLE",
            "Volume column is missing.",
        )

    volume = pd.to_numeric(data["volume"], errors="coerce")

    if volume.isna().any() or not np.isfinite(volume).all():
        return _empty_result(
            "DATA_UNAVAILABLE",
            "Volume contains missing or invalid values.",
        )

    if (volume < 0).any() or float(volume.sum()) <= 0:
        return _empty_result(
            "DATA_UNAVAILABLE",
            "Volume is zero or invalid; profile cannot be calculated.",
        )

    if bins < 2 or not 0 < value_area_pct < 1:
        return _empty_result(
            "INVALID_SETTINGS",
            "Bins and value-area percentage are invalid.",
        )

    lows = data["low"].to_numpy(dtype=float)
    highs = data["high"].to_numpy(dtype=float)
    volumes = volume.to_numpy(dtype=float)

    minimum = float(np.min(lows))
    maximum = float(np.max(highs))

    if maximum <= minimum:
        return _empty_result(
            "DATA_UNAVAILABLE",
            "Price range is too narrow to build a profile.",
        )

    edges = np.linspace(minimum, maximum, bins + 1)
    profile = np.zeros(bins, dtype=float)

    # Approximate each candle's volume as evenly distributed
    # across the price bins touched by its high-low range.
    for low, high, candle_volume in zip(lows, highs, volumes):
        first = max(0, np.searchsorted(edges, low, side="right") - 1)
        last = min(bins - 1, np.searchsorted(edges, high, side="left"))

        touched = np.arange(first, last + 1)

        if len(touched):
            profile[touched] += candle_volume / len(touched)

    if profile.sum() <= 0:
        return _empty_result(
            "DATA_UNAVAILABLE",
            "No usable volume could be allocated.",
        )

    centers = (edges[:-1] + edges[1:]) / 2
    poc_index = int(np.argmax(profile))

    target_volume = profile.sum() * value_area_pct
    selected = {poc_index}
    accumulated = float(profile[poc_index])

    left = poc_index - 1
    right = poc_index + 1

    while accumulated < target_volume and (left >= 0 or right < bins):
        left_volume = profile[left] if left >= 0 else -1
        right_volume = profile[right] if right < bins else -1

        if right_volume > left_volume:
            selected.add(right)
            accumulated += float(profile[right])
            right += 1
        elif left >= 0:
            selected.add(left)
            accumulated += float(profile[left])
            left -= 1
        else:
            break

    vah = float(edges[max(selected) + 1])
    val = float(edges[min(selected)])

    average_volume = float(profile.mean())
    hvn = [
        round(float(centers[i]), 6)
        for i in range(1, bins - 1)
        if profile[i] > profile[i - 1]
        and profile[i] > profile[i + 1]
        and profile[i] >= average_volume
    ]

    lvn = [
        round(float(centers[i]), 6)
        for i in range(1, bins - 1)
        if profile[i] < profile[i - 1]
        and profile[i] < profile[i + 1]
        and profile[i] < average_volume
    ]

    return {
        "status": "ANALYZED",
        "classification": "ESTIMATED_VOLUME_PROFILE",
        "confidence_score": 40,
        "poc": round(float(centers[poc_index]), 6),
        "vah": round(vah, 6),
        "val": round(val, 6),
        "hvn_levels": hvn,
        "lvn_levels": lvn,
        "total_volume": round(float(profile.sum()), 3),
        "bins": bins,
        "value_area_percent": value_area_pct,
        "method": "Candle OHLCV range allocation approximation",
        "warnings": [
            "This is an estimated candle-based profile, not tick-level volume.",
            "Source volume may differ from centralized exchange volume.",
        ],
    }


def detect_distribution(
    df: pd.DataFrame,
    lookback: int = 40,
) -> Dict[str, Any]:
    data, error = _prepare(df, minimum=lookback)

    if error:
        return _empty_result("INSUFFICIENT_DATA", error)

    window = data.tail(lookback)
    midpoint = (window["high"] + window["low"]) / 2

    average_price = float(window["close"].mean())

    if average_price <= 0:
        return _empty_result("DATA_UNAVAILABLE", "Invalid average price.")

    range_pct = (
        float(window["high"].max() - window["low"].min())
        / average_price
        * 100
    )

    first_half = window.iloc[: lookback // 2]
    second_half = window.iloc[lookback // 2:]

    evidence = []

    if range_pct <= 4:
        evidence.append("Price remained within a relatively narrow range.")

    if len(first_half) and len(second_half):
        first_high = float(first_half["high"].max())
        second_high = float(second_half["high"].max())

        if second_high <= first_high * 1.005:
            evidence.append("Recent highs did not extend materially higher.")

    if window["close"].iloc[-1] <= midpoint.iloc[-1]:
        evidence.append("Latest close is in the lower half of its candle.")

    detected = len(evidence) >= 2

    return {
        "status": "ANALYZED",
        "classification": (
            "POTENTIAL_DISTRIBUTION" if detected else "NOT_DETECTED"
        ),
        "confidence_score": min(100, len(evidence) * 30),
        "evidence": evidence,
        "warnings": [
            "A sideways or weakening range does not prove distribution."
        ],
        "lookback_candles": lookback,
        "range_percent": round(range_pct, 3),
    }


def analyze_advanced_market_structure(
    df: pd.DataFrame,
) -> Dict[str, Any]:
    """Run all four independent educational analysis modules."""

    return {
        "accumulation": detect_accumulation(df),
        "liquidity_sweeps": detect_liquidity_sweeps(df),
        "volume_profile": calculate_volume_profile(df),
        "distribution": detect_distribution(df),
        "notes": [
            "Patterns are descriptive heuristics, not trading instructions.",
            "Confidence scores measure heuristic evidence only, not outcome probability.",
        ],
    }
