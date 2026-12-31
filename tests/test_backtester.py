import numpy as np
import pandas as pd
import pytest

from intelligence import backtester
from intelligence.backtester import BacktestConfig, run_backtest, run_multi_timeframe_backtest


def make_ohlcv_df(n=260, seed=7, start=2000.0, trend=0.0, freq="D"):
    rng = np.random.default_rng(seed)
    steps = rng.normal(trend, 1.0, size=n)
    close = start + np.cumsum(steps)
    close = np.maximum(close, 10.0)
    open_ = close + rng.normal(0, 0.3, size=n)
    high = np.maximum(open_, close) + rng.uniform(0.1, 1.0, size=n)
    low = np.minimum(open_, close) - rng.uniform(0.1, 1.0, size=n)
    low = np.maximum(low, 1.0)
    volume = rng.integers(100, 1000, size=n).astype(float)
    df = pd.DataFrame({
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    })
    df.index = pd.date_range("2024-01-01", periods=n, freq=freq, tz="UTC")
    return df


def make_simple_df():
    # deterministic, easy-to-reason prices
    idx = pd.date_range("2024-01-01", periods=6, freq="D", tz="UTC")
    df = pd.DataFrame({
        "open":  [100.0, 100.0, 110.0, 120.0, 115.0, 105.0],
        "high":  [101.0, 101.0, 111.0, 121.0, 116.0, 106.0],
        "low":   [ 99.0,  99.0, 109.0, 119.0, 114.0, 104.0],
        "close": [100.0, 100.0, 110.0, 120.0, 115.0, 105.0],
        "volume":[1000, 1000, 1000, 1000, 1000, 1000],
    }, index=idx)
    return df


class TestBacktestConfig:
    def test_defaults(self):
        cfg = BacktestConfig()
        cfg.validate()
        assert cfg.initial_capital == 10000.0
        assert cfg.spread >= 0
        assert cfg.commission >= 0

    def test_invalid_values(self):
        with pytest.raises(ValueError):
            BacktestConfig(initial_capital=0).validate()
        with pytest.raises(ValueError):
            BacktestConfig(position_size=0).validate()
        with pytest.raises(ValueError):
            BacktestConfig(position_size=1.5).validate()
        with pytest.raises(ValueError):
            BacktestConfig(spread=-0.1).validate()
        with pytest.raises(ValueError):
            BacktestConfig(commission=-0.1).validate()
        with pytest.raises(ValueError):
            BacktestConfig(slippage=-0.1).validate()
        with pytest.raises(ValueError):
            BacktestConfig(stop_loss_pct=0).validate()
        with pytest.raises(ValueError):
            BacktestConfig(take_profit_pct=-1).validate()
        with pytest.raises(ValueError):
            BacktestConfig(smc_filter_mode="unknown").validate()


class TestRunBacktestValidation:
    def test_rejects_empty_df(self):
        with pytest.raises(ValueError):
            run_backtest(pd.DataFrame())

    def test_rejects_non_dataframe(self):
        with pytest.raises(TypeError):
            run_backtest([1, 2, 3])  # type: ignore[arg-type]

    def test_rejects_missing_columns(self):
        df = pd.DataFrame({"close": [1, 2, 3]})
        with pytest.raises(ValueError):
            run_backtest(df)

    def test_accepts_minimal_ohlc(self):
        df = make_ohlcv_df(n=60)[["open", "high", "low", "close"]].copy()
        report = run_backtest(df)
        assert report["status"] == "OK"


