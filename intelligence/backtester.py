"""
Historical backtesting engine for the STARKX Signal Intelligence Engine.

This module simulates BUY/SELL/WAIT analysis signals on historical OHLCV data.
It is analysis/simulation only:
- no live broker connections
- no real-money execution
- no fabricated results (metrics come only from provided data)

Look-ahead bias protection:
- indicators/signals are computed using data up to the current bar only
- trades are executed on the NEXT bar open (never on the same bar's future data)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from analysis.indicators import calculate_indicators
from intelligence.multi_timeframe.analyzer import analyze_timeframes
from intelligence.multi_timeframe.consensus import build_consensus
from intelligence.signal_engine import generate_signal
from intelligence.smart_money_concepts import analyze_smart_money_concepts


REPORT_TYPE = "SIMULATED_BACKTEST"


@dataclass
class BacktestConfig:
    """Configuration for backtest simulation.

    Costs are modeled conservatively and are USER-CONFIGURABLE ASSUMPTIONS ONLY.
    They are NOT verified broker/exchange costs.

    - spread: round-trip/entry-exit price friction as fraction of price (e.g. 0.0002 = 0.02%)
      Half-spread is applied on entry and half on exit.
    - commission: fraction per side (e.g. 0.0004 = 0.04% per side), applied on entry and exit.
    - slippage: fraction of price per side, applied on entry and exit.

    For GC=F (COMEX gold futures proxy) these defaults are generic placeholders;
    real futures commissions/fees/spread/slippage vary by venue and are unknown here.
    """

    initial_capital: float = 10_000.0
    position_size: float = 1.0  # fraction of equity (0-1]
    spread: float = 0.0002
    commission: float = 0.0004
    slippage: float = 0.0
    allow_short: bool = False
    stop_loss_pct: Optional[float] = None  # e.g. 0.01 = 1%
    take_profit_pct: Optional[float] = None  # e.g. 0.02 = 2%
    smc_filter_mode: str = "off"  # off | avoid_conflicts (experimental research filter)

    def validate(self) -> None:
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be > 0")
        if not (0 < self.position_size <= 1):
            raise ValueError("position_size must be in (0, 1]")
        for name in ("spread", "commission", "slippage"):
            value = getattr(self, name)
            if value < 0:
                raise ValueError(f"{name} must be >= 0")
        for name in ("stop_loss_pct", "take_profit_pct"):
            value = getattr(self, name)
            if value is not None and value <= 0:
                raise ValueError(f"{name} must be > 0 when provided")
        if self.smc_filter_mode not in {"off", "avoid_conflicts"}:
            raise ValueError("smc_filter_mode must be 'off' or 'avoid_conflicts'")


def _as_float(value: Any) -> Optional[float]:
    try:
        if value is None or pd.isna(value):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _validate_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(df, pd.DataFrame):
        raise TypeError("df must be a pandas DataFrame")
    if df.empty:
        raise ValueError("df must not be empty")
    required = {"open", "high", "low", "close"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"df missing required columns: {sorted(missing)}")
    out = df.copy()
    # ensure sorted by index for deterministic simulation
    out = out.sort_index()
    return out


def _execution_price(raw_price: float, side: str, direction: str, config: BacktestConfig) -> float:
    """Apply spread/slippage to a raw fill price.

    side: 'entry' or 'exit'
    direction: 'long' or 'short'
    """
    price = float(raw_price)
    half_spread = config.spread / 2.0
    slip = config.slippage

    if direction == "long":
        if side == "entry":
            return price * (1.0 + half_spread + slip)
        return price * (1.0 - half_spread - slip)

    # short
    if side == "entry":
        return price * (1.0 - half_spread - slip)
    return price * (1.0 + half_spread + slip)


def _compute_max_drawdown(equity_curve: List[float]) -> float:
    if not equity_curve:
        return 0.0
    peak = equity_curve[0]
    max_dd = 0.0
    for value in equity_curve:
        if value > peak:
            peak = value
        if peak > 0:
            dd = (peak - value) / peak
            if dd > max_dd:
                max_dd = dd
    return float(max_dd)


def _trade_metrics(trades: List[Dict[str, Any]], initial_capital: float, equity_curve: List[float]) -> Dict[str, Any]:
    closed = [t for t in trades if t.get("status") == "closed"]
    wins = [t for t in closed if t["net_pnl"] > 0]
    losses = [t for t in closed if t["net_pnl"] < 0]
    breakeven = [t for t in closed if t["net_pnl"] == 0]

    gross_profit = sum(t["net_pnl"] for t in wins)
    gross_loss_abs = abs(sum(t["net_pnl"] for t in losses))
    net_profit = sum(t["net_pnl"] for t in closed)

    win_rate = (len(wins) / len(closed) * 100.0) if closed else 0.0
    if gross_loss_abs > 0:
        profit_factor = gross_profit / gross_loss_abs
    elif gross_profit > 0:
        profit_factor = float("inf")
    else:
        profit_factor = 0.0

    # Average risk/reward based on realized wins/losses
    avg_win = (gross_profit / len(wins)) if wins else 0.0
    avg_loss_abs = (gross_loss_abs / len(losses)) if losses else 0.0
    if avg_loss_abs > 0:
        avg_risk_reward = avg_win / avg_loss_abs
    elif avg_win > 0:
        avg_risk_reward = float("inf")
    else:
        avg_risk_reward = 0.0

    total_return_pct = ((equity_curve[-1] / initial_capital) - 1.0) * 100.0 if equity_curve else 0.0
    max_drawdown_pct = _compute_max_drawdown(equity_curve) * 100.0

    return {
        "initial_capital": float(initial_capital),
        "final_equity": float(equity_curve[-1]) if equity_curve else float(initial_capital),
        "total_return_pct": round(total_return_pct, 6),
        "net_profit": round(net_profit, 6),
        "net_simulated_pnl": round(net_profit, 6),  # explicit simulation label
        "gross_profit": round(gross_profit, 6),
        "gross_loss": round(-gross_loss_abs, 6),
        "win_rate_pct": round(win_rate, 4),
        "profit_factor": round(profit_factor, 6) if np.isfinite(profit_factor) else "inf",
        "max_drawdown_pct": round(max_drawdown_pct, 6),
        "average_win": round(avg_win, 6),
        "average_loss": round(-avg_loss_abs, 6),
        "average_risk_reward": round(avg_risk_reward, 6) if np.isfinite(avg_risk_reward) else "inf",
        "number_of_trades": len(closed),
        "total_simulated_trades": len(closed),
        "winning_trades": len(wins),
        "losing_trades": len(losses),
        "breakeven_trades": len(breakeven),
    }


def _apply_smc_conflict_filter(signal_result: Dict[str, Any], history: pd.DataFrame) -> Dict[str, Any]:
    """Downgrade a directional signal when current SMC context conflicts.

    The detector receives history only through the signal bar, preserving the
    backtest's no-look-ahead contract. This is an experimental filter, not a
    claim that SMC heuristics improve future performance.
    """
    signal = signal_result.get("signal", "WAIT")
    if signal not in {"BUY", "SELL"}:
        return signal_result

    smc = analyze_smart_money_concepts(history)
    expected = "BULLISH" if signal == "BUY" else "BEARISH"
    blockers: List[str] = []
    location = (smc.get("premium_discount") or {}).get("zone")
    if signal == "BUY" and location == "PREMIUM":
        blockers.append("SMC filter: BUY withheld because price is in the measured premium half of the rolling range.")
    elif signal == "SELL" and location == "DISCOUNT":
        blockers.append("SMC filter: SELL withheld because price is in the measured discount half of the rolling range.")

    fvg = smc.get("fair_value_gaps") or {}
    inversions = fvg.get("inverse_fvgs") or []
    if inversions:
        latest_inversion = max(inversions, key=lambda item: item.get("formed_bar", -1))
        inversion = latest_inversion.get("inversion")
        if signal == "BUY" and inversion == "INVERTED_BEARISH":
            blockers.append("SMC filter: latest inverse FVG is bearish.")
        elif signal == "SELL" and inversion == "INVERTED_BULLISH":
            blockers.append("SMC filter: latest inverse FVG is bullish.")

    if blockers:
        filtered = dict(signal_result)
        filtered["signal"] = "WAIT"
        filtered["reasons"] = list(signal_result.get("reasons") or []) + blockers
        filtered["smc_filter"] = {"mode": "avoid_conflicts", "blocked": True, "reasons": blockers}
        return filtered

    filtered = dict(signal_result)
    filtered["smc_filter"] = {"mode": "avoid_conflicts", "blocked": False, "reasons": []}
    return filtered


def _build_signal_timeline(
    analyzed: pd.DataFrame,
    config: BacktestConfig,
    multi_timeframe_by_index: Optional[Dict[Any, Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Generate signal per bar using only data available up to that bar."""
    timeline: List[Dict[str, Any]] = []
    min_history = 2

    for i in range(len(analyzed)):
        row_time = analyzed.index[i]
        history = analyzed.iloc[: i + 1]  # no look-ahead: up to current bar only
        if len(history) < min_history:
            signal_result = {
                "signal": "WAIT",
                "strength": 0,
                "reasons": ["Insufficient history for signal generation."],
                "bias": "NEUTRAL",
            }
        else:
            mtf = None
            if multi_timeframe_by_index is not None:
                mtf = multi_timeframe_by_index.get(row_time)
            signal_result = generate_signal(history, multi_timeframe=mtf, use_precomputed_indicators=True)
            if config.smc_filter_mode == "avoid_conflicts" and len(history) >= 3:
                signal_result = _apply_smc_conflict_filter(signal_result, history)

        timeline.append({
            "index": row_time,
            "signal": signal_result.get("signal", "WAIT"),
            "strength": signal_result.get("strength", 0),
            "bias": signal_result.get("bias", "NEUTRAL"),
            "reasons": signal_result.get("reasons", []),
            "conflicts": signal_result.get("conflicts", []),
            "consensus": signal_result.get("consensus", {}),
            "smc_filter": signal_result.get("smc_filter", {"mode": config.smc_filter_mode, "blocked": False, "reasons": []}),
        })
    return timeline


