import numpy as np
import pandas as pd
import pytest

from intelligence import backtester
from intelligence.backtester import BacktestConfig
from intelligence.validation import (
    chronological_split,
    run_out_of_sample_validation,
    run_walk_forward_validation,
)


def make_df(n=240):
    rng = np.random.default_rng(12)
    close = 2000 + np.cumsum(rng.normal(0, 2, n))
    open_ = close + rng.normal(0, 0.5, n)
    return pd.DataFrame(
        {
            "open": open_,
            "high": np.maximum(open_, close) + 1,
            "low": np.minimum(open_, close) - 1,
            "close": close,
            "volume": np.full(n, 1000),
        },
        index=pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC"),
    )


def wait_signal(*args, **kwargs):
    return {
        "signal": "WAIT", "strength": 0, "bias": "NEUTRAL",
        "reasons": [], "conflicts": [], "consensus": {},
    }


class TestChronologicalSplit:
    def test_final_segment_is_contiguous_and_unshuffled(self):
        df = make_df(100)
        split = chronological_split(df, test_fraction=0.2, min_train_bars=60)
        assert len(split["train"]) == 80
        assert len(split["test"]) == 20
        assert split["train"].index[-1] < split["test"].index[0]
        assert split["test"].index.equals(df.index[80:])

    def test_rejects_unsorted_or_duplicate_timestamps(self):
        df = make_df(100)
        with pytest.raises(ValueError, match="chronological"):
            chronological_split(df.iloc[::-1])
        duplicate = df.copy()
        duplicate.index = list(df.index[:-1]) + [df.index[-2]]
        with pytest.raises(ValueError, match="unique"):
            chronological_split(duplicate)

    def test_rejects_invalid_split_parameters(self):
        with pytest.raises(ValueError, match="test_fraction"):
            chronological_split(make_df(), test_fraction=0.8)
        with pytest.raises(ValueError, match="training"):
            chronological_split(make_df(70), test_fraction=0.2, min_train_bars=60)


class TestOutOfSampleValidation:
    def test_holdout_uses_final_segment_and_reports_simulation_only(self, monkeypatch):
        monkeypatch.setattr(backtester, "generate_signal", wait_signal)
        result = run_out_of_sample_validation(make_df(), test_fraction=0.2)
        assert result["status"] == "OK"
        assert result["simulation_only"] is True
        assert result["execution_enabled"] is False
        assert result["validation_type"] == "FINAL_CHRONOLOGICAL_OUT_OF_SAMPLE"
        assert result["split"]["test_bars"] == 48
        assert result["test"]["test_bars"] == 48
        assert result["test"]["closed_test_trades"] == 0

    def test_boundary_trades_are_not_counted(self):
        from intelligence.validation import _score_test_trades
        cfg = BacktestConfig()
        trades = [
            {"status": "closed", "signal_time": 1, "entry_time": 2, "exit_time": 3,
             "return_pct": 1.0, "net_pnl": 1.0},
            {"status": "closed", "signal_time": 0, "entry_time": 1, "exit_time": 3,
             "return_pct": 1.0, "net_pnl": 1.0},
            {"status": "closed", "signal_time": 2, "entry_time": 3, "exit_time": 5,
             "return_pct": 1.0, "net_pnl": 1.0},
        ]
        result = _score_test_trades(trades, cfg, 1, 4, 4)
        assert result["closed_test_trades"] == 1
        assert result["excluded_boundary_trades"] == 2


class TestWalkForwardValidation:
    def test_folds_are_ordered_non_overlapping_and_prefix_bounded(self, monkeypatch):
        monkeypatch.setattr(backtester, "generate_signal", wait_signal)
        result = run_walk_forward_validation(
            make_df(240), n_splits=4, min_train_bars=120, embargo_bars=2
        )
        assert result["status"] == "OK"
        assert result["fold_count"] == 4
        starts = [pd.Timestamp(f["test"]["window_start"]) for f in result["folds"]]
        ends = [pd.Timestamp(f["test"]["window_end"]) for f in result["folds"]]
        assert all(ends[i] < starts[i + 1] for i in range(3))
        assert all(f["test"]["test_bars"] > 0 for f in result["folds"])

    def test_each_fold_simulation_stops_at_its_own_end(self, monkeypatch):
        seen_lengths = []
        real_run_backtest = backtester.run_backtest

        def capture_prefix(df, *args, **kwargs):
            seen_lengths.append(len(df))
            return real_run_backtest(df, *args, **kwargs)

        monkeypatch.setattr(backtester, "generate_signal", wait_signal)
        monkeypatch.setattr("intelligence.validation.run_backtest", capture_prefix)
        run_walk_forward_validation(make_df(220), n_splits=3, min_train_bars=100)
        assert len(seen_lengths) == 3
        assert seen_lengths == sorted(seen_lengths)
        assert seen_lengths[-1] == 220

    def test_rejects_invalid_fold_configuration(self):
        with pytest.raises(ValueError, match="n_splits"):
            run_walk_forward_validation(make_df(), n_splits=1)
        with pytest.raises(ValueError, match="embargo"):
            run_walk_forward_validation(make_df(), embargo_bars=-1)
