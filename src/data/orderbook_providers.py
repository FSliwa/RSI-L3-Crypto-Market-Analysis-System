#!/usr/bin/env python3
"""
Orderbook Data Providers Integration
Integrates Tardis.dev (Crypto L2) and Polygon.io (NYSE L1) into TITAN/Council

This module provides real L2/L1 orderbook data for:
- Whale order detection
- Spoofing detection
- Bid/Ask imbalance analysis
- Order book pressure signals
- Liquidation cascade prediction
"""

import os
import asyncio
import aiohttp
import logging
from datetime import datetime
from typing import Dict, Any, Optional, List
from dataclasses import dataclass

logger = logging.getLogger("TitanOrderbook")

# ============================================================================
# CONFIGURATION
# ============================================================================

@dataclass
class TardisConfig:
    """Tardis.dev API configuration"""
    api_key: str
    base_url: str = "https://api.tardis.dev/v1"
    rate_limit: int = 10  # requests per second
    timeout: int = 60
    
    @classmethod
    def from_env(cls) -> "TardisConfig":
        api_key = os.getenv(
            "TARDIS_API_KEY", 
            "TD.crlhp8EFSOGonUOJ.6mMxeWIFYQtvGJj.2PFO-VHWKbk-cm2.nDpVPcpljk4fkLW.Oxd2kRjOMzi0Yts.hTVZ"
        )
        return cls(api_key=api_key)


@dataclass
class PolygonConfig:
    """Polygon.io API configuration"""
    api_key: str
    base_url: str = "https://api.polygon.io"
    rate_limit: int = 5  # requests per second (free tier)
    timeout: int = 30
    
    @classmethod
    def from_env(cls) -> "PolygonConfig":
        api_key = os.getenv("POLYGON_API_KEY", "LriiNqr8OdMj02juBFTPQitQ60y2_MAT")
        return cls(api_key=api_key)


# ============================================================================
# RATE LIMITER
# ============================================================================

class RateLimiter:
    """Token bucket rate limiter for API calls"""
    
    def __init__(self, rate: float, per: float = 1.0):
        self.rate = rate
        self.per = per
        self.tokens = rate
        self.last_update = asyncio.get_event_loop().time() if asyncio.get_event_loop().is_running() else 0
        self._lock = asyncio.Lock()
    
    async def acquire(self):
        async with self._lock:
            try:
                now = asyncio.get_event_loop().time()
            except RuntimeError:
                now = 0
            elapsed = now - self.last_update
            self.tokens = min(self.rate, self.tokens + elapsed * (self.rate / self.per))
            self.last_update = now
            
            if self.tokens < 1:
                wait_time = (1 - self.tokens) * (self.per / self.rate)
                await asyncio.sleep(wait_time)
                self.tokens = 0
            else:
                self.tokens -= 1


# ============================================================================
# DATA STRUCTURES
# ============================================================================

