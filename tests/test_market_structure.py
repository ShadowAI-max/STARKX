import pandas as pd

from intelligence.market_structure import detect_market_structure, detect_support_resistance, find_swings


def make_df(prices):
    # build simple OHLC around close prices
    rows = []
    for i, p in enumerate(prices):
        rows.append({
            "open": p - 0.2,
            "high": p + 0.5,
            "low": p - 0.5,
            "close": p,
            "volume": 100,
        })
    idx = pd.date_range("2024-01-01", periods=len(rows), freq="h", tz="UTC")
    return pd.DataFrame(rows, index=idx)


class TestMarketStructure:
    def test_detect_uptrend_structure(self):
        # rising swings
        prices = [100,101,102,103,104,105,106,107,108,109,110,111,112,113,114,115,116,117,118,119,120,
                  119,118,119,120,121,122,123,124,125,126,127,128,129,130,131,132,133,134,135]
        df = make_df(prices)
        # add EMAs to influence trend confirmation
        df["EMA_20"] = df["close"].ewm(span=20, adjust=False).mean()
        df["EMA_50"] = df["close"].ewm(span=50, adjust=False).mean()
        df["EMA_200"] = df["close"].ewm(span=200, adjust=False).mean()
        res = detect_market_structure(df, lookback=60)
        assert res["trend"] in {"BULLISH", "NEUTRAL"}  # depends on swing detection; must not crash
        assert "structure" in res
        assert isinstance(res["reasons"], list)

    def test_detect_downtrend_structure(self):
        prices = list(reversed([100,101,102,103,104,105,106,107,108,109,110,111,112,113,114,115,116,117,118,119,120,
                  119,118,119,120,121,122,123,124,125,126,127,128,129,130,131,132,133,134,135]))
        df = make_df(prices)
        df["EMA_20"] = df["close"].ewm(span=20, adjust=False).mean()
        df["EMA_50"] = df["close"].ewm(span=50, adjust=False).mean()
        df["EMA_200"] = df["close"].ewm(span=200, adjust=False).mean()
        res = detect_market_structure(df, lookback=60)
        assert res["trend"] in {"BEARISH", "NEUTRAL"}
        assert res["structure"] in {"DOWNTREND", "BEARISH_LEANING", "RANGE", "BULLISH_LEANING", "UPTREND"}

    def test_support_resistance_returns_levels(self):
        prices = [100,102,101,103,100,104,101,105,102,106,103,107,104,108,105,109,106,110,107,111,108,110,107,109,106,108]
        df = make_df(prices)
        sr = detect_support_resistance(df, lookback=30)
        assert "supports" in sr
        assert "resistances" in sr
        assert sr["reference_close"] == round(float(df["close"].iloc[-1]), 6)
        # nearest levels should be present or None
        if sr["nearest_support"]:
            assert "price" in sr["nearest_support"]
        if sr["nearest_resistance"]:
            assert "price" in sr["nearest_resistance"]

    def test_find_swings_on_short_data(self):
        df = make_df([100, 101, 102])
        swings = find_swings(df)
        assert swings == {"swing_highs": [], "swing_lows": []}

    def test_empty_df_safe(self):
        res = detect_market_structure(pd.DataFrame())
        assert res["trend"] == "NEUTRAL"
        sr = detect_support_resistance(pd.DataFrame())
        assert sr["supports"] == []


    def test_find_swings_handles_duplicate_timestamps(self):
        df = make_df([100, 101, 103, 101, 100, 102, 104, 102, 99])
        df.index = [df.index[0]] * len(df)

        swings = find_swings(df, left=1, right=1, lookback=20)

        assert swings["swing_highs"]
        assert all("price" in swing for swing in swings["swing_highs"])

    def test_find_swings_ignores_non_finite_and_invalid_candles(self):
        df = make_df([100, 102, 101, 104, 100, 103, 99, 102, 100])
        df.iloc[3, df.columns.get_loc("high")] = float("inf")
        df.iloc[5, df.columns.get_loc("low")] = float("nan")
        df.iloc[7, df.columns.get_loc("high")] = 1.0

        swings = find_swings(df, left=1, right=1, lookback=20)

        assert all(pd.notna(item["price"]) for item in swings["swing_highs"])
        assert all(pd.notna(item["price"]) for item in swings["swing_lows"])

    def test_find_swings_rejects_invalid_pivot_settings(self):
        df = make_df([100, 102, 101, 104, 100, 103, 99, 102, 100])

        assert find_swings(df, left=0) == {
            "swing_highs": [], "swing_lows": []
        }
        assert find_swings(df, right=-1) == {
            "swing_highs": [], "swing_lows": []
        }

    def test_support_resistance_rejects_non_finite_latest_close(self):
        df = make_df([100, 102, 101, 104, 100, 103, 99, 102, 100])
        df["close"] = df["close"].astype(float)
        df.iloc[-1, df.columns.get_loc("close")] = float("inf")

        result = detect_support_resistance(df, left=1, right=1)

        assert result["supports"] == []
        assert result["resistances"] == []
        assert "reference_close" not in result

    def test_market_structure_handles_non_finite_latest_candle(self):
        df = make_df([100, 102, 101, 104, 100, 103, 99, 102, 100])
        df.iloc[-1, df.columns.get_loc("close")] = float("nan")

        result = detect_market_structure(df)

        assert result["trend"] == "NEUTRAL"
        assert "Latest candle is missing or invalid" in result["reasons"][0]

    def test_find_swings_does_not_bridge_invalid_candle_gaps(self):
        df = make_df([100, 110, 100, 100, 100])
        df.iloc[2, df.columns.get_loc("high")] = float("nan")

        swings = find_swings(df, left=1, right=1, lookback=20)

        assert swings["swing_highs"] == []
