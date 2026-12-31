import numpy as np
import pandas as pd

from intelligence.smart_money_concepts import (
    analyze_smart_money_concepts,
    calculate_premium_discount,
    detect_fair_value_gaps,
    detect_order_blocks,
)


def make_df(rows):
    index = pd.date_range("2025-01-01", periods=len(rows), freq="h", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=index)


def test_detects_bullish_fvg_and_later_inversion():
    df = make_df([
        [100, 101, 99, 100],
        [100, 102, 99.5, 101],
        [104, 106, 103, 105],
        [104, 105, 102, 103],
        [100, 102, 99, 100],
    ])
    result = detect_fair_value_gaps(df, min_gap_atr=0)
    assert result["status"] == "ANALYZED"
    gap = next(item for item in result["bullish_gaps"] if item["formed_bar"] == 2)
    assert gap["lower"] == 101.0
    assert gap["upper"] == 103.0
    assert gap["status"] == "INVERTED_BEARISH"
    assert len(result["inverse_fvgs"]) == 1


def test_detects_bearish_fvg():
    df = make_df([
        [105, 106, 104, 105],
        [104, 105, 103, 104],
        [100, 101, 98, 99],
    ])
    result = detect_fair_value_gaps(df, min_gap_atr=0)
    gap = next(item for item in result["bearish_gaps"] if item["formed_bar"] == 2)
    assert gap["lower"] == 101.0
    assert gap["upper"] == 104.0
    assert gap["status"] == "OPEN"


def test_order_block_requires_displacement_and_opposing_candle():
    rows = []
    for i in range(15):
        rows.append([100.0, 101.0, 99.0, 100.2])
    rows[13] = [100.0, 100.5, 99.0, 99.5]  # final bearish candle
    rows[14] = [100.0, 105.0, 99.8, 104.5]  # strong bullish range break
    result = detect_order_blocks(make_df(rows), displacement_atr=1.0, break_lookback=10)
    assert result["status"] == "ANALYZED"
    assert any(item["direction"] == "BULLISH" for item in result["bullish_order_blocks"])
    block = result["bullish_order_blocks"][-1]
    assert block["lower"] == 99.0
    assert block["upper"] == 100.5


def test_premium_discount_classifies_recent_range():
    rows = [[100, 101, 99, 100] for _ in range(10)]
    rows[-1] = [101, 103, 100, 100.5]
    result = calculate_premium_discount(make_df(rows), lookback=10)
    assert result["status"] == "ANALYZED"
    assert result["zone"] == "DISCOUNT"
    assert result["equilibrium"] == 101.0


def test_smc_combined_result_has_all_modules():
    result = analyze_smart_money_concepts(make_df([[100, 101, 99, 100] for _ in range(60)]))
    assert result["fair_value_gaps"]["status"] == "ANALYZED"
    assert result["order_blocks"]["status"] == "ANALYZED"
    assert result["premium_discount"]["status"] == "ANALYZED"


def test_empty_data_is_handled_without_exception():
    result = analyze_smart_money_concepts(pd.DataFrame())
    assert result["fair_value_gaps"]["status"] == "INSUFFICIENT_DATA"
    assert result["order_blocks"]["status"] == "INSUFFICIENT_DATA"
    assert result["premium_discount"]["status"] == "INSUFFICIENT_DATA"


def test_invalid_settings_are_reported():
    df = make_df([[100, 101, 99, 100] for _ in range(20)])
    assert detect_fair_value_gaps(df, lookback=0)["status"] == "INVALID_SETTINGS"
    assert detect_order_blocks(df, break_lookback=0)["status"] == "INVALID_SETTINGS"
    assert calculate_premium_discount(df, lookback=0)["status"] == "INVALID_SETTINGS"
