"""
Glassnode API Client for ASE Fund
Fetches advanced on-chain metrics: SOPR, NUPL, LTH/STH Ratio, Hash Rate, Active Addresses
Requires paid subscription ($29/m starter)
"""

import httpx
import logging
from typing import Dict, Any, Optional
from datetime import datetime, timedelta

logger = logging.getLogger("GlassnodeClient")


class GlassnodeClient:
    """
    Glassnode API Client for advanced on-chain analytics.
    
    Pricing: $29/m (Starter) - $799/m (Professional)
    Docs: https://docs.glassnode.com/
    """
    
    BASE_URL = "https://api.glassnode.com/v1/metrics"
    
    def __init__(self, api_key: str = ""):
        self.api_key = api_key
        self.http_client = httpx.AsyncClient(timeout=30.0)
        self.demo_mode = not api_key
        
        if self.demo_mode:
            logger.warning("⚠️ Glassnode API key not provided. Using demo/fallback data.")
    
    async def _request(self, endpoint: str, params: Dict = None) -> Dict:
        """Make authenticated request to Glassnode API"""
        if self.demo_mode:
            return self._get_demo_data(endpoint)
        
        if params is None:
            params = {}
        
        params["api_key"] = self.api_key
        params["a"] = params.get("a", "BTC")  # Default asset
        params["f"] = "JSON"  # Format
        
        try:
            url = f"{self.BASE_URL}{endpoint}"
            response = await self.http_client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
            
            if isinstance(data, list) and len(data) > 0:
                return {"status": "ok", "data": data[-1]}  # Latest value
            return {"status": "ok", "data": data}
            
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 401:
                logger.error("❌ Glassnode API key invalid or expired")
            elif e.response.status_code == 429:
                logger.warning("⚠️ Glassnode rate limit hit")
            else:
                logger.error(f"❌ Glassnode API error: {e}")
            return self._get_demo_data(endpoint)
        except Exception as e:
            logger.error(f"❌ Glassnode request error: {e}")
            return self._get_demo_data(endpoint)
    
    def _get_demo_data(self, endpoint: str) -> Dict:
        """Return demo data when API is unavailable"""
        demo_data = {
            "/indicators/sopr": {"v": 1.02, "t": int(datetime.utcnow().timestamp())},
            "/indicators/net_unrealized_profit_loss": {"v": 0.45, "t": int(datetime.utcnow().timestamp())},
            "/indicators/rhodl_ratio": {"v": 12500, "t": int(datetime.utcnow().timestamp())},
            "/supply/active_more_1y_percent": {"v": 0.68, "t": int(datetime.utcnow().timestamp())},
            "/addresses/active_count": {"v": 925000, "t": int(datetime.utcnow().timestamp())},
            "/mining/hash_rate_mean": {"v": 550000000000000000000, "t": int(datetime.utcnow().timestamp())},
            "/mining/difficulty_latest": {"v": 75000000000000, "t": int(datetime.utcnow().timestamp())},
        }
        
        data = demo_data.get(endpoint, {"v": 0, "t": int(datetime.utcnow().timestamp())})
        return {"status": "demo", "data": data}
    
    async def get_sopr(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get SOPR (Spent Output Profit Ratio).
        
        SOPR > 1: Coins moved at profit = Healthy/Bullish
        SOPR = 1: Breakeven level = Key support/resistance
        SOPR < 1: Coins moved at loss = Capitulation/Bearish
        
        In bull markets: SOPR resets to 1 are buying opportunities
        In bear markets: SOPR spikes above 1 are selling opportunities
        """
        data = await self._request("/indicators/sopr", {"a": symbol})
        
        if data.get("status") == "demo":
            sopr_value = data["data"]["v"]
        else:
            sopr_value = data.get("data", {}).get("v", 1.0)
        
        # Determine signal
        if sopr_value > 1.05:
            signal = "PROFIT_TAKING"
            interpretation = "Holders selling at profit - Watch for distribution"
            market_phase = "Distribution possible"
        elif sopr_value > 1.0:
            signal = "HEALTHY_PROFIT"
            interpretation = "Modest profit taking - Healthy market"
            market_phase = "Healthy trend"
        elif sopr_value > 0.98:
            signal = "BREAKEVEN"
            interpretation = "SOPR near 1 - Key decision level"
            market_phase = "Consolidation"
        elif sopr_value > 0.95:
            signal = "MILD_LOSS"
            interpretation = "Some selling at loss - Possible support"
            market_phase = "Correction"
        else:
            signal = "CAPITULATION"
            interpretation = "Heavy selling at loss - Potential bottom"
            market_phase = "Capitulation"
        
        return {
            "symbol": symbol,
            "sopr": round(sopr_value, 4),
            "signal": signal,
            "interpretation": interpretation,
            "market_phase": market_phase,
            "at_breakeven": 0.99 <= sopr_value <= 1.01,
            "capitulation": sopr_value < 0.95,
            "profit_taking": sopr_value > 1.05
        }
    
    async def get_nupl(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get NUPL (Net Unrealized Profit/Loss).
        
        NUPL > 0.75: Euphoria/Greed - TOP signal
        NUPL 0.5-0.75: Belief - Bull market
        NUPL 0.25-0.5: Optimism - Early bull
        NUPL 0-0.25: Hope/Anxiety - Transition
        NUPL < 0: Capitulation - BOTTOM signal
        """
        data = await self._request("/indicators/net_unrealized_profit_loss", {"a": symbol})
        
        if data.get("status") == "demo":
            nupl_value = data["data"]["v"]
        else:
            nupl_value = data.get("data", {}).get("v", 0.45)
        
        # Determine phase
        if nupl_value > 0.75:
            phase = "EUPHORIA"
            signal = "EXTREME_GREED"
            interpretation = "Extreme greed - Historical top zone"
            action = "SELL / Take Profits"
        elif nupl_value > 0.5:
            phase = "BELIEF"
            signal = "GREED"
            interpretation = "Bull market belief phase"
            action = "HOLD / Trail Stops"
        elif nupl_value > 0.25:
            phase = "OPTIMISM"
            signal = "BULLISH"
            interpretation = "Optimism building - Early bull"
            action = "ACCUMULATE"
        elif nupl_value > 0:
            phase = "HOPE"
            signal = "NEUTRAL"
            interpretation = "Hope/Anxiety - Transition period"
            action = "WAIT / Small positions"
        elif nupl_value > -0.25:
            phase = "FEAR"
            signal = "BEARISH"
            interpretation = "Fear setting in - Correction"
            action = "CAUTION"
        else:
            phase = "CAPITULATION"
            signal = "EXTREME_FEAR"
            interpretation = "Capitulation - Historical bottom zone"
            action = "STRONG BUY"
        
        return {
            "symbol": symbol,
            "nupl": round(nupl_value, 4),
            "nupl_pct": round(nupl_value * 100, 2),
            "phase": phase,
            "signal": signal,
            "interpretation": interpretation,
            "recommended_action": action,
            "at_top": nupl_value > 0.75,
            "at_bottom": nupl_value < 0
        }
    
    async def get_lth_sth_ratio(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get Long-Term Holder (LTH) vs Short-Term Holder (STH) ratio.
        Uses supply held >1 year as LTH proxy.
        
        High LTH %: Strong hands dominating = Bullish long-term
        Low LTH %: Weak hands dominating = Bearish/Volatile
        """
        # Get % of supply active more than 1 year
        data = await self._request("/supply/active_more_1y_percent", {"a": symbol})
        
        if data.get("status") == "demo":
            lth_pct = data["data"]["v"]
        else:
            lth_pct = data.get("data", {}).get("v", 0.65)
        
        sth_pct = 1 - lth_pct
        ratio = lth_pct / sth_pct if sth_pct > 0 else float('inf')
        
        # Determine signal
        if lth_pct > 0.70:
            signal = "STRONG_HANDS_DOMINANT"
            interpretation = "Long-term holders dominating supply - Bullish"
            supply_shock = "HIGH"
        elif lth_pct > 0.60:
            signal = "LTH_ACCUMULATING"
            interpretation = "Healthy LTH accumulation"
            supply_shock = "MODERATE"
        elif lth_pct > 0.50:
            signal = "BALANCED"
            interpretation = "Balanced holder distribution"
            supply_shock = "LOW"
        elif lth_pct > 0.40:
            signal = "STH_RISING"
            interpretation = "Short-term speculation increasing"
            supply_shock = "NONE"
        else:
            signal = "SPECULATION_EXTREME"
            interpretation = "Extreme speculation - Weak hands dominant"
            supply_shock = "NEGATIVE"
        
        return {
            "symbol": symbol,
            "lth_supply_pct": round(lth_pct * 100, 2),
            "sth_supply_pct": round(sth_pct * 100, 2),
            "lth_sth_ratio": round(ratio, 2),
            "signal": signal,
            "interpretation": interpretation,
            "supply_shock_potential": supply_shock,
            "strong_hands_dominant": lth_pct > 0.65
        }
    
    async def get_active_addresses(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get active addresses count.
        
        Rising active addresses = Growing network usage = Bullish
        Falling active addresses = Declining interest = Bearish
        """
        data = await self._request("/addresses/active_count", {"a": symbol})
        
        if data.get("status") == "demo":
            active = data["data"]["v"]
        else:
            active = data.get("data", {}).get("v", 900000)
        
        # Interpret based on typical BTC levels
        if symbol.upper() == "BTC":
            if active > 1_100_000:
                activity = "VERY_HIGH"
                interpretation = "Extremely high network activity"
            elif active > 950_000:
                activity = "HIGH"
                interpretation = "Strong network usage"
            elif active > 800_000:
                activity = "NORMAL"
                interpretation = "Normal network activity"
            elif active > 600_000:
                activity = "LOW"
                interpretation = "Below average activity"
            else:
                activity = "VERY_LOW"
                interpretation = "Very low network usage"
        else:
            activity = "UNKNOWN"
            interpretation = "Activity level varies by asset"
        
        return {
            "symbol": symbol,
            "active_addresses": int(active),
            "active_addresses_formatted": f"{active:,.0f}",
            "activity_level": activity,
            "interpretation": interpretation,
            "bullish": active > 900_000 if symbol.upper() == "BTC" else None
        }
    
    async def get_hash_rate(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get Bitcoin hash rate and difficulty.
        
        Rising hash rate = Miners confident = Bullish
        Falling hash rate = Miner capitulation = Bearish short-term, bullish long-term
        """
        if symbol.upper() != "BTC":
            return {"symbol": symbol, "note": "Hash rate only available for BTC"}
        
        hash_data = await self._request("/mining/hash_rate_mean", {"a": "BTC"})
        diff_data = await self._request("/mining/difficulty_latest", {"a": "BTC"})
        
        if hash_data.get("status") == "demo":
            hash_rate = hash_data["data"]["v"]
        else:
            hash_rate = hash_data.get("data", {}).get("v", 500e18)
        
        if diff_data.get("status") == "demo":
            difficulty = diff_data["data"]["v"]
        else:
            difficulty = diff_data.get("data", {}).get("v", 70e12)
        
        # Convert to EH/s (exahashes)
        hash_rate_eh = hash_rate / 1e18
        difficulty_t = difficulty / 1e12
        
        # Interpret
        if hash_rate_eh > 600:
            trend = "ALL_TIME_HIGH"
            interpretation = "Hash rate at ATH - Maximum miner confidence"
        elif hash_rate_eh > 500:
            trend = "VERY_HIGH"
            interpretation = "Hash rate very high - Strong miner confidence"
        elif hash_rate_eh > 400:
            trend = "HIGH"
            interpretation = "Hash rate healthy"
        elif hash_rate_eh > 300:
            trend = "MODERATE"
            interpretation = "Hash rate moderate"
        else:
            trend = "LOW"
            interpretation = "Hash rate declining - Miner stress"
        
        return {
            "symbol": "BTC",
            "hash_rate_eh_s": round(hash_rate_eh, 2),
            "hash_rate_formatted": f"{hash_rate_eh:.1f} EH/s",
            "difficulty_t": round(difficulty_t, 2),
            "difficulty_formatted": f"{difficulty_t:.1f} T",
            "trend": trend,
            "interpretation": interpretation,
            "miner_confidence": "HIGH" if hash_rate_eh > 450 else "MODERATE" if hash_rate_eh > 350 else "LOW"
        }
    
    async def get_full_analysis(self, symbol: str = "BTC") -> Dict[str, Any]:
        """Get complete Glassnode on-chain analysis with cycle detection"""
        import asyncio
        
        # Fetch all metrics in parallel
        results = await asyncio.gather(
            self.get_sopr(symbol),
            self.get_nupl(symbol),
            self.get_lth_sth_ratio(symbol),
            self.get_active_addresses(symbol),
            self.get_hash_rate(symbol) if symbol.upper() == "BTC" else asyncio.sleep(0),
            return_exceptions=True
        )
        
        sopr = results[0] if not isinstance(results[0], Exception) else {"signal": "UNKNOWN"}
        nupl = results[1] if not isinstance(results[1], Exception) else {"signal": "UNKNOWN"}
        lth_sth = results[2] if not isinstance(results[2], Exception) else {"signal": "UNKNOWN"}
        active = results[3] if not isinstance(results[3], Exception) else {"activity_level": "UNKNOWN"}
        hash_rate = results[4] if symbol.upper() == "BTC" and not isinstance(results[4], Exception) else None
        
        # Determine market cycle phase
        bullish_signals = 0
        bearish_signals = 0
        
        # SOPR analysis
        if sopr.get("capitulation"):
            bullish_signals += 2  # Capitulation = contrarian buy
        elif sopr.get("profit_taking"):
            bearish_signals += 1
        
        # NUPL analysis
        if nupl.get("at_bottom"):
            bullish_signals += 2
        elif nupl.get("at_top"):
            bearish_signals += 2
        elif nupl.get("signal") == "BULLISH":
            bullish_signals += 1
        elif nupl.get("signal") == "BEARISH":
            bearish_signals += 1
        
        # LTH/STH analysis
        if lth_sth.get("strong_hands_dominant"):
            bullish_signals += 1
        
        # Active addresses
        if active.get("bullish"):
            bullish_signals += 1
        
        # Hash rate
        if hash_rate and hash_rate.get("miner_confidence") == "HIGH":
            bullish_signals += 1
        
        # Determine cycle phase
        if bullish_signals >= 4:
            cycle_phase = "ACCUMULATION"
            cycle_signal = "STRONG_BUY"
        elif bullish_signals >= 2 and bearish_signals <= 1:
            cycle_phase = "MARKUP"
            cycle_signal = "BUY"
        elif bearish_signals >= 4:
            cycle_phase = "DISTRIBUTION"
            cycle_signal = "SELL"
        elif bearish_signals >= 2:
            cycle_phase = "MARKDOWN"
            cycle_signal = "CAUTION"
        else:
            cycle_phase = "TRANSITION"
            cycle_signal = "NEUTRAL"
        
        summary = f"""📊 Glassnode On-Chain Analysis ({symbol}):
• SOPR: {sopr.get('sopr', 'N/A')} ({sopr.get('signal', 'N/A')})
• NUPL: {nupl.get('nupl', 'N/A')} - Phase: {nupl.get('phase', 'N/A')}
• LTH Supply: {lth_sth.get('lth_supply_pct', 'N/A')}% ({lth_sth.get('signal', 'N/A')})
• Active Addresses: {active.get('active_addresses_formatted', 'N/A')} ({active.get('activity_level', 'N/A')})
{"• Hash Rate: " + hash_rate.get('hash_rate_formatted', 'N/A') + " (" + hash_rate.get('trend', 'N/A') + ")" if hash_rate else ""}
• Cycle Phase: {cycle_phase} | Signal: {cycle_signal}
• Bullish Factors: {bullish_signals} | Bearish Factors: {bearish_signals}"""
        
        return {
            "symbol": symbol,
            "sopr": sopr,
            "nupl": nupl,
            "lth_sth_ratio": lth_sth,
            "active_addresses": active,
            "hash_rate": hash_rate,
            "cycle_phase": cycle_phase,
            "cycle_signal": cycle_signal,
            "bullish_factors": bullish_signals,
            "bearish_factors": bearish_signals,
            "summary": summary,
            "timestamp": datetime.utcnow().isoformat()
        }
    
    async def close(self):
        """Close HTTP client"""
        await self.http_client.aclose()


# Singleton instance
_glassnode_client: Optional[GlassnodeClient] = None


async def get_glassnode_client(api_key: str = "") -> GlassnodeClient:
    """Get or create Glassnode client instance"""
    global _glassnode_client
    if _glassnode_client is None:
        _glassnode_client = GlassnodeClient(api_key)
    return _glassnode_client

