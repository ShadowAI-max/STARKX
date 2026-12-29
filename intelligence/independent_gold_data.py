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
