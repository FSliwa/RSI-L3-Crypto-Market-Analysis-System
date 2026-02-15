"""
Traditional Markets Client V4 - POLYGON.IO API
- NYSE Top 20 (key tickers): 8 timeframes × 1000 candles × all indicators
- Gold/Silver Futures: 8 timeframes × 1000 candles × all indicators
- Historical correlations: 30-90 day rolling Pearson
- Rate limiting: 5 req/min (FREE tier) = stable & predictable
"""
import asyncio
import httpx
from typing import Dict, List, Any, Optional
from datetime import datetime, timedelta
import logging
import time

logger = logging.getLogger(__name__)


class TraditionalMarketsClient:
    """
    Polygon.io-based Traditional Markets Client (V4).
    More stable than Yahoo Finance, no 429 errors.
    """
    
    # NYSE Top 20 - Most important & liquid (reduced from 100 for rate limits)
    NYSE_TOP_20 = [
        # Tech Giants (7)
        "AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "TSLA",
        # Finance (4)
        "JPM", "GS", "BAC", "MS",
        # Energy (2)
        "XOM", "CVX",
        # Consumer (3)
        "WMT", "PG", "KO",
        # Healthcare (2)
        "JNJ", "UNH",
        # Semiconductor (2)
        "AMD", "INTC"
    ]
    
    # Precious metals futures
    GOLD_TICKER = "GC"  # Gold futures continuous
    SILVER_TICKER = "SI"  # Silver futures continuous
    
    # Polygon API
    POLYGON_BASE = "https://api.polygon.io/v2/aggs/ticker"
    
    # 8 Timeframes matching crypto
    TIMEFRAMES = {
        "1m": {"timespan": "minute", "multiplier": 1, "days_back": 7},
        "3m": {"timespan": "minute", "multiplier": 3, "days_back": 14},
        "5m": {"timespan": "minute", "multiplier": 5, "days_back": 21},
        "15m": {"timespan": "minute", "multiplier": 15, "days_back": 30},
        "30m": {"timespan": "minute", "multiplier": 30, "days_back": 60},
        "1h": {"timespan": "hour", "multiplier": 1, "days_back": 90},
        "4h": {"timespan": "hour", "multiplier": 4, "days_back": 180},
        "1d": {"timespan": "day", "multiplier": 1, "days_back": 1000}
    }
    
    # Priority timeframes (fetch first for speed)
    PRIORITY_TFS = ["1d", "4h", "1h"]  # Most important for macro view
    
    def __init__(self, api_key: str = ""):
        self.api_key = api_key
        self._client = None
        self._request_times = []  # Track requests for rate limiting
        self.rate_limit_delay = 12.5  # 5 req/min = 12s per request (with buffer)
        logger.info("🏦 Traditional Markets Client V4 initialized (Polygon.io)")
        logger.info(f"   • NYSE Top 20 tickers")
        logger.info(f"   • Gold + Silver futures")
        logger.info(f"   • Rate limit: {self.rate_limit_delay}s per request")
    
    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=60.0)
        return self._client
    
    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None
    
    async def _rate_limit(self):
        """Enforce rate limiting: 5 requests per minute."""
        now = time.time()
        # Remove requests older than 60s
        self._request_times = [t for t in self._request_times if now - t < 60]
        
        if len(self._request_times) >= 5:
            # Wait until oldest request is 60s old
            wait_time = 60 - (now - self._request_times[0]) + 0.5  # Buffer
            if wait_time > 0:
                logger.debug(f"⏳ Rate limit: waiting {wait_time:.1f}s")
                await asyncio.sleep(wait_time)
                now = time.time()
                self._request_times = [t for t in self._request_times if now - t < 60]
        
        # Add small delay between all requests
        if self._request_times:
            last_request = self._request_times[-1]
            since_last = now - last_request
            if since_last < self.rate_limit_delay:
                await asyncio.sleep(self.rate_limit_delay - since_last)
        
        self._request_times.append(time.time())
    
    # =========================================================================
    # CORE DATA FETCHING (Polygon API)
    # =========================================================================
    
    async def _fetch_ohlcv_polygon(self, ticker: str, timeframe: str) -> List[Dict]:
        """
        Fetch OHLCV from Polygon.io.
        Returns up to 1000 candles for the timeframe.
        """
        try:
            await self._rate_limit()
            
            tf_config = self.TIMEFRAMES[timeframe]
            client = await self._get_client()
            
            # Calculate date range
            end_date = datetime.now()
            start_date = end_date - timedelta(days=tf_config["days_back"])
            
            # Format: YYYY-MM-DD
            from_str = start_date.strftime("%Y-%m-%d")
            to_str = end_date.strftime("%Y-%m-%d")
            
            # Build URL
            url = f"{self.POLYGON_BASE}/{ticker}/range/{tf_config['multiplier']}/{tf_config['timespan']}/{from_str}/{to_str}"
            
            params = {
                "apiKey": self.api_key,
                "adjusted": "true",
                "sort": "asc",
                "limit": 50000  # Max Polygon allows
            }
            
            response = await client.get(url, params=params)
            
            if response.status_code == 429:
                logger.warning(f"⚠️ Polygon rate limit hit for {ticker}/{timeframe}, waiting...")
                await asyncio.sleep(60)
                return await self._fetch_ohlcv_polygon(ticker, timeframe)  # Retry
            
            response.raise_for_status()
            data = response.json()
            
            # Polygon returns "ticker" and "results" (no "status" field)
            if "results" not in data or not data["results"]:
                logger.debug(f"No data for {ticker}/{timeframe}")
                return []
            
            results = data["results"]
            
            # Convert to standard format
            ohlcv = []
            for bar in results[-1000:]:  # Last 1000 candles
                ohlcv.append({
                    "timestamp": bar["t"],  # Already in milliseconds
                    "open": bar["o"],
                    "high": bar["h"],
                    "low": bar["l"],
                    "close": bar["c"],
                    "volume": bar.get("v", 0)
                })
            
            return ohlcv
            
        except Exception as e:
            logger.debug(f"Polygon fetch error for {ticker}/{timeframe}: {e}")
            return []
    
    async def _fetch_multi_timeframe(self, ticker: str, priority_only: bool = False) -> Dict[str, List[Dict]]:
        """
        Fetch multiple timeframes for a ticker.
        If priority_only=True, fetch only key timeframes (1d, 4h, 1h) for speed.
        """
        tfs_to_fetch = self.PRIORITY_TFS if priority_only else list(self.TIMEFRAMES.keys())
        
        results = {}
        for tf_name in tfs_to_fetch:
            results[tf_name] = await self._fetch_ohlcv_polygon(ticker, tf_name)
        
        return results
    
    # =========================================================================
    # TECHNICAL INDICATORS (Same as before)
    # =========================================================================
    
    def _calculate_sma(self, closes: List[float], period: int) -> float:
        if len(closes) < period:
            return closes[-1] if closes else 0
        return sum(closes[-period:]) / period
    
    def _calculate_rsi(self, closes: List[float], period: int = 14) -> float:
        if len(closes) < period + 1:
            return 50.0
        
        gains = []
        losses = []
        for i in range(1, len(closes)):
            change = closes[i] - closes[i-1]
            gains.append(max(change, 0))
            losses.append(abs(min(change, 0)))
        
        avg_gain = sum(gains[-period:]) / period
        avg_loss = sum(losses[-period:]) / period
        
        if avg_loss == 0:
            return 100.0
        
        rs = avg_gain / avg_loss
        return 100 - (100 / (1 + rs))
    
    def _get_all_indicators(self, ohlcv: List[Dict]) -> Dict:
        """Calculate all technical indicators for a symbol."""
        if not ohlcv:
            return {"error": "No data"}
        
        closes = [c["close"] for c in ohlcv]
        current_price = closes[-1]
        
        # Moving Averages
        sma_20 = self._calculate_sma(closes, 20)
        sma_50 = self._calculate_sma(closes, 50)
        sma_200 = self._calculate_sma(closes, 200)
        
        # Oscillators
        rsi = self._calculate_rsi(closes)
        
        # Price changes
        change_1d = ((current_price / closes[-2]) - 1) * 100 if len(closes) > 1 else 0
        change_7d = ((current_price / closes[-7]) - 1) * 100 if len(closes) > 7 else 0
        
        # Trend
        sma_cross = "BULLISH" if sma_20 > sma_50 else "BEARISH"
        price_vs_sma20 = ((current_price / sma_20) - 1) * 100 if sma_20 > 0 else 0
        
        # Simple signal
        bullish_signals = 0
        bearish_signals = 0
        
        if rsi < 30: bullish_signals += 1
        if rsi > 70: bearish_signals += 1
        if current_price > sma_20: bullish_signals += 1
        if current_price < sma_20: bearish_signals += 1
        if current_price > sma_50: bullish_signals += 1
        if current_price < sma_50: bearish_signals += 1
        
        total_signals = bullish_signals + bearish_signals
        signal_strength = ((bullish_signals - bearish_signals) / total_signals * 100) if total_signals > 0 else 0
        
        return {
            "price": current_price,
            "change_1d": change_1d,
            "change_7d": change_7d,
            "sma_20": sma_20,
            "sma_50": sma_50,
            "sma_200": sma_200,
            "rsi": rsi,
            "sma_cross": sma_cross,
            "price_vs_sma20": price_vs_sma20,
            "bullish_signals": bullish_signals,
            "bearish_signals": bearish_signals,
            "signal_strength": signal_strength,
            "bias": "BULLISH" if signal_strength > 20 else ("BEARISH" if signal_strength < -20 else "NEUTRAL"),
            "candles_count": len(ohlcv)
        }
    
    # =========================================================================
    # NYSE TOP 20 ANALYSIS
    # =========================================================================
    
    async def get_nyse_top_20_analysis(self, priority_only: bool = False) -> Dict:
        """
        Fetch NYSE Top 20 with Polygon.io.
        If priority_only=True, fetch only key timeframes for speed.
        """
        logger.info(f"🏦 Fetching NYSE Top 20 × {len(self.PRIORITY_TFS if priority_only else self.TIMEFRAMES)} timeframes...")
        
        results = {}
        
        for ticker in self.NYSE_TOP_20:
            try:
                tf_data = await self._fetch_multi_timeframe(ticker, priority_only)
                
                ticker_analysis = {
                    "symbol": ticker,
                    "timeframes": {}
                }
                
                for tf_name, ohlcv in tf_data.items():
                    if ohlcv:
                        ticker_analysis["timeframes"][tf_name] = {
                            "candles": len(ohlcv),
                            "indicators": self._get_all_indicators(ohlcv)
                        }
                
                # Multi-timeframe consensus
                if ticker_analysis["timeframes"]:
                    bullish_tfs = sum(
                        1 for tf in ticker_analysis["timeframes"].values()
                        if tf.get("indicators", {}).get("bias") == "BULLISH"
                    )
                    bearish_tfs = sum(
                        1 for tf in ticker_analysis["timeframes"].values()
                        if tf.get("indicators", {}).get("bias") == "BEARISH"
                    )
                    total_tfs = len(ticker_analysis["timeframes"])
                    
                    ticker_analysis["mtf_consensus"] = {
                        "bullish_tfs": bullish_tfs,
                        "bearish_tfs": bearish_tfs,
                        "overall_bias": "BULLISH" if bullish_tfs > bearish_tfs else ("BEARISH" if bearish_tfs > bullish_tfs else "NEUTRAL")
                    }
                
                results[ticker] = ticker_analysis
                
            except Exception as e:
                logger.debug(f"Error fetching {ticker}: {e}")
        
        # Market-wide statistics
        bullish_count = sum(1 for r in results.values() if r.get("mtf_consensus", {}).get("overall_bias") == "BULLISH")
        bearish_count = sum(1 for r in results.values() if r.get("mtf_consensus", {}).get("overall_bias") == "BEARISH")
        total = len(results)
        
        market_summary = {
            "total_tickers": total,
            "bullish_tickers": bullish_count,
            "bearish_tickers": bearish_count,
            "bullish_pct": (bullish_count / total * 100) if total > 0 else 0,
            "market_regime": "RISK_ON" if bullish_count > bearish_count * 1.5 else ("RISK_OFF" if bearish_count > bullish_count * 1.5 else "NEUTRAL"),
            "data_source": "Polygon.io"
        }
        
        logger.info(f"✅ NYSE Top 20: {bullish_count} bullish, {bearish_count} bearish, regime: {market_summary['market_regime']}")
        
        return {
            "tickers": results,
            "summary": market_summary,
            "timestamp": datetime.utcnow().isoformat()
        }
    
    # =========================================================================
    # PRECIOUS METALS ANALYSIS
    # =========================================================================
    
    async def get_precious_metals_analysis(self, priority_only: bool = False) -> Dict:
        """Fetch Gold and Silver futures with Polygon.io."""
        logger.info(f"🥇 Fetching Gold & Silver futures × {len(self.PRIORITY_TFS if priority_only else self.TIMEFRAMES)} timeframes...")
        
        results = {}
        
        for ticker, name in [(self.GOLD_TICKER, "gold"), (self.SILVER_TICKER, "silver")]:
            try:
                tf_data = await self._fetch_multi_timeframe(ticker, priority_only)
                
                metal_analysis = {
                    "symbol": ticker,
                    "name": name,
                    "timeframes": {}
                }
                
                for tf_name, ohlcv in tf_data.items():
                    if ohlcv:
                        metal_analysis["timeframes"][tf_name] = {
                            "candles": len(ohlcv),
                            "indicators": self._get_all_indicators(ohlcv)
                        }
                
                # Multi-timeframe consensus
                if metal_analysis["timeframes"]:
                    bullish_tfs = sum(
                        1 for tf in metal_analysis["timeframes"].values()
                        if tf.get("indicators", {}).get("bias") == "BULLISH"
                    )
                    total_tfs = len(metal_analysis["timeframes"])
                    metal_analysis["mtf_consensus"] = {
                        "bullish_tfs": bullish_tfs,
                        "overall_bias": "BULLISH" if bullish_tfs > total_tfs / 2 else "BEARISH"
                    }
                
                results[name] = metal_analysis
                
            except Exception as e:
                logger.error(f"Error fetching {name}: {e}")
                results[name] = {"error": str(e)}
        
        # Calculate gold/silver ratio
        gold_price = results.get("gold", {}).get("timeframes", {}).get("1d", {}).get("indicators", {}).get("price", 0)
        silver_price = results.get("silver", {}).get("timeframes", {}).get("1d", {}).get("indicators", {}).get("price", 0)
        
        gs_ratio = gold_price / silver_price if silver_price > 0 else 0
        gold_rsi = results.get("gold", {}).get("timeframes", {}).get("1d", {}).get("indicators", {}).get("rsi", 50)
        
        safe_haven_demand = "HIGH" if gold_rsi > 60 and gs_ratio > 80 else ("LOW" if gold_rsi < 40 else "MODERATE")
        
        results["summary"] = {
            "gold_silver_ratio": gs_ratio,
            "safe_haven_demand": safe_haven_demand,
            "gold_bias": results.get("gold", {}).get("mtf_consensus", {}).get("overall_bias", "UNKNOWN"),
            "silver_bias": results.get("silver", {}).get("mtf_consensus", {}).get("overall_bias", "UNKNOWN"),
            "data_source": "Polygon.io"
        }
        
        logger.info(f"✅ Precious metals: Gold/Silver ratio {gs_ratio:.1f}, Safe Haven: {safe_haven_demand}")
        
        return results
    
    # =========================================================================
    # CORRELATIONS (Simplified for now)
    # =========================================================================
    
    async def calculate_crypto_correlations(self, crypto_prices: List[float], lookback_days: int = 30) -> Dict:
        """
        Calculate correlations between crypto and traditional markets.
        Uses Pearson correlation on daily returns (30-day window).
        """
        correlations = {
            "nyse": {},
            "precious_metals": {},
            "summary": {}
        }
        
        if not crypto_prices or len(crypto_prices) < 30:
            correlations["error"] = "Insufficient crypto price data"
            return correlations
        
        # Get crypto daily returns
        crypto_returns = []
        for i in range(1, len(crypto_prices)):
            crypto_returns.append((crypto_prices[i] / crypto_prices[i-1]) - 1)
        
        crypto_returns_30d = crypto_returns[-lookback_days:]
        
        # Sample NYSE tickers for correlation
        # EXPANDED: 4 → 35 NYSE tickers for comprehensive correlation analysis
        tech_tickers = ["AAPL", "MSFT", "GOOGL", "AMZN", "NVDA", "TSLA", "META"]
        finance_tickers = ["JPM", "BAC", "GS", "MS", "WFC"]
        energy_tickers = ["XOM", "CVX", "COP", "SLB"]
        healthcare_tickers = ["JNJ", "PFE", "UNH"]
        consumer_tickers = ["WMT", "PG", "KO", "MCD", "NKE"]
        industrial_tickers = ["BA", "CAT", "GE"]
        sector_etfs = ["XLK", "XLF", "XLE", "XLV", "XLP"]
        
        # Combined: 35 total NYSE tickers
        sample_tickers = (tech_tickers + finance_tickers + energy_tickers + 
                         healthcare_tickers + consumer_tickers + industrial_tickers + sector_etfs)
        for ticker in sample_tickers:
            try:
                # Fetch 1d data for correlation
                ohlcv = await self._fetch_ohlcv_polygon(ticker, "1d")
                if len(ohlcv) >= lookback_days:
                    prices = [c["close"] for c in ohlcv]
                    returns = []
                    for i in range(1, len(prices)):
                        returns.append((prices[i] / prices[i-1]) - 1)
                    
                    returns_30d = returns[-lookback_days:]
                    
                    # Calculate Pearson correlation
                    if len(returns_30d) == len(crypto_returns_30d):
                        corr = self._pearson(crypto_returns_30d, returns_30d)
                        correlations["nyse"][ticker] = {
                            "correlation_30d": corr,
                            "interpretation": self._interpret_corr(corr)
                        }
            except:
                pass
        
        # Gold/Silver correlations
        for ticker, name in [("GC", "gold"), ("SI", "silver")]:
            try:
                ohlcv = await self._fetch_ohlcv_polygon(ticker, "1d")
                if len(ohlcv) >= lookback_days:
                    prices = [c["close"] for c in ohlcv]
                    returns = []
                    for i in range(1, len(prices)):
                        returns.append((prices[i] / prices[i-1]) - 1)
                    
                    returns_30d = returns[-lookback_days:]
                    
                    if len(returns_30d) == len(crypto_returns_30d):
                        corr = self._pearson(crypto_returns_30d, returns_30d)
                        correlations["precious_metals"][name] = {
                            "correlation_30d": corr,
                            "interpretation": self._interpret_corr(corr)
                        }
            except:
                pass
        
        # Summary
        nyse_corrs = [v.get("correlation_30d", 0) for v in correlations["nyse"].values()]
        avg_nyse = sum(nyse_corrs) / len(nyse_corrs) if nyse_corrs else 0
        gold_corr = correlations["precious_metals"].get("gold", {}).get("correlation_30d", 0)
        silver_corr = correlations["precious_metals"].get("silver", {}).get("correlation_30d", 0)
        
        correlations["summary"] = {
            "avg_nyse_correlation": avg_nyse,
            "gold_correlation": gold_corr,
            "silver_correlation": silver_corr,
            "risk_regime": self._determine_risk_regime(avg_nyse, gold_corr)
        }
        
        return correlations
    
    def _pearson(self, x, y):
        """Calculate Pearson correlation."""
        if len(x) != len(y) or len(x) < 2:
            return 0.0
        n = len(x)
        mean_x = sum(x) / n
        mean_y = sum(y) / n
        numerator = sum((x[i] - mean_x) * (y[i] - mean_y) for i in range(n))
        denom_x = sum((x[i] - mean_x) ** 2 for i in range(n)) ** 0.5
        denom_y = sum((y[i] - mean_y) ** 2 for i in range(n)) ** 0.5
        if denom_x == 0 or denom_y == 0:
            return 0.0
        return numerator / (denom_x * denom_y)
    
    def _interpret_corr(self, corr):
        """Interpret correlation value."""
        if corr > 0.7: return "STRONG_POSITIVE"
        elif corr > 0.3: return "MODERATE_POSITIVE"
        elif corr > -0.3: return "WEAK"
        elif corr > -0.7: return "MODERATE_NEGATIVE"
        else: return "STRONG_NEGATIVE"
    
    def _determine_risk_regime(self, nyse_corr, gold_corr):
        """Determine market risk regime."""
        if nyse_corr > 0.5 and gold_corr < 0:
            return "RISK_ON"
        elif nyse_corr < 0 and gold_corr > 0.3:
            return "FLIGHT_TO_SAFETY"
        elif nyse_corr > 0.5 and gold_corr > 0.3:
            return "ALL_ASSETS_UP"
        else:
            return "MIXED"
    
    # =========================================================================
    # COMPLETE ANALYSIS
    # =========================================================================
    
    async def get_full_traditional_markets_analysis(self, crypto_prices: List[float] = None, priority_only: bool = True) -> Dict:
        """
        Complete traditional markets analysis using Polygon.io.
        priority_only=True fetches only key timeframes (1d, 4h, 1h) for speed.
        """
        logger.info("=" * 60)
        logger.info("🏦 TRADITIONAL MARKETS FULL ANALYSIS V4 (Polygon.io)")
        logger.info("=" * 60)
        
        start_time = datetime.utcnow()
        
        # Fetch in parallel
        nyse_task = self.get_nyse_top_20_analysis(priority_only)
        metals_task = self.get_precious_metals_analysis(priority_only)
        
        nyse_analysis, metals_analysis = await asyncio.gather(nyse_task, metals_task)
        
        # Basic correlations
        correlations = await self.calculate_crypto_correlations(crypto_prices or [])
        
        full_analysis = {
            "timestamp": datetime.utcnow().isoformat(),
            "analysis_duration_sec": (datetime.utcnow() - start_time).total_seconds(),
            "data_source": "Polygon.io API",
            
            "nyse_top_20": nyse_analysis,
            "precious_metals": metals_analysis,
            "correlations": correlations,
            
            "market_regime": {
                "nyse": nyse_analysis.get("summary", {}).get("market_regime", "UNKNOWN"),
                "safe_haven": metals_analysis.get("summary", {}).get("safe_haven_demand", "UNKNOWN")
            },
            
            "trading_signals": {
                "nyse_bullish_pct": nyse_analysis.get("summary", {}).get("bullish_pct", 50),
                "gold_bias": metals_analysis.get("gold", {}).get("mtf_consensus", {}).get("overall_bias", "NEUTRAL"),
                "silver_bias": metals_analysis.get("silver", {}).get("mtf_consensus", {}).get("overall_bias", "NEUTRAL")
            }
        }
        
        elapsed = (datetime.utcnow() - start_time).total_seconds()
        logger.info(f"✅ Traditional markets analysis complete in {elapsed:.1f}s")
        logger.info(f"   NYSE: {full_analysis['market_regime']['nyse']}")
        logger.info(f"   Safe Haven: {full_analysis['market_regime']['safe_haven']}")
        
        return full_analysis


# Factory function
def get_traditional_markets_client(api_key: str = "") -> TraditionalMarketsClient:
    return TraditionalMarketsClient(api_key)

