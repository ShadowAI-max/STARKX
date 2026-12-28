import requests
import pandas as pd

API_URL = "https://xaus.com/api/v1/chart"

TIMEFRAMES = ["1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w"]

def fetch_timeframe(interval):
    response = requests.get(
        API_URL,
        params={"symbol": "xau", "range": "2y", "interval": interval},
        timeout=30
    )
    response.raise_for_status()

    points = response.json().get("points", [])
    if not points:
        raise ValueError(f"No candle data for {interval}")

    df = pd.DataFrame(points)
    df = df.rename(columns={
        "t": "timestamp",
        "o": "open",
        "h": "high",
        "l": "low",
        "c": "close",
        "v": "volume"
    })

    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="s", utc=True)
    df = df.sort_values("timestamp").drop_duplicates("timestamp")
    df = df.set_index("timestamp")

    return df

def fetch_all_timeframes():
    results = {}

    for interval in TIMEFRAMES:
        try:
            df = fetch_timeframe(interval)
            results[interval] = df
            print(f"{interval}: {len(df)} candles | latest: {df.index[-1]}")
        except Exception as error:
            print(f"{interval}: ERROR - {error}")

    return results

if __name__ == "__main__":
    print("===== SHADOW AI MULTI-TIMEFRAME DATA =====")
    data = fetch_all_timeframes()
    print(f"Successful timeframes: {len(data)}/{len(TIMEFRAMES)}")