@dataclass
class L2OrderbookData:
    """L2 Orderbook analysis result"""
    symbol: str
    timestamp: datetime
    mid_price: float
    spread: float
    spread_pct: float
    imbalance: float  # -1 to 1 (negative = bearish, positive = bullish)
    depth_bid: float
    depth_ask: float
    pressure: float  # directional pressure
    weighted_mid: float
    top_bid: float
    top_ask: float
    whale_orders: List[Dict]  # Large orders detected
    spoofing_score: float  # 0-1 probability of spoofing
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'symbol': self.symbol,
            'timestamp': self.timestamp.isoformat(),
            'mid_price': self.mid_price,
            'spread': self.spread,
            'spread_pct': self.spread_pct,
            'imbalance': self.imbalance,
            'depth_bid': self.depth_bid,
            'depth_ask': self.depth_ask,
            'pressure': self.pressure,
            'weighted_mid': self.weighted_mid,
            'top_bid': self.top_bid,
            'top_ask': self.top_ask,
            'whale_orders': self.whale_orders,
            'spoofing_score': self.spoofing_score,
        }
    
    def get_summary(self) -> str:
        """Generate human-readable summary for Council agents"""
        direction = "🟢 BULLISH" if self.imbalance > 0.1 else "🔴 BEARISH" if self.imbalance < -0.1 else "⚪ NEUTRAL"
        whale_alert = f"🐋 {len(self.whale_orders)} WHALE ORDERS DETECTED!" if self.whale_orders else ""
        spoof_alert = f"⚠️ SPOOFING RISK: {self.spoofing_score*100:.0f}%" if self.spoofing_score > 0.3 else ""
        
        return f"""
📊 L2 ORDERBOOK ANALYSIS ({self.symbol})
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
💰 Mid Price: ${self.mid_price:,.2f}
📏 Spread: {self.spread_pct:.4f}%
⚖️ Imbalance: {self.imbalance:+.2f} {direction}
📈 Bid Depth: ${self.depth_bid:,.0f}
📉 Ask Depth: ${self.depth_ask:,.0f}
🎯 Pressure: {self.pressure:+.2f}
{whale_alert}
{spoof_alert}
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""


@dataclass  
class L1QuoteData:
    """L1 Quote data for stocks"""
    ticker: str
    timestamp: datetime
    bid_price: float
    ask_price: float
    bid_size: int
    ask_size: int
    spread: float
    spread_pct: float
    imbalance: float
    mid_price: float
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'ticker': self.ticker,
            'timestamp': self.timestamp.isoformat(),
            'bid_price': self.bid_price,
            'ask_price': self.ask_price,
            'bid_size': self.bid_size,
            'ask_size': self.ask_size,
            'spread': self.spread,
            'spread_pct': self.spread_pct,
            'imbalance': self.imbalance,
            'mid_price': self.mid_price,
        }
    
    def get_summary(self) -> str:
        """Generate human-readable summary"""
        direction = "🟢 BID" if self.imbalance > 0.1 else "🔴 ASK" if self.imbalance < -0.1 else "⚪ BALANCED"
        
        return f"""
