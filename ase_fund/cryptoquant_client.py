"""
CryptoQuant API Client for ASE Fund
Fetches on-chain metrics: Exchange Netflow, MVRV, Stablecoin Supply Ratio
"""

import httpx
import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta

logger = logging.getLogger("CryptoQuantClient")


class CryptoQuantClient:
    """
    CryptoQuant API Client for on-chain analytics.
    FREE tier available with rate limits.
    
    Docs: https://cryptoquant.com/docs
    """
    
    BASE_URL = "https://api.cryptoquant.com/v1"
    
    def __init__(self, api_key: str = ""):
        self.api_key = api_key
        self.http_client = httpx.AsyncClient(timeout=30.0)
        self.demo_mode = not api_key
        
        if self.demo_mode:
            logger.warning("⚠️ CryptoQuant API key not provided. Using demo/fallback data.")
    
    async def _request(self, endpoint: str, params: Dict = None) -> Dict:
        """Make authenticated request to CryptoQuant API"""
        if self.demo_mode:
            return self._get_demo_data(endpoint)
        
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        
        try:
            url = f"{self.BASE_URL}{endpoint}"
            response = await self.http_client.get(url, headers=headers, params=params)
            response.raise_for_status()
            return response.json()
        except Exception as e:
            logger.error(f"❌ CryptoQuant API error: {e}")
            return self._get_demo_data(endpoint)
    
    def _get_demo_data(self, endpoint: str) -> Dict:
        """Return demo data when API is unavailable"""
        if "netflow" in endpoint:
            return {
                "status": "demo",
                "data": {
                    "netflow_total": -15420.5,  # Negative = outflow (bullish)
                    "inflow_24h": 8520.3,
                    "outflow_24h": 23940.8,
                    "netflow_7d": -45230.2,
                    "trend": "outflow"
                }
            }
        elif "mvrv" in endpoint:
            return {
                "status": "demo",
                "data": {
                    "mvrv": 1.85,
                    "mvrv_z_score": 0.42
                }
            }
        elif "stablecoin" in endpoint:
            return {
                "status": "demo",
                "data": {
                    "ssr": 12.5,  # Stablecoin Supply Ratio
                    "ssr_change_24h": 2.3
                }
            }
        return {"status": "demo", "data": {}}
    
    async def get_exchange_netflow(self, symbol: str = "btc") -> Dict[str, Any]:
        """
        Get exchange netflow (inflow - outflow).
        
        Negative netflow = coins leaving exchanges = BULLISH (hodlers accumulating)
        Positive netflow = coins entering exchanges = BEARISH (preparing to sell)
        """
        symbol = symbol.lower().replace("usdt", "").replace("usd", "")
        
        try:
            # Try to get real data
            data = await self._request(f"/{symbol}/exchange-flows/netflow")
            
            if data.get("status") == "demo":
                netflow_data = data["data"]
            else:
                # Parse real API response
                netflow_data = data.get("result", data.get("data", {}))
            
            netflow_total = netflow_data.get("netflow_total", 0)
            inflow = netflow_data.get("inflow_24h", 0)
            outflow = netflow_data.get("outflow_24h", 0)
            
            # Determine signal
            if netflow_total < -10000:
                signal = "STRONG_ACCUMULATION"
                interpretation = "Massive outflows = Strong accumulation by holders"
            elif netflow_total < -1000:
                signal = "ACCUMULATION"
                interpretation = "Significant outflows = Coins moving to cold storage"
            elif netflow_total > 10000:
                signal = "STRONG_DISTRIBUTION"
                interpretation = "Massive inflows = Preparing for large sell-off"
            elif netflow_total > 1000:
                signal = "DISTRIBUTION"
                interpretation = "Significant inflows = Potential sell pressure"
            else:
                signal = "NEUTRAL"
                interpretation = "Balanced flows = No clear direction"
            
            return {
                "symbol": symbol.upper(),
                "netflow_24h": netflow_total,
                "inflow_24h": inflow,
                "outflow_24h": outflow,
                "netflow_7d": netflow_data.get("netflow_7d", netflow_total * 7),
                "trend": netflow_data.get("trend", "outflow" if netflow_total < 0 else "inflow"),
                "signal": signal,
                "interpretation": interpretation,
                "bullish_indicator": netflow_total < 0  # Outflow is bullish
            }
            
        except Exception as e:
            logger.error(f"❌ Exchange netflow error: {e}")
            return {
                "symbol": symbol.upper(),
                "netflow_24h": 0,
                "signal": "UNKNOWN",
                "error": str(e)
            }
    
    async def get_mvrv_ratio(self, symbol: str = "btc") -> Dict[str, Any]:
        """
        Get MVRV (Market Value to Realized Value) ratio.
        
        MVRV > 3.5: Market extremely overvalued = SELL signal
        MVRV > 2.5: Market overvalued = Caution
        MVRV 1.0-2.5: Fair value range
        MVRV < 1.0: Market undervalued = BUY signal
        MVRV < 0.8: Extreme undervaluation = Strong BUY
        """
        symbol = symbol.lower().replace("usdt", "").replace("usd", "")
        
        try:
            data = await self._request(f"/{symbol}/market-indicator/mvrv")
            
            if data.get("status") == "demo":
                mvrv_data = data["data"]
            else:
                mvrv_data = data.get("result", data.get("data", {}))
            
            mvrv = mvrv_data.get("mvrv", 1.5)
            mvrv_z = mvrv_data.get("mvrv_z_score", 0)
            
            # Determine signal and phase
            if mvrv > 3.5:
                signal = "EXTREME_OVERVALUED"
                phase = "EUPHORIA"
                interpretation = "Market extremely overvalued - Historical top zone"
                action = "SELL / Take Profits"
            elif mvrv > 2.5:
                signal = "OVERVALUED"
                phase = "GREED"
                interpretation = "Market overvalued - Reduce exposure"
                action = "REDUCE / Tighten Stops"
            elif mvrv > 1.5:
                signal = "FAIR_VALUE_HIGH"
                phase = "OPTIMISM"
                interpretation = "Market in upper fair value - Monitor closely"
                action = "HOLD"
            elif mvrv > 1.0:
                signal = "FAIR_VALUE"
                phase = "NEUTRAL"
                interpretation = "Market at fair value"
                action = "HOLD / Accumulate"
            elif mvrv > 0.8:
                signal = "UNDERVALUED"
                phase = "FEAR"
                interpretation = "Market undervalued - Accumulation zone"
                action = "BUY"
            else:
                signal = "EXTREME_UNDERVALUED"
                phase = "CAPITULATION"
                interpretation = "Market extremely undervalued - Historical bottom zone"
                action = "STRONG BUY"
            
            return {
                "symbol": symbol.upper(),
                "mvrv": round(mvrv, 3),
                "mvrv_z_score": round(mvrv_z, 3),
                "signal": signal,
                "market_phase": phase,
                "interpretation": interpretation,
                "recommended_action": action,
                "overvalued": mvrv > 2.5,
                "undervalued": mvrv < 1.0
            }
            
        except Exception as e:
            logger.error(f"❌ MVRV ratio error: {e}")
            return {
                "symbol": symbol.upper(),
                "mvrv": None,
                "signal": "UNKNOWN",
                "error": str(e)
            }
    
    async def get_stablecoin_supply_ratio(self) -> Dict[str, Any]:
        """
        Get Stablecoin Supply Ratio (SSR).
        
        SSR = BTC Market Cap / Stablecoin Market Cap
        
        Low SSR: Lots of stablecoins relative to BTC = Buying power ready = BULLISH
        High SSR: Few stablecoins relative to BTC = Less buying power = BEARISH
        """
        try:
            data = await self._request("/btc/stablecoin/supply-ratio")
            
            if data.get("status") == "demo":
                ssr_data = data["data"]
            else:
                ssr_data = data.get("result", data.get("data", {}))
            
            ssr = ssr_data.get("ssr", 12.5)
            ssr_change = ssr_data.get("ssr_change_24h", 0)
            
            # Determine signal
            if ssr < 5:
                signal = "EXTREME_BUYING_POWER"
                interpretation = "Massive stablecoin reserves = Strong buying potential"
            elif ssr < 10:
                signal = "HIGH_BUYING_POWER"
                interpretation = "Significant stablecoins on sidelines = Bullish"
            elif ssr < 15:
                signal = "MODERATE_BUYING_POWER"
                interpretation = "Normal stablecoin levels"
            elif ssr < 20:
                signal = "LOW_BUYING_POWER"
                interpretation = "Limited dry powder = Less fuel for rally"
            else:
                signal = "DEPLETED_BUYING_POWER"
                interpretation = "Very low stablecoin reserves = Bearish"
            
            return {
                "ssr": round(ssr, 2),
                "ssr_change_24h_pct": round(ssr_change, 2),
                "signal": signal,
                "interpretation": interpretation,
                "buying_power": "HIGH" if ssr < 10 else "MODERATE" if ssr < 15 else "LOW",
                "bullish_indicator": ssr < 12
            }
            
        except Exception as e:
            logger.error(f"❌ Stablecoin Supply Ratio error: {e}")
            return {
                "ssr": None,
                "signal": "UNKNOWN",
                "error": str(e)
            }
    
    async def get_full_analysis(self, symbol: str = "btc") -> Dict[str, Any]:
        """Get complete CryptoQuant on-chain analysis"""
        
        # Fetch all metrics in parallel
        import asyncio
        netflow, mvrv, ssr = await asyncio.gather(
            self.get_exchange_netflow(symbol),
            self.get_mvrv_ratio(symbol),
            self.get_stablecoin_supply_ratio(),
            return_exceptions=True
        )
        
        # Handle exceptions
        if isinstance(netflow, Exception):
            netflow = {"signal": "UNKNOWN", "error": str(netflow)}
        if isinstance(mvrv, Exception):
            mvrv = {"signal": "UNKNOWN", "error": str(mvrv)}
        if isinstance(ssr, Exception):
            ssr = {"signal": "UNKNOWN", "error": str(ssr)}
        
        # Calculate combined signal
        bullish_count = 0
        bearish_count = 0
        
        # Netflow analysis
        if netflow.get("bullish_indicator"):
            bullish_count += 1
        elif netflow.get("signal") in ["DISTRIBUTION", "STRONG_DISTRIBUTION"]:
            bearish_count += 1
        
        # MVRV analysis
        if mvrv.get("undervalued"):
            bullish_count += 1
        elif mvrv.get("overvalued"):
            bearish_count += 1
        
        # SSR analysis
        if ssr.get("bullish_indicator"):
            bullish_count += 1
        elif ssr.get("buying_power") == "LOW":
            bearish_count += 1
        
        # Combined signal
        if bullish_count >= 2:
            combined_signal = "BULLISH"
            confidence = bullish_count / 3 * 100
        elif bearish_count >= 2:
            combined_signal = "BEARISH"
            confidence = bearish_count / 3 * 100
        else:
            combined_signal = "NEUTRAL"
            confidence = 50
        
        # Generate summary
        summary_parts = []
        if netflow.get("signal"):
            summary_parts.append(f"Exchange Flow: {netflow.get('signal')}")
        if mvrv.get("signal"):
            summary_parts.append(f"MVRV: {mvrv.get('signal')} (Phase: {mvrv.get('market_phase', 'N/A')})")
        if ssr.get("signal"):
            summary_parts.append(f"Stablecoin Ratio: {ssr.get('signal')}")
        
        summary = f"""📊 CryptoQuant On-Chain Analysis ({symbol.upper()}):
• {' | '.join(summary_parts)}
• Combined Signal: {combined_signal} ({confidence:.0f}% confidence)
• Bullish Factors: {bullish_count}/3 | Bearish Factors: {bearish_count}/3"""
        
        return {
            "symbol": symbol.upper(),
            "exchange_netflow": netflow,
            "mvrv": mvrv,
            "stablecoin_ratio": ssr,
            "combined_signal": combined_signal,
            "confidence": confidence,
            "bullish_factors": bullish_count,
            "bearish_factors": bearish_count,
            "summary": summary,
            "timestamp": datetime.utcnow().isoformat()
        }
    
    async def close(self):
        """Close HTTP client"""
        await self.http_client.aclose()


# Singleton instance
_cryptoquant_client: Optional[CryptoQuantClient] = None


async def get_cryptoquant_client(api_key: str = "") -> CryptoQuantClient:
    """Get or create CryptoQuant client instance"""
    global _cryptoquant_client
    if _cryptoquant_client is None:
        _cryptoquant_client = CryptoQuantClient(api_key)
    return _cryptoquant_client