def _empty_trade(direction: str, signal_time: Any, signal: str, strength: Any) -> Dict[str, Any]:
    return {
        "direction": direction,
        "status": "open",
        "signal_time": signal_time,
        "signal": signal,
        "signal_strength": strength,
        "entry_time": None,
        "entry_price": None,
        "exit_time": None,
        "exit_price": None,
        "exit_reason": None,
        "units": None,
        "gross_pnl": None,
        "net_pnl": None,
        "return_pct": None,
        "costs": None,
    }


def _close_trade(
    trade: Dict[str, Any],
    exit_time: Any,
    raw_exit_price: float,
    reason: str,
    config: BacktestConfig,
) -> Dict[str, Any]:
    direction = trade["direction"]
    exit_price = _execution_price(raw_exit_price, "exit", direction, config)
    units = float(trade["units"])
    entry_price = float(trade["entry_price"])

    if direction == "long":
        gross_pnl = (raw_exit_price - float(trade["raw_entry_price"])) * units
        net_pnl = (exit_price - entry_price) * units
        # subtract commissions (entry+exit) based on notional
        entry_commission = float(trade["raw_entry_price"]) * units * config.commission
        exit_commission = raw_exit_price * units * config.commission
    else:
        gross_pnl = (float(trade["raw_entry_price"]) - raw_exit_price) * units
        net_pnl = (entry_price - exit_price) * units
        entry_commission = float(trade["raw_entry_price"]) * units * config.commission
        exit_commission = raw_exit_price * units * config.commission

    net_pnl = net_pnl - entry_commission - exit_commission
    gross_pnl = gross_pnl  # before costs

    trade.update({
        "status": "closed",
        "exit_time": exit_time,
        "raw_exit_price": float(raw_exit_price),
        "exit_price": float(exit_price),
        "exit_reason": reason,
        "gross_pnl": float(gross_pnl),
        "net_pnl": float(net_pnl),
        "return_pct": float((net_pnl / trade["entry_notional"]) * 100.0) if trade["entry_notional"] else 0.0,
        "costs": float((abs(gross_pnl - net_pnl))),
    })
    return trade