class TestBacktestNoLookahead:
    def test_signal_generator_sees_only_history_up_to_bar(self, monkeypatch):
        df = make_simple_df()
        seen_lengths = []
        seen_last_times = []

        def fake_generate_signal(history, multi_timeframe=None, use_precomputed_indicators=False):
            # history must be a prefix of the full df
            seen_lengths.append(len(history))
            seen_last_times.append(history.index[-1])
            # ensure no future rows leaked: last index of history must be <= current iteration point
            # and history should start at df start
            assert history.index[0] == df.index[0]
            return {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}}

        monkeypatch.setattr(backtester, "generate_signal", fake_generate_signal)
        report = run_backtest(df, config=BacktestConfig())

        # generate_signal is called only when there is enough history (>=2 bars)
        # and it must receive only data up to the current bar (no look-ahead).
        assert seen_lengths == [2, 3, 4, 5, 6]
        assert seen_last_times == list(df.index)[1:]
        # verify each call saw a prefix ending at the current bar
        for length, last_time in zip(seen_lengths, seen_last_times):
            assert last_time == df.index[length - 1]
        assert report["status"] == "OK"

    def test_multi_timeframe_uses_only_fully_closed_rows(self, monkeypatch):
        idx = pd.date_range("2024-01-01", periods=6, freq="D", tz="UTC")
        primary = pd.DataFrame({
            "open": [100,  101, 102, 103, 104, 105],
            "high": [101,  102, 103, 104, 105, 106],
            "low":  [ 99,  100, 101, 102, 103, 104],
            "close":[100,  101, 102, 103, 104, 105],
            "volume":[100]*6,
        }, index=idx)
        # Two-day candles are indexed by their OPEN time. The Jan 1 candle
        # is not complete until Jan 3; the Jan 3 candle is not complete until Jan 5.
        htf_idx = pd.date_range("2024-01-01", periods=3, freq="2D", tz="UTC")
        htf = pd.DataFrame({
            "open": [100, 102, 104],
            "high": [101, 103, 105],
            "low":  [99, 101, 103],
            "close":[100, 102, 104],
            "volume":[100]*3,
        }, index=htf_idx)

        captured = []

        def fake_analyze_timeframes(snapshot):
            captured.append({tf: list(d.index) for tf, d in snapshot.items()})
            return {tf: {"status": "INSUFFICIENT DATA"} for tf in snapshot}

        monkeypatch.setattr(backtester, "analyze_timeframes", fake_analyze_timeframes)
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}},
        )

        report = run_multi_timeframe_backtest({"1d": primary, "2d": htf}, primary_timeframe="1d")
        assert report["status"] == "OK"

        # Jan 1 primary bar closes Jan 2: no two-day candle has closed yet.
        assert captured[0].get("2d", []) == []
        # Jan 2 primary bar closes Jan 3: Jan 1 two-day candle is now complete.
        assert captured[1]["2d"] == [htf_idx[0]]
        # Jan 3 primary bar closes Jan 4: Jan 3 two-day candle is still incomplete.
        assert captured[2]["2d"] == [htf_idx[0]]
        # Jan 4 primary bar closes Jan 5: Jan 3 two-day candle becomes available.
        assert captured[3]["2d"] == [htf_idx[0], htf_idx[1]]
        # Jan 5 primary bar closes Jan 6: Jan 5 two-day candle is still incomplete.
        assert captured[4]["2d"] == [htf_idx[0], htf_idx[1]]
        assert captured[5]["2d"] == [htf_idx[0], htf_idx[1], htf_idx[2]]

    def test_multi_timeframe_rejects_unknown_duration_label(self):
        df = make_ohlcv_df(n=60, freq="h")
        with pytest.raises(ValueError, match="unsupported timeframe"):
            run_multi_timeframe_backtest({"1h": df, "custom": df}, primary_timeframe="1h")