📊 L1 QUOTE ({self.ticker})
━━━━━━━━━━━━━━━━━━━━━━━━
💰 Mid: ${self.mid_price:.2f}
📏 Spread: {self.spread_pct:.4f}%
⚖️ Imbalance: {self.imbalance:+.2f} {direction}
📈 Bid: ${self.bid_price:.2f} x {self.bid_size:,}
📉 Ask: ${self.ask_price:.2f} x {self.ask_size:,}
━━━━━━━━━━━━━━━━━━━━━━━━
"""


# ============================================================================
# TARDIS L2 PROVIDER (CRYPTO)
# ============================================================================

class TardisL2Provider:
    """
    Provides L2 orderbook data from Tardis.dev for crypto markets.
    
    Features:
    - Full L2 depth analysis
    - Whale order detection
    - Spoofing detection
    - Imbalance signals
    """
    
    # Supported exchanges and their symbol mapping
    EXCHANGE_MAPPING = {
        "binance": {"BTC/USDT": "btcusdt", "ETH/USDT": "ethusdt", "SOL/USDT": "solusdt"},
        "binance-futures": {"BTC/USDT": "btcusdt", "ETH/USDT": "ethusdt"},
        "bybit": {"BTC/USDT": "BTCUSDT", "ETH/USDT": "ETHUSDT"},
    }
    
    # Whale order thresholds (in USD)
    WHALE_THRESHOLD = {
        "BTC/USDT": 500_000,
        "ETH/USDT": 250_000,
        "SOL/USDT": 100_000,
        "default": 100_000
    }
    
    def __init__(self, config: Optional[TardisConfig] = None):
        self.config = config or TardisConfig.from_env()
        self.rate_limiter = RateLimiter(self.config.rate_limit)
        self.session: Optional[aiohttp.ClientSession] = None
        self._initialized = False
        
        logger.info("TardisL2Provider initialized")
    
    async def initialize(self):
        """Initialize the HTTP session"""
        if not self._initialized:
            headers = {"Authorization": f"Bearer {self.config.api_key}"}
            self.session = aiohttp.ClientSession(
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=self.config.timeout)
            )
            self._initialized = True
    
    async def close(self):
        """Close the HTTP session"""
        if self.session:
            await self.session.close()
            self._initialized = False
    
    async def _request(self, url: str, params: Dict = None) -> Dict:
        """Make rate-limited HTTP request"""
        await self.initialize()
        await self.rate_limiter.acquire()
        
        try:
            async with self.session.get(url, params=params) as resp:
                if resp.status == 200:
                    # Handle gzipped responses
                    if resp.headers.get('Content-Encoding') == 'gzip':
                        import gzip
                        data = await resp.read()
                        return gzip.decompress(data).decode()
                    return await resp.json()
                elif resp.status == 429:
                    logger.warning("Tardis rate limit hit, waiting 60s...")
                    await asyncio.sleep(60)
                    return await self._request(url, params)
                else:
                    logger.error(f"Tardis API error: {resp.status}")
                    return {}
        except Exception as e:
            logger.error(f"Tardis request failed: {e}")
            return {}
    
    def _detect_whale_orders(self, bids: List, asks: List, symbol: str) -> List[Dict]:
        """Detect large whale orders in the orderbook"""
        threshold = self.WHALE_THRESHOLD.get(symbol, self.WHALE_THRESHOLD["default"])
        whales = []
        
        for price, size in bids[:50]:  # Check top 50 levels
            value = price * size
            if value >= threshold:
                whales.append({
                    'side': 'bid',
                    'price': price,
                    'size': size,
                    'value_usd': value
                })
        
        for price, size in asks[:50]:
            value = price * size
            if value >= threshold:
                whales.append({
                    'side': 'ask',
                    'price': price,
                    'size': size,
                    'value_usd': value
                })
        
        return sorted(whales, key=lambda x: x['value_usd'], reverse=True)
    
    def _calculate_spoofing_score(self, bids: List, asks: List) -> float:
        """
        Calculate probability of spoofing based on orderbook patterns.
        
        Spoofing indicators:
        - Large orders far from mid price
        - Asymmetric depth distribution
        - Orders that appear/disappear rapidly (need historical data)
        """
        if not bids or not asks:
            return 0.0
        
        mid_price = (bids[0][0] + asks[0][0]) / 2
        
        # Check for large orders far from mid (potential spoof)
        spoof_score = 0.0
        
        # Large bid walls far from mid
        for i, (price, size) in enumerate(bids[10:30]):  # Levels 10-30
            distance_pct = (mid_price - price) / mid_price
            value = price * size
            if value > 200_000 and distance_pct > 0.01:  # >1% away, >$200k
                spoof_score += 0.1
        
        # Large ask walls far from mid
        for i, (price, size) in enumerate(asks[10:30]):
            distance_pct = (price - mid_price) / mid_price
            value = price * size
            if value > 200_000 and distance_pct > 0.01:
                spoof_score += 0.1
        
        return min(spoof_score, 1.0)
    
    async def fetch_orderbook(self, symbol: str, exchange: str = "binance") -> Optional[L2OrderbookData]:
        """
        Fetch L2 orderbook data for a crypto symbol.
        
        Args:
            symbol: Trading pair (e.g., "BTC/USDT")
            exchange: Exchange name (binance, bybit, etc.)
        
        Returns:
            L2OrderbookData with full analysis
        """
        # For real-time, we'll use ccxt as Tardis is mainly historical
        # This is a wrapper that can be enhanced with Tardis historical data
        
        try:
            import ccxt.async_support as ccxt
            
            exchange_map = {
                "binance": ccxt.binance(),
                "bybit": ccxt.bybit(),
                "kraken": ccxt.kraken(),
            }
            
            ex = exchange_map.get(exchange.lower(), ccxt.binance())
            
            try:
                orderbook = await ex.fetch_order_book(symbol, limit=50)
                
                bids = [(float(b[0]), float(b[1])) for b in orderbook.get('bids', [])]
                asks = [(float(a[0]), float(a[1])) for a in orderbook.get('asks', [])]
                
                if not bids or not asks:
                    return None
                
                # Calculate metrics
                best_bid = bids[0][0]
                best_ask = asks[0][0]
                mid_price = (best_bid + best_ask) / 2
                spread = best_ask - best_bid
                spread_pct = (spread / mid_price) * 100
                
                # Depth at top 10 levels (in quote currency)
                depth_bid = sum(p * s for p, s in bids[:10])
                depth_ask = sum(p * s for p, s in asks[:10])
                
                # Imbalance (-1 to 1)
                total_depth = depth_bid + depth_ask
                imbalance = (depth_bid - depth_ask) / total_depth if total_depth > 0 else 0
                
                # Pressure
                pressure = imbalance  # Can be enhanced with trade flow
                
                # Weighted mid
                bid_weight = bids[0][1]
                ask_weight = asks[0][1]
                total_weight = bid_weight + ask_weight
                weighted_mid = (best_bid * ask_weight + best_ask * bid_weight) / total_weight if total_weight > 0 else mid_price
                
                # Whale detection
                whale_orders = self._detect_whale_orders(bids, asks, symbol)
                
                # Spoofing detection
                spoofing_score = self._calculate_spoofing_score(bids, asks)
                
                return L2OrderbookData(
                    symbol=symbol,
                    timestamp=datetime.utcnow(),
                    mid_price=mid_price,
                    spread=spread,
                    spread_pct=spread_pct,
                    imbalance=imbalance,
                    depth_bid=depth_bid,
                    depth_ask=depth_ask,
                    pressure=pressure,
                    weighted_mid=weighted_mid,
                    top_bid=best_bid,
                    top_ask=best_ask,
                    whale_orders=whale_orders,
                    spoofing_score=spoofing_score
                )
            finally:
                await ex.close()
                
        except Exception as e:
            logger.error(f"Failed to fetch orderbook for {symbol}: {e}")
            return None
    
    async def get_historical_snapshots(
        self,
        symbol: str,
        exchange: str,
        start_date: datetime,
        end_date: datetime,
    ) -> List[Dict]:
        """
        Fetch historical L2 snapshots from Tardis.
        Useful for backtesting and pattern detection.
        """
        # Map symbol to Tardis format
        tardis_symbol = self.EXCHANGE_MAPPING.get(exchange, {}).get(symbol, symbol.replace("/", "").lower())
        
        url = f"{self.config.base_url}/data-feeds/{exchange}"
        params = {
            "from": start_date.strftime("%Y-%m-%d"),
            "to": end_date.strftime("%Y-%m-%d"),
            "filters": f"[{{\"channel\":\"book_snapshot_25_100ms\",\"symbols\":[\"{tardis_symbol}\"]}}]"
        }
        
        data = await self._request(url, params)
        return data if isinstance(data, list) else []


# ============================================================================
# POLYGON L1 PROVIDER (STOCKS)
# ============================================================================

class PolygonL1Provider:
    """
    Provides L1 quote data from Polygon.io for NYSE/NASDAQ stocks.
    
    Features:
    - Real-time NBBO quotes
    - Spread analysis
    - Stock-crypto correlation signals
    """
    
    # Top stocks for correlation analysis
    TOP_TICKERS = [
        "AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "META", "TSLA",
        "JPM", "V", "MA", "BAC", "GS",  # Financials (crypto correlated)
        "COIN", "MSTR", "RIOT", "MARA",  # Crypto-related stocks
        "SPY", "QQQ", "DIA",  # ETFs
    ]
    
    def __init__(self, config: Optional[PolygonConfig] = None):
        self.config = config or PolygonConfig.from_env()
        self.rate_limiter = RateLimiter(self.config.rate_limit)
        self.session: Optional[aiohttp.ClientSession] = None
        self._initialized = False
        
        logger.info("PolygonL1Provider initialized")
    
    async def initialize(self):
        """Initialize the HTTP session"""
        if not self._initialized:
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.config.timeout)
            )
            self._initialized = True
    
    async def close(self):
        """Close the HTTP session"""
        if self.session:
            await self.session.close()
            self._initialized = False
    
    async def _request(self, endpoint: str, params: Dict = None) -> Dict:
        """Make rate-limited request to Polygon API"""
        await self.initialize()
        await self.rate_limiter.acquire()
        
        url = f"{self.config.base_url}{endpoint}"
        params = params or {}
        params["apiKey"] = self.config.api_key
        
        try:
            async with self.session.get(url, params=params) as resp:
                if resp.status == 200:
                    return await resp.json()
                elif resp.status == 429:
                    logger.warning("Polygon rate limit hit, waiting...")
                    await asyncio.sleep(60)
                    return await self._request(endpoint, params)
                else:
                    logger.error(f"Polygon API error: {resp.status}")
                    return {}
        except Exception as e:
            logger.error(f"Polygon request failed: {e}")
            return {}
    
    async def fetch_quote(self, ticker: str) -> Optional[L1QuoteData]:
        """
        Fetch L1 NBBO quote for a stock ticker.
        
        Args:
            ticker: Stock ticker (e.g., "AAPL")
        
        Returns:
            L1QuoteData with quote analysis
        """
        data = await self._request(f"/v2/last/nbbo/{ticker}")
        
        if data.get("status") == "OK" and data.get("results"):
            r = data["results"]
            
            bid_price = r.get("p", 0)
            ask_price = r.get("P", 0)
            bid_size = r.get("s", 0)
            ask_size = r.get("S", 0)
            
            if bid_price == 0 or ask_price == 0:
                return None
            
            mid_price = (bid_price + ask_price) / 2
            spread = ask_price - bid_price
            spread_pct = (spread / mid_price) * 100 if mid_price > 0 else 0
            
            total_size = bid_size + ask_size
            imbalance = (bid_size - ask_size) / total_size if total_size > 0 else 0
            
            return L1QuoteData(
                ticker=ticker,
                timestamp=datetime.fromtimestamp(r.get("t", 0) / 1e9) if r.get("t") else datetime.utcnow(),
                bid_price=bid_price,
                ask_price=ask_price,
                bid_size=bid_size,
                ask_size=ask_size,
                spread=spread,
                spread_pct=spread_pct,
                imbalance=imbalance,
                mid_price=mid_price
            )
        
        return None
    
    async def fetch_multiple_quotes(self, tickers: List[str] = None) -> Dict[str, L1QuoteData]:
        """Fetch quotes for multiple tickers"""
        tickers = tickers or self.TOP_TICKERS
        
        tasks = [self.fetch_quote(ticker) for ticker in tickers]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        quotes = {}
        for ticker, result in zip(tickers, results):
            if isinstance(result, L1QuoteData):
                quotes[ticker] = result
        
        logger.info(f"Fetched {len(quotes)}/{len(tickers)} L1 quotes")
        return quotes
    
    async def get_crypto_stock_correlation(self) -> Dict[str, Any]:
        """
        Get crypto-related stock quotes for correlation analysis.
        Useful for detecting institutional sentiment.
        """
        crypto_stocks = ["COIN", "MSTR", "RIOT", "MARA"]
        quotes = await self.fetch_multiple_quotes(crypto_stocks)
        
        # Calculate aggregate sentiment
        if not quotes:
            return {"sentiment": "unknown", "stocks": {}}
        
        total_imbalance = sum(q.imbalance for q in quotes.values())
        avg_imbalance = total_imbalance / len(quotes)
        
        sentiment = "bullish" if avg_imbalance > 0.1 else "bearish" if avg_imbalance < -0.1 else "neutral"
        
        return {
            "sentiment": sentiment,
            "avg_imbalance": avg_imbalance,
            "stocks": {t: q.to_dict() for t, q in quotes.items()}
        }


# ============================================================================
# UNIFIED ORDERBOOK INTERFACE
# ============================================================================

class OrderbookProvider:
    """
    Unified interface for orderbook data from multiple sources.
    Use this class in TITAN/Council for orderbook analysis.
    """
    
    def __init__(self):
        self.tardis = TardisL2Provider()
        self.polygon = PolygonL1Provider()
        logger.info("OrderbookProvider initialized with Tardis + Polygon")
    
    async def close(self):
        """Close all connections"""
        await self.tardis.close()
        await self.polygon.close()
    
    async def get_crypto_orderbook(self, symbol: str, exchange: str = "binance") -> Optional[L2OrderbookData]:
        """
        Get L2 orderbook for crypto.
        
        Args:
            symbol: Trading pair (e.g., "BTC/USDT")
            exchange: Exchange name
        
        Returns:
            L2OrderbookData with whale detection, spoofing score, etc.
        """
        return await self.tardis.fetch_orderbook(symbol, exchange)
    
    async def get_stock_quote(self, ticker: str) -> Optional[L1QuoteData]:
        """
        Get L1 quote for a stock.
        
        Args:
            ticker: Stock ticker (e.g., "AAPL")
        
        Returns:
            L1QuoteData with imbalance analysis
        """
        return await self.polygon.fetch_quote(ticker)
    
    async def get_market_context(self, crypto_symbol: str = "BTC/USDT") -> Dict[str, Any]:
        """
        Get full market context for Council agents.
        Combines crypto orderbook + stock correlation signals.
        
        Returns dict with:
        - crypto_orderbook: L2 data for crypto
        - stock_sentiment: Crypto-related stock sentiment
        - correlation_signals: Cross-market signals
        """
        # Fetch crypto orderbook
        crypto_data = await self.get_crypto_orderbook(crypto_symbol)
        
        # Fetch stock sentiment
        stock_sentiment = await self.polygon.get_crypto_stock_correlation()
        
        # Generate correlation signals
        signals = []
        
        if crypto_data and stock_sentiment.get("sentiment") != "unknown":
            crypto_direction = "bullish" if crypto_data.imbalance > 0.1 else "bearish" if crypto_data.imbalance < -0.1 else "neutral"
            stock_direction = stock_sentiment.get("sentiment", "neutral")
            
            if crypto_direction == stock_direction and crypto_direction != "neutral":
                signals.append(f"✅ CONFIRMATION: Both crypto and stocks are {crypto_direction}")
            elif crypto_direction != "neutral" and stock_direction != "neutral" and crypto_direction != stock_direction:
                signals.append(f"⚠️ DIVERGENCE: Crypto is {crypto_direction}, stocks are {stock_direction}")
        
        return {
            "crypto_orderbook": crypto_data.to_dict() if crypto_data else None,
            "crypto_summary": crypto_data.get_summary() if crypto_data else "No orderbook data",
            "stock_sentiment": stock_sentiment,
            "correlation_signals": signals,
            "timestamp": datetime.utcnow().isoformat()
        }


# ============================================================================
# CONVENIENCE FUNCTIONS
# ============================================================================

async def get_orderbook_summary(symbol: str = "BTC/USDT") -> str:
    """
    Quick function to get orderbook summary for Council.
    Use in prompts to provide real-time orderbook context.
    """
    provider = OrderbookProvider()
    try:
        data = await provider.get_crypto_orderbook(symbol)
        if data:
            return data.get_summary()
        return f"⚠️ Could not fetch orderbook for {symbol}"
    finally:
        await provider.close()


async def get_full_market_context(crypto_symbol: str = "BTC/USDT") -> Dict[str, Any]:
    """
    Get full market context including crypto orderbook and stock sentiment.
    """
    provider = OrderbookProvider()
    try:
        return await provider.get_market_context(crypto_symbol)
    finally:
        await provider.close()


# ============================================================================
# TEST
# ============================================================================

if __name__ == "__main__":
    async def test():
        print("Testing OrderbookProvider...")
        
        provider = OrderbookProvider()
        
        # Test crypto orderbook
        print("\n=== CRYPTO L2 ORDERBOOK ===")
        crypto_data = await provider.get_crypto_orderbook("BTC/USDT")
        if crypto_data:
            print(crypto_data.get_summary())
        
        # Test stock quote
        print("\n=== STOCK L1 QUOTE ===")
        stock_data = await provider.get_stock_quote("AAPL")
        if stock_data:
            print(stock_data.get_summary())
        
        # Test full market context
        print("\n=== FULL MARKET CONTEXT ===")
        context = await provider.get_market_context("BTC/USDT")
        print(f"Crypto Summary: {context.get('crypto_summary', 'N/A')[:200]}...")
        print(f"Stock Sentiment: {context.get('stock_sentiment', {}).get('sentiment', 'N/A')}")
        print(f"Signals: {context.get('correlation_signals', [])}")
        
        await provider.close()
        print("\nDone!")
    
    asyncio.run(test())
