import sys
from pathlib import Path

PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT in sys.path:
    sys.path.remove(PROJECT_ROOT)
sys.path.insert(0, PROJECT_ROOT)

import time
from html import escape as html_escape
from datetime import datetime, timezone

import streamlit as st
import plotly.graph_objects as go
import pandas as pd

from config.settings import MT5Settings, IndependentGoldSettings
from intelligence.live_market_analyst import LiveMarketAnalyst
from intelligence.independent_gold_analyst import IndependentGoldAnalyst
from intelligence.backtester import BacktestConfig, run_backtest
from intelligence.validation import run_out_of_sample_validation, run_walk_forward_validation
from intelligence.independent_gold_data import IndependentGoldDataClient, IndependentGoldDataSettings, IndependentDataError
from app.dashboard_support import (
    get_market_registry,
    get_mode_options,
    format_age_seconds,
    freshness_label,
    signal_badge,
    normalize_report_for_display,
    build_signal_display_payload,
    make_refresh_state_key,
    default_refresh_state,
    utc_now_iso,
    parse_iso_datetime,
    age_seconds_from_iso,
    can_start_refresh,
    next_scheduled_refresh_iso,
    classify_refresh_error,
    mark_report_stale,
)


st.set_page_config(page_title="STARKX — Market Analyst", page_icon="◼", layout="wide")

st.markdown(
    """
<style>
.stApp {background:#0b0f14;color:#e7e7e7;}
.block-title {font-size: 0.85rem; letter-spacing: 0.08em; color:#a0a7b4; text-transform: uppercase;}
.small-note {color:#a0a7b4; font-size:0.9rem;}
.warn-box {border:1px solid #6b4f00; background:#2a2108; padding:0.75rem 1rem; border-radius:8px;}
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {min-width:0;}
[data-testid="stDataFrame"], [data-testid="stPlotlyChart"] {max-width:100%; min-width:0;}
@media (max-width: 768px) {
  [data-testid="stHorizontalBlock"] {flex-direction:column; align-items:stretch; gap:0.5rem;}
  [data-testid="stHorizontalBlock"] > [data-testid="column"] {
    width:100% !important; min-width:100% !important; flex:1 1 100% !important;
  }
  [data-testid="stMetric"] {padding:0.45rem 0.55rem;}
  [data-testid="stMetricValue"] {font-size:1.25rem;}
  [data-testid="stPlotlyChart"] {overflow-x:auto;}
  .block-container {padding-left:0.85rem; padding-right:0.85rem;}
}
</style>
""",
    unsafe_allow_html=True,
)

st.title("STARKX — Live Market Analyst")
st.caption("Research/analysis only. No order execution. No fabricated prices. Live analysis is separate from backtesting/paper trading.")

mt5_settings = MT5Settings.from_env()
ind_settings = IndependentGoldSettings.from_env()

# --- Sidebar controls ---
with st.sidebar:
    st.header("Mode / Market")
    mode_options = get_mode_options()
    mode_labels = {m["label"]: m["key"] for m in mode_options}
    selected_mode_label = st.radio(
        "Analysis mode",
        options=list(mode_labels.keys()),
        index=0,
        help="Independent Gold uses a delayed/free public data source (GC=F proxy). Legacy MT5 uses local MT5 terminal data.",
    )
    mode = mode_labels[selected_mode_label]
    mode_desc = next((m["description"] for m in mode_options if m["key"] == mode), "")
    st.caption(mode_desc)

    st.divider()
    st.subheader("Market / Instrument")
    registry = get_market_registry()
    market = next((m for m in registry if m.key == "gold"), registry[0])
    st.selectbox("Market", options=[m.label for m in registry], index=0, disabled=True, help="Multi-market architecture placeholder. Only Gold is implemented in this phase.")
    instrument_labels = [i.label for i in market.instruments]
    default_instrument = 0 if mode == "independent_gold" else 1
    instrument_label = st.selectbox("Instrument / Feed", options=instrument_labels, index=default_instrument)
    instrument = next((i for i in market.instruments if i.label == instrument_label), market.instruments[0])
    st.caption(instrument.note)

    st.divider()
    st.subheader("Analysis Settings")
    default_symbol = ind_settings.display_symbol if mode == "independent_gold" else mt5_settings.symbol
    symbol = st.text_input("Display symbol", value=default_symbol, help="Display label for analysis. Independent mode source symbol remains configured separately.")
    bars = st.number_input("Bars per timeframe", min_value=60, max_value=1000, value=int(ind_settings.bars if mode == "independent_gold" else mt5_settings.bars), step=50)
    tfs_default = ",".join(ind_settings.timeframes if mode == "independent_gold" else mt5_settings.timeframes)
    tfs_raw = st.text_input(
        "Timeframes (comma-separated)",
        value=tfs_default,
        help=(
            "Independent Gold supports M5, M10, M15, H1, H4 and D1. "
            "M5/M10 are optional analysis inputs; leave them out of the default list "
            "to reduce requests to the free public data source."
        ),
    )
    timeframes = [t.strip().upper() for t in tfs_raw.split(",") if t.strip()]

    st.divider()
    st.subheader("Refresh")
    auto_refresh_enabled = st.toggle("Enable auto-refresh", value=False, help="Automatically refresh live analysis on an interval. Manual refresh remains available.")
    refresh_interval_seconds = int(st.number_input("Refresh interval (seconds)", min_value=10, max_value=300, value=30, step=5, help="Default 30 seconds. Applies to automatic refresh cooldown/scheduling."))
    run_once = st.button("Run analysis / Refresh now", type="primary")

    st.divider()
    if mode == "independent_gold":
        st.markdown("**Independent mode (env, optional):**")
        st.code("INDEPENDENT_GOLD_SYMBOL, INDEPENDENT_GOLD_DISPLAY_SYMBOL, INDEPENDENT_GOLD_TIMEFRAMES, INDEPENDENT_GOLD_BARS, INDEPENDENT_GOLD_TIMEOUT_SECONDS", language="text")
        st.caption("Uses free Yahoo Finance chart endpoint (GC=F proxy). No MT5 credentials. Delayed/free-source data, not verified real-time broker data.")
    else:
        st.markdown("**Legacy MT5 mode (env):**")
        st.code("MT5_LOGIN, MT5_PASSWORD, MT5_SERVER, MT5_PATH, MT5_SYMBOL, MT5_TIMEFRAMES, MT5_BARS", language="text")
        st.caption("Credentials are read from env vars; passwords are not displayed.")

