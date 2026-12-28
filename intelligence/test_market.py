def main():
    import requests
    import pandas as pd
    import sys
    sys.path.insert(0, "analysis")

    from indicators import calculate_indicators
    from market_analysis import analyze_market

    url = "https://xaus.com/api/v1/chart?symbol=xau&range=2y&interval=1d"
    data = requests.get(url, timeout=20).json()

    df = pd.DataFrame(data["points"])
    df = df.rename(columns={
        "o": "open", "h": "high",
        "l": "low", "c": "close", "v": "volume"
    })

    df = calculate_indicators(df)
    report = analyze_market(df)

    print("\n===== SHADOW AI MARKET INTELLIGENCE =====")
    for key, value in report.items():
        print(f"{key.upper()}: {value}")
    print("========================================")


if __name__ == "__main__":
    main()