class TestBacktestSimulation:
    def test_buy_signal_enters_next_open_and_exits_on_sell_signal(self, monkeypatch):
        df = make_simple_df()
        # signals by bar index: bar0 WAIT, bar1 BUY (enter at bar2 open), bar2 WAIT, bar3 SELL (exit at bar4 open)
        signals = ["WAIT", "BUY", "WAIT", "SELL", "WAIT", "WAIT"]

        def fake_generate_signal(history, multi_timeframe=None, use_precomputed_indicators=False):
            i = len(history) - 1
            return {"signal": signals[i], "strength": 80, "bias": "BULLISH", "reasons": ["test"], "conflicts": [], "consensus": {}}

        monkeypatch.setattr(backtester, "generate_signal", fake_generate_signal)
        cfg = BacktestConfig(initial_capital=1000.0, position_size=1.0, spread=0.0, commission=0.0, slippage=0.0)
        report = run_backtest(df, config=cfg)

        assert report["metrics"]["number_of_trades"] == 1
        trade = report["trades"][0]
        assert trade["direction"] == "long"
        # entry should be next bar after BUY signal (bar1) => bar2 open
        assert trade["signal_time"] == df.index[1]
        assert trade["entry_time"] == df.index[2]
        assert trade["entry_price"] == 110.0
        # exit should be next bar after SELL signal (bar3) => bar4 open
        assert trade["exit_time"] == df.index[4]
        assert trade["exit_price"] == 115.0
        assert trade["exit_reason"] == "opposite_signal"
        assert trade["net_pnl"] == pytest.approx((115.0 - 110.0) * (1000.0 / 110.0))

    def test_scheduled_opposite_exit_at_open_precedes_intrabar_stop(self, monkeypatch):
        df = make_simple_df()
        # The scheduled exit is at bar 4 open (115). Its low also crosses
        # the stop level, but the already-scheduled open exit must win.
        df.loc[df.index[4], "low"] = 100.0
        signals = ["WAIT", "BUY", "WAIT", "SELL", "WAIT", "WAIT"]
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda history, **k: {
                "signal": signals[len(history) - 1],
                "strength": 80,
                "bias": "BULLISH",
                "reasons": [],
                "conflicts": [],
                "consensus": {},
            },
        )
        cfg = BacktestConfig(
            initial_capital=1000.0,
            spread=0.0,
            commission=0.0,
            slippage=0.0,
            stop_loss_pct=0.05,
        )

        report = run_backtest(df, config=cfg)
        trade = report["trades"][0]

        assert trade["exit_time"] == df.index[4]
        assert trade["exit_price"] == 115.0
        assert trade["exit_reason"] == "opposite_signal"

    def test_scheduled_exit_waits_for_next_valid_open(self, monkeypatch):
        df = make_simple_df()
        # The exit is due on bar 4, but its open is missing. The low crosses
        # the stop; that intrabar move must not pre-empt the scheduled exit.
        df.loc[df.index[4], "open"] = np.nan
        df.loc[df.index[4], "low"] = 100.0
        signals = ["WAIT", "BUY", "WAIT", "SELL", "WAIT", "WAIT"]
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda history, **k: {
                "signal": signals[len(history) - 1],
                "strength": 80,
                "bias": "BULLISH",
                "reasons": [],
                "conflicts": [],
                "consensus": {},
            },
        )
        cfg = BacktestConfig(
            initial_capital=1000.0,
            spread=0.0,
            commission=0.0,
            slippage=0.0,
            stop_loss_pct=0.05,
        )

        report = run_backtest(df, config=cfg)
        trade = report["trades"][0]

        assert trade["exit_time"] == df.index[5]
        assert trade["exit_price"] == 105.0
        assert trade["exit_reason"] == "opposite_signal"

    def test_costs_and_spread_reduce_profit(self, monkeypatch):
        df = make_simple_df()
        signals = ["WAIT", "BUY", "WAIT", "SELL", "WAIT", "WAIT"]
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BULLISH", "reasons": [], "conflicts": [], "consensus": {}})

        cfg_no_cost = BacktestConfig(initial_capital=1000.0, position_size=1.0, spread=0.0, commission=0.0, slippage=0.0)
        cfg_cost = BacktestConfig(initial_capital=1000.0, position_size=1.0, spread=0.002, commission=0.001, slippage=0.001)
        r_no = run_backtest(df, config=cfg_no_cost)
        r_cost = run_backtest(df, config=cfg_cost)

        assert r_cost["metrics"]["number_of_trades"] == 1
        assert r_no["metrics"]["number_of_trades"] == 1
        assert r_cost["trades"][0]["net_pnl"] < r_no["trades"][0]["net_pnl"]
        assert r_cost["trades"][0]["entry_price"] > r_no["trades"][0]["entry_price"]  # long entry worse with spread/slip
        assert r_cost["trades"][0]["exit_price"] < r_no["trades"][0]["exit_price"]    # long exit worse

    def test_wait_signals_produce_no_trades(self, monkeypatch):
        df = make_simple_df()
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_backtest(df)
        assert report["metrics"]["number_of_trades"] == 0
        assert report["metrics"]["total_return_pct"] == 0.0
        assert report["metrics"]["final_equity"] == pytest.approx(report["config"]["initial_capital"])

    def test_sell_signal_ignored_when_short_disabled(self, monkeypatch):
        df = make_simple_df()
        signals = ["SELL", "SELL", "SELL", "SELL", "SELL", "SELL"]
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BEARISH", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_backtest(df, config=BacktestConfig(allow_short=False))
        assert report["metrics"]["number_of_trades"] == 0

    def test_short_trade_when_enabled(self, monkeypatch):
        df = make_simple_df()
        # SELL on bar1 -> enter short at bar2 open (110), BUY on bar3 -> exit at bar4 open (115)? that's a loss
        signals = ["WAIT", "SELL", "WAIT", "BUY", "WAIT", "WAIT"]
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BEARISH", "reasons": [], "conflicts": [], "consensus": {}})
        cfg = BacktestConfig(initial_capital=1000.0, spread=0.0, commission=0.0, slippage=0.0, allow_short=True)
        report = run_backtest(df, config=cfg)
        assert report["metrics"]["number_of_trades"] == 1
        trade = report["trades"][0]
        assert trade["direction"] == "short"
        assert trade["entry_price"] == 110.0
        assert trade["exit_price"] == 115.0
        assert trade["net_pnl"] < 0  # short lost because price went up

    def test_end_of_data_closes_open_trade(self, monkeypatch):
        df = make_simple_df()
        signals = ["WAIT", "BUY", "WAIT", "WAIT", "WAIT", "WAIT"]
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BULLISH", "reasons": [], "conflicts": [], "consensus": {}})
        cfg = BacktestConfig(initial_capital=1000.0, spread=0.0, commission=0.0, slippage=0.0)
        report = run_backtest(df, config=cfg)
        assert report["metrics"]["number_of_trades"] == 1
        trade = report["trades"][0]
        assert trade["exit_reason"] == "end_of_data"
        assert trade["exit_time"] == df.index[-1]
        assert trade["exit_price"] == df.iloc[-1]["close"]


