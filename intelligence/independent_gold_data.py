"""
Independent free XAUUSD/Gold market data client for STARKX.

Phase 1 goal:
- Fetch real market data from a free public source without paid services.
- No MetaTrader5, no broker account, no order execution.

Source (verified in development environment, 2026-12-23):
- Yahoo Finance public chart endpoint (query1.finance.yahoo.com)
- Symbol used: GC=F (COMEX Gold futures) as a free XAUUSD proxy

Important limitations (must be surfaced to users):
- GC=F is gold futures, not spot XAUUSD from a broker feed.
- Prices can differ from broker XAUUSD quotes/spreads.
- Data may be delayed, missing, or temporarily unavailable.
- Yahoo endpoint is unofficial/public and may rate-limit or change.
- No missing prices are fabricated or interpolated by this client.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence
import json
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd


YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
DEFAULT_SOURCE_NAME = "yahoo_finance_chart"
DEFAULT_SYMBOL = "GC=F"  # free gold futures proxy for XAUUSD
DEFAULT_USER_AGENT = "STARKX-IndependentGold/1.0"

# STARKX timeframe -> Yahoo interval/range defaults.
# Ranges are chosen to provide enough history for indicator warmup (EMA200) without over-fetching.
TIMEFRAME_MAP: Dict[str, Dict[str, str]] = {
    "M15": {"interval": "15m", "range": "1mo"},
    "H1": {"interval": "1h", "range": "3mo"},
    "H4": {"interval": "4h", "range": "6mo"},
    "D1": {"interval": "1d", "range": "2y"},
}

# Conservative freshness defaults (seconds). These are used only to label/report staleness.
DEFAULT_MAX_AGE_SECONDS: Dict[str, int] = {
    "M15": 60 * 45,         # 45 min
    "H1": 60 * 60 * 3,      # 3 hours
    "H4": 60 * 60 * 8,      # 8 hours
    "D1": 60 * 60 * 36,     # 36 hours
}


class IndependentDataError(RuntimeError):
    """Raised when independent market data cannot be fetched/validated."""


class RateLimitDataError(IndependentDataError):
    """Raised when provider rate-limits or temporarily blocks requests."""


class TemporaryDataError(IndependentDataError):
    """Raised when provider is temporarily unavailable (network/5xx/timeout)."""


@dataclass
class IndependentGoldDataSettings:
    source_name: str = DEFAULT_SOURCE_NAME
    symbol: str = DEFAULT_SYMBOL
    display_symbol: str = "XAUUSD"  # user-facing symbol label
    timeframes: List[str] = field(default_factory=lambda: ["M15", "H1", "H4", "D1"])
    bars: int = 300
    timeout_seconds: int = 15
    max_retries: int = 1
    retry_backoff_seconds: float = 1.0
    max_age_seconds: Dict[str, int] = field(default_factory=lambda: dict(DEFAULT_MAX_AGE_SECONDS))
    user_agent: str = DEFAULT_USER_AGENT

    @property
    def source_symbol(self) -> str:
        return self.symbol

    @classmethod
    def from_env(cls) -> "IndependentGoldDataSettings":
        import os

        def _env(name: str, default: Optional[str] = None) -> Optional[str]:
            v = os.getenv(name)
            return v if v not in (None, "") else default

        tfs_raw = _env("INDEPENDENT_GOLD_TIMEFRAMES")
        tfs = [t.strip().upper() for t in tfs_raw.split(",") if t.strip()] if tfs_raw else ["M15", "H1", "H4", "D1"]
        bars_raw = _env("INDEPENDENT_GOLD_BARS")
        bars = int(bars_raw) if bars_raw and bars_raw.strip().lstrip("-").isdigit() else 300
        timeout_raw = _env("INDEPENDENT_GOLD_TIMEOUT_SECONDS")
        timeout = int(timeout_raw) if timeout_raw and timeout_raw.strip().lstrip("-").isdigit() else 15
        retries_raw = _env("INDEPENDENT_GOLD_MAX_RETRIES")
        retries = int(retries_raw) if retries_raw and retries_raw.strip().lstrip("-").isdigit() else 1
        return cls(
            symbol=_env("INDEPENDENT_GOLD_SYMBOL", DEFAULT_SYMBOL) or DEFAULT_SYMBOL,
            display_symbol=_env("INDEPENDENT_GOLD_DISPLAY_SYMBOL", "XAUUSD") or "XAUUSD",
            timeframes=tfs,
            bars=max(60, bars),
            timeout_seconds=max(5, timeout),
            max_retries=max(0, retries),
        )


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        f = float(value)
        if pd.isna(f):
            return None
        return f
    except Exception:
        return None


def _normalize_symbol(symbol: str) -> str:
    s = (symbol or "").strip()
    if not s:
        raise IndependentDataError("Symbol is required.")
    return s


def _map_timeframe(timeframe: str) -> Dict[str, str]:
    tf = (timeframe or "").strip().upper()
    if tf not in TIMEFRAME_MAP:
        raise IndependentDataError(
            f"Unsupported timeframe '{timeframe}'. Supported: {sorted(TIMEFRAME_MAP.keys())}"
        )
    return dict(TIMEFRAME_MAP[tf])


def _completed_candle_mask(
    index: pd.DatetimeIndex,
    timeframe: str,
    now: datetime,
    exchange_timezone: Optional[str] = None,
) -> pd.Series:
    """Identify completed candles using exchange-local calendar boundaries for D1.

    Intraday bars use fixed elapsed durations. Daily bars use the next local
    calendar midnight when a valid provider exchange timezone is available,
    which correctly handles 23/25-hour DST days. If timezone metadata is absent
    or invalid, fall back to a conservative fixed 24-hour UTC duration.
    """
    tf = (timeframe or "").strip().upper()
    if tf == "D1" and exchange_timezone:
        try:
            local_starts = index.tz_convert(exchange_timezone)
            local_closes = local_starts + pd.DateOffset(days=1)
            now_local = pd.Timestamp(now).tz_convert(exchange_timezone)
            return pd.Series(local_closes <= now_local, index=index)
        except (TypeError, ValueError, KeyError):
            # Missing/invalid timezone metadata: conservative UTC fallback.
            pass

    seconds = {"M15": 15 * 60, "H1": 60 * 60, "H4": 4 * 60 * 60, "D1": 24 * 60 * 60}
    if tf not in seconds:
        raise IndependentDataError(f"Unsupported timeframe '{timeframe}'.")
    return pd.Series(
        (index + pd.to_timedelta(seconds[tf], unit="s")) <= pd.Timestamp(now),
        index=index,
    )


def _build_url(symbol: str, interval: str, range_: str) -> str:
    base = YAHOO_CHART_URL.format(symbol=urllib.parse.quote(symbol, safe="=.^-"))
    query = urllib.parse.urlencode({"interval": interval, "range": range_})
    return f"{base}?{query}"


class IndependentGoldDataClient:
    """Free public-data client for XAUUSD analysis (GC=F proxy via Yahoo chart endpoint)."""

    def __init__(self, settings: Optional[Any] = None):
        # Accept either module settings or config.settings.IndependentGoldSettings-like object.
        if settings is None:
            settings = IndependentGoldDataSettings.from_env()
        self.settings = self._normalize_settings(settings)

    @staticmethod
    def _normalize_settings(settings: Any) -> IndependentGoldDataSettings:
        if isinstance(settings, IndependentGoldDataSettings):
            return settings
        # Duck-type config.settings.IndependentGoldSettings
        return IndependentGoldDataSettings(
            source_name=getattr(settings, "source_name", DEFAULT_SOURCE_NAME),
            symbol=getattr(settings, "source_symbol", getattr(settings, "symbol", DEFAULT_SYMBOL)),
            display_symbol=getattr(settings, "display_symbol", "XAUUSD"),
            timeframes=list(getattr(settings, "timeframes", ["M15", "H1", "H4", "D1"])),
            bars=int(getattr(settings, "bars", 300)),
            timeout_seconds=int(getattr(settings, "timeout_seconds", 15)),
            max_retries=int(getattr(settings, "max_retries", 1)),
            retry_backoff_seconds=float(getattr(settings, "retry_backoff_seconds", 1.0)),
            max_age_seconds=dict(getattr(settings, "max_age_seconds", dict(DEFAULT_MAX_AGE_SECONDS))),
        )

    @property
    def source_name(self) -> str:
        return self.settings.source_name

    def source_limitations(self) -> List[str]:
        return [
            "Source is Yahoo Finance public chart endpoint (free, unofficial).",
            f"Symbol used is {self.settings.source_symbol} (gold futures proxy), not broker spot XAUUSD.",
            "Prices may differ from broker XAUUSD and may be delayed or incomplete.",
            "No missing candles/prices are fabricated or interpolated.",
            "If data is stale or unavailable, analysis must report that state explicitly.",
        ]

    def _fetch_json(self, url: str) -> Dict[str, Any]:
        last_error: Optional[Exception] = None
        attempts = self.settings.max_retries + 1
        for attempt in range(attempts):
            try:
                req = urllib.request.Request(
                    url,
                    headers={
                        "User-Agent": self.settings.user_agent,
                        "Accept": "application/json,text/plain,*/*",
                    },
                )
                with urllib.request.urlopen(req, timeout=self.settings.timeout_seconds) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                payload = json.loads(raw)
                if not isinstance(payload, dict):
                    raise IndependentDataError("Unexpected response format (not a JSON object).")
                return payload
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", errors="ignore")[:200].lower()
                except Exception:
                    body = ""
                last_error = exc
                if exc.code == 429 or ("too many requests" in body) or ("rate limit" in body):
                    err = RateLimitDataError(f"Provider rate-limited the request (HTTP {exc.code}). Please wait before retrying.")
                elif exc.code in {500, 502, 503, 504}:
                    err = TemporaryDataError(f"Provider temporarily unavailable (HTTP {exc.code}).")
                else:
                    err = IndependentDataError(f"HTTP error from data provider ({exc.code}).")
                # A 429 is an explicit provider cooldown signal. Retrying immediately
                # can amplify rate limiting, so surface it without another request.
                if isinstance(err, RateLimitDataError):
                    raise err
                if attempt < attempts - 1:
                    time.sleep(self.settings.retry_backoff_seconds * (attempt + 1))
                    continue
                raise err
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, IndependentDataError) as exc:
                last_error = exc
                # URLError/Timeout are temporary/unavailable conditions in most cases.
                if isinstance(exc, (urllib.error.URLError, TimeoutError)):
                    wrapped = TemporaryDataError(f"Temporary data provider/network error: {exc}")
                else:
                    wrapped = exc if isinstance(exc, IndependentDataError) else IndependentDataError(str(exc))
                if attempt < attempts - 1:
                    time.sleep(self.settings.retry_backoff_seconds * (attempt + 1))
                    continue
                if isinstance(wrapped, IndependentDataError):
                    raise wrapped
                raise IndependentDataError(f"Failed to fetch market data: {wrapped}")
            except Exception as exc:
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(self.settings.retry_backoff_seconds * (attempt + 1))
                    continue
                raise IndependentDataError(f"Failed to fetch market data: {exc}")
        raise IndependentDataError(f"Failed to fetch market data: {last_error}")

    def _parse_chart_payload(self, payload: Dict[str, Any], timeframe: str) -> pd.DataFrame:
        chart = payload.get("chart")
        if not isinstance(chart, dict):
            raise IndependentDataError("Invalid response: missing chart object.")
        error = chart.get("error")
        if error:
            raise IndependentDataError(f"Data source error: {error}")
        results = chart.get("result")
        if not isinstance(results, list) or not results:
            raise IndependentDataError("No chart result returned by data source.")
        result = results[0] if isinstance(results[0], dict) else None
        if not isinstance(result, dict):
            raise IndependentDataError("Invalid chart result format.")

        timestamps = result.get("timestamp")
        indicators = result.get("indicators", {}) if isinstance(result.get("indicators"), dict) else {}
        quotes = indicators.get("quote", []) if isinstance(indicators.get("quote"), list) else []
        quote = quotes[0] if quotes and isinstance(quotes[0], dict) else None
        if not isinstance(timestamps, list) or not isinstance(quote, dict):
            raise IndependentDataError("Missing timestamp/quote data from source.")

        opens = quote.get("open")
        highs = quote.get("high")
        lows = quote.get("low")
        closes = quote.get("close")
        volumes = quote.get("volume")

        # OHLC arrays are mandatory; volume is optional metadata. Providers
        # sometimes return a null volume array for instruments/sessions where
        # volume is unavailable. Treat that as missing, never as zero.
        if not all(isinstance(values, list) for values in (opens, highs, lows, closes)):
            raise IndependentDataError("Missing or invalid OHLC arrays from source.")
        if not isinstance(volumes, list):
            volumes = []

        rows: List[Dict[str, Any]] = []
        n = min(len(timestamps), len(opens), len(highs), len(lows), len(closes))
        for i in range(n):
            ts = timestamps[i]
            o = _safe_float(opens[i])
            h = _safe_float(highs[i])
            l = _safe_float(lows[i])
            c = _safe_float(closes[i])
            v = _safe_float(volumes[i]) if i < len(volumes) else None
            # Skip rows with missing OHLC or malformed timestamps; never fabricate.
            if ts is None or o is None or h is None or l is None or c is None:
                continue
            try:
                if isinstance(ts, bool):
                    continue
                timestamp_seconds = int(ts)
                if float(ts) != timestamp_seconds:
                    continue
                timestamp = pd.to_datetime(timestamp_seconds, unit="s", utc=True)
            except (TypeError, ValueError, OverflowError):
                # One malformed provider timestamp must not discard valid candles.
                continue
            if h < l or h < o or h < c or l > o or l > c:
                # Reject inconsistent OHLC candles; never guess or repair.
                continue
            if v is not None and v < 0:
                # Negative volume is invalid; reject the entire candle.
                continue
            rows.append({
                "timestamp": timestamp,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
            })

        if not rows:
            raise IndependentDataError(f"No valid OHLC candles returned for timeframe {timeframe}.")

        df = pd.DataFrame(rows)
        df = df.dropna(subset=["timestamp", "open", "high", "low", "close"])
        df = df.sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last")
        df = df.set_index("timestamp")
        # Final validation: numeric and finite
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        before = len(df)
        df = df.replace([float("inf"), float("-inf")], pd.NA).dropna(subset=["open", "high", "low", "close"])
        if df.empty:
            raise IndependentDataError(f"All candles were invalid for timeframe {timeframe} (dropped={before}).")
        return df

    def _meta_from_payload(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        try:
            result = payload["chart"]["result"][0]
            meta = result.get("meta", {}) if isinstance(result, dict) else {}
        except Exception:
            meta = {}
        if not isinstance(meta, dict):
            meta = {}
        # Extract only observed metadata fields; no fabrication.
        keys = [
            "symbol", "currency", "exchangeName", "instrumentType",
            "regularMarketPrice", "regularMarketTime", "timezone", "gmtoffset",
            "dataGranularity", "range",
        ]
        out = {k: meta.get(k) for k in keys if k in meta}
        return out

    def get_chart_rates(
        self,
        timeframe: str = "M5",
        bars: Optional[int] = None,
        symbol: Optional[str] = None,
        include_in_analysis: bool = False,
    ) -> Dict[str, Any]:
        """Fetch M5/M10 candles from Yahoo's 5-minute feed.

        M10 is aggregated only from pairs of fully completed M5 candles;
        incomplete pairs are discarded. By default this remains a chart-only
        request. The analysis path opts in explicitly so visual chart requests
        cannot silently become multi-timeframe inputs.
        """
        tf = (timeframe or "").strip().upper()
        if tf not in {"M5", "M10"}:
            raise IndependentDataError("Timeframe must be M5 or M10.")

        sym = _normalize_symbol(symbol or self.settings.source_symbol)
        count = int(bars or self.settings.bars)
        if count < 1:
            raise IndependentDataError("bars must be >= 1.")

        # Yahoo's 5-minute interval is available for a limited recent history.
        mapped = {"interval": "5m", "range": "60d"}
        url = _build_url(sym, mapped["interval"], mapped["range"])
        payload = self._fetch_json(url)
        df = self._parse_chart_payload(payload, "M5")
        now = _utc_now()

        newest_dt = df.index[-1].to_pydatetime()
        if newest_dt.tzinfo is None:
            newest_dt = newest_dt.replace(tzinfo=timezone.utc)
        if (now - newest_dt.astimezone(timezone.utc)).total_seconds() < -60:
            raise IndependentDataError("Future candle timestamp detected for M5 data.")

        # Yahoo timestamps identify candle starts. Only closed 5-minute candles
        # are eligible for either chart interval.
        df = df.loc[(df.index + pd.to_timedelta(5 * 60, unit="s")) <= pd.Timestamp(now)].copy()
        if df.empty:
            raise IndependentDataError("No completed M5 candles are available.")

        if tf == "M10":
            grouped = df.resample("10min", origin="epoch", label="left", closed="left")
            result = grouped.agg({
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": lambda values: values.sum(min_count=2),
            })
            pair_counts = grouped["close"].count()
            # Exactly two source candles are required; missing/partial pairs
            # are omitted instead of manufacturing an M10 candle.
            result = result.loc[pair_counts.eq(2)].copy()
            df = result.dropna(subset=["open", "high", "low", "close"])
            if df.empty:
                raise IndependentDataError("No complete M10 candles could be built from paired M5 data.")

        df = df.tail(count).copy()
        last_ts = df.index[-1]
        age_seconds = max(0.0, (now - last_ts.to_pydatetime().astimezone(timezone.utc)).total_seconds())
        max_age = 20 * 60 if tf == "M5" else 30 * 60
        is_stale = age_seconds > max_age
        metadata = {
            "status": "OK",
            "chart_only": not include_in_analysis,
            "analysis_eligible": bool(include_in_analysis),
            "source": self.settings.source_name,
            "source_symbol": sym,
            "display_symbol": self.settings.display_symbol,
            "timeframe": tf,
            "source_interval": "5m",
            "range": mapped["range"],
            "bars_requested": count,
            "bars_received": len(df),
            "fetched_at": _iso(now),
            "last_candle_time": _iso(last_ts.to_pydatetime()),
            "age_seconds": age_seconds,
            "max_age_seconds": max_age,
            "is_stale": is_stale,
            "data_quality_status": "STALE" if is_stale else "FRESH",
            "is_live_source": False,
            "price_type": "gold_futures_proxy",
            "source_meta": self._meta_from_payload(payload),
            "limitations": [
                (
                    "Analysis-eligible interval when explicitly requested."
                    if include_in_analysis
                    else "Chart-only interval; excluded from STARKX multi-timeframe analysis."
                ),
                f"M5 uses Yahoo Finance 5-minute {sym} candles.",
                "M10 is aggregated from two completed M5 candles; incomplete pairs are omitted.",
                "GC=F is COMEX gold futures, not exact broker spot XAUUSD.",
                "Yahoo data may be delayed, incomplete, unavailable, or rate-limited.",
            ],
        }
        return {"df": df, "metadata": metadata}

    def get_rates(self, symbol: Optional[str] = None, timeframe: str = "H1", bars: Optional[int] = None) -> Dict[str, Any]:
        """Fetch actual OHLCV candles for one timeframe.

        Returns a dict containing:
        - df: pandas DataFrame indexed by UTC timestamp with OHLCV columns
        - metadata: source/symbol/time/freshness details
        """
        sym = _normalize_symbol(symbol or self.settings.source_symbol)
        tf = (timeframe or "").upper().strip()
        count = int(bars or self.settings.bars)
        if count < 60:
            raise IndependentDataError("bars must be >= 60 for indicator-ready analysis.")

        if tf in {"M5", "M10"}:
            result = self.get_chart_rates(
                timeframe=tf,
                bars=count,
                symbol=sym,
                include_in_analysis=True,
            )
            if len(result["df"]) < 60:
                raise IndependentDataError(
                    f"Insufficient completed candles returned for {tf}: "
                    f"got {len(result['df'])}, need >= 60."
                )
            return result

        mapped = _map_timeframe(tf)
        url = _build_url(sym, mapped["interval"], mapped["range"])
        payload = self._fetch_json(url)
        df = self._parse_chart_payload(payload, tf)
        now = _utc_now()

        # Yahoo timestamps identify candle start times. Reject materially
        # future-dated source data before removing any still-forming candle.
        newest_dt = df.index[-1].to_pydatetime()
        if newest_dt.tzinfo is None:
            newest_dt = newest_dt.replace(tzinfo=timezone.utc)
        newest_age = (now - newest_dt.astimezone(timezone.utc)).total_seconds()
        if newest_age < -60:
            raise IndependentDataError(
                f"Future candle timestamp detected for {tf}: {newest_dt.astimezone(timezone.utc).isoformat()}."
            )

        # Only expose fully closed candles to downstream indicators. Daily
        # candles use exchange-local calendar boundaries when Yahoo provides a
        # valid timezone, so DST transitions do not shift the close by an hour.
        source_meta = self._meta_from_payload(payload)
        exchange_timezone = source_meta.get("timezone") if isinstance(source_meta, dict) else None
        closed_mask = _completed_candle_mask(df.index, tf, now, exchange_timezone)
        df = df.loc[closed_mask].copy()

        if len(df) < 60:
            raise IndependentDataError(
                f"Insufficient completed candles returned for {tf}: got {len(df)}, need >= 60."
            )
        if len(df) > count:
            df = df.tail(count).copy()

        last_ts = df.index[-1]
        if not isinstance(last_ts, pd.Timestamp):
            raise IndependentDataError("Invalid candle timestamp index.")
        last_dt = last_ts.to_pydatetime()
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        age_seconds = (now - last_dt.astimezone(timezone.utc)).total_seconds()
        if age_seconds < -60:
            # Allow only a small clock-skew tolerance (<= 60 seconds).
            raise IndependentDataError(
                f"Future completed-candle timestamp detected for {tf}: {last_dt.astimezone(timezone.utc).isoformat()}."
            )
        if age_seconds < 0:
            age_seconds = 0.0
        max_age = int(self.settings.max_age_seconds.get(tf, DEFAULT_MAX_AGE_SECONDS.get(tf, 3600)))
        is_stale = age_seconds > max_age

        meta = source_meta
        # Observed market time from source metadata when present
        source_market_time = None
        rmt = meta.get("regularMarketTime")
        if isinstance(rmt, (int, float)):
            try:
                source_market_time = _iso(datetime.fromtimestamp(int(rmt), tz=timezone.utc))
            except Exception:
                source_market_time = None

        metadata: Dict[str, Any] = {
            "status": "OK",
            "source": self.settings.source_name,
            "source_symbol": sym,
            "display_symbol": self.settings.display_symbol,
            "timeframe": tf,
            "interval": mapped["interval"],
            "range": mapped["range"],
            "bars_requested": count,
            "bars_received": int(len(df)),
            "fetched_at": _iso(now),
            "last_candle_time": _iso(last_dt),
            "source_market_time": source_market_time,
            "age_seconds": round(age_seconds, 3),
            "max_age_seconds": max_age,
            "is_stale": bool(is_stale),
            "data_quality_status": "STALE" if is_stale else "FRESH",
            "is_live_source": False,  # public chart endpoint; never claim broker-live
            "price_type": "gold_futures_proxy",
            "source_meta": meta,
            "limitations": self.source_limitations(),
        }
        return {"df": df, "metadata": metadata}

    def get_latest_price(self, symbol: Optional[str] = None, timeframe: str = "H1") -> Dict[str, Any]:
        """Get latest observed price from the most recent candle (no fabrication)."""
        result = self.get_rates(symbol=symbol, timeframe=timeframe, bars=max(60, min(self.settings.bars, 120)))
        df = result["df"]
        meta = result["metadata"]
        last = df.iloc[-1]
        price = _safe_float(last.get("close"))
        if price is None:
            raise IndependentDataError("Latest close price unavailable from source.")
        return {
            "status": "OK",
            "source": self.settings.source_name,
            "symbol": meta.get("display_symbol", self.settings.display_symbol),
            "source_symbol": meta.get("source_symbol"),
            "timeframe": meta.get("timeframe"),
            "price": float(price),
            "price_time": meta.get("last_candle_time"),
            "fetched_at": meta.get("fetched_at"),
            "age_seconds": meta.get("age_seconds"),
            "max_age_seconds": meta.get("max_age_seconds"),
            "is_stale": meta.get("is_stale"),
            "is_live_source": False,
            "price_basis": "last_candle_close",
            "limitations": self.source_limitations(),
        }

    def get_rates_multi(self, symbol: Optional[str] = None, timeframes: Optional[Sequence[str]] = None, bars: Optional[int] = None) -> Dict[str, Any]:
        tfs = list(timeframes or self.settings.timeframes)
        if not tfs:
            raise IndependentDataError("At least one timeframe is required.")
        data: Dict[str, pd.DataFrame] = {}
        metadata: Dict[str, Dict[str, Any]] = {}
        errors: Dict[str, str] = {}
        for index, tf in enumerate(tfs):
            try:
                res = self.get_rates(symbol=symbol, timeframe=tf, bars=bars)
                data[tf.upper()] = res["df"]
                metadata[tf.upper()] = res["metadata"]
            except RateLimitDataError as exc:
                # A provider 429 applies to the endpoint, not just this interval.
                # Stop immediately instead of sending one more request per timeframe.
                errors[tf.upper()] = str(exc)
                for skipped_tf in tfs[index + 1:]:
                    errors[str(skipped_tf).upper()] = (
                        "Skipped because the provider rate-limited an earlier "
                        "timeframe request; wait before retrying."
                    )
                break
            except Exception as exc:
                errors[tf.upper()] = str(exc)
        return {
            "status": "OK" if data else "ERROR",
            "source": self.settings.source_name,
            "symbol": (symbol or self.settings.source_symbol),
            "display_symbol": self.settings.display_symbol,
            "timeframes_requested": [str(t).upper() for t in tfs],
            "timeframes_received": list(data.keys()),
            "data": data,
            "metadata": metadata,
            "errors": errors,
            "ok": bool(data),
            "limitations": self.source_limitations(),
        }

    def get_status(self) -> Dict[str, Any]:
        """Lightweight source status check (no fake 'connected' state)."""
        status: Dict[str, Any] = {
            "source": self.settings.source_name,
            "source_symbol": self.settings.source_symbol,
            "display_symbol": self.settings.display_symbol,
            "checked_at": _iso(_utc_now()),
            "ok": False,
            "limitations": self.source_limitations(),
        }
        try:
            # Minimal fetch to confirm endpoint responds and returns parseable candles.
            result = self.get_rates(timeframe="H1", bars=60)
            meta = result["metadata"]
            status.update({
                "ok": True,
                "last_candle_time": meta.get("last_candle_time"),
                "age_seconds": meta.get("age_seconds"),
                "is_stale": meta.get("is_stale"),
                "bars_received": meta.get("bars_received"),
            })
        except Exception as exc:
            status["error"] = str(exc)
        return status
