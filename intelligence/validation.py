"""Leakage-aware chronological validation for STARKX historical simulations.

All outputs are educational simulation diagnostics. This module does not fit a
predictive model, place orders, or establish future performance.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from intelligence.backtester import BacktestConfig, _trade_metrics, run_backtest


def _validate_indexed_data(df: pd.DataFrame, min_bars: int = 60) -> pd.DataFrame:
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    if df.empty:
        raise ValueError("df must not be empty")
    required = {"open", "high", "low", "close"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"df missing required columns: {sorted(missing)}")
    if not df.index.is_monotonic_increasing:
        raise ValueError("df index must already be chronological; sort upstream explicitly")
    if not df.index.is_unique:
        raise ValueError("df index must contain unique timestamps")
    if len(df) < min_bars:
        raise ValueError(f"at least {min_bars} bars are required; received {len(df)}")
    return df.copy()


def chronological_split(
    df: pd.DataFrame,
    test_fraction: float = 0.20,
    min_train_bars: int = 60,
) -> Dict[str, Any]:
    """Reserve the final contiguous fraction as unseen out-of-sample data."""
    data = _validate_indexed_data(df, min_bars=min_train_bars + 1)
    if not 0.05 <= test_fraction <= 0.50:
        raise ValueError("test_fraction must be between 0.05 and 0.50")
    test_bars = max(1, int(np.ceil(len(data) * test_fraction)))
    split_at = len(data) - test_bars
    if split_at < min_train_bars:
        raise ValueError("not enough bars remain in the training/warm-up segment")
    return {
        "train": data.iloc[:split_at].copy(),
        "test": data.iloc[split_at:].copy(),
        "split_position": split_at,
        "train_start": str(data.index[0]),
        "train_end": str(data.index[split_at - 1]),
        "test_start": str(data.index[split_at]),
        "test_end": str(data.index[-1]),
        "train_bars": split_at,
        "test_bars": test_bars,
    }


def _score_test_trades(
    trades: List[Dict[str, Any]],
    config: BacktestConfig,
    start_time: Any,
    end_time: Any,
    test_bars: int,
) -> Dict[str, Any]:
    """Score only trades signalled and entered inside a test window.

    Reconstructs a test-only equity curve by compounding each closed trade's
    realized return on its entry notional, scaled by configured position_size.
    Trades crossing either boundary are excluded and counted separately.
    """
    closed = [t for t in trades if t.get("status") == "closed"]
    eligible = [
        t for t in closed
        if t.get("signal_time") is not None
        and t.get("entry_time") is not None
        and t.get("exit_time") is not None
        and start_time <= t["signal_time"] <= end_time
        and start_time <= t["entry_time"] <= end_time
        and t["exit_time"] <= end_time
    ]
    crossing = len(closed) - len(eligible)
    equity = float(config.initial_capital)
    curve = [equity]
    normalized_trades: List[Dict[str, Any]] = []
    for trade in eligible:
        trade_return = float(trade.get("return_pct") or 0.0) / 100.0
        equity *= max(0.0, 1.0 + trade_return * config.position_size)
        curve.append(equity)
        normalized = dict(trade)
        normalized["net_pnl"] = equity - curve[-2]
        normalized_trades.append(normalized)

    metrics = _trade_metrics(normalized_trades, config.initial_capital, curve)
    metrics["number_of_trades"] = len(eligible)
    metrics["total_simulated_trades"] = len(eligible)
    return {
        "status": "OK",
        "window_start": str(start_time),
        "window_end": str(end_time),
        "test_bars": int(test_bars),
        "closed_test_trades": len(eligible),
        "excluded_boundary_trades": crossing,
        "metrics": metrics,
        "equity_curve": [
            {"step": i, "equity": float(value)} for i, value in enumerate(curve)
        ],
        "trades": eligible,
        "sample_warning": (
            "Fewer than 30 closed test trades; metrics are highly uncertain."
            if len(eligible) < 30 else None
        ),
    }


def run_out_of_sample_validation(
    df: pd.DataFrame,
    config: Optional[BacktestConfig] = None,
    test_fraction: float = 0.20,
    min_train_bars: int = 60,
) -> Dict[str, Any]:
    """Evaluate only the final untouched chronological holdout segment."""
    data = _validate_indexed_data(df, min_bars=min_train_bars + 1)
    cfg = config or BacktestConfig()
    cfg.validate()
    split = chronological_split(data, test_fraction, min_train_bars)
    # Running through the holdout end preserves all causal warm-up history.
    # run_backtest generates each signal from its prefix only.
    full_prefix_report = run_backtest(data, config=cfg)
    scored = _score_test_trades(
        full_prefix_report.get("trades", []), cfg,
        split["test"].index[0], split["test"].index[-1], len(split["test"]),
    )
    return {
        "status": "OK",
        "validation_type": "FINAL_CHRONOLOGICAL_OUT_OF_SAMPLE",
        "simulation_only": True,
        "execution_enabled": False,
        "split": {k: v for k, v in split.items() if k not in {"train", "test"}},
        "test": scored,
        "notes": [
            "The final contiguous segment is held out chronologically; no random shuffling is used.",
            "Signal history before and within the test segment is causal; trades are scored only when signal, entry, and exit all fall inside the holdout.",
            "Trades crossing the holdout boundary are excluded from test metrics.",
            "This is one historical holdout, not proof of future performance.",
            "All transaction costs are user-configured assumptions, not verified venue costs.",
            "GC=F is a COMEX futures proxy, not broker spot XAUUSD.",
        ],
    }


def run_walk_forward_validation(
    df: pd.DataFrame,
    config: Optional[BacktestConfig] = None,
    n_splits: int = 4,
    min_train_bars: int = 120,
    embargo_bars: int = 1,
) -> Dict[str, Any]:
    """Expanding-window walk-forward evaluation with disjoint forward test folds.

    Each fold is simulated using only the prefix ending at that fold's end.
    The embargo bars are left unscored between the prior training boundary and
    each test window. This is a chronological evaluation, not model fitting.
    """
    data = _validate_indexed_data(df, min_bars=min_train_bars + 2)
    cfg = config or BacktestConfig()
    cfg.validate()
    if n_splits < 2 or n_splits > 10:
        raise ValueError("n_splits must be between 2 and 10")
    if embargo_bars < 0:
        raise ValueError("embargo_bars must be >= 0")

    remaining = len(data) - min_train_bars
    fold_size = remaining // n_splits
    if fold_size < 2:
        raise ValueError("insufficient bars for requested walk-forward folds")
    folds: List[Dict[str, Any]] = []
    for fold_no in range(n_splits):
        train_end = min_train_bars + fold_no * fold_size
        test_start = train_end + embargo_bars
        test_end = (
            min_train_bars + (fold_no + 1) * fold_size
            if fold_no < n_splits - 1 else len(data)
        )
        if test_start >= test_end:
            raise ValueError("embargo leaves an empty test fold; reduce embargo or splits")
        # Prefix is truncated at this fold's final bar. Later bars cannot affect it.
        prefix = data.iloc[:test_end]
        prefix_report = run_backtest(prefix, config=cfg)
        scored = _score_test_trades(
            prefix_report.get("trades", []), cfg,
            data.index[test_start], data.index[test_end - 1], test_end - test_start,
        )
        folds.append({
            "fold": fold_no + 1,
            "train_bars": int(train_end),
            "embargo_bars": int(embargo_bars),
            "test": scored,
        })

    valid_folds = [f for f in folds if f["test"]["status"] == "OK"]
    total_trades = sum(f["test"]["closed_test_trades"] for f in valid_folds)
    all_test_trades = [t for f in valid_folds for t in f["test"]["trades"]]
    aggregate_equity = float(cfg.initial_capital)
    aggregate_curve = [aggregate_equity]
    for trade in all_test_trades:
        ret = float(trade.get("return_pct") or 0.0) / 100.0
        aggregate_equity *= max(0.0, 1.0 + ret * cfg.position_size)
        aggregate_curve.append(aggregate_equity)
    aggregate_metrics = _trade_metrics(
        [
            {**t, "net_pnl": aggregate_curve[i + 1] - aggregate_curve[i]}
            for i, t in enumerate(all_test_trades)
        ],
        cfg.initial_capital,
        aggregate_curve,
    )
    return {
        "status": "OK",
        "validation_type": "EXPANDING_WINDOW_WALK_FORWARD",
        "simulation_only": True,
        "execution_enabled": False,
        "fold_count": len(folds),
        "folds": folds,
        "aggregate_test_metrics": aggregate_metrics,
        "total_closed_test_trades": total_trades,
        "notes": [
            "Each fold is evaluated only after its historical training/warm-up prefix.",
            "Test windows are chronological and non-overlapping; future bars are not passed to earlier fold simulations.",
            "Signals are not fitted on a training set; the fixed STARKX rule engine is replayed causally.",
            "Boundary-crossing trades are excluded, and a small trade sample is explicitly flagged.",
            "Metrics are historical simulation diagnostics, not forecasts or guarantees.",
        ],
    }