class TestBacktestMetrics:
    def test_metrics_keys_present(self, monkeypatch):
        df = make_ohlcv_df(n=80)
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_backtest(df)
        metrics = report["metrics"]
        for key in [
            "initial_capital", "final_equity", "total_return_pct", "net_profit",
            "gross_profit", "gross_loss", "win_rate_pct", "profit_factor",
            "max_drawdown_pct", "average_win", "average_loss", "average_risk_reward",
            "number_of_trades", "winning_trades", "losing_trades", "breakeven_trades",
        ]:
            assert key in metrics

    def test_win_rate_and_profit_factor_and_counts(self, monkeypatch):
        df = make_simple_df()
        # Create two trades: one win, one loss
        # Bar0 WAIT, Bar1 BUY -> enter bar2 open 110, Bar2 SELL -> exit bar3 open 120 (win +10)
        # Bar3 BUY -> enter bar4 open 115, Bar4 SELL -> exit bar5 open 105 (loss -10)
        signals = ["WAIT", "BUY", "SELL", "BUY", "SELL", "WAIT"]
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BULLISH", "reasons": [], "conflicts": [], "consensus": {}})
        cfg = BacktestConfig(initial_capital=1000.0, position_size=1.0, spread=0.0, commission=0.0, slippage=0.0)
        report = run_backtest(df, config=cfg)
        m = report["metrics"]
        assert m["number_of_trades"] == 2
        assert m["winning_trades"] == 1
        assert m["losing_trades"] == 1
        assert m["win_rate_pct"] == pytest.approx(50.0)
        # Profit factor = gross_profit / abs(gross_loss) = 10/10 = 1 (per unit scaled) but units differ because equity changed.
        # Use actual trade pnls to verify.
        t1, t2 = report["trades"]
        assert t1["net_pnl"] > 0
        assert t2["net_pnl"] < 0
        expected_pf = t1["net_pnl"] / abs(t2["net_pnl"])
        assert m["profit_factor"] == pytest.approx(round(expected_pf, 6))
        assert m["average_win"] == pytest.approx(round(t1["net_pnl"], 6))
        assert m["average_loss"] == pytest.approx(round(t2["net_pnl"], 6))
        assert m["average_risk_reward"] == pytest.approx(round(t1["net_pnl"] / abs(t2["net_pnl"]), 6))

    def test_total_return_and_equity(self, monkeypatch):
        df = make_simple_df()
        signals = ["WAIT", "BUY", "WAIT", "SELL", "WAIT", "WAIT"]
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BULLISH", "reasons": [], "conflicts": [], "consensus": {}})
        cfg = BacktestConfig(initial_capital=1000.0, position_size=1.0, spread=0.0, commission=0.0, slippage=0.0)
        report = run_backtest(df, config=cfg)
        m = report["metrics"]
        assert m["initial_capital"] == 1000.0
        assert m["final_equity"] == pytest.approx(1000.0 + report["trades"][0]["net_pnl"])
        assert m["total_return_pct"] == pytest.approx(((m["final_equity"] / 1000.0) - 1.0) * 100.0)
        assert m["net_profit"] == pytest.approx(report["trades"][0]["net_pnl"])

    def test_max_drawdown(self, monkeypatch):
        df = make_simple_df()
        # losing trade: BUY at bar2 open 110, SELL at bar4 open 115? no wait - construct a loss
        # BUY on bar1 -> enter bar2 open 110, SELL on bar4 -> exit bar5 open 105 (loss)
        signals = ["WAIT", "BUY", "WAIT", "WAIT", "SELL", "WAIT"]
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BULLISH", "reasons": [], "conflicts": [], "consensus": {}})
        cfg = BacktestConfig(initial_capital=1000.0, position_size=1.0, spread=0.0, commission=0.0, slippage=0.0)
        report = run_backtest(df, config=cfg)
        assert report["metrics"]["number_of_trades"] == 1
        assert report["metrics"]["max_drawdown_pct"] > 0
        # equity curve should show drawdown
        equities = [p["equity"] for p in report["equity_curve"]]
        peak = max(equities)
        trough_after_peak = min(equities[equities.index(peak):]) if peak in equities else min(equities)
        assert peak >= trough_after_peak

    def test_equity_curve_marks_unrealized_drawdown_while_trade_is_open(self, monkeypatch):
        df = make_simple_df()
        # Enter long at 110, then mark an open-position decline at bar 3 close 90.
        df.loc[df.index[3], "low"] = 89.0
        df.loc[df.index[3], "close"] = 90.0
        signals = ["WAIT", "BUY", "WAIT", "WAIT", "WAIT", "WAIT"]
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda history, **k: {
                "signal": signals[len(history) - 1],
                "strength": 80,
                "bias": "BULLISH",
                "reasons": [],
                "conflicts": [],
                "consensus": {},
            },
        )
        cfg = BacktestConfig(
            initial_capital=1000.0,
            spread=0.0,
            commission=0.0,
            slippage=0.0,
        )

        report = run_backtest(df, config=cfg)
        equity = [point["equity"] for point in report["equity_curve"]]

        assert len(equity) == len(df)
        assert equity[3] == pytest.approx(1000.0 + ((90.0 - 110.0) * (1000.0 / 110.0)))
        assert report["metrics"]["max_drawdown_pct"] > 15.0
        assert report["metrics"]["final_equity"] == pytest.approx(equity[-1])

    def test_no_trades_metrics_are_zeroed(self, monkeypatch):
        df = make_simple_df()
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_backtest(df)
        m = report["metrics"]
        assert m["number_of_trades"] == 0
        assert m["win_rate_pct"] == 0.0
        assert m["profit_factor"] == 0.0
        assert m["average_risk_reward"] == 0.0
        assert m["max_drawdown_pct"] == 0.0


