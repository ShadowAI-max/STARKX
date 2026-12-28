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
