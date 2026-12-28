import numpy as np
import pandas as pd

from intelligence.advanced_market_structure import (
    analyze_advanced_market_structure,
    calculate_volume_profile,
    detect_accumulation,
    detect_distribution,
    detect_liquidity_sweeps,
)


def make_df(size=60):
    index = pd.date_range(
        "2024-01-01",
        periods=size,
        freq="h",
        tz="UTC",
    )
    close = np.full(size, 2000.0)

    return pd.DataFrame(
        {
            "open": close - 0.2,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": np.full(size, 100.0),
        },
        index=index,
    )


def test_accumulation_returns_valid_result():
    result = detect_accumulation(make_df())

    assert result["status"] == "ANALYZED"
    assert "classification" in result
    assert "evidence" in result


def test_distribution_returns_valid_result():
    result = detect_distribution(make_df())

    assert result["status"] == "ANALYZED"
    assert "classification" in result


def test_liquidity_sweep_returns_valid_result():
    result = detect_liquidity_sweeps(make_df())

    assert result["status"] == "ANALYZED"
    assert "classification" in result


def test_volume_profile_returns_valid_levels():
    result = calculate_volume_profile(make_df())

    assert result["status"] == "ANALYZED"
    assert result["poc"] is not None
    assert result["vah"] >= result["val"]
    assert result["total_volume"] > 0


def test_volume_profile_missing_volume():
    df = make_df().drop(columns=["volume"])

    result = calculate_volume_profile(df)

    assert result["status"] == "DATA_UNAVAILABLE"


def test_volume_profile_zero_volume():
    df = make_df()
    df["volume"] = 0

    result = calculate_volume_profile(df)

    assert result["status"] == "DATA_UNAVAILABLE"


def test_empty_dataframe_is_safe():
    df = pd.DataFrame()

    assert detect_accumulation(df)["status"] == "INSUFFICIENT_DATA"
    assert detect_distribution(df)["status"] == "INSUFFICIENT_DATA"
    assert detect_liquidity_sweeps(df)["status"] == "INSUFFICIENT_DATA"
    assert calculate_volume_profile(df)["status"] == "INSUFFICIENT_DATA"


def test_invalid_candle_data_is_filtered():
    df = make_df()
    df.loc[df.index[-25:], "high"] = 1000

    result = detect_accumulation(df)

    assert result["status"] == "INSUFFICIENT_DATA"


def test_combined_analysis_contains_all_four_modules():
    result = analyze_advanced_market_structure(make_df())

    assert "accumulation" in result
    assert "liquidity_sweeps" in result
    assert "volume_profile" in result
    assert "distribution" in result
    assert "notes" in result


def test_short_data_does_not_crash():
    df = make_df(size=5)

    assert detect_accumulation(df)["status"] == "INSUFFICIENT_DATA"
    assert detect_distribution(df)["status"] == "INSUFFICIENT_DATA"
    assert detect_liquidity_sweeps(df)["status"] == "INSUFFICIENT_DATA"