class TestStopTakeProfit:
    def test_long_stop_gap_fills_at_open_not_trigger_price(self, monkeypatch):
        df = make_simple_df()
        df.loc[df.index[5], "open"] = 100.0
        df.loc[df.index[5], "high"] = 106.0
        df.loc[df.index[5], "low"] = 99.0
        df.loc[df.index[5], "close"] = 105.0
        signals = ["WAIT", "BUY", "WAIT", "WAIT", "WAIT", "WAIT"]
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda history, **k: {
                "signal": signals[len(history) - 1],
                "strength": 80,
                "bias": "BULLISH",
                "reasons": [],
                "conflicts": [],
                "consensus": {},
            },
        )
        cfg = BacktestConfig(
            initial_capital=1000.0,
            spread=0.0,
            commission=0.0,
            slippage=0.0,
            stop_loss_pct=0.05,
        )

        trade = run_backtest(df, config=cfg)["trades"][0]

        assert trade["exit_reason"] == "stop_loss_gap"
        assert trade["exit_time"] == df.index[5]
        assert trade["exit_price"] == 100.0

    def test_short_stop_gap_fills_at_open_not_trigger_price(self, monkeypatch):
        df = make_simple_df()
        df.loc[df.index[3], ["open", "high", "low", "close"]] = [112.0, 114.0, 111.0, 113.0]
        df.loc[df.index[4], ["open", "high", "low", "close"]] = [113.0, 115.0, 112.0, 114.0]
        df.loc[df.index[5], ["open", "high", "low", "close"]] = [120.0, 121.0, 119.0, 120.0]
        signals = ["WAIT", "SELL", "WAIT", "WAIT", "WAIT", "WAIT"]
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda history, **k: {
                "signal": signals[len(history) - 1],
                "strength": 80,
                "bias": "BEARISH",
                "reasons": [],
                "conflicts": [],
                "consensus": {},
            },
        )
        cfg = BacktestConfig(
            initial_capital=1000.0,
            spread=0.0,
            commission=0.0,
            slippage=0.0,
            allow_short=True,
            stop_loss_pct=0.05,
        )

        trade = run_backtest(df, config=cfg)["trades"][0]

        assert trade["exit_reason"] == "stop_loss_gap"
        assert trade["exit_time"] == df.index[5]
        assert trade["exit_price"] == 120.0

    def test_stop_loss_exits_long(self, monkeypatch):
        df = make_simple_df()
        # BUY on bar1 -> enter bar2 open 110. Set stop loss 5% => stop at 104.5
        # bar4 low is 114 so no, bar5 low is 104 so stop should hit on bar5
        signals = ["WAIT", "BUY", "WAIT", "WAIT", "WAIT", "WAIT"]
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BULLISH", "reasons": [], "conflicts": [], "consensus": {}})
        cfg = BacktestConfig(initial_capital=1000.0, spread=0.0, commission=0.0, slippage=0.0,
                             stop_loss_pct=0.05)  # 5% below 110 = 104.5
        report = run_backtest(df, config=cfg)
        trade = report["trades"][0]
        assert trade["exit_reason"] == "stop_loss"
        assert trade["exit_time"] == df.index[5]
        assert trade["net_pnl"] < 0

    def test_take_profit_exits_long(self, monkeypatch):
        df = make_simple_df()
        # BUY on bar1 -> enter bar2 open 110. Take profit 5% => 115.5
        # bar3 high is 121 so take profit should hit on bar3
        signals = ["WAIT", "BUY", "WAIT", "WAIT", "WAIT", "WAIT"]
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda history, **k: {"signal": signals[len(history)-1], "strength": 80, "bias": "BULLISH", "reasons": [], "conflicts": [], "consensus": {}})
        cfg = BacktestConfig(initial_capital=1000.0, spread=0.0, commission=0.0, slippage=0.0,
                             take_profit_pct=0.05)  # 5% above 110 = 115.5
        report = run_backtest(df, config=cfg)
        trade = report["trades"][0]
        assert trade["exit_reason"] == "take_profit"
        assert trade["exit_time"] == df.index[3]
        assert trade["net_pnl"] > 0