# Apply settings for this run
settings_for_run = {
    "mode": mode,
    "symbol": symbol.strip() or default_symbol,
    "bars": int(bars),
    "timeframes": timeframes or (ind_settings.timeframes if mode == "independent_gold" else mt5_settings.timeframes),
    "refresh_interval_seconds": int(refresh_interval_seconds),
    "auto_refresh_enabled": bool(auto_refresh_enabled),
}

state_key = make_refresh_state_key(mode, market.key, instrument.key)
if state_key not in st.session_state:
    st.session_state[state_key] = default_refresh_state()
refresh_state = st.session_state[state_key]


def _set_state(**kwargs):
    refresh_state.update(kwargs)
    st.session_state[state_key] = refresh_state


def build_analyst(selected_mode: str):
    if selected_mode == "independent_gold":
        cfg = IndependentGoldSettings.from_env()
        cfg.display_symbol = settings_for_run["symbol"]
        cfg.bars = settings_for_run["bars"]
        cfg.timeframes = list(settings_for_run["timeframes"])
        cfg.poll_seconds = settings_for_run["refresh_interval_seconds"]
        return IndependentGoldAnalyst(settings=cfg)
    cfg = MT5Settings.from_env()
    cfg.symbol = settings_for_run["symbol"]
    cfg.bars = settings_for_run["bars"]
    cfg.timeframes = list(settings_for_run["timeframes"])
    cfg.poll_seconds = settings_for_run["refresh_interval_seconds"]
    return LiveMarketAnalyst(settings=cfg)


def _source_capability_note(selected_mode: str) -> str:
    if selected_mode == "independent_gold":
        return "Delayed/free-source proxy (Yahoo Finance GC=F). Not verified real-time broker data."
    return "Local MT5 terminal feed (user terminal/broker source). Not independently verified by STARKX."


def run_analysis_once(trigger: str = "manual") -> None:
    """Run one guarded analysis refresh. Never duplicates concurrent requests."""
    if trigger == "manual":
        # Manual refresh is always available; only concurrent duplicate requests are blocked.
        allowed = not refresh_state.get("refresh_inflight")
        reason = "Refresh already in progress." if not allowed else "OK"
    else:
        allowed, reason = can_start_refresh(refresh_state, min_interval_seconds=settings_for_run["refresh_interval_seconds"])
    if not allowed:
        _set_state(last_refresh_error=f"{reason} (trigger={trigger})", last_refresh_error_type="COOLDOWN")
        return

    attempt_at = utc_now_iso()
    _set_state(refresh_inflight=True, last_refresh_attempt_at=attempt_at, last_refresh_error=None, last_refresh_error_type=None)
    try:
        analyst = build_analyst(mode)
        # Recalculate only after a successful data fetch+validation inside analyst.
        report = analyst.analyze_symbol(symbol=settings_for_run["symbol"], timeframes=settings_for_run["timeframes"], bars=settings_for_run["bars"])
        report["_refresh_meta"] = {
            "trigger": trigger,
            "attempted_at": attempt_at,
            "completed_at": utc_now_iso(),
            "refresh_interval_seconds": settings_for_run["refresh_interval_seconds"],
            "state_key": state_key,
        }

        if report.get("status") == "OK":
            _set_state(
                last_report=report,
                last_successful_report=report,
                last_successful_update_at=report.get("analyzed_at") or utc_now_iso(),
                last_refresh_error=None,
                last_refresh_error_type=None,
                last_mode=mode,
                next_scheduled_refresh_at=next_scheduled_refresh_iso({"last_successful_update_at": report.get("analyzed_at") or utc_now_iso()}, settings_for_run["refresh_interval_seconds"]),
            )
        else:
            # Preserve last successful report but mark it stale/old context.
            last_success = refresh_state.get("last_successful_report")
            preserved = mark_report_stale(last_success, "Previous successful report preserved for context only; it is not fresh.") if last_success else None
            err_type = "DATA_UNAVAILABLE" if report.get("status") == "DATA_UNAVAILABLE" else "REFRESH_ERROR"
            err_msg = "; ".join(report.get("errors") or []) or report.get("status") or "Refresh failed"
            _set_state(
                last_report=report,
                last_successful_report=preserved or last_success,
                last_refresh_error=err_msg,
                last_refresh_error_type=err_type,
                last_mode=mode,
                next_scheduled_refresh_at=next_scheduled_refresh_iso({"last_refresh_attempt_at": attempt_at}, settings_for_run["refresh_interval_seconds"]),
            )
    except Exception as exc:
        last_success = refresh_state.get("last_successful_report")
        preserved = mark_report_stale(last_success, "Previous successful report preserved for context only; latest refresh failed.") if last_success else None
        err_type = classify_refresh_error(exc)
        _set_state(
            last_report=refresh_state.get("last_report"),
            last_successful_report=preserved or last_success,
            last_refresh_error=f"{err_type}: {exc}",
            last_refresh_error_type=err_type,
            last_mode=mode,
            next_scheduled_refresh_at=next_scheduled_refresh_iso({"last_refresh_attempt_at": attempt_at}, settings_for_run["refresh_interval_seconds"]),
        )
    finally:
        _set_state(refresh_inflight=False)


