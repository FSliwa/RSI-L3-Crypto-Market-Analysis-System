"""
TITAN V4 - Fast Mode Orchestrator Wrapper
==========================================

Wraps slow API calls with timeouts and provides graceful degradation.
This ensures signal generation completes in < 60 seconds.
"""

import asyncio
import logging
from typing import Any, Dict, Callable, Coroutine
from functools import wraps

logger = logging.getLogger("FastModeWrapper")

# Default timeouts
DEFAULT_TIMEOUT = 5.0
LLM_TIMEOUT = 30.0


async def with_timeout(coro: Coroutine, timeout: float = DEFAULT_TIMEOUT, 
                       default: Any = None, name: str = "unknown") -> Any:
    """
    Execute coroutine with timeout, return default on timeout/error.
    
    Args:
        coro: Coroutine to execute
        timeout: Timeout in seconds
        default: Default value to return on timeout/error
        name: Name for logging
    """
    try:
        result = await asyncio.wait_for(coro, timeout=timeout)
        return result
    except asyncio.TimeoutError:
        logger.warning(f"⏱️ [FAST MODE] {name} timed out after {timeout}s - using default")
        return default
    except Exception as e:
        logger.debug(f"⚠️ [FAST MODE] {name} failed: {e} - using default")
        return default


async def fetch_with_fallback(
    primary_coro: Coroutine,
    fallback_value: Any,
    timeout: float = DEFAULT_TIMEOUT,
    name: str = "API"
) -> Any:
    """Fetch with timeout and fallback"""
    return await with_timeout(primary_coro, timeout, fallback_value, name)


class FastModeDataFetcher:
    """
    Fast mode data fetcher that skips slow APIs and uses timeouts.
    """
    
    # APIs to skip entirely (broken/paid-only)
    SKIP_APIS = {
        'twitter',      # 402 Payment Required
        'coinmetrics',  # 403 Forbidden
        'polygon',      # 401 Unauthorized (rate limited)
        'glassnode',    # Paid tier only
        'cryptoquant',  # Paid tier only
        'tardis',       # Paid tier only
        'tradingview',  # Slow scraping
        'blockchain_scanner',  # Slow, rate limited
    }
    
    # Timeouts per API
    TIMEOUTS = {
        'binance': 10.0,
        'coinglass': 8.0,
        'fear_greed': 5.0,
        'defillama': 5.0,
        'fred': 5.0,
        'tavily': 8.0,
        'dune': 5.0,
        'orderbook': 5.0,
        'llm': 30.0,
        'council': 180.0,  # 3 minutes for 36 agents
        'default': 5.0,
    }
    
    @classmethod
    def should_skip(cls, api_name: str) -> bool:
        """Check if API should be skipped"""
        return api_name.lower() in cls.SKIP_APIS
    
    @classmethod
    def get_timeout(cls, api_name: str) -> float:
        """Get timeout for API"""
        return cls.TIMEOUTS.get(api_name.lower(), cls.TIMEOUTS['default'])
    
    @classmethod
    async def safe_fetch(cls, coro: Coroutine, api_name: str, 
                         default: Any = None) -> Any:
        """
        Safely fetch data with appropriate timeout.
        Returns default if API should be skipped or times out.
        """
        if cls.should_skip(api_name):
            logger.debug(f"⏭️ [FAST MODE] Skipping {api_name}")
            return default
        
        timeout = cls.get_timeout(api_name)
        return await with_timeout(coro, timeout, default, api_name)


# Convenience functions
async def safe_fetch(coro: Coroutine, api_name: str, default: Any = None) -> Any:
    """Convenience wrapper for FastModeDataFetcher.safe_fetch"""
    return await FastModeDataFetcher.safe_fetch(coro, api_name, default)


def skip_if_slow(api_name: str):
    """Decorator to skip function if API is in skip list"""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            if FastModeDataFetcher.should_skip(api_name):
                logger.debug(f"⏭️ [FAST MODE] Skipping {func.__name__}")
                return None
            return await func(*args, **kwargs)
        return wrapper
    return decorator