class TestBacktestReport:
    def test_report_structure(self, monkeypatch):
        df = make_ohlcv_df(n=80)
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_backtest(df)
        assert report["status"] == "OK"
        assert "config" in report
        assert "data" in report
        assert "metrics" in report
        assert "signal_summary" in report
        assert "trades" in report
        assert "equity_curve" in report
        assert "notes" in report
        assert report["data"]["bars"] == len(df)
        assert set(report["signal_summary"].keys()) == {"BUY", "SELL", "WAIT"}
        assert any("no live orders" in n.lower() for n in report["notes"])
        assert any("no look-ahead" in n.lower() or "no look" in n.lower() for n in report["notes"])

    def test_equity_curve_length_matches_bars(self, monkeypatch):
        df = make_ohlcv_df(n=50)
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_backtest(df)
        assert len(report["equity_curve"]) == len(df)
        # each point has time and equity
        assert "time" in report["equity_curve"][0]
        assert "equity" in report["equity_curve"][0]


class TestMultiTimeframeBacktest:
    def test_multi_timeframe_report(self, monkeypatch):
        df1h = make_ohlcv_df(n=260, freq="h", seed=1)
        df4h = make_ohlcv_df(n=120, freq="4h", seed=2)
        monkeypatch.setattr(backtester, "generate_signal",
                            lambda *a, **k: {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}})
        report = run_multi_timeframe_backtest({"1h": df1h, "4h": df4h}, primary_timeframe="1h")
        assert report["status"] == "OK"
        assert report["multi_timeframe"]["primary_timeframe"] == "1h"
        assert set(report["multi_timeframe"]["timeframes_used"]) == {"1h", "4h"}
        assert "no look-ahead" in report["multi_timeframe"]["mode"].lower()
        assert report["data"]["bars"] == len(df1h)

    def test_multi_timeframe_requires_primary(self):
        df = make_ohlcv_df(n=60)
        with pytest.raises(ValueError):
            run_multi_timeframe_backtest({"1h": df}, primary_timeframe="4h")

    def test_multi_timeframe_rejects_empty(self):
        with pytest.raises(ValueError):
            run_multi_timeframe_backtest({}, primary_timeframe="1h")

    def test_multi_timeframe_passes_consensus_to_signal_engine(self, monkeypatch):
        # Ensure the signal engine receives multi_timeframe (consensus) argument
        df1h = make_ohlcv_df(n=260, freq="h", seed=1)
        df4h = make_ohlcv_df(n=120, freq="4h", seed=2)
        received = []

        def fake_generate_signal(history, multi_timeframe=None, use_precomputed_indicators=False):
            received.append(multi_timeframe)
            return {"signal": "WAIT", "strength": 0, "bias": "NEUTRAL", "reasons": [], "conflicts": [], "consensus": {}}

        monkeypatch.setattr(backtester, "generate_signal", fake_generate_signal)
        run_multi_timeframe_backtest({"1h": df1h, "4h": df4h}, primary_timeframe="1h")
        # generate_signal is called for bars with sufficient history (>=2). No look-ahead.
        assert len(received) == len(df1h) - 1
        # at least some should be dict consensus objects (from build_consensus)
        assert any(isinstance(x, dict) for x in received)
        # consensus dicts should have expected keys
        non_none = [x for x in received if isinstance(x, dict)]
        assert any("status" in x for x in non_none)