def _render_disclaimer(selected_mode: str, report: dict | None = None):
    st.markdown("### Data source & limitations")
    if selected_mode == "independent_gold":
        st.warning(
            "Independent Gold uses Yahoo Finance public chart data for **GC=F (COMEX gold futures)** as a free proxy. "
            "It is **NOT exact spot XAUUSD** and may differ from broker quotes/spreads. "
            "This is **delayed/free-source data, not verified real-time broker data**. Data may be stale, incomplete, or unavailable. No missing prices are fabricated."
        )
    else:
        st.info(
            "Legacy MT5 mode uses your local MetaTrader 5 terminal/data feed. "
            "It requires a local MT5 installation and valid terminal access. No orders are executed."
        )
    st.error("**Research-only / hypothetical analysis. Not financial advice. No trade execution. No profit guarantee.**")
    if report:
        limitations = report.get("limitations") or []
        if limitations:
            with st.expander("Source limitations (from report)"):
                for item in limitations:
                    st.write(f"- {item}")


def _render_refresh_status(selected_mode: str, report: dict | None = None):
    st.markdown("#### Live refresh status")
    now = datetime.now(timezone.utc)
    last_attempt = refresh_state.get("last_refresh_attempt_at")
    last_success = refresh_state.get("last_successful_update_at")
    next_refresh = next_scheduled_refresh_iso(refresh_state, settings_for_run["refresh_interval_seconds"]) if settings_for_run["auto_refresh_enabled"] else None
    if settings_for_run["auto_refresh_enabled"]:
        _set_state(next_scheduled_refresh_at=next_refresh)
    report = report or {}
    mds = report.get("market_data_status") or {}
    diagnostics = report.get("source_diagnostics") or {}
    diagnostic_type = diagnostics.get("type", "NOT_REPORTED")
    age = mds.get("age_seconds")
    if age is None and mds.get("last_candle_time"):
        age = age_seconds_from_iso(mds.get("last_candle_time"), now=now)
    is_stale = mds.get("is_stale")
    stale_reason = mds.get("stale_reason")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Auto-refresh", "ON" if settings_for_run["auto_refresh_enabled"] else "OFF")
    c2.metric("Interval", f"{settings_for_run['refresh_interval_seconds']}s")
    c3.metric("Last successful update", last_success or "N/A")
    c4.metric("Last refresh attempt", last_attempt or "N/A")

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Next scheduled refresh", next_refresh or "Manual only")
    c6.metric("Current data age", format_age_seconds(age) if age is not None else "N/A")
    c7.metric("Freshness", "STALE" if is_stale is True else ("FRESH" if is_stale is False else "UNKNOWN"))
    c8.metric("Source type", "Free proxy / delayed" if selected_mode == "independent_gold" else "MT5 terminal")

    st.caption(_source_capability_note(selected_mode))
    err = refresh_state.get("last_refresh_error")
    err_type = refresh_state.get("last_refresh_error_type")
    if err:
        st.warning(f"Last refresh error ({err_type or 'ERROR'}): {err}")
    if stale_reason:
        st.warning(f"Freshness note: {stale_reason}")
    if diagnostic_type == "RATE_LIMITED":
        st.warning("Data provider rate limit detected. Wait before retrying.")
    elif diagnostic_type == "PROVIDER_UNAVAILABLE":
        st.warning("Data provider temporarily unavailable.")
    elif diagnostic_type == "NETWORK_FAILURE":
        st.warning("Network failure while requesting market data.")
    elif diagnostic_type == "PARTIAL_DATA_ERRORS":
        st.info("Some requested timeframes have data errors.")
    elif diagnostic_type == "NO_PROVIDER_ERROR_DETECTED" and is_stale is True:
        st.info("Old candles detected, but the cause is unconfirmed. Market closure is not confirmed.")


def _render_not_implemented(selected_mode: str, selected_instrument_label: str):
    st.info(
        f"'{selected_instrument_label}' is not implemented in this phase. "
        "The dashboard architecture supports adding it later, but no fake data or analysis will be shown now."
    )
    st.caption("Implemented now: Gold / XAUUSD Independent (GC=F proxy) and Legacy MT5 XAUUSD mode.")


def _signal_color(signal: str) -> str:
    return signal_badge(signal)


def _html_text(value) -> str:
    """Escape provider/report values before placing them in HTML markup."""
    return html_escape(str(value if value is not None else "N/A"), quote=True)


def _fmt_price(v):
    if v is None:
        return "N/A"
    try:
        return f"{float(v):.5f}"
    except Exception:
        return str(v)


