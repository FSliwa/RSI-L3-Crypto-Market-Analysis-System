"""
Macro Data Client for ASE Investment Funds
Fetches macro economic data from free sources

Sources:
- Fear & Greed Index (alternative.me)
- Economic Calendar (free APIs)
- DXY, SPX correlation data (Yahoo Finance)
- FRED-like data from free sources
"""

import logging
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx

logger = logging.getLogger("MacroDataClient")


@dataclass
class MacroIndicator:
    """Macro economic indicator"""
    name: str
    value: float
    previous: float
    change: float
    change_pct: float
    timestamp: datetime
    source: str


class MacroDataClient:
    """
    Macro Data Client using free APIs
    
    Data sources:
    - Fear & Greed Index: alternative.me (FREE)
    - Yahoo Finance: Market data (FREE)
    - Trading Economics: Economic calendar (FREE tier)
    - Investing.com: Economic calendar (FREE)
    """
    
    FEAR_GREED_URL = "https://api.alternative.me/fng/"
    YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart"
    
    # Fallback sources (FREE!)
    BINANCE_API_URL = "https://api.binance.com/api/v3/klines"
    FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
    
    def __init__(self):
        self._http_client: Optional[httpx.AsyncClient] = None
        self._cache: Dict[str, Any] = {}
        self._cache_expiry: Dict[str, datetime] = {}
        
    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=30.0,
                headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
                }
            )
        return self._http_client
    
    def _is_cached(self, key: str) -> bool:
        """Check if data is cached and not expired"""
        if key in self._cache and key in self._cache_expiry:
            return datetime.utcnow() < self._cache_expiry[key]
        return False
    
    def _set_cache(self, key: str, value: Any, ttl_minutes: int = 15):
        """Cache data with TTL"""
        self._cache[key] = value
        self._cache_expiry[key] = datetime.utcnow() + timedelta(minutes=ttl_minutes)
    
    async def get_fear_greed_index(self) -> Dict[str, Any]:
        """
        Get Fear & Greed Index from alternative.me
        
        Returns:
            dict with value (0-100), classification, and history
        """
        cache_key = "fear_greed"
        if self._is_cached(cache_key):
            return self._cache[cache_key]
            
        try:
            client = await self._get_client()
            
            response = await client.get(
                self.FEAR_GREED_URL,
                params={"limit": 30, "format": "json"}
            )
            
            if response.status_code == 200:
                data = response.json()
                
                if data.get("data"):
                    current = data["data"][0]
                    history = data["data"]
                    
                    # Calculate trend
                    values = [int(d["value"]) for d in history[:7]]
                    avg_7d = sum(values) / len(values) if values else 50
                    
                    current_val = int(current["value"])
                    
                    result = {
                        "value": current_val,
                        "classification": current["value_classification"],
                        "timestamp": datetime.fromtimestamp(int(current["timestamp"])),
                        "avg_7d": avg_7d,
                        "trend": "increasing" if current_val > avg_7d else "decreasing",
                        "interpretation": self._interpret_fear_greed(current_val),
                        "history": [
                            {
                                "value": int(d["value"]),
                                "classification": d["value_classification"],
                                "date": datetime.fromtimestamp(int(d["timestamp"])).strftime("%Y-%m-%d")
                            }
                            for d in history[:7]
                        ]
                    }
                    
                    self._set_cache(cache_key, result, ttl_minutes=60)
                    return result
                    
            return {"value": 50, "classification": "Neutral", "error": "Failed to fetch"}
            
        except Exception as e:
            logger.error(f"❌ Fear & Greed error: {e}")
            return {"value": 50, "classification": "Neutral", "error": str(e)}
    
    def _interpret_fear_greed(self, value: int) -> Dict[str, Any]:
        """Interpret Fear & Greed value for trading signals"""
        if value <= 20:
            return {
                "signal": "EXTREME_FEAR",
                "action": "Potential buying opportunity (contrarian)",
                "strength": "strong",
                "bias": "bullish"
            }
        elif value <= 40:
            return {
                "signal": "FEAR",
                "action": "Market cautious, watch for accumulation",
                "strength": "moderate",
                "bias": "slightly_bullish"
            }
        elif value <= 60:
            return {
                "signal": "NEUTRAL",
                "action": "No strong sentiment edge",
                "strength": "weak",
                "bias": "neutral"
            }
        elif value <= 80:
            return {
                "signal": "GREED",
                "action": "Market euphoric, be cautious",
                "strength": "moderate",
                "bias": "slightly_bearish"
            }
        else:
            return {
                "signal": "EXTREME_GREED",
                "action": "Potential selling opportunity (contrarian)",
                "strength": "strong",
                "bias": "bearish"
            }
    

    async def _get_dxy_from_binance(self):
        """Fallback: DXY proxy from Binance EURUSDT (inverse)"""
        try:
            client = await self._get_client()
            response = await client.get(
                "https://api.binance.com/api/v3/klines",
                params={"symbol": "EURUSDT", "interval": "1d", "limit": 7}
            )
            if response.status_code == 200:
                data = response.json()
                if data and len(data) >= 2:
                    current = float(data[-1][4])
                    previous = float(data[-2][4])
                    dxy_now = 120 / current if current > 0 else 104
                    dxy_prev = 120 / previous if previous > 0 else 104
                    logger.info(f"DXY (Binance fallback): {round(dxy_now, 2)}")
                    return {
                        "value": round(dxy_now, 2),
                        "change_1d_pct": round((dxy_now - dxy_prev) / dxy_prev * 100, 2) if dxy_prev else 0,
                        "trend": "strengthening" if dxy_now > dxy_prev else "weakening",
                        "crypto_implication": "bearish" if dxy_now > dxy_prev else "bullish",
                        "source": "binance_fallback"
                    }
            return None
        except Exception as e:
            logger.warning(f"Binance DXY fallback error: {e}")
            return None
    
    async def _get_vix_from_fred(self):
        """Fallback: VIX from FRED (Federal Reserve) - FREE!"""
        try:
            client = await self._get_client()
            response = await client.get(
                "https://fred.stlouisfed.org/graph/fredgraph.csv",
                params={"id": "VIXCLS"}
            )
            if response.status_code == 200:
                text_lines = response.text.strip().split("\n")
                if len(text_lines) > 1:
                    parts = text_lines[-1].split(",")
                    if len(parts) >= 2 and parts[1] != ".":
                        try:
                            vix = float(parts[1])
                            state = "LOW" if vix < 20 else "NORMAL" if vix < 25 else "HIGH"
                            impl = "bullish" if vix < 20 else "neutral" if vix < 25 else "fear"
                            logger.info(f"VIX (FRED fallback): {vix} ({state})")
                            return {
                                "value": vix,
                                "state": state,
                                "crypto_implication": impl,
                                "source": "fred_fallback"
                            }
                        except ValueError:
                            pass
            return None
        except Exception as e:
            logger.warning(f"FRED VIX fallback error: {e}")
            return None

    async def get_dxy_data(self) -> Dict[str, Any]:
        """
        Get US Dollar Index (DXY) data from Yahoo Finance
        
        DXY correlation: Usually inversely correlated with BTC
        """
        cache_key = "dxy"
        if self._is_cached(cache_key):
            return self._cache[cache_key]
            
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.YAHOO_CHART_URL}/DX-Y.NYB",
                params={
                    "interval": "1d",
                    "range": "1mo"
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                result = data.get("chart", {}).get("result", [{}])[0]
                
                quotes = result.get("indicators", {}).get("quote", [{}])[0]
                closes = quotes.get("close", [])
                
                # Filter out None values
                closes = [c for c in closes if c is not None]
                
                if closes and len(closes) >= 2:
                    current = closes[-1]
                    previous = closes[-2]
                    week_ago = closes[-5] if len(closes) >= 5 else closes[0]
                    
                    dxy_result = {
                        "value": current,
                        "change_1d": current - previous if previous else 0,
                        "change_1d_pct": ((current - previous) / previous * 100) if previous else 0,
                        "change_7d_pct": ((current - week_ago) / week_ago * 100) if week_ago else 0,
                        "trend": "strengthening" if current and previous and current > previous else "weakening",
                        "crypto_implication": "bearish" if current and previous and current > previous else "bullish",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                    
                    self._set_cache(cache_key, dxy_result, ttl_minutes=30)
                    return dxy_result
                    
            # Try Binance fallback
            fb = await self._get_dxy_from_binance()
            if fb:
                self._set_cache(cache_key, fb, ttl_minutes=30)
                return fb
            return {"value": 104.0, "trend": "neutral", "source": "demo"}
            
        except Exception as e:
            logger.error(f"❌ DXY data error: {e}, trying fallback...")
            fb = await self._get_dxy_from_binance()
            if fb:
                self._set_cache(cache_key, fb, ttl_minutes=30)
                return fb
            return {"value": 104.0, "trend": "neutral", "source": "demo"}
    
    async def get_spx_data(self) -> Dict[str, Any]:
        """
        Get S&P 500 data from Yahoo Finance
        
        SPX correlation: Usually positively correlated with BTC
        """
        cache_key = "spx"
        if self._is_cached(cache_key):
            return self._cache[cache_key]
            
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.YAHOO_CHART_URL}/%5EGSPC",
                params={
                    "interval": "1d",
                    "range": "1mo"
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                result = data.get("chart", {}).get("result", [{}])[0]
                
                quotes = result.get("indicators", {}).get("quote", [{}])[0]
                closes = quotes.get("close", [])
                
                # Filter out None values
                closes = [c for c in closes if c is not None]
                
                if closes and len(closes) >= 2:
                    current = closes[-1]
                    previous = closes[-2]
                    week_ago = closes[-5] if len(closes) >= 5 else closes[0]
                    
                    spx_result = {
                        "value": current,
                        "change_1d": current - previous if previous else 0,
                        "change_1d_pct": ((current - previous) / previous * 100) if previous else 0,
                        "change_7d_pct": ((current - week_ago) / week_ago * 100) if week_ago else 0,
                        "trend": "bullish" if current and previous and current > previous else "bearish",
                        "crypto_implication": "bullish" if current and previous and current > previous else "bearish",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                    
                    self._set_cache(cache_key, spx_result, ttl_minutes=30)
                    return spx_result
                    
            return {"value": None, "error": "Failed to fetch SPX"}
            
        except Exception as e:
            logger.error(f"❌ SPX data error: {e}")
            return {"value": None, "error": str(e)}
    
    async def get_treasury_yields(self) -> Dict[str, Any]:
        """
        Get US Treasury yields (10Y, 2Y) from Yahoo Finance
        
        High yields usually = risk-off = bearish crypto
        """
        cache_key = "treasury"
        if self._is_cached(cache_key):
            return self._cache[cache_key]
            
        try:
            client = await self._get_client()
            
            results = {}
            
            # 10-Year Treasury
            response_10y = await client.get(
                f"{self.YAHOO_CHART_URL}/%5ETNX",
                params={"interval": "1d", "range": "1mo"}
            )
            
            if response_10y.status_code == 200:
                data = response_10y.json()
                result = data.get("chart", {}).get("result", [{}])[0]
                quotes = result.get("indicators", {}).get("quote", [{}])[0]
                closes = [c for c in quotes.get("close", []) if c is not None]
                
                if closes and len(closes) >= 2:
                    current = closes[-1]
                    previous = closes[-2]
                    results["us10y"] = {
                        "value": current,
                        "change_1d": current - previous if current and previous else 0,
                        "trend": "rising" if current and previous and current > previous else "falling"
                    }
            
            # 2-Year Treasury
            response_2y = await client.get(
                f"{self.YAHOO_CHART_URL}/%5EIRX",
                params={"interval": "1d", "range": "1mo"}
            )
            
            if response_2y.status_code == 200:
                data = response_2y.json()
                result = data.get("chart", {}).get("result", [{}])[0]
                quotes = result.get("indicators", {}).get("quote", [{}])[0]
                closes = [c for c in quotes.get("close", []) if c is not None]
                
                if closes and len(closes) >= 2:
                    current = closes[-1]
                    previous = closes[-2]
                    results["us2y"] = {
                        "value": current,
                        "change_1d": current - previous if current and previous else 0,
                        "trend": "rising" if current and previous and current > previous else "falling"
                    }
            
            # Yield curve (10Y - 2Y spread)
            if "us10y" in results and "us2y" in results:
                val_10y = results["us10y"].get("value")
                val_2y = results["us2y"].get("value")
                if val_10y is not None and val_2y is not None:
                    spread = val_10y - val_2y
                    results["yield_curve"] = {
                        "spread": spread,
                        "inverted": spread < 0,
                        "implication": "recession_risk" if spread < 0 else "normal"
                    }
            
            results["crypto_implication"] = "bearish" if results.get("us10y", {}).get("trend") == "rising" else "bullish"
            results["timestamp"] = datetime.utcnow().isoformat()
            
            self._set_cache(cache_key, results, ttl_minutes=30)
            return results
            
        except Exception as e:
            logger.error(f"❌ Treasury yields error: {e}")
            return {"error": str(e)}
    
    async def get_gold_data(self) -> Dict[str, Any]:
        """
        Get Gold price data from Yahoo Finance
        
        Gold correlation: BTC sometimes acts as "digital gold"
        """
        cache_key = "gold"
        if self._is_cached(cache_key):
            return self._cache[cache_key]
            
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.YAHOO_CHART_URL}/GC=F",
                params={
                    "interval": "1d",
                    "range": "1mo"
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                result = data.get("chart", {}).get("result", [{}])[0]
                
                quotes = result.get("indicators", {}).get("quote", [{}])[0]
                closes = quotes.get("close", [])
                
                # Filter out None values
                closes = [c for c in closes if c is not None]
                
                if closes and len(closes) >= 2:
                    current = closes[-1]
                    previous = closes[-2]
                    week_ago = closes[-5] if len(closes) >= 5 else closes[0]
                    
                    gold_result = {
                        "value": current,
                        "change_1d": (current - previous) if current and previous else 0,
                        "change_1d_pct": ((current - previous) / previous * 100) if current and previous else 0,
                        "change_7d_pct": ((current - week_ago) / week_ago * 100) if current and week_ago else 0,
                        "trend": "bullish" if current and previous and current > previous else "bearish",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                    
                    self._set_cache(cache_key, gold_result, ttl_minutes=30)
                    return gold_result
                    
            return {"value": None, "error": "Failed to fetch Gold"}
            
        except Exception as e:
            logger.error(f"❌ Gold data error: {e}")
            return {"value": None, "error": str(e)}
    
    async def get_vix_data(self) -> Dict[str, Any]:
        """
        Get VIX (Volatility Index) from Yahoo Finance
        
        High VIX = fear = usually bearish crypto
        """
        cache_key = "vix"
        if self._is_cached(cache_key):
            return self._cache[cache_key]
            
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.YAHOO_CHART_URL}/%5EVIX",
                params={
                    "interval": "1d",
                    "range": "1mo"
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                result = data.get("chart", {}).get("result", [{}])[0]
                
                quotes = result.get("indicators", {}).get("quote", [{}])[0]
                closes = [c for c in quotes.get("close", []) if c is not None]
                
                if closes and len(closes) >= 2:
                    current = closes[-1]
                    previous = closes[-2]
                    
                    # VIX interpretation (with None safety)
                    if current is None:
                        vix_state = "UNKNOWN"
                        implication = "no_data"
                    elif current < 15:
                        vix_state = "LOW_VOLATILITY"
                        implication = "complacency"
                    elif current < 20:
                        vix_state = "NORMAL"
                        implication = "stable"
                    elif current < 30:
                        vix_state = "ELEVATED"
                        implication = "caution"
                    else:
                        vix_state = "HIGH_FEAR"
                        implication = "panic"
                    
                    vix_result = {
                        "value": current,
                        "change_1d": (current - previous) if current and previous else 0,
                        "state": vix_state,
                        "implication": implication,
                        "trend": "increasing" if current and previous and current > previous else "decreasing",
                        "crypto_implication": "bearish" if current and previous and current > previous else "bullish",
                        "timestamp": datetime.utcnow().isoformat()
                    }
                    
                    self._set_cache(cache_key, vix_result, ttl_minutes=30)
                    return vix_result
                    
            # Try FRED fallback
            fb = await self._get_vix_from_fred()
            if fb:
                self._set_cache(cache_key, fb, ttl_minutes=30)
                return fb
            return {"value": 15.0, "state": "LOW", "source": "demo"}
            
        except Exception as e:
            logger.error(f"❌ VIX data error: {e}, trying fallback...")
            fb = await self._get_vix_from_fred()
            if fb:
                self._set_cache(cache_key, fb, ttl_minutes=30)
                return fb
            return {"value": 15.0, "state": "LOW", "source": "demo"}
    
    async def get_full_macro_analysis(self) -> Dict[str, Any]:
        """
        Get complete macro analysis for crypto trading
        
        Combines all macro indicators into unified signal
        """
        # Fetch all data in parallel
        import asyncio
        
        fear_greed, dxy, spx, treasury, gold, vix = await asyncio.gather(
            self.get_fear_greed_index(),
            self.get_dxy_data(),
            self.get_spx_data(),
            self.get_treasury_yields(),
            self.get_gold_data(),
            self.get_vix_data()
        )
        
        # Calculate macro score
        bullish_signals = 0
        bearish_signals = 0
        
        # Fear & Greed (contrarian)
        fg_value = fear_greed.get("value", 50)
        if fg_value <= 30:
            bullish_signals += 2  # Extreme fear = buy
        elif fg_value >= 70:
            bearish_signals += 2  # Extreme greed = sell
        
        # DXY (inverse correlation)
        if dxy.get("crypto_implication") == "bullish":
            bullish_signals += 1
        elif dxy.get("crypto_implication") == "bearish":
            bearish_signals += 1
        
        # SPX (positive correlation)
        if spx.get("crypto_implication") == "bullish":
            bullish_signals += 1
        elif spx.get("crypto_implication") == "bearish":
            bearish_signals += 1
        
        # Treasury (inverse)
        if treasury.get("crypto_implication") == "bullish":
            bullish_signals += 1
        elif treasury.get("crypto_implication") == "bearish":
            bearish_signals += 1
        
        # VIX (inverse)
        if vix.get("crypto_implication") == "bullish":
            bullish_signals += 1
        elif vix.get("crypto_implication") == "bearish":
            bearish_signals += 1
        
        # Calculate overall signal
        total_signals = bullish_signals + bearish_signals
        if total_signals > 0:
            macro_score = (bullish_signals - bearish_signals) / total_signals
        else:
            macro_score = 0
        
        if macro_score >= 0.4:
            macro_signal = "BULLISH"
        elif macro_score <= -0.4:
            macro_signal = "BEARISH"
        else:
            macro_signal = "NEUTRAL"
        
        return {
            "timestamp": datetime.utcnow().isoformat(),
            "indicators": {
                "fear_greed": fear_greed,
                "dxy": dxy,
                "spx": spx,
                "treasury": treasury,
                "gold": gold,
                "vix": vix
            },
            "analysis": {
                "bullish_signals": bullish_signals,
                "bearish_signals": bearish_signals,
                "macro_score": macro_score,
                "signal": macro_signal,
                "confidence": min(85, 50 + abs(macro_score) * 35)
            },
            "summary": f"Macro environment is {macro_signal.lower()} for crypto. " +
                       f"Fear&Greed: {fg_value} ({fear_greed.get('classification', 'N/A')}), " +
                       f"DXY: {dxy.get('trend', 'N/A')}, " +
                       f"VIX: {vix.get('state', 'N/A')}"
        }
    
    async def close(self):
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()


# Singleton
_macro_client: Optional[MacroDataClient] = None

def get_macro_data_client() -> MacroDataClient:
    global _macro_client
    if _macro_client is None:
        _macro_client = MacroDataClient()
    return _macro_client