class TestBacktestSMCFilter:
    def test_smc_filter_blocks_buy_in_premium_range(self, monkeypatch):
        df = make_ohlcv_df(n=12)
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda *a, **k: {
                "signal": "BUY", "strength": 80, "bias": "BULLISH",
                "reasons": ["Bullish indicator alignment"], "conflicts": [], "consensus": {},
            },
        )
        monkeypatch.setattr(
            backtester,
            "analyze_smart_money_concepts",
            lambda history: {
                "premium_discount": {"zone": "PREMIUM"},
                "fair_value_gaps": {"inverse_fvgs": []},
            },
        )
        analyzed = backtester.calculate_indicators(df)
        timeline = backtester._build_signal_timeline(
            analyzed, BacktestConfig(smc_filter_mode="avoid_conflicts")
        )
        assert timeline[-1]["signal"] == "WAIT"
        assert timeline[-1]["smc_filter"]["blocked"] is True
        assert any("premium" in reason.lower() for reason in timeline[-1]["reasons"])

    def test_smc_filter_preserves_buy_when_context_does_not_conflict(self, monkeypatch):
        df = make_ohlcv_df(n=12)
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda *a, **k: {
                "signal": "BUY", "strength": 80, "bias": "BULLISH",
                "reasons": ["Bullish indicator alignment"], "conflicts": [], "consensus": {},
            },
        )
        monkeypatch.setattr(
            backtester,
            "analyze_smart_money_concepts",
            lambda history: {
                "premium_discount": {"zone": "DISCOUNT"},
                "fair_value_gaps": {"inverse_fvgs": []},
            },
        )
        analyzed = backtester.calculate_indicators(df)
        timeline = backtester._build_signal_timeline(
            analyzed, BacktestConfig(smc_filter_mode="avoid_conflicts")
        )
        assert timeline[-1]["signal"] == "BUY"
        assert timeline[-1]["smc_filter"]["blocked"] is False

    def test_smc_filter_only_receives_history_available_at_each_bar(self, monkeypatch):
        df = make_ohlcv_df(n=12)
        seen_lengths = []
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda *a, **k: {
                "signal": "BUY", "strength": 80, "bias": "BULLISH",
                "reasons": [], "conflicts": [], "consensus": {},
            },
        )
        def fake_smc(history):
            seen_lengths.append(len(history))
            return {
                "premium_discount": {"zone": "DISCOUNT"},
                "fair_value_gaps": {"inverse_fvgs": []},
            }
        monkeypatch.setattr(backtester, "analyze_smart_money_concepts", fake_smc)
        analyzed = backtester.calculate_indicators(df)
        timeline = backtester._build_signal_timeline(
            analyzed, BacktestConfig(smc_filter_mode="avoid_conflicts")
        )
        assert seen_lengths == list(range(3, len(df) + 1))
        assert len(timeline) == len(df)

    def test_default_backtest_does_not_apply_smc_filter(self, monkeypatch):
        df = make_ohlcv_df(n=12)
        monkeypatch.setattr(
            backtester,
            "generate_signal",
            lambda *a, **k: {
                "signal": "BUY", "strength": 80, "bias": "BULLISH",
                "reasons": [], "conflicts": [], "consensus": {},
            },
        )
        def fail_if_called(_history):
            raise AssertionError("SMC filter should be off by default")
        monkeypatch.setattr(backtester, "analyze_smart_money_concepts", fail_if_called)
        analyzed = backtester.calculate_indicators(df)
        timeline = backtester._build_signal_timeline(analyzed, BacktestConfig())
        assert timeline[-1]["signal"] == "BUY"
        assert timeline[-1]["smc_filter"]["mode"] == "off"
