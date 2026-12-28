import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

# Ensure project root is importable
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def make_ohlcv_df(n=250, start_price=2000.0, seed=42, lowercase=True):
    """Create a deterministic synthetic OHLCV DataFrame."""
    rng = np.random.default_rng(seed)
    # random walk for close
    steps = rng.normal(0, 2, size=n)
    close = start_price + np.cumsum(steps)
    close = np.maximum(close, 1.0)  # keep positive
    open_ = close + rng.normal(0, 1, size=n)
    high = np.maximum(open_, close) + rng.uniform(0.1, 3.0, size=n)
    low = np.minimum(open_, close) - rng.uniform(0.1, 3.0, size=n)
    low = np.maximum(low, 0.1)
    volume = rng.integers(100, 1000, size=n).astype(float)

    if lowercase:
        df = pd.DataFrame({
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        })
    else:
        df = pd.DataFrame({
            "Open": open_,
            "High": high,
            "Low": low,
            "Close": close,
            "Volume": volume,
        })
    df.index = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return df


@pytest.fixture
def ohlcv_lower():
    return make_ohlcv_df(lowercase=True)


@pytest.fixture
def ohlcv_upper():
    return make_ohlcv_df(lowercase=False)


@pytest.fixture
def short_ohlcv_lower():
    return make_ohlcv_df(n=30, lowercase=True)


@pytest.fixture
def short_ohlcv_upper():
    return make_ohlcv_df(n=30, lowercase=False)
