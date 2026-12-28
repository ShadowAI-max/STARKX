"""
Exness MT5 market-data client for STARKX.

This module handles connection, reconnection, and market data retrieval from
MetaTrader5. It is DATA-ONLY in this phase (no order placement).

Design notes:
- `MetaTrader5` is imported lazily/optionally so the rest of the system can run
  (and tests can mock the interface) even when the package/terminal is unavailable.
- No credentials are hardcoded. Use config.settings.MT5Settings / env vars.
- Never fabricate prices: all prices/candles come from MT5 responses.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
import importlib
import math
import re
import time

import numpy as np
import pandas as pd

from config.settings import MT5Settings


# Common MT5 timeframe names. Resolved against the mt5 module at runtime.
TIMEFRAME_NAMES: Dict[str, str] = {
    "M1": "TIMEFRAME_M1",
    "M5": "TIMEFRAME_M5",
    "M15": "TIMEFRAME_M15",
    "M30": "TIMEFRAME_M30",
    "H1": "TIMEFRAME_H1",
    "H4": "TIMEFRAME_H4",
    "D1": "TIMEFRAME_D1",
    "W1": "TIMEFRAME_W1",
    "MN1": "TIMEFRAME_MN1",
}

# Common Exness/broker symbol aliases. Used only for matching existing MT5 symbols.
SYMBOL_ALIASES: Dict[str, List[str]] = {
    "XAUUSD": [
        "XAUUSD", "GOLD", "XAUUSDm", "XAUUSD.", "XAUUSD.a", "XAUUSD.b",
        "XAUUSD.c", "XAUUSD.pro", "XAUUSD.raw", "XAUUSD.m", "XAUUSD_m",
        "XAUUSDc", "GOLDm",
    ],
    "EURUSD": ["EURUSD", "EURUSDm", "EURUSD.", "EURUSD.a", "EURUSDc"],
    "GBPUSD": ["GBPUSD", "GBPUSDm", "GBPUSD.", "GBPUSD.a", "GBPUSDc"],
    "USDJPY": ["USDJPY", "USDJPYm", "USDJPY.", "USDJPY.a", "USDJPYc"],
}

# Short base names without broker decorations, used for candidate generation.
SYMBOL_BASE_ALIASES: Dict[str, List[str]] = {
    "XAUUSD": ["XAUUSD", "GOLD"],
    "EURUSD": ["EURUSD"],
    "GBPUSD": ["GBPUSD"],
    "USDJPY": ["USDJPY"],
}

# Known Exness / broker account-type suffixes appended to a base instrument.
BROKER_SUFFIXES: Tuple[str, ...] = (
    "m", ".", ".a", ".b", ".c", ".m", ".pro", ".raw",
    "_m", "-m", "#", "mini", "micro",
)

# Less common broker prefixes, handled defensively when scanning symbol lists.
BROKER_PREFIXES: Tuple[str, ...] = ("m:", "m.", "m_", "mini:", "micro:")

# Maximum tolerated clock skew into the future (seconds) for ticks and candles.
MAX_FUTURE_SKEW_SECONDS: int = 300

# Conservative hints for frequently seen MetaTrader5 last_error() codes.
MT5_ERROR_CODE_HINTS: Dict[int, str] = {
    10004: "Exness authorization rejected: verify MT5_LOGIN, MT5_PASSWORD and MT5_SERVER.",
    10005: "MT5 error 10005: check terminal connectivity and account session.",
    10006: "MT5 IPC timeout: verify the terminal is responsive or increase MT5_TIMEOUT_MS.",
    10007: "MT5 error 10007: check connection parameters (MT5_LOGIN/MT5_SERVER/MT5_PATH).",
    10008: "MT5 error 10008: check terminal initialization state and IPC availability.",
}


def _compact_symbol(value: str) -> str:
    """Uppercase letters/digits only, for case/punctuation-insensitive comparison."""
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


_ALIAS_TO_CANONICAL: Dict[str, str] = {}
for _canonical, _names in SYMBOL_ALIASES.items():
    _ALIAS_TO_CANONICAL[_compact_symbol(_canonical)] = _canonical
    for _alias in _names:
        _ALIAS_TO_CANONICAL[_compact_symbol(_alias)] = _canonical


def _strip_broker_decoration(value: str) -> Optional[str]:
    """Remove one known broker prefix or suffix, preserving original casing."""
    text = str(value or "").strip()
    if not text:
        return None
    upper = text.upper()
    for prefix in BROKER_PREFIXES:
        p = prefix.upper()
        if upper.startswith(p) and len(text) > len(p):
            return text[len(p):]
    for suffix in sorted(BROKER_SUFFIXES, key=len, reverse=True):
        s = suffix.upper()
        if upper.endswith(s) and len(text) > len(s):
            return text[:-len(s)]
    return None


def _canonical_symbol_base(value: str) -> str:
    """Resolve a requested/broker symbol to its canonical instrument base.

    Examples: XAUUSDm / GOLD / XAUUSD.a / XAUUSDm.pro -> XAUUSD.
    Unknown instruments keep their compact uppercase form (no fabrication).
    """
    raw = str(value or "").strip()
    compact = _compact_symbol(raw)
    if not compact:
        return ""
    if compact in _ALIAS_TO_CANONICAL:
        return _ALIAS_TO_CANONICAL[compact]
    current = raw
    for _ in range(4):
        stripped = _strip_broker_decoration(current)
        if not stripped:
            break
        current = stripped
        key = _compact_symbol(current)
        if key in _ALIAS_TO_CANONICAL:
            return _ALIAS_TO_CANONICAL[key]
    return compact


@dataclass
class MT5ConnectionStatus:
    connected: bool
    terminal_info_available: bool = False
    account_info_available: bool = False
    server: Optional[str] = None
    login: Optional[int] = None
    symbol: Optional[str] = None
    last_error: Optional[str] = None
    authorized: bool = False
    init_ok: bool = False
    login_attempted: bool = False
    login_ok: Optional[bool] = None
    error_code: Optional[int] = None
    login_error: Optional[str] = None


class MT5Client:
    """Small adapter over the MetaTrader5 package."""

    def __init__(self, settings: Optional[MT5Settings] = None, mt5: Any = None):
        self.settings = settings or MT5Settings.from_env()
        self._mt5 = mt5  # injectable for tests
        self._connected = False

    # ---------- mt5 module / availability ----------
    def _load_mt5(self) -> Any:
        if self._mt5 is not None:
            return self._mt5
        spec = importlib.util.find_spec("MetaTrader5")
        if spec is None:
            raise RuntimeError(
                "MetaTrader5 package is not installed. Install it and run on a supported platform with MT5 terminal access."
            )
        self._mt5 = importlib.import_module("MetaTrader5")
        return self._mt5

    @property
    def mt5(self) -> Any:
        return self._load_mt5()

    def is_available(self) -> bool:
        try:
            self._load_mt5()
            return True
        except Exception:
            return False

    # ---------- connection ----------
    def connect(self) -> MT5ConnectionStatus:
        """Initialize and optionally login to MT5 terminal."""
        try:
            mt5 = self._load_mt5()
        except Exception as exc:
            self._connected = False
            return MT5ConnectionStatus(
                False,
                last_error=self._format_connection_error("MT5 import/load failed", exc),
                authorized=False,
                init_ok=False,
            )

        kwargs: Dict[str, Any] = {}
        if self.settings.path:
            kwargs["path"] = self.settings.path
        if self.settings.login is not None:
            kwargs["login"] = self.settings.login
        if self.settings.password:
            kwargs["password"] = self.settings.password
        if self.settings.server:
            kwargs["server"] = self.settings.server
        if self.settings.timeout_ms:
            kwargs["timeout"] = self.settings.timeout_ms
        if self.settings.portable:
            kwargs["portable"] = True

        login_attempted = False
        login_ok: Optional[bool] = None
        login_error: Optional[str] = None
        login_error_code: Optional[int] = None
        try:
            ok = mt5.initialize(**kwargs) if kwargs else mt5.initialize()
        except Exception as exc:
            self._connected = False
            code, _ = self._last_error_parts()
            return MT5ConnectionStatus(
                False,
                last_error=self._format_connection_error("MT5 initialize failed", exc),
                authorized=False,
                init_ok=False,
                login_attempted=login_attempted,
                login_ok=login_ok,
                error_code=code,
            )

        if not ok:
            code, msg = self._last_error_parts()
            err = msg or "initialize returned false"
            self._connected = False
            return MT5ConnectionStatus(
                False,
                last_error=self._format_connection_error("MT5 initialize returned false", err),
                authorized=False,
                init_ok=False,
                login_attempted=login_attempted,
                login_ok=login_ok,
                error_code=code,
            )

        # Some terminals initialize but are not logged in; attempt explicit login when creds provided.
        if self.settings.login is not None and self.settings.password and self.settings.server:
            login_attempted = True
            try:
                login_ok = bool(mt5.login(self.settings.login, password=self.settings.password, server=self.settings.server))
            except Exception as exc:
                login_ok = False
                login_error = str(exc)
            else:
                if not login_ok:
                    login_error_code, login_msg = self._last_error_parts()
                    login_error = login_msg or "login failed"
                    if login_error_code is not None:
                        login_error = f"{login_error_code}: {login_error}"
            # Do not hard-fail here; terminal may already be authorized. Status check below decides.

        self._connected = True
        status = self.get_connection_status()
        status.init_ok = True
        status.login_attempted = login_attempted
        status.login_ok = login_ok
        if login_attempted and login_error:
            status.login_error = self._format_connection_error("MT5 login failed", login_error)
        if login_attempted and login_ok is False and not status.authorized:
            detail = login_error or status.last_error or "login failed"
            status.last_error = self._format_connection_error("MT5 login/authorization failed", detail)
            status.error_code = login_error_code or status.error_code
        return status

    def ensure_connection(self) -> MT5ConnectionStatus:
        """Reconnect if needed."""
        status = self.get_connection_status()
        if status.connected:
            return status
        for attempt in range(self.settings.max_retries + 1):
            status = self.connect()
            if status.connected:
                return status
            if attempt < self.settings.max_retries:
                time.sleep(self.settings.retry_backoff_seconds * (attempt + 1))
        return status

    def shutdown(self) -> None:
        if self._mt5 is None:
            self._connected = False
            return
        try:
            self._mt5.shutdown()
        finally:
            self._connected = False

    def get_connection_status(self) -> MT5ConnectionStatus:
        if self._mt5 is None:
            return MT5ConnectionStatus(
                False,
                last_error=self._format_connection_error("MetaTrader5 not loaded", "MetaTrader5 package not installed"),
                authorized=False,
            )
        try:
            terminal = self._mt5.terminal_info()
        except Exception:
            terminal = None
        try:
            account = self._mt5.account_info()
        except Exception:
            account = None

        terminal_connected = terminal is not None
        # account_info is the clearest authorization signal; some terminals expose terminal_info even when not logged in.
        account_login = getattr(account, "login", None) if account else None
        authorized = bool(account is not None and account_login)
        connected = bool(terminal_connected and (authorized or self.settings.login is None))
        # If credentials were supplied but account is missing, report as not connected/authorized.
        if terminal_connected and self.settings.login is not None and not authorized:
            connected = False
        self._connected = bool(connected)
        code, detail = self._last_error_parts()
        last_error = None
        if not terminal_connected:
            last_error = self._format_connection_error("MT5 terminal not connected", detail)
        elif not connected:
            last_error = self._format_connection_error(
                "MT5 terminal initialized but account not authorized",
                detail or "account_info unavailable; check login/server/password",
            )
        return MT5ConnectionStatus(
            connected=bool(connected),
            terminal_info_available=terminal is not None,
            account_info_available=account is not None,
            server=getattr(account, "server", None) if account else self.settings.server,
            login=getattr(account, "login", None) if account else self.settings.login,
            symbol=self.settings.symbol,
            last_error=last_error,
            authorized=authorized,
            init_ok=bool(terminal_connected),
            error_code=code,
        )

    def _last_error_parts(self) -> Tuple[Optional[int], Optional[str]]:
        """Return (code, message) from mt5.last_error(), ignoring the success sentinel."""
        if self._mt5 is None:
            return None, "MetaTrader5 not loaded"
        try:
            err = self._mt5.last_error()
        except Exception as exc:
            return None, f"last_error unavailable: {exc}"
        if err is None:
            return None, None
        # mt5.last_error() typically returns (code, message)
        if isinstance(err, (tuple, list)):
            code = err[0] if len(err) >= 1 else None
            msg = err[1] if len(err) >= 2 else str(err)
            if code == 1 and str(msg).lower().startswith("success"):
                return None, None
            try:
                code = int(code) if code is not None else None
            except (TypeError, ValueError):
                code = None
            return code, str(msg) if msg is not None else None
        return None, str(err)

    def _last_error_message(self) -> Optional[str]:
        _, msg = self._last_error_parts()
        return msg

    def _format_connection_error(self, action: str, err: Any = None) -> str:
        code: Optional[int] = None
        if err is None:
            code, detail = self._last_error_parts()
            msg = detail or "unknown error"
        else:
            msg = str(err)
            match = re.match(r"\s*(\d{4,6}):", msg)
            code = int(match.group(1)) if match else None
        lower = f"{action} {msg}".lower()
        hints: List[str] = []

        def add_hint(hint: str) -> None:
            if hint not in hints:
                hints.append(hint)

        if "not installed" in lower or "metatrader5 package" in lower:
            add_hint("Install MetaTrader5 package and run on Windows with MT5 terminal access.")
        if "no ipc connection" in lower:
            add_hint("Open the target terminal (MT5_PATH) and confirm algo trading/API permissions.")
        if "ipc" in lower or "terminal" in lower or "not running" in lower:
            add_hint("Ensure the MT5 terminal is running and IPC/API access is enabled.")
        if "authoriz" in lower or "login" in lower or "password" in lower or "account_info" in lower:
            add_hint("Check MT5_LOGIN/MT5_PASSWORD/MT5_SERVER and Exness account authorization.")
        if "timeout" in lower:
            add_hint("Increase MT5_TIMEOUT_MS or verify terminal/network responsiveness.")
        if code in MT5_ERROR_CODE_HINTS:
            add_hint(MT5_ERROR_CODE_HINTS[code])
        hint_text = f" Hints: {' '.join(hints)}" if hints else ""
        return f"{action}: {msg}.{hint_text}"

    # ---------- symbol / market data ----------
    def _resolve_timeframe(self, timeframe: str) -> int:
        mt5 = self._load_mt5()
        name = str(timeframe).upper().strip()
        attr = TIMEFRAME_NAMES.get(name)
        if not attr:
            raise ValueError(f"Unsupported timeframe: {timeframe}. Supported: {sorted(TIMEFRAME_NAMES)}")
        value = getattr(mt5, attr, None)
        if value is None:
            raise ValueError(f"MetaTrader5 module has no attribute {attr}")
        return int(value)

    def _symbol_candidates(self, symbol: str) -> List[str]:
        """Build ordered candidate names for Exness/broker suffix variants."""
        raw = str(symbol or "").strip()
        if not raw:
            return []
        canonical = _canonical_symbol_base(raw)
        candidates: List[str] = []

        def add(name: str) -> None:
            name = str(name or "").strip()
            # MT5 symbol names are case-sensitive (e.g. XAUUSDm), so dedup exact strings.
            if name and name not in candidates:
                candidates.append(name)

        # Preserve explicit user-provided name first, then direct aliases.
        add(raw)
        if canonical:
            for alias in SYMBOL_ALIASES.get(canonical, []):
                add(alias)

        # Generate suffix/prefix variants from short base names only.
        bases: List[str] = []
        for base in ([raw] + SYMBOL_BASE_ALIASES.get(canonical, [])) if canonical else [raw]:
            if base not in bases:
                bases.append(base)
        for base in bases:
            add(base)
        for base in bases:
            upper_base = base.upper()
            for suffix in BROKER_SUFFIXES:
                add(base + suffix)
                if suffix.isalpha():
                    add(upper_base + suffix)
                    add(upper_base + suffix.upper())
                else:
                    add(upper_base + suffix)
            for prefix in BROKER_PREFIXES:
                add(prefix + base)
                add(prefix.upper() + upper_base)
        return candidates

    @staticmethod
    def _symbol_match_score(requested: str, name: str, visible: bool = True) -> Optional[tuple]:
        """Return a sortable score if `name` plausibly represents `requested`, else None.

        Rejects substring false positives like EURUSD -> EURUSDJPY; only canonical
        aliases, known suffixes or separator-delimited suffixes are accepted.
        """
        if not name:
            return None
        req_u = str(requested or "").strip().upper()
        name_u = str(name).strip().upper()
        vis_rank = 0 if visible else 1
        if name_u == req_u:
            return (0, vis_rank, 0, len(name), name)
        req_canon = _canonical_symbol_base(requested)
        name_canon = _canonical_symbol_base(name)
        if req_canon and req_canon == name_canon:
            return (1, vis_rank, max(0, len(name) - len(req_canon)), len(name), name)
        req_compact = _compact_symbol(requested)
        sep = re.match(r"^([A-Z0-9]+)([.\-_#!].+)$", name_u)
        if sep and req_compact and _compact_symbol(sep.group(1)) == req_compact:
            return (2, vis_rank, len(sep.group(2)), len(name), name)
        for suffix in sorted(BROKER_SUFFIXES, key=len, reverse=True):
            s = suffix.upper()
            if name_u.endswith(s) and name_u[:-len(s)] == req_u:
                return (2, vis_rank, len(s), len(name), name)
        return None

    def ensure_symbol(self, symbol: Optional[str] = None) -> str:
        mt5 = self._load_mt5()
        requested = symbol or self.settings.symbol

        def _activate(info: Any, name: str) -> str:
            if not getattr(info, "visible", True):
                try:
                    mt5.symbol_select(name, True)
                except Exception:
                    pass
            return getattr(info, "name", name) or name

        # 1) Try direct/known candidates (canonical + Exness suffix variants).
        for cand in self._symbol_candidates(requested):
            info = mt5.symbol_info(cand)
            if info is not None:
                return _activate(info, cand)

        # 2) Scan available symbols for suffix/prefix matches (Exness variants).
        all_symbols = mt5.symbols_get() or []
        names: List[str] = []
        scored: List[tuple] = []
        for entry in all_symbols:
            name = getattr(entry, "name", "")
            if not name:
                continue
            names.append(name)
            score = self._symbol_match_score(requested, name, bool(getattr(entry, "visible", True)))
            if score is not None:
                scored.append((score, name))
        if scored:
            scored.sort(key=lambda item: item[0])
            best = scored[0][1]
            info = mt5.symbol_info(best)
            if info is not None:
                return _activate(info, best)

        # No guess/fabrication: report what was requested and a few close names for diagnostics.
        sample = ", ".join(names[:10]) if names else "none"
        raise RuntimeError(
            f"Symbol not found in MT5 for request '{requested}' "
            f"(canonical base: {_canonical_symbol_base(requested) or 'unknown'}). "
            f"Tried candidates: {self._symbol_candidates(requested)[:8]}. "
            f"Available sample: {sample}"
        )

    @staticmethod
    def _parse_unix_timestamp(value: Any, label: str) -> Tuple[datetime, float]:
        """Convert MT5 Unix seconds/milliseconds to a UTC datetime and second value."""
        try:
            num = float(value)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"{label} has invalid timestamp: {value!r}") from exc
        if not math.isfinite(num):
            raise RuntimeError(f"{label} has non-finite timestamp: {value!r}")
        # MT5 can return seconds or milliseconds depending on build/field; normalize.
        if num > 10_000_000_000:
            num /= 1000.0
        if num <= 0:
            raise RuntimeError(f"{label} has non-positive timestamp: {value!r}")
        try:
            return datetime.fromtimestamp(num, tz=timezone.utc), num
        except (OverflowError, OSError, ValueError) as exc:
            raise RuntimeError(f"{label} has out-of-range timestamp: {value!r}") from exc

    def _validate_tick(self, tick: Any, symbol: str) -> Dict[str, Any]:
        label = f"MT5 tick for {symbol}"
        tick_time = getattr(tick, "time", None)
        if tick_time is None:
            # Some MT5 builds expose time_msc when time is absent.
            time_msc = getattr(tick, "time_msc", None)
            if time_msc is None:
                raise RuntimeError(f"{label} missing timestamp (time)")
            tick_time = float(time_msc) / 1000.0
        ts, tick_time_num = self._parse_unix_timestamp(tick_time, label)
        now = datetime.now(timezone.utc)
        age_seconds = (now - ts).total_seconds()
        # Guard against wildly future timestamps (clock skew)
        if age_seconds < -MAX_FUTURE_SKEW_SECONDS:
            raise RuntimeError(f"{label} timestamp is in the future: {ts.isoformat()}")
        max_age = self.settings.max_tick_age_seconds
        if max_age is not None and max_age > 0 and age_seconds > max_age:
            raise RuntimeError(
                f"{label} is stale: age {age_seconds:.1f}s exceeds max_tick_age_seconds={max_age}"
            )

        raw_prices = {name: getattr(tick, name, None) for name in ("bid", "ask", "last")}
        for name, raw in raw_prices.items():
            if raw is not None:
                try:
                    finite = math.isfinite(float(raw))
                except (TypeError, ValueError):
                    finite = False
                if not finite:
                    raise RuntimeError(f"{label} has invalid {name}: {raw}")

        bid = _safe_float(raw_prices["bid"])
        ask = _safe_float(raw_prices["ask"])
        last = _safe_float(raw_prices["last"])
        if bid is None and ask is None and last is None:
            raise RuntimeError(f"{label} missing price fields (bid/ask/last)")
        for name, value in (("bid", bid), ("ask", ask), ("last", last)):
            if value is not None and value <= 0:
                raise RuntimeError(f"{label} has invalid {name}: {value}")
        if bid is not None and ask is not None and ask < bid:
            raise RuntimeError(f"{label} has ask < bid ({ask} < {bid})")

        return {
            "symbol": symbol,
            "time": ts.isoformat(),
            "timestamp": int(tick_time_num),
            "age_seconds": round(max(0.0, age_seconds), 3),
            "bid": bid,
            "ask": ask,
            "last": last,
            "volume": _safe_float(getattr(tick, "volume", None)),
            "spread": (ask - bid) if (ask is not None and bid is not None) else None,
            "source": "mt5",
        }

    def get_tick(self, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Get latest tick. Returns actual MT5 tick data (no fabrication)."""
        self._require_connected()
        mt5 = self._load_mt5()
        sym = self.ensure_symbol(symbol)
        tick = mt5.symbol_info_tick(sym)
        if tick is None:
            raise RuntimeError(self._format_connection_error(
                f"No tick data returned for {sym}",
                self._last_error_message() or "symbol may be inactive or market closed",
            ))
        return self._validate_tick(tick, sym)

    def get_rates(self, symbol: Optional[str] = None, timeframe: str = "H1", bars: Optional[int] = None) -> pd.DataFrame:
        """Fetch OHLCV candle data from MT5 and return normalized DataFrame."""
        self._require_connected()
        mt5 = self._load_mt5()
        sym = self.ensure_symbol(symbol)
        tf = self._resolve_timeframe(timeframe)
        count = int(bars or self.settings.bars)
        if count <= 0:
            raise ValueError("bars must be > 0")

        rates = mt5.copy_rates_from_pos(sym, tf, 0, count)
        if rates is None:
            raise RuntimeError(self._format_connection_error(
                f"No candle data returned for {sym} {timeframe}",
                self._last_error_message() or "history unavailable for this symbol/timeframe",
            ))
        if len(rates) == 0:
            raise RuntimeError(f"Empty candle data returned for {sym} {timeframe}")

        df = pd.DataFrame(list(rates))
        # MT5 columns: time, open, high, low, close, tick_volume, spread, real_volume
        rename = {
            "time": "time",
            "open": "open",
            "high": "high",
            "low": "low",
            "close": "close",
            "tick_volume": "volume",
            "real_volume": "real_volume",
            "spread": "spread",
        }
        df = df.rename(columns={k: v for k, v in rename.items() if k in df.columns})
        if "time" not in df.columns:
            raise RuntimeError("MT5 rates missing time column")

        df["time"] = self._parse_rate_times(df["time"])
        if "volume" not in df.columns and "real_volume" in df.columns:
            df["volume"] = df["real_volume"]
        if "volume" not in df.columns:
            df["volume"] = 0.0

        for col in ["open", "high", "low", "close", "volume"]:
            if col not in df.columns:
                raise RuntimeError(f"MT5 rates missing required column: {col}")
            df[col] = pd.to_numeric(df[col], errors="coerce")

        df = df.dropna(subset=["time", "open", "high", "low", "close"])
        if len(df) == 0:
            raise RuntimeError(f"No valid candle rows returned for {sym} {timeframe}")
        df["volume"] = df["volume"].fillna(0.0)
        df = df.sort_values("time").drop_duplicates(subset=["time"]).set_index("time")
        # keep standard columns
        keep = [c for c in ["open", "high", "low", "close", "volume", "spread", "real_volume"] if c in df.columns]
        df = df[keep]

        ohlc = df[["open", "high", "low", "close"]]
        if not np.isfinite(ohlc.to_numpy(dtype=float)).all() or not (ohlc > 0).all().all():
            raise RuntimeError(f"MT5 rates for {sym} {timeframe} contain non-positive or non-finite prices")
        ohlc_ok = (
            (df["high"] >= df["low"])
            & (df["high"] >= df[["open", "close"]].max(axis=1) - 1e-9)
            & (df["low"] <= df[["open", "close"]].min(axis=1) + 1e-9)
        ).all()
        if not ohlc_ok:
            raise RuntimeError(f"MT5 rates for {sym} {timeframe} contain invalid OHLC values")

        # Optional candle freshness validation (actual data only; no fabrication)
        self._validate_candle_freshness(df, sym, timeframe)
        return df

    @staticmethod
    def _parse_rate_times(series: pd.Series) -> pd.Series:
        """Parse MT5 candle times (seconds or milliseconds; also tolerates ISO strings)."""
        numeric = pd.to_numeric(series, errors="coerce")
        if len(series) > 0 and numeric.notna().sum() == series.notna().sum():
            if len(numeric) > 0 and float(numeric.max()) > 10_000_000_000:
                numeric = numeric / 1000.0
            return pd.to_datetime(numeric, unit="s", utc=True, errors="coerce")
        return pd.to_datetime(series, utc=True, errors="coerce")

    def _validate_candle_freshness(self, df: pd.DataFrame, sym: str, timeframe: str) -> None:
        """Validate the newest candle timestamp (future skew + optional max age)."""
        if len(df) == 0:
            return
        last_ts = df.index[-1]
        if not isinstance(last_ts, pd.Timestamp) or pd.isna(last_ts):
            raise RuntimeError(f"MT5 rates for {sym} {timeframe} have invalid index timestamp")
        if last_ts.tzinfo is None:
            last_ts = last_ts.tz_localize("UTC")
        else:
            last_ts = last_ts.tz_convert("UTC")
        now = pd.Timestamp(datetime.now(timezone.utc))
        age_seconds = (now - last_ts).total_seconds()
        if age_seconds < -MAX_FUTURE_SKEW_SECONDS:
            raise RuntimeError(
                f"MT5 rates for {sym} {timeframe} have future last candle timestamp: {last_ts.isoformat()}"
            )
        max_age = self.settings.max_candle_age_seconds
        if max_age is not None and max_age > 0 and age_seconds > max_age:
            raise RuntimeError(
                f"MT5 rates for {sym} {timeframe} are stale: last candle age {age_seconds:.1f}s exceeds max_candle_age_seconds={max_age}"
            )

    def get_rates_multi(
        self,
        symbol: Optional[str] = None,
        timeframes: Optional[Sequence[str]] = None,
        bars: Optional[int] = None,
    ) -> Dict[str, pd.DataFrame]:
        """Fetch candles for multiple timeframes. Partial failures are returned per timeframe."""
        sym = symbol or self.settings.symbol
        tfs = list(timeframes or self.settings.timeframes)
        result: Dict[str, pd.DataFrame] = {}
        errors: Dict[str, str] = {}
        for tf in tfs:
            try:
                result[tf] = self.get_rates(symbol=sym, timeframe=tf, bars=bars)
            except Exception as exc:
                errors[tf] = str(exc)
        # Attach errors as attribute-like metadata via a plain dict wrapper pattern is awkward;
        # callers can use get_rates_multi_safe for structured response.
        if not result and errors:
            # Raise a combined error when everything failed.
            msg = "; ".join(f"{k}: {v}" for k, v in errors.items())
            raise RuntimeError(f"Failed to fetch any timeframe data for {sym}: {msg}")
        self._last_multi_errors = errors
        return result

    def get_rates_multi_safe(
        self,
        symbol: Optional[str] = None,
        timeframes: Optional[Sequence[str]] = None,
        bars: Optional[int] = None,
    ) -> Dict[str, Any]:
        sym = symbol or self.settings.symbol
        tfs = list(timeframes or self.settings.timeframes)
        data: Dict[str, pd.DataFrame] = {}
        errors: Dict[str, str] = {}
        for tf in tfs:
            try:
                data[tf] = self.get_rates(symbol=sym, timeframe=tf, bars=bars)
            except Exception as exc:
                errors[tf] = str(exc)
        return {
            "symbol": sym,
            "timeframes": tfs,
            "data": data,
            "errors": errors,
            "ok": len(data) > 0,
        }

    def _require_connected(self) -> None:
        status = self.get_connection_status()
        if not status.connected:
            raise RuntimeError(f"MT5 not connected: {status.last_error or 'unknown error'}")


def _safe_float(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        result = float(value)
        if not math.isfinite(result):
            return None
        return result
    except (TypeError, ValueError):
        return None