def render_report(report: dict, selected_mode: str) -> None:
    report = normalize_report_for_display(report, selected_mode)
    status = report.get("status")
    consensus = report.get("consensus") or {}
    structure = report.get("structure") or {}
    market_context = structure.get("trend", "N/A")
    sr = report.get("support_resistance") or {}

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Mode", report.get("display_mode", report.get("mode", "N/A")))
    c2.metric(report.get("display_connection_label", "Connection"), report.get("display_connection_value", "N/A"))
    c3.metric("Symbol", report.get("symbol", settings_for_run["symbol"]))
    c4.metric("Last Price", _fmt_price(report.get("display_price")))
    c5.metric("Timeframes", str(len(report.get("timeframe_reports", {}))))
    stale = report.get("display_is_stale")
    quality = report.get("display_data_quality_status") or ("STALE" if stale is True else ("FRESH" if stale is False else "UNKNOWN"))
    c6.metric("Data quality", quality)
    st.markdown("#### Data status")
    d1, d2, d3, d4 = st.columns(4)
    d1.write(f"**Source:** {report.get('source', 'N/A')}")
    d2.write(f"**Source symbol:** {report.get('source_symbol', report.get('tick', {}).get('symbol', 'N/A'))}")
    d3.write(f"**Last candle / price time:** {report.get('display_last_candle_time') or report.get('display_price_time') or 'N/A'}")
    age = report.get('display_age_seconds')
    d4.write(f"**Data age:** {format_age_seconds(age) if age is not None else 'N/A'}")
    st.caption(f"Source type: {report.get('display_source_kind', 'N/A')}")
    if selected_mode == "independent_gold":
        st.caption(
            f"Freshness: {freshness_label(report.get('display_is_stale'), report.get('display_age_seconds'), (report.get('market_data_status') or {}).get('max_age_seconds'))}. "
            "Timestamp is from source candle data."
        )

    # Advanced educational market-structure analysis
    advanced = report.get("advanced_market_structure") or {}

    st.markdown("### Advanced Market Structure")

    if advanced:
        accumulation = advanced.get("accumulation") or {}
        sweeps = advanced.get("liquidity_sweeps") or {}
        profile = advanced.get("volume_profile") or {}
        distribution = advanced.get("distribution") or {}

        a1, a2 = st.columns(2)

        with a1:
            st.markdown("#### Accumulation")
            st.write(accumulation.get("classification", "N/A"))
            for item in accumulation.get("evidence", []):
                st.write(f"- {item}")

        with a2:
            st.markdown("#### Distribution")
            st.write(distribution.get("classification", "N/A"))
            for item in distribution.get("evidence", []):
                st.write(f"- {item}")

        st.markdown("#### Potential Liquidity Sweeps")
        st.write(sweeps.get("classification", "N/A"))
        for item in sweeps.get("evidence", []):
            st.write(f"- {item}")

        st.markdown("#### Estimated Volume Profile")

        if profile.get("status") == "ANALYZED":
            p1, p2, p3 = st.columns(3)
            p1.metric("POC", str(profile.get("poc", "N/A")))
            p2.metric("VAH", str(profile.get("vah", "N/A")))
            p3.metric("VAL", str(profile.get("val", "N/A")))

            st.write("**High-volume nodes:**", profile.get("hvn_levels", []))
            st.write("**Low-volume nodes:**", profile.get("lvn_levels", []))
            st.caption(profile.get("method", ""))

        else:
            st.warning(
                "Volume profile unavailable: "
                + ", ".join(profile.get("warnings", []))
            )

        for name, result in [
            ("Accumulation", accumulation),
            ("Distribution", distribution),
            ("Liquidity sweeps", sweeps),
            ("Volume profile", profile),
        ]:
            for warning in result.get("warnings", []):
                st.caption(f"{name} warning: {warning}")

        st.caption(
            "These are heuristic observations, not proof of market intent "
            "or predictions of future price movement."
        )

    else:
        st.info("Advanced market-structure analysis is not available.")

    # Smart Money Concepts are descriptive OHLCV heuristics, not proof of intent.
    smc = report.get("smart_money_concepts") or {}
    if smc:
        st.markdown("### Smart Money Concepts")
        st.caption("FVG, inverse FVG, order-block and range-location observations. These are heuristic zones, not verified institutional orders.")
        fvg = smc.get("fair_value_gaps") or {}
        ob = smc.get("order_blocks") or {}
        pd_zone = smc.get("premium_discount") or {}
        z1, z2, z3 = st.columns(3)
        z1.metric("Range location", pd_zone.get("zone", "N/A"))
        z2.metric("Equilibrium", _fmt_price(pd_zone.get("equilibrium")))
        z3.metric("Range position", f'{pd_zone.get("range_position_percent"):.1f}%' if isinstance(pd_zone.get("range_position_percent"), (int, float)) else "N/A")

        fvg_left, fvg_right = st.columns(2)
        with fvg_left:
            st.markdown("#### Fair Value Gaps")
            gap_items = (fvg.get("bullish_gaps") or [])[-3:] + (fvg.get("bearish_gaps") or [])[-3:]
            if gap_items:
                for item in sorted(gap_items, key=lambda row: row.get("formed_bar", -1), reverse=True):
                    st.write(f"- {item.get('direction')} · {_fmt_price(item.get('lower'))}–{_fmt_price(item.get('upper'))} · {item.get('status')}")
            else:
                st.write("No qualifying three-candle gaps detected.")
            inversions = (fvg.get("inverse_fvgs") or [])[-3:]
            if inversions:
                st.markdown("**Inverse FVG observations**")
                for item in inversions:
                    st.write(f"- {item.get('inversion')} · {_fmt_price(item.get('lower'))}–{_fmt_price(item.get('upper'))}")

        with fvg_right:
            st.markdown("#### Order Blocks")
            blocks = (ob.get("bullish_order_blocks") or [])[-3:] + (ob.get("bearish_order_blocks") or [])[-3:]
            if blocks:
                for item in sorted(blocks, key=lambda row: row.get("displacement_at", ""), reverse=True):
                    st.write(f"- {item.get('direction')} · {_fmt_price(item.get('lower'))}–{_fmt_price(item.get('upper'))} · {item.get('status')}")
            else:
                st.write("No qualifying displacement/order-block pattern detected.")

        for warning in (fvg.get("warnings") or []) + (ob.get("warnings") or []) + (pd_zone.get("warnings") or []):
            st.caption(f"SMC limitation: {warning}")
    else:
        st.info("Smart Money Concepts analysis is not available.")

    if status != "OK":
        st.error("Analysis unavailable or blocked for safety. Showing actual state (no fabricated data, no stale fresh signal).")
        for err in report.get("errors", []):
            st.write(f"- {err}")
        if report.get("warnings"):
            st.warning("Warnings:")
            for w in report.get("warnings", []):
                st.write(f"- {w}")
        with st.expander("Raw report"):
            st.json({k: v for k, v in report.items() if k not in {"chart", "signal", "trade_plan", "confidence"}})
        return

    st.markdown("### Educational Market Context")
    st.metric("Observed structure trend", market_context)
    st.markdown(
        f"<div class='small-note'>Primary timeframe: {_html_text(report.get('primary_timeframe'))} | Price basis: {_html_text(report.get('price_source'))} | Timestamp: {_html_text(report.get('timestamp') or report.get('analyzed_at'))}</div>",
        unsafe_allow_html=True,
    )

    signal_view = build_signal_display_payload(report)
    st.markdown("### STARKX Signal")
    signal_name = signal_view["signal"]
    if signal_view["blocked"]:
        st.warning("DATA UNAVAILABLE — directional signals are blocked until valid, fresh data is available.")
    elif signal_name == "BUY":
        st.success("BUY analysis signal — review the evidence and hypothetical levels below.")
    elif signal_name == "SELL":
        st.error("SELL analysis signal — review the evidence and hypothetical levels below.")
    else:
        st.info("WAIT — the current evidence does not justify a directional signal.")

    sig1, sig2, sig3 = st.columns(3)
    sig1.metric("Signal", signal_name)
    sig2.metric("Signal strength", f'{signal_view["strength"]:.0f}/100' if signal_view["strength"] is not None else "N/A")
    score_text = f'{signal_view["confidence_score"]:.0f}/100 · {signal_view["confidence_label"]}' if signal_view["confidence_score"] is not None else signal_view["confidence_label"]
    sig3.metric("Confluence score", score_text)
    st.caption("Scores are heuristic confluence measures, not win probabilities or guarantees.")

    if signal_view["plan_available"]:
        st.markdown("#### Hypothetical trade plan (research only)")
        p1, p2, p3, p4 = st.columns(4)
        p1.metric("Entry reference", _fmt_price(signal_view["entry_price"]))
        p2.metric("Stop loss", _fmt_price(signal_view["stop_loss"]))
        p3.metric("Take profit 1", _fmt_price(signal_view["take_profit"]))
        p4.metric("Take profit 2", _fmt_price(signal_view["take_profit_2"]))
        rr1, rr2 = st.columns(2)
        rr1.metric("Reward / risk 1", f'{signal_view["risk_reward_1"]:.2f}R' if signal_view["risk_reward_1"] is not None else "N/A")
        rr2.metric("Reward / risk 2", f'{signal_view["risk_reward_2"]:.2f}R' if signal_view["risk_reward_2"] is not None else "N/A")
        if signal_view.get("entry_zone_low") is not None and signal_view.get("entry_zone_high") is not None:
            entry_source = signal_view.get("entry_zone_source") or "SMC zone"
            entry_low = signal_view["entry_zone_low"]
            entry_high = signal_view["entry_zone_high"]
            entry_type = signal_view.get("entry_type", "SMC_RETEST_REFERENCE")
            st.caption(f"Entry zone: {entry_source} · {_fmt_price(entry_low)}–{_fmt_price(entry_high)} · {entry_type}")
        else:
            entry_type = signal_view.get("entry_type") or "LATEST_CLOSE_REFERENCE"
            st.caption(f"Entry reference: {entry_type}. No nearby supportive SMC retest zone qualified.")
        st.caption("These are hypothetical levels, not executable orders or personalized instructions.")
        for note in signal_view["plan_notes"]:
            st.write(f"- {note}")
    elif signal_name in {"BUY", "SELL"}:
        st.warning("A directional analysis exists, but its hypothetical price plan is incomplete or invalid. No levels are displayed.")

    with st.expander("Why STARKX produced this result", expanded=True):
        for reason in signal_view["reasons"]:
            st.write(f"- {reason}")
        if signal_view["conflicts"]:
            st.markdown("**Conflicting evidence**")
            for item in signal_view["conflicts"]:
                st.write(f"- {item}")
        if signal_view["risk_warnings"]:
            st.markdown("**Risk and data warnings**")
            for item in signal_view["risk_warnings"]:
                st.write(f"- {item}")

    st.caption(
        "STARKX reports technical-analysis observations for research. No order execution is enabled; "
        "no signal guarantees a profitable outcome."
    )

    left, right = st.columns(2)
    with left:
        st.subheader("Observed indicator context")
        snap = (report.get("signal") or {}).get("snapshot", {})
        if snap:
            with st.expander("Indicator snapshot (observed/derived)"):
                st.json(snap)
        else:
            st.info("Indicator snapshot unavailable.")
    with right:
        st.subheader("Interpretation")
        st.write(
            "Indicators and structure labels summarize historical observations. "
            "They do not predict outcomes or establish a suitable financial action."
        )
        for warning in report.get("warnings", []):
            st.write(f"- {warning}")

    st.subheader("Market structure & levels")
    s1, s2, s3, s4 = st.columns(4)
    s1.metric("Trend", structure.get("trend", "N/A"))
    s2.metric("Structure", structure.get("structure", "N/A"))
    s3.metric("Nearest Support", _fmt_price((sr.get("nearest_support") or {}).get("price")))
    s4.metric("Nearest Resistance", _fmt_price((sr.get("nearest_resistance") or {}).get("price")))
    for reason in structure.get("reasons", []):
        st.write(f"- {reason}")

    st.subheader("Multi-timeframe consensus")
    st.write(
        f"Timeframes analyzed: **{consensus.get('timeframes_checked', consensus.get('checked', 'N/A'))}**"
    )
    tf_reports = report.get("timeframe_reports", {})
    if tf_reports:
        rows = []
        for tf, r in tf_reports.items():
            rows.append({
                "timeframe": tf,
                "status": r.get("status"),
                "rsi": r.get("rsi"),
                "close": r.get("close"),
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True)

    st.subheader("Chart (observed candles)")
    try:
        chart = report.get("chart") or {}
        chart_df = chart.get("candles")
        chart_tf = "REPORT"
        if selected_mode == "independent_gold":
            chart_tf = st.selectbox(
                "Chart interval",
                options=["Report timeframe", "M5 (chart only)", "M10 (chart only)"],
                index=0,
                help=(
                    "This separate chart request is visual only. M5/M10 can also be "
                    "included as optional inputs in the analysis timeframes above."
                ),
                key="independent_chart_interval",
            )
            if chart_tf != "Report timeframe" and st.button("Load selected chart", key="load_chart_only_interval"):
                requested_tf = chart_tf.split(" ")[0]
                try:
                    chart_settings = IndependentGoldDataSettings.from_env()
                    chart_settings.display_symbol = settings_for_run["symbol"]
                    chart_client = IndependentGoldDataClient(settings=chart_settings)
                    chart_result = chart_client.get_chart_rates(timeframe=requested_tf, bars=int(bars))
                    st.session_state["starkx_chart_only_result"] = {
                        "timeframe": requested_tf,
                        "df": chart_result["df"],
                        "metadata": chart_result["metadata"],
                        "error": None,
                    }
                except IndependentDataError as exc:
                    st.session_state["starkx_chart_only_result"] = {
                        "timeframe": requested_tf,
                        "df": None,
                        "metadata": None,
                        "error": str(exc),
                    }
            chart_only = st.session_state.get("starkx_chart_only_result") or {}
            if chart_tf != "Report timeframe":
                chart_df = None
                requested_tf = chart_tf.split(" ")[0]
                if chart_only.get("timeframe") == requested_tf and chart_only.get("df") is not None:
                    chart_df = chart_only["df"]
                    chart_meta = chart_only.get("metadata") or {}
                    st.caption(f"{requested_tf} chart-only data · {chart_meta.get('data_quality_status', 'UNKNOWN')} · {chart_meta.get('bars_received', 0)} candles")
                    if chart_meta.get("is_stale"):
                        st.warning("These chart candles are stale. Treat them as historical context only.")
                elif chart_only.get("timeframe") == requested_tf and chart_only.get("error"):
                    st.warning(f"{requested_tf} chart unavailable: {chart_only['error']}")
                else:
                    st.info("Select an M5/M10 interval, then tap **Load selected chart**. These candles remain separate from analysis.")
        if chart_df is None or (hasattr(chart_df, "empty") and chart_df.empty):
            st.warning("Chart unavailable: no candle data included in report.")
        else:
            fig = go.Figure()
            fig.add_trace(go.Candlestick(x=chart_df.index, open=chart_df["open"], high=chart_df["high"], low=chart_df["low"], close=chart_df["close"], name="Observed price"))
            if chart_tf == "Report timeframe":
                from analysis.indicators import calculate_indicators
                d2 = calculate_indicators(chart_df.copy())
                for col in ["EMA_20", "EMA_50", "EMA_200"]:
                    if col in d2.columns:
                        fig.add_trace(go.Scatter(x=d2.index, y=d2[col], name=col))
            fig.update_layout(template="plotly_dark", height=520, xaxis_rangeslider_visible=False)
            st.plotly_chart(fig, use_container_width=True)
            source_note = chart.get("source_symbol") or chart.get("source") or "report"
            st.caption(f"Chart source: {source_note}.")
            if selected_mode == "independent_gold":
                st.caption("Independent mode uses GC=F COMEX gold futures proxy candles, not exact spot XAUUSD. M5/M10 are chart-only and excluded from analyst calculations.")
    except Exception as exc:
        st.warning(f"Chart unavailable: {exc}")

    # Optional historical simulation: uses only the observed candles in this report.
    backtest_df = (report.get("chart") or {}).get("candles")
    # Keep validation controls safe when a report has missing/short chart history.
    has_validation_data = isinstance(backtest_df, pd.DataFrame) and len(backtest_df) >= 66
    filter_mode = "off"
    last_bar = str(backtest_df.index[-1]) if isinstance(backtest_df, pd.DataFrame) and not backtest_df.empty else "no-data"
    st.markdown("### Historical Strategy Simulation")
    st.caption("Historical simulation only. It is not a forecast, does not use future candles for signals, and does not place orders. Spread and commission are generic assumptions, not verified broker costs.")
    if isinstance(backtest_df, pd.DataFrame) and len(backtest_df) >= 60:
        filter_label = st.selectbox(
            "Signal model",
            options=["Baseline signal engine", "Conservative SMC conflict filter (experimental)"],
            index=0,
            key=f"starkx_backtest_filter::{report.get('primary_timeframe', 'H1')}",
        )
        filter_mode = "avoid_conflicts" if filter_label.startswith("Conservative") else "off"
        last_bar = str(backtest_df.index[-1])
        backtest_key = f"starkx_backtest::{report.get('primary_timeframe', 'H1')}::{last_bar}::{filter_mode}"
        if st.button("Run historical simulation", key=f"run_{backtest_key}"):
            try:
                with st.spinner("Simulating historical signals and next-bar fills..."):
                    result = run_backtest(
                        backtest_df,
                        config=BacktestConfig(
                            initial_capital=10_000.0,
                            position_size=0.10,
                            spread=0.0002,
                            commission=0.0004,
                            slippage=0.0001,
                            allow_short=True,
                            smc_filter_mode=filter_mode,
                        ),
                        metadata={
                            "symbol": report.get("symbol"),
                            "source_symbol": report.get("source_symbol"),
                            "source": report.get("source"),
                            "timeframe": report.get("primary_timeframe"),
                            "data_type": "observed_historical_ohlcv",
                        },
                    )
                    st.session_state[backtest_key] = result
            except Exception as exc:
                st.error(f"Historical simulation failed: {exc}")

        backtest_result = st.session_state.get(backtest_key)
        if backtest_result:
            metrics = backtest_result.get("metrics") or {}
            st.caption(f"Model: {filter_label} · Bars: {backtest_result.get('data', {}).get('bars', 0)} · Simulated trades only")
            b1, b2, b3, b4 = st.columns(4)
            b1.metric("Simulated return", f"{metrics.get('total_return_pct', 0):.2f}%")
            b2.metric("Maximum drawdown", f"{metrics.get('max_drawdown_pct', 0):.2f}%")
            b3.metric("Win rate", f"{metrics.get('win_rate_pct', 0):.1f}%")
            b4.metric("Closed trades", str(metrics.get("number_of_trades", 0)))
            b5, b6 = st.columns(2)
            b5.metric("Profit factor", str(metrics.get("profit_factor", "N/A")))
            b6.metric("Final simulated equity", f"{metrics.get('final_equity', 0):,.2f}")
            summary = backtest_result.get("signal_summary") or {}
            st.write("**Signal counts:**", summary)
            with st.expander("Simulated equity curve"):
                equity_points = backtest_result.get("equity_curve") or []
                if equity_points:
                    equity_frame = pd.DataFrame(equity_points)
                    equity_frame["time"] = pd.to_datetime(equity_frame["time"], errors="coerce")
                    equity_frame = equity_frame.dropna(subset=["time"]).set_index("time")
                    if not equity_frame.empty:
                        st.line_chart(equity_frame["equity"])
                else:
                    st.info("No equity-curve points were produced.")
            st.caption("Results depend on this selected historical sample and the stated cost assumptions. They do not establish future performance.")
    else:
        st.info("At least 60 observed candles are required before a historical simulation can run.")

    # Chronological validation: final holdout plus expanding-window forward folds.
    st.markdown("### Walk-forward & out-of-sample validation")
    st.caption(
        "Chronological, simulation-only evaluation. The final holdout is kept separate; "
        "walk-forward folds use only data available up to each fold end. These diagnostics "
        "do not prove future performance. GC=F is a futures proxy, not exact spot XAUUSD."
    )
    validation_config = BacktestConfig(
        initial_capital=10_000.0,
        position_size=0.10,
        spread=0.0002,
        commission=0.0004,
        slippage=0.0001,
        allow_short=True,
        smc_filter_mode=filter_mode,
    )
    validation_key = (
        f"starkx_validation::{report.get('primary_timeframe', 'H1')}::"
        f"{last_bar}::{filter_mode}"
    )
    v1, v2, v3 = st.columns(3)
    with v1:
        holdout_fraction = st.selectbox(
            "Final holdout size",
            options=[0.15, 0.20, 0.25, 0.30],
            index=1,
            format_func=lambda value: f"{int(value * 100)}%",
            key=f"{validation_key}::holdout",
        )
    with v2:
        fold_count = st.selectbox(
            "Walk-forward folds",
            options=[3, 4, 5],
            index=1,
            key=f"{validation_key}::folds",
        )
    with v3:
        embargo_bars = st.selectbox(
            "Embargo bars",
            options=[0, 1, 2, 3],
            index=1,
            key=f"{validation_key}::embargo",
        )
    if st.button("Run chronological validation", key=f"run_{validation_key}", disabled=not has_validation_data):
        try:
            with st.spinner("Running final holdout and expanding-window validation..."):
                oos = run_out_of_sample_validation(
                    backtest_df,
                    config=validation_config,
                    test_fraction=holdout_fraction,
                    min_train_bars=60,
                )
                wf = run_walk_forward_validation(
                    backtest_df,
                    config=validation_config,
                    n_splits=fold_count,
                    min_train_bars=max(60, min(120, len(backtest_df) // 2)),
                    embargo_bars=embargo_bars,
                )
                st.session_state[validation_key] = {"oos": oos, "walk_forward": wf}
        except Exception as exc:
            st.error(f"Chronological validation failed: {exc}")

    if not has_validation_data:
        st.info("At least 66 clean, unique chronological candles are required for the selected holdout and three-fold validation settings.")

    validation_result = st.session_state.get(validation_key)
    if validation_result:
        oos_test = validation_result["oos"]["test"]
        oos_metrics = oos_test.get("metrics") or {}
        st.markdown("#### Final unseen holdout")
        st.caption(
            f"Training/warm-up: {validation_result['oos']['split']['train_bars']} bars · "
            f"Holdout: {oos_test['test_bars']} bars · "
            f"Closed in-window trades: {oos_test['closed_test_trades']} · "
            f"Excluded boundary-crossing trades: {oos_test['excluded_boundary_trades']}"
        )
        om1, om2, om3, om4 = st.columns(4)
        om1.metric("Holdout return", f"{oos_metrics.get('total_return_pct', 0):.2f}%")
        om2.metric("Holdout drawdown", f"{oos_metrics.get('max_drawdown_pct', 0):.2f}%")
        om3.metric("Holdout win rate", f"{oos_metrics.get('win_rate_pct', 0):.1f}%")
        om4.metric("Holdout trades", str(oos_test["closed_test_trades"]))
        if oos_test.get("sample_warning"):
            st.warning(oos_test["sample_warning"])

        wf_result = validation_result["walk_forward"]
        st.markdown("#### Expanding-window walk-forward folds")
        fold_rows = []
        for fold in wf_result["folds"]:
            test = fold["test"]
            fm = test.get("metrics") or {}
            fold_rows.append({
                "Fold": fold["fold"],
                "Training bars": fold["train_bars"],
                "Test start": test["window_start"],
                "Test end": test["window_end"],
                "Test bars": test["test_bars"],
                "Closed trades": test["closed_test_trades"],
                "Return %": fm.get("total_return_pct", 0),
                "Drawdown %": fm.get("max_drawdown_pct", 0),
                "Win rate %": fm.get("win_rate_pct", 0),
            })
            if test.get("sample_warning"):
                st.caption(f"Fold {fold['fold']}: {test['sample_warning']}")
        st.dataframe(pd.DataFrame(fold_rows), use_container_width=True)
        st.caption(
            f"Combined test-window closed trades: {wf_result['total_closed_test_trades']}. "
            "Fold metrics are historical simulation diagnostics; no parameter tuning or "
            "model fitting is performed by this validation layer."
        )
    else:
        st.info("Run chronological validation to measure the final holdout and forward folds.")

    if report.get("warnings"):
        st.warning("Warnings")
        for w in report["warnings"]:
            st.write(f"- {w}")

    with st.expander("Raw analysis report"):
        # Keep diagnostics useful without exposing internal directional
        # action fields or hypothetical order levels in the dashboard.
        hidden_fields = {"chart", "signal", "trade_plan", "confidence"}
        st.json({k: v for k, v in report.items() if k not in hidden_fields})

    st.info("Educational market research only. Directional analysis labels and hypothetical trade-plan references are not guarantees or personalized instructions. No broker order execution is enabled.")


# --- Main area ---
_render_disclaimer(mode)

# Auto-refresh scheduler (Streamlit 1.68 fragment). Manual refresh remains available.
if settings_for_run["auto_refresh_enabled"] and instrument.implemented:
    @st.fragment(run_every=settings_for_run["refresh_interval_seconds"])
    def _auto_refresh_tick():
        # Only trigger when due; run_analysis_once enforces cooldown/inflight guard.
        allowed, _reason = can_start_refresh(refresh_state, min_interval_seconds=settings_for_run["refresh_interval_seconds"])
        if allowed:
            st.session_state[f"pending_auto_refresh::{state_key}"] = True
            st.rerun()
    _auto_refresh_tick()

pending_auto = bool(st.session_state.pop(f"pending_auto_refresh::{state_key}", False))

# Architecture placeholder guard
if (mode == "independent_gold" and instrument.key != "xauusd_independent") or (mode == "legacy_mt5" and instrument.key != "xauusd_mt5_legacy"):
    if not instrument.implemented:
        _render_not_implemented(mode, instrument.label)
        st.stop()

if run_once or pending_auto:
    if not instrument.implemented:
        _render_not_implemented(mode, instrument.label)
    else:
        trigger = "manual" if run_once else "auto_refresh"
        with st.spinner("Fetching market data and analyzing..."):
            run_analysis_once(trigger=trigger)

# Render current/last successful status
current_report = refresh_state.get("last_report")
last_successful = refresh_state.get("last_successful_report")
render_report_for_status = current_report or last_successful
_render_refresh_status(mode, render_report_for_status)

if current_report and current_report.get("status") != "OK" and last_successful:
    st.warning("Showing last successful report below (marked stale/preserved context). Latest refresh did not produce a fresh valid signal.")
    render_report(last_successful, mode)
    with st.expander("Latest failed/blocked refresh report"):
        st.json({k: v for k, v in current_report.items() if k != "chart"})
elif render_report_for_status:
    render_report(render_report_for_status, refresh_state.get("last_mode") or mode)
else:
    st.info("Choose a mode and click 'Run analysis / Refresh now'.")
    st.markdown(
        """
**Live Market Analysis (implemented):**
- Manual refresh + optional auto-refresh (default 30s, configurable)
- Freshness/safety gate blocks stale, invalid, or insufficient data from being presented as current market context
- Preserves last successful report when refresh fails (marked stale)
- No duplicate chart fetch (uses candles from analysis report)
- No execution, no fabricated values

**Legacy MT5 mode (preserved):** local MT5 live-analysis workflow (analysis-only).

**Planned (not implemented):** Forex, Silver, Indices, Commodities, Crypto.
"""
    )