def _mark_to_market_equity(
    realized_equity: float,
    open_trade: Optional[Dict[str, Any]],
    mark_price: Optional[float],
    config: BacktestConfig,
) -> float:
    """Mark an open position to the bar close, including estimated exit costs."""
    if open_trade is None or mark_price is None or mark_price <= 0:
        return float(realized_equity)

    direction = open_trade["direction"]
    units = float(open_trade["units"])
    entry_price = float(open_trade["entry_price"])
    raw_entry_price = float(open_trade["raw_entry_price"])
    estimated_exit_price = _execution_price(mark_price, "exit", direction, config)

    if direction == "long":
        unrealized_pnl = (estimated_exit_price - entry_price) * units
    else:
        unrealized_pnl = (entry_price - estimated_exit_price) * units

    entry_commission = raw_entry_price * units * config.commission
    estimated_exit_commission = mark_price * units * config.commission
    unrealized_pnl -= entry_commission + estimated_exit_commission
    return float(realized_equity + unrealized_pnl)


def run_backtest(
    df: pd.DataFrame,
    config: Optional[BacktestConfig] = None,
    multi_timeframe_by_index: Optional[Dict[Any, Dict[str, Any]]] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run a historical backtest over OHLCV data.

    Args:
        df: Historical OHLCV DataFrame with columns open,high,low,close (lowercase).
            Index should be chronological (datetime recommended).
        config: BacktestConfig. Uses defaults when None.
        multi_timeframe_by_index: Optional mapping of bar index -> multi-timeframe
            consensus/reports known at that bar. This allows MTF backtests without
            look-ahead when the caller provides time-aligned consensus snapshots.
        metadata: Optional observed-data/source metadata (symbol, source, proxy note,
            timeframe, freshness/staleness). Stored in report as observed context only.

    Returns:
        Detailed SIMULATED_BACKTEST report dict (metrics, trades, equity curve).
        No live orders are placed.
    """
    cfg = config or BacktestConfig()
    cfg.validate()
    data = _validate_ohlcv(df)

    # Precompute indicators once on full price history? No: that would be safe only
    # because indicators are causal (EMA/RSI/MACD use past/current rows). We compute
    # once for efficiency and then slice by position (history up to bar i) when
    # generating signals. This preserves no-look-ahead because the signal generator
    # only receives history up to i.
    analyzed = calculate_indicators(data)

    timeline = _build_signal_timeline(analyzed, cfg, multi_timeframe_by_index)

    equity = float(cfg.initial_capital)
    equity_curve: List[float] = [equity]
    equity_timestamps: List[Any] = []
    trades: List[Dict[str, Any]] = []
    open_trade: Optional[Dict[str, Any]] = None
    pending_entry: Optional[Dict[str, Any]] = None  # signal on bar i -> execute on i+1 open

    for i in range(len(analyzed)):
        row = analyzed.iloc[i]
        ts = analyzed.index[i]
        bar_open = _as_float(row.get("open"))
        bar_high = _as_float(row.get("high"))
        bar_low = _as_float(row.get("low"))
        bar_close = _as_float(row.get("close"))

        # 1) Execute pending entry at today's open (signal came from previous bar).
        if pending_entry is not None and open_trade is None:
            if bar_open is not None and bar_open > 0:
                direction = pending_entry["direction"]
                entry_price = _execution_price(bar_open, "entry", direction, cfg)
                notional = equity * cfg.position_size
                # commission on entry is charged at close of trade calculation; reserve via units sizing
                units = notional / entry_price if entry_price > 0 else 0.0
                open_trade = _empty_trade(direction, pending_entry["signal_time"], pending_entry["signal"], pending_entry["strength"])
                open_trade.update({
                    "entry_time": ts,
                    "raw_entry_price": float(bar_open),
                    "entry_price": float(entry_price),
                    "units": float(units),
                    "entry_notional": float(notional),
                })
            pending_entry = None

        # 2) Execute a previously scheduled exit at this bar's open.
        # It must take precedence over stop/take checks using this bar's range.
        pending_exit_at_open = (
            open_trade is not None and bool(open_trade.get("_execute_exit_now", False))
        )
        if pending_exit_at_open and open_trade is not None:
            if bar_open is not None and bar_open > 0:
                open_trade.pop("_execute_exit_now", None)
                reason = open_trade.pop("_pending_exit_reason", "opposite_signal")
                closed = _close_trade(open_trade, ts, float(bar_open), reason, cfg)
                equity += float(closed["net_pnl"])
                trades.append(closed)
                open_trade = None

        # 3) Manage open trade with this bar's range only when no open exit is pending.
        # If the open is missing/invalid, preserve the pending exit for the next valid bar
        # and do not let later intrabar data pre-empt the scheduled open exit.
        if (
            open_trade is not None
            and not pending_exit_at_open
            and bar_high is not None
            and bar_low is not None
        ):
            direction = open_trade["direction"]
            entry = float(open_trade["entry_price"])
            exit_price_raw = None
            exit_reason = None

            if direction == "long":
                stop_price = entry * (1.0 - cfg.stop_loss_pct) if cfg.stop_loss_pct else None
                take_price = entry * (1.0 + cfg.take_profit_pct) if cfg.take_profit_pct else None
                # Conservative: if both could be hit in the same bar, assume stop first.
                if stop_price is not None and bar_open is not None and bar_open <= stop_price:
                    # A stop cannot fill at its trigger after price has gapped below it.
                    exit_price_raw = bar_open
                    exit_reason = "stop_loss_gap"
                elif stop_price is not None and bar_low <= stop_price:
                    exit_price_raw = stop_price
                    exit_reason = "stop_loss"
                elif take_price is not None and bar_high >= take_price:
                    exit_price_raw = take_price
                    exit_reason = "take_profit"
            else:
                stop_price = entry * (1.0 + cfg.stop_loss_pct) if cfg.stop_loss_pct else None
                take_price = entry * (1.0 - cfg.take_profit_pct) if cfg.take_profit_pct else None
                if stop_price is not None and bar_open is not None and bar_open >= stop_price:
                    # A short stop cannot fill at its trigger after price has gapped above it.
                    exit_price_raw = bar_open
                    exit_reason = "stop_loss_gap"
                elif stop_price is not None and bar_high >= stop_price:
                    exit_price_raw = stop_price
                    exit_reason = "stop_loss"
                elif take_price is not None and bar_low <= take_price:
                    exit_price_raw = take_price
                    exit_reason = "take_profit"

            if exit_price_raw is not None:
                closed = _close_trade(open_trade, ts, float(exit_price_raw), exit_reason, cfg)
                equity += float(closed["net_pnl"])
                trades.append(closed)
                open_trade = None

        # 4) Process signal generated on this bar's close (act on next bar).
        sig = timeline[i]["signal"]
        if open_trade is None and pending_entry is None:
            if sig == "BUY":
                pending_entry = {"direction": "long", "signal_time": ts, "signal": sig, "strength": timeline[i]["strength"]}
            elif sig == "SELL" and cfg.allow_short:
                pending_entry = {"direction": "short", "signal_time": ts, "signal": sig, "strength": timeline[i]["strength"]}
        elif open_trade is not None:
            # Exit on opposite signal at next open (schedule by closing on next bar open)
            if open_trade["direction"] == "long" and sig == "SELL":
                open_trade["_pending_exit_reason"] = "opposite_signal"
                open_trade["_execute_exit_now_next"] = True
            elif open_trade["direction"] == "short" and sig == "BUY":
                open_trade["_pending_exit_reason"] = "opposite_signal"
                open_trade["_execute_exit_now_next"] = True

        # Convert "set this bar" marker to "execute next bar"
        if open_trade is not None and open_trade.pop("_execute_exit_now_next", False):
            open_trade["_execute_exit_now"] = True

        equity_timestamps.append(ts)
        equity_curve.append(_mark_to_market_equity(equity, open_trade, bar_close, cfg))

    # Close any open trade at final bar close (end-of-test mark-to-market exit)
    if open_trade is not None:
        last_row = analyzed.iloc[-1]
        last_close = _as_float(last_row.get("close"))
        if last_close is not None:
            reason = open_trade.pop("_pending_exit_reason", "end_of_data")
            closed = _close_trade(open_trade, analyzed.index[-1], float(last_close), reason, cfg)
            equity += float(closed["net_pnl"])
            trades.append(closed)
            equity_curve[-1] = float(equity)
            open_trade = None

    # Drop any internal flags from trades (defensive)
    for t in trades:
        t.pop("_pending_exit_reason", None)
        t.pop("_execute_exit_now", None)

    metrics = _trade_metrics(trades, cfg.initial_capital, equity_curve)

    signal_counts = {"BUY": 0, "SELL": 0, "WAIT": 0}
    for s in timeline:
        signal_counts[s["signal"]] = signal_counts.get(s["signal"], 0) + 1

    observed = {
        "symbol": None,
        "source_symbol": None,
        "timeframe": None,
        "source": None,
        "is_proxy": None,
        "proxy_note": None,
        "data_freshness": None,
        "data_is_stale": None,
        "last_candle_time": str(analyzed.index[-1]),
        "bars": len(analyzed),
    }
    if isinstance(metadata, dict):
        for k in list(observed.keys()):
            if k in metadata and metadata[k] is not None:
                observed[k] = metadata[k]
        # keep any extra observed metadata fields (safe, non-simulated)
        for k, v in metadata.items():
            if k not in observed:
                observed[k] = v

    report = {
        "status": "OK",
        "report_type": REPORT_TYPE,
        "simulation_only": True,
        "execution_enabled": False,
        "observed_data": observed,
        "config": {
            "initial_capital": cfg.initial_capital,
            "position_size": cfg.position_size,
            "spread": cfg.spread,
            "commission": cfg.commission,
            "slippage": cfg.slippage,
            "allow_short": cfg.allow_short,
            "stop_loss_pct": cfg.stop_loss_pct,
            "take_profit_pct": cfg.take_profit_pct,
            "smc_filter_mode": cfg.smc_filter_mode,
            "costs_are_assumptions": True,
            "costs_verified": False,
        },
        "data": {
            "bars": len(analyzed),
            "start": str(analyzed.index[0]),
            "end": str(analyzed.index[-1]),
            "data_type": "observed_historical_ohlcv",
            "simulated_performance": True,
        },
        "metrics": metrics,
        "signal_summary": signal_counts,
        "trades": trades,
        "equity_curve": [
            {"time": str(ts), "equity": float(eq)}
            for ts, eq in zip(equity_timestamps, equity_curve[1:])
        ],
        "notes": [
            "SIMULATED_BACKTEST: simulation only. No live orders. No real-money execution.",
            "Observed historical data is used as input; performance metrics are simulated/hypothetical.",
            "Signals are generated using data available up to each bar (no look-ahead).",
            "Entries/exits are simulated on the next bar open unless stop/take is hit intrabar; stop gaps fill at the observed open.",
            "Open positions are marked to the bar close with estimated exit costs; final equity is realized at the end of the test.",
            "Spread/commission/slippage are configurable assumptions and are NOT verified broker/exchange costs.",
            "Results are hypothetical and based solely on the provided historical data.",
        ],
    }
    return report


def _timeframe_duration(tf: str) -> pd.Timedelta:
    """Return a fixed bar duration for common intraday/daily timeframe labels."""
    label = str(tf).upper().strip()
    if not label:
        raise ValueError("timeframe label must not be empty")

    units = {"M": "minutes", "MIN": "minutes", "H": "hours", "HR": "hours", "D": "days", "W": "weeks"}
    number = ""
    unit = ""
    for char in label:
        if char.isdigit() and not unit:
            number += char
        else:
            unit += char
    if not number or unit not in units:
        number = ""
        unit = ""
        for char in reversed(label):
            if char.isdigit():
                number = char + number
            else:
                unit = char + unit
    if not number or unit not in units:
        raise ValueError(f"unsupported timeframe label for safe MTF alignment: {tf!r}")
    amount = int(number)
    if amount <= 0:
        raise ValueError(f"timeframe duration must be positive: {tf!r}")
    return pd.Timedelta(**{units[unit]: amount})


def run_multi_timeframe_backtest(
    data_by_timeframe: Dict[str, pd.DataFrame],
    primary_timeframe: str,
    config: Optional[BacktestConfig] = None,
) -> Dict[str, Any]:
    """Backtest primary timeframe using consensus from higher/lower timeframes.

    To prevent look-ahead bias, candle indexes are treated as bar-open times.
    A timeframe candle is visible only after its full duration has elapsed by the
    close of the current primary bar.
    """
    if primary_timeframe not in data_by_timeframe:
        raise ValueError("primary_timeframe must exist in data_by_timeframe")
    if not isinstance(data_by_timeframe, dict) or not data_by_timeframe:
        raise ValueError("data_by_timeframe must be a non-empty dict")

    # Precompute per-timeframe analyzed data (causal indicators) and sorted indexes
    analyzed_by_tf: Dict[str, pd.DataFrame] = {}
    for tf, df in data_by_timeframe.items():
        analyzed_by_tf[tf] = calculate_indicators(_validate_ohlcv(df))

    primary = analyzed_by_tf[primary_timeframe]
    durations = {tf: _timeframe_duration(tf) for tf in analyzed_by_tf}
    primary_duration = durations[primary_timeframe]
    mtf_by_index: Dict[Any, Dict[str, Any]] = {}

    for ts in primary.index:
        # Indexes represent candle OPEN times. At the primary candle close,
        # only timeframe candles whose close time has elapsed are observable.
        primary_close_time = ts + primary_duration
        snapshot: Dict[str, pd.DataFrame] = {}
        for tf, tf_df in analyzed_by_tf.items():
            close_times = tf_df.index + durations[tf]
            visible = tf_df.loc[close_times <= primary_close_time]
            if not visible.empty:
                snapshot[tf] = visible
        reports = analyze_timeframes(snapshot)
        mtf_by_index[ts] = build_consensus(reports)

    report = run_backtest(primary, config=config, multi_timeframe_by_index=mtf_by_index)
    report["multi_timeframe"] = {
        "primary_timeframe": primary_timeframe,
        "timeframes_used": sorted(analyzed_by_tf.keys()),
        "mode": "candle-close-aligned consensus (no look-ahead)",
    }
    report["notes"].append("Multi-timeframe consensus includes only candles fully closed by the primary candle close; indexes are treated as candle-open times.")
    return report


def _normalize_timeframe_label(tf: str) -> str:
    return str(tf).upper().strip()


def run_backtests_by_timeframe(
    data_by_timeframe: Dict[str, pd.DataFrame],
    config: Optional[BacktestConfig] = None,
    metadata_by_timeframe: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Run the generic backtest engine separately for each timeframe.

    Returns a SIMULATED_BACKTEST report with `results_by_timeframe`.
    This is reusable for any symbol/source (not Gold-specific).
    """
    if not isinstance(data_by_timeframe, dict) or not data_by_timeframe:
        return {
            "status": "ERROR",
            "report_type": REPORT_TYPE,
            "simulation_only": True,
            "execution_enabled": False,
            "errors": ["No timeframe data provided."],
            "results_by_timeframe": {},
            "notes": [
                "SIMULATED_BACKTEST: no simulation run because no observed historical data was provided.",
            ],
        }

    results: Dict[str, Any] = {}
    errors: Dict[str, str] = {}
    for tf, df in data_by_timeframe.items():
        tf_label = _normalize_timeframe_label(tf)
        meta = (metadata_by_timeframe or {}).get(tf, {}) or (metadata_by_timeframe or {}).get(tf_label, {})
        try:
            if df is None or not isinstance(df, pd.DataFrame) or df.empty:
                raise ValueError("missing or empty OHLCV data")
            # basic stale/invalid handling: drop rows with missing OHLC values
            clean = df.copy().sort_index()
            required = {"open", "high", "low", "close"}
            missing = required - set(clean.columns)
            if missing:
                raise ValueError(f"missing columns: {sorted(missing)}")
            clean = clean.replace([np.inf, -np.inf], np.nan).dropna(subset=["open", "high", "low", "close"])
            if clean.empty:
                raise ValueError("all OHLC rows invalid after cleaning")
            if len(clean) < 60:
                raise ValueError(f"insufficient bars ({len(clean)}); minimum 60 required")
            # attach observed timeframe
            local_meta = dict(meta)
            local_meta.setdefault("timeframe", tf_label)
            local_meta.setdefault("bars", int(len(clean)))
            local_meta.setdefault("last_candle_time", str(clean.index[-1]))
            rep = run_backtest(clean, config=config, metadata=local_meta)
            rep["observed_data"]["timeframe"] = tf_label
            results[tf_label] = rep
        except Exception as exc:
            errors[tf_label] = str(exc)
            results[tf_label] = {
                "status": "ERROR",
                "report_type": REPORT_TYPE,
                "simulation_only": True,
                "execution_enabled": False,
                "observed_data": {**(meta if isinstance(meta, dict) else {}), "timeframe": tf_label},
                "errors": [str(exc)],
                "metrics": {},
                "trades": [],
                "equity_curve": [],
            }

    # Aggregate summary (simulation-only)
    total_trades = 0
    total_net = 0.0
    wins = 0
    losses = 0
    for rep in results.values():
        if rep.get("status") == "OK":
            m = rep.get("metrics", {})
            total_trades += int(m.get("total_simulated_trades", m.get("number_of_trades", 0)) or 0)
            total_net += float(m.get("net_simulated_pnl", m.get("net_profit", 0.0)) or 0.0)
            wins += int(m.get("winning_trades", 0) or 0)
            losses += int(m.get("losing_trades", 0) or 0)
    aggregate = {
        "timeframes_requested": [_normalize_timeframe_label(t) for t in data_by_timeframe.keys()],
        "timeframes_succeeded": [tf for tf, r in results.items() if r.get("status") == "OK"],
        "timeframes_failed": [tf for tf, r in results.items() if r.get("status") != "OK"],
        "total_simulated_trades": total_trades,
        "net_simulated_pnl": round(total_net, 6),
        "winning_trades": wins,
        "losing_trades": losses,
        "win_rate_pct": round((wins / (wins + losses) * 100.0), 4) if (wins + losses) > 0 else 0.0,
    }

    return {
        "status": "OK" if any(r.get("status") == "OK" for r in results.values()) else "ERROR",
        "report_type": REPORT_TYPE,
        "simulation_only": True,
        "execution_enabled": False,
        "aggregate": aggregate,
        "results_by_timeframe": results,
        "errors": errors,
        "notes": [
            "SIMULATED_BACKTEST: results are simulated from observed historical OHLCV data only. No live trading.",
            "Each timeframe is backtested independently using the same generic engine and configured cost assumptions.",
            "Spread/commission/slippage are assumptions and NOT verified real broker/exchange costs.",
        ],
    }


def run_independent_gold_backtest(
    timeframes: Optional[List[str]] = None,
    bars: int = 300,
    config: Optional[BacktestConfig] = None,
    settings: Optional[Any] = None,
    client: Optional[Any] = None,
) -> Dict[str, Any]:
    """Convenience wrapper: fetch GC=F (COMEX gold futures proxy) historical data and run generic backtests.

    This uses the free independent data source. It is NOT spot XAUUSD and is not broker-verified.
    The backtest engine itself remains generic/reusable.
    """
    try:
        from config.settings import IndependentGoldSettings as RuntimeIndependentGoldSettings
        from intelligence.independent_gold_data import IndependentGoldDataClient, IndependentDataError
    except Exception as exc:
        return {
            "status": "ERROR",
            "report_type": REPORT_TYPE,
            "simulation_only": True,
            "execution_enabled": False,
            "errors": [f"Independent data components unavailable: {exc}"],
            "results_by_timeframe": {},
        }

    cfg_settings = settings or RuntimeIndependentGoldSettings.from_env()
    data_client = client or IndependentGoldDataClient(cfg_settings)
    tfs = [str(tf).upper().strip() for tf in (timeframes or getattr(cfg_settings, "timeframes", ["M15", "H1", "H4", "D1"])) if str(tf).strip()]
    count = int(bars or getattr(cfg_settings, "bars", 300))
    if count < 60:
        return {
            "status": "ERROR",
            "report_type": REPORT_TYPE,
            "simulation_only": True,
            "execution_enabled": False,
            "symbol": getattr(cfg_settings, "display_symbol", "XAUUSD"),
            "source_symbol": getattr(cfg_settings, "symbol", "GC=F"),
            "errors": [f"Insufficient bars requested ({count}); minimum 60 required."],
            "results_by_timeframe": {},
        }

    try:
        mtf = data_client.get_rates_multi(symbol=getattr(cfg_settings, "symbol", "GC=F"), timeframes=tfs, bars=count)
    except Exception as exc:
        return {
            "status": "ERROR",
            "report_type": REPORT_TYPE,
            "simulation_only": True,
            "execution_enabled": False,
            "symbol": getattr(cfg_settings, "display_symbol", "XAUUSD"),
            "source_symbol": getattr(cfg_settings, "symbol", "GC=F"),
            "source": getattr(data_client, "source_name", "independent_free_source"),
            "errors": [f"Data fetch failed: {exc}"],
            "results_by_timeframe": {},
        }

    data_by_tf = mtf.get("data", {}) if isinstance(mtf, dict) else {}
    metadata = mtf.get("metadata", {}) if isinstance(mtf, dict) else {}
    fetch_errors = (mtf.get("errors", {}) if isinstance(mtf, dict) else {}) or {}

    metadata_by_tf: Dict[str, Dict[str, Any]] = {}
    for tf, m in metadata.items():
        mm = dict(m) if isinstance(m, dict) else {}
        mm.setdefault("symbol", getattr(cfg_settings, "display_symbol", "XAUUSD"))
        mm.setdefault("source_symbol", getattr(cfg_settings, "symbol", "GC=F"))
        mm.setdefault("source", getattr(data_client, "source_name", "independent_free_source"))
        mm.setdefault("is_proxy", True)
        mm.setdefault("proxy_note", "GC=F is a COMEX gold futures proxy from free Yahoo Finance data, not exact spot XAUUSD broker pricing.")
        mm.setdefault("data_freshness", "stale" if mm.get("is_stale") else "fresh")
        mm.setdefault("data_is_stale", bool(mm.get("is_stale", False)))
        metadata_by_tf[tf] = mm

    report = run_backtests_by_timeframe(data_by_tf, config=config, metadata_by_timeframe=metadata_by_tf)
    report.update({
        "symbol": getattr(cfg_settings, "display_symbol", "XAUUSD"),
        "source_symbol": getattr(cfg_settings, "symbol", "GC=F"),
        "source": getattr(data_client, "source_name", "independent_free_source"),
        "instrument_note": "GC=F COMEX Gold futures proxy (Yahoo Finance free source). Not exact spot XAUUSD.",
        "data_fetch_errors": fetch_errors,
        "limitations": data_client.source_limitations() if hasattr(data_client, "source_limitations") else [],
    })
    # Safety labeling
    report.setdefault("notes", [])
    report["notes"].append("Observed data source is GC=F COMEX gold futures proxy; results are SIMULATED_BACKTEST only.")
    if any((isinstance(v, dict) and v.get("data_is_stale")) for v in metadata_by_tf.values()):
        report["warnings"] = report.get("warnings", []) + ["Some historical/last-candle source data was flagged stale by the source metadata."]
    if fetch_errors:
        report["warnings"] = report.get("warnings", []) + [f"Some timeframes could not be fetched: {fetch_errors}"]
    if report.get("status") != "OK":
        report["errors"] = list(report.get("errors", {}).values()) if isinstance(report.get("errors"), dict) else report.get("errors", [])
        if not report["errors"]:
            report["errors"] = ["No timeframe backtests completed."]
    return report


__all__ = [
    "BacktestConfig",
    "run_backtest",
    "run_multi_timeframe_backtest",
    "run_backtests_by_timeframe",
    "run_independent_gold_backtest",
    "REPORT_TYPE",
]
