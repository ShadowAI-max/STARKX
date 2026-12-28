def main():
    import requests
    import pandas as pd
    from indicators import calculate_indicators

    url = "https://xaus.com/api/v1/chart?symbol=xau&range=2y&interval=1d"
    data = requests.get(url, timeout=20).json()

    df = pd.DataFrame(data["points"])
    df = df.rename(columns={"o":"open","h":"high","l":"low","c":"close","v":"volume"})

    result = calculate_indicators(df)

    print(result[["close","EMA_20","EMA_50","EMA_200","RSI_14","MACD","ATR_14"]].tail(3))
    print("\nSHADOW AI TECHNICAL ANALYSIS: SUCCESS")


if __name__ == "__main__":
    main()
