"""
Runtime configuration for STARKX.

Values are read from environment variables when available.
No secrets are hardcoded. Missing MT5 credentials are handled gracefully.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value


def _env_int(name: str, default: int) -> int:
    value = _env(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    value = _env(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    value = _env(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


DEFAULT_TIMEFRAMES: List[str] = ["M15", "H1", "H4", "D1"]

# Independent (free-source) Gold Analyst defaults
DEFAULT_INDEPENDENT_TIMEFRAMES: List[str] = ["M15", "H1", "H4", "D1"]
DEFAULT_INDEPENDENT_SYMBOL = "GC=F"  # Yahoo Finance gold futures proxy
DEFAULT_INDEPENDENT_DISPLAY_SYMBOL = "XAUUSD"


@dataclass
class MT5Settings:
    # Connection / account (Exness MT5). All optional so the app can run without live credentials.
    login: Optional[int] = None
    password: Optional[str] = None
    server: Optional[str] = None
    path: Optional[str] = None  # path to terminal64.exe / terminal executable
    timeout_ms: int = 10000
    portable: bool = False

    # Market data
    symbol: str = "XAUUSD"
    timeframes: List[str] = field(default_factory=lambda: list(DEFAULT_TIMEFRAMES))
    bars: int = 300

    # Monitoring
    poll_seconds: int = 15
    max_retries: int = 3
    retry_backoff_seconds: float = 2.0

    # Data freshness validation (seconds). None/0 disables freshness enforcement.
    max_tick_age_seconds: Optional[int] = None
    max_candle_age_seconds: Optional[int] = None

    @classmethod
    def from_env(cls) -> "MT5Settings":
        login_raw = _env("MT5_LOGIN")
        login = int(login_raw) if login_raw and login_raw.strip().lstrip("-").isdigit() else None
        timeframes_raw = _env("MT5_TIMEFRAMES")
        timeframes = (
            [tf.strip().upper() for tf in timeframes_raw.split(",") if tf.strip()]
            if timeframes_raw
            else list(DEFAULT_TIMEFRAMES)
        )
        max_tick_age = _env("MT5_MAX_TICK_AGE_SECONDS")
        max_candle_age = _env("MT5_MAX_CANDLE_AGE_SECONDS")
        return cls(
            login=login,
            password=_env("MT5_PASSWORD"),
            server=_env("MT5_SERVER"),
            path=_env("MT5_PATH"),
            timeout_ms=_env_int("MT5_TIMEOUT_MS", 10000),
            portable=_env_bool("MT5_PORTABLE", False),
            symbol=_env("MT5_SYMBOL", "XAUUSD") or "XAUUSD",
            timeframes=timeframes,
            bars=max(50, _env_int("MT5_BARS", 300)),
            poll_seconds=max(2, _env_int("MT5_POLL_SECONDS", 15)),
            max_retries=max(0, _env_int("MT5_MAX_RETRIES", 3)),
            retry_backoff_seconds=max(0.0, _env_float("MT5_RETRY_BACKOFF_SECONDS", 2.0)),
            max_tick_age_seconds=(max(0, int(max_tick_age)) if max_tick_age and max_tick_age.strip().lstrip('-').isdigit() else None),
            max_candle_age_seconds=(max(0, int(max_candle_age)) if max_candle_age and max_candle_age.strip().lstrip('-').isdigit() else None),
        )

    def masked(self) -> Dict[str, object]:
        """Safe representation for logs/UI (no password leakage)."""
        return {
            "login": self.login,
            "password_set": bool(self.password),
            "server": self.server,
            "path": self.path,
            "timeout_ms": self.timeout_ms,
            "portable": self.portable,
            "symbol": self.symbol,
            "timeframes": list(self.timeframes),
            "bars": self.bars,
            "poll_seconds": self.poll_seconds,
            "max_retries": self.max_retries,
            "retry_backoff_seconds": self.retry_backoff_seconds,
            "max_tick_age_seconds": self.max_tick_age_seconds,
            "max_candle_age_seconds": self.max_candle_age_seconds,
        }


@dataclass
class IndependentGoldSettings:
    """Settings for independent free-source XAUUSD/Gold analysis (no MT5, no paid APIs)."""

    source_name: str = "yahoo_finance_chart"
    source_symbol: str = DEFAULT_INDEPENDENT_SYMBOL
    display_symbol: str = DEFAULT_INDEPENDENT_DISPLAY_SYMBOL
    timeframes: List[str] = field(default_factory=lambda: list(DEFAULT_INDEPENDENT_TIMEFRAMES))
    bars: int = 300
    timeout_seconds: int = 15
    max_retries: int = 2
    retry_backoff_seconds: float = 1.0
    poll_seconds: int = 30
    # freshness thresholds in seconds; stale data must be labeled, never hidden
    max_age_seconds: Dict[str, int] = field(default_factory=lambda: {
        "M15": 45 * 60,
        "H1": 3 * 60 * 60,
        "H4": 8 * 60 * 60,
        "D1": 36 * 60 * 60,
    })

    @classmethod
    def from_env(cls) -> "IndependentGoldSettings":
        timeframes_raw = _env("INDEPENDENT_GOLD_TIMEFRAMES")
        timeframes = (
            [tf.strip().upper() for tf in timeframes_raw.split(",") if tf.strip()]
            if timeframes_raw
            else list(DEFAULT_INDEPENDENT_TIMEFRAMES)
        )
        return cls(
            source_name=_env("INDEPENDENT_GOLD_SOURCE", "yahoo_finance_chart") or "yahoo_finance_chart",
            source_symbol=_env("INDEPENDENT_GOLD_SYMBOL", DEFAULT_INDEPENDENT_SYMBOL) or DEFAULT_INDEPENDENT_SYMBOL,
            display_symbol=_env("INDEPENDENT_GOLD_DISPLAY_SYMBOL", DEFAULT_INDEPENDENT_DISPLAY_SYMBOL) or DEFAULT_INDEPENDENT_DISPLAY_SYMBOL,
            timeframes=timeframes,
            bars=max(60, _env_int("INDEPENDENT_GOLD_BARS", 300)),
            timeout_seconds=max(5, _env_int("INDEPENDENT_GOLD_TIMEOUT_SECONDS", 15)),
            max_retries=max(0, _env_int("INDEPENDENT_GOLD_MAX_RETRIES", 2)),
            retry_backoff_seconds=max(0.0, _env_float("INDEPENDENT_GOLD_RETRY_BACKOFF_SECONDS", 1.0)),
            poll_seconds=max(5, _env_int("INDEPENDENT_GOLD_POLL_SECONDS", 30)),
        )

    def masked(self) -> Dict[str, object]:
        return {
            "source_name": self.source_name,
            "source_symbol": self.source_symbol,
            "display_symbol": self.display_symbol,
            "timeframes": list(self.timeframes),
            "bars": self.bars,
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
            "retry_backoff_seconds": self.retry_backoff_seconds,
            "poll_seconds": self.poll_seconds,
            "max_age_seconds": dict(self.max_age_seconds),
        }
