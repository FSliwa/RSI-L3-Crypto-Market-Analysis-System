"""
ASE Fund Orchestrator - FAST MODE Configuration
================================================

This module provides fast-mode settings that skip slow/broken APIs
to ensure quick signal generation (< 60 seconds per symbol).

Enable by setting TITAN_FAST_MODE=true in .env
"""

# APIs to SKIP in fast mode (broken, slow, or paid-only)
SKIP_APIS_FAST_MODE = {
    # Twitter - 402 Payment Required
    "twitter": True,
    
    # CoinMetrics - 403 Forbidden (needs paid API)
    "coinmetrics": True,
    
    # Polygon - 401 Unauthorized (rate limited heavily)
    "polygon": True,
    
    # Glassnode - requires paid tier
    "glassnode": True,
    
    # CryptoQuant - requires paid tier  
    "cryptoquant": True,
    
    # Tardis - requires paid tier
    "tardis": True,
    
    # TradingView scraping - slow and unreliable
    "tradingview": True,
    
    # Blockchain scanner - slow, rate limited
    "blockchain_scanner": True,
}

# APIs to KEEP (working and essential)
ESSENTIAL_APIS = {
    # Binance - core market data (FREE)
    "binance": True,
    
    # Coinglass - derivatives data (FREE tier available)
    "coinglass": True,
    
    # Fear & Greed Index (FREE)
    "fear_greed": True,
    
    # DeFiLlama TVL (FREE)
    "defillama": True,
    
    # FRED Macro (FREE with API key)
    "fred": True,
    
    # Tavily Search (FREE tier)
    "tavily": True,
    
    # Dune Analytics (FREE tier)
    "dune": True,
}

# Timeouts for API calls (seconds)
API_TIMEOUTS = {
    "default": 5.0,        # Default timeout for any API
    "binance": 10.0,       # Binance is reliable, give more time
    "coinglass": 8.0,      # Coinglass can be slow
    "llm": 30.0,           # LLM calls need more time
    "council": 120.0,      # Council deliberation (increased from 60s)
}

# Maximum total time for data fetching phase
MAX_DATA_FETCH_TIME = 45.0  # seconds

# Minimum required data sources for valid analysis
MIN_REQUIRED_SOURCES = {
    "market_data": True,     # Price, OHLCV, volume
    "indicators": True,      # RSI, MACD, etc.
}


def should_skip_api(api_name: str, fast_mode: bool = True) -> bool:
    """Check if an API should be skipped based on mode"""
    if not fast_mode:
        return False
    return SKIP_APIS_FAST_MODE.get(api_name.lower(), False)


def get_timeout(api_name: str) -> float:
    """Get timeout for specific API"""
    return API_TIMEOUTS.get(api_name.lower(), API_TIMEOUTS["default"])
