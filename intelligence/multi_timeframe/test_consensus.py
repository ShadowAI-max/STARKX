def main():
    from data_engine import fetch_all_timeframes
    from analyzer import analyze_timeframes
    from consensus import build_consensus

    reports = analyze_timeframes(fetch_all_timeframes())
    summary = build_consensus(reports)

    print("\n===== SHADOW AI MARKET CONSENSUS =====")
    for key, value in summary.items():
        print(f"{key.upper()}: {value}")
    print("======================================")


if __name__ == "__main__":
    main()
