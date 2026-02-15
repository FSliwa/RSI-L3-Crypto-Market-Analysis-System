"""
Coinglass API Client for ASE Investment Funds - FIXED VERSION
Fetches derivatives data: funding rates, open interest, liquidations, long/short ratios

API Key: aa36cd1ee0544d4e94b3183fd53c83ea
API Docs: https://coinglass.com/

FIXED ISSUES:
- Added required 'time_type' parameter to endpoints that need it
- Removed non-existent endpoints (liquidation_map, etc.)
- Using correct /liquidation_history endpoint
"""

import logging
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from datetime import datetime

import httpx

logger = logging.getLogger("CoinglassClient")


@dataclass
class LiquidationData:
    """Liquidation data from Coinglass"""
    symbol: str
    long_liquidations_usd_24h: float
    short_liquidations_usd_24h: float
    total_liquidations_usd_24h: float
    dominant_side: str  # 'long' or 'short' - which side got liquidated more
    timestamp: datetime


@dataclass
class FundingRateData:
    """Funding rate data"""
    symbol: str
    oi_weighted_rate: float
    oi_weighted_rate_pct: float
    annualized_rate_pct: float
    sentiment: str
    signal: str
    exchanges: List[Dict]
    timestamp: datetime


class CoinglassClient:
    """
    Coinglass API Client for derivatives data
    
    Working Endpoints (tested 2025-01-26):
    - /funding - funding rates (no params required)
    - /open_interest - OI data (no params required) 
    - /perpetual_market - market data (symbol required)
    - /long_short - L/S ratio (symbol + time_type required)
    - /liquidation_history - liquidations (symbol + time_type required)
    """
    
    BASE_URL = "https://open-api.coinglass.com/public/v2"
    
    def __init__(self, api_key: str = None):
        self.api_key = api_key or "aa36cd1ee0544d4e94b3183fd53c83ea"
        self._http_client: Optional[httpx.AsyncClient] = None
        
    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=30.0)
        return self._http_client
    
    async def close(self):
        """Close the HTTP client"""
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()
            self._http_client = None
    
    def _get_headers(self) -> Dict[str, str]:
        return {
            "accept": "application/json",
            "coinglassSecret": self.api_key
        }
    
    async def get_funding_rate(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get funding rate data across exchanges.
        Endpoint: /funding (no extra params needed, but filters by symbol)
        """
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/funding",
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("code") == "0":
                    all_data = data.get("data", [])
                    
                    # Find our symbol
                    symbol_data = None
                    for item in all_data:
                        if item.get("symbol") == symbol:
                            symbol_data = item
                            break
                    
                    if not symbol_data:
                        logger.warning(f"Symbol {symbol} not found in funding data")
                        return self._default_funding_response()
                    
                    # Get exchanges list from uMarginList (USDT-margined perpetuals)
                    exchanges = symbol_data.get("uMarginList", [])
                    
                    # Calculate simple average funding rate (no OI data in this endpoint)
                    total_rate = 0
                    valid_exchanges = 0
                    
                    for ex in exchanges:
                        rate = ex.get("rate")
                        if rate is not None:
                            total_rate += float(rate)
                            valid_exchanges += 1
                    
                    # Average funding rate (already in percentage form e.g., 0.01 = 0.01%)
                    avg_rate = total_rate / valid_exchanges if valid_exchanges > 0 else 0
                    avg_rate_decimal = avg_rate / 100  # Convert to decimal (0.01% -> 0.0001)
                    
                    # Annualized funding rate (8h funding * 3 * 365)
                    annualized_rate = avg_rate_decimal * 3 * 365 * 100  # Back to percentage
                    
                    # Interpret funding rate (rate is in percentage like 0.01 = 0.01%)
                    if avg_rate > 0.01:  # > 0.01% per 8h
                        sentiment = "bullish_crowded"
                        signal = "SHORT_OPPORTUNITY"
                    elif avg_rate > 0.005:
                        sentiment = "mildly_bullish"
                        signal = "MILD_SHORT_BIAS"
                    elif avg_rate < -0.01:
                        sentiment = "bearish_crowded"
                        signal = "LONG_OPPORTUNITY"
                    elif avg_rate < -0.005:
                        sentiment = "mildly_bearish"
                        signal = "MILD_LONG_BIAS"
                    else:
                        sentiment = "neutral"
                        signal = "NEUTRAL"
                    
                    # Get price from symbol data
                    current_price = float(symbol_data.get("uPrice", 0))
                    
                    return {
                        "symbol": symbol,
                        "avg_rate_pct": round(avg_rate, 6),  # e.g., 0.0057%
                        "avg_rate_decimal": round(avg_rate_decimal, 8),
                        "annualized_rate_pct": round(annualized_rate, 2),
                        "sentiment": sentiment,
                        "signal": signal,
                        "current_price": current_price,
                        "exchanges_count": valid_exchanges,
                        "top_exchanges": [
                            {
                                "name": ex.get("exchangeName"),
                                "rate": ex.get("rate"),
                                "next_funding": ex.get("nextFundingTime")
                            }
                            for ex in exchanges[:5]
                        ],
                        "timestamp": datetime.utcnow().isoformat()
                    }
                    
            logger.warning(f"Coinglass funding API error: {response.status_code}")
            return self._default_funding_response()
            
        except Exception as e:
            logger.error(f"❌ Coinglass funding error: {e}")
            return self._default_funding_response()
    
    def _default_funding_response(self) -> Dict[str, Any]:
        return {
            "symbol": "BTC",
            "avg_rate_pct": 0,
            "avg_rate_decimal": 0,
            "annualized_rate_pct": 0,
            "sentiment": "unknown",
            "signal": "NO_DATA",
            "current_price": 0,
            "exchanges_count": 0,
            "top_exchanges": [],
            "timestamp": datetime.utcnow().isoformat()
        }
    
    async def get_open_interest(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get aggregated open interest data.
        Endpoint: /open_interest (REQUIRES symbol)
        """
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/open_interest",
                params={"symbol": symbol},  # REQUIRED!
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("code") == "0":
                    all_data = data.get("data", [])
                    
                    # First item with exchangeName="All" is aggregated
                    if all_data and len(all_data) > 0:
                        symbol_data = all_data[0]  # First is aggregate
                        
                        return {
                            "symbol": symbol,
                            "open_interest_usd": float(symbol_data.get("openInterest", 0)),
                            "open_interest_amount": float(symbol_data.get("openInterestAmount", 0)),
                            "change_1h_pct": float(symbol_data.get("h1OIChangePercent", 0)),
                            "change_4h_pct": float(symbol_data.get("h4OIChangePercent", 0)),
                            "change_24h_pct": float(symbol_data.get("h24Change", 0)),
                            "volume_24h_usd": float(symbol_data.get("volUsd", 0)),
                            "avg_funding_rate": float(symbol_data.get("avgFundingRate", 0)),
                            "oi_vol_ratio": float(symbol_data.get("oiVolRadio", 0)),
                            "timestamp": datetime.utcnow().isoformat()
                        }
                else:
                    logger.warning(f"Coinglass OI API error: {data.get('msg')}")
                    
            return {}
            
        except Exception as e:
            logger.error(f"❌ Coinglass OI error: {e}")
            return {}
    
    async def get_long_short_ratio(self, symbol: str = "BTC", time_type: str = "h1") -> Dict[str, Any]:
        """
        Get long/short ratio across exchanges.
        Endpoint: /long_short (REQUIRES symbol + time_type)
        
        Args:
            symbol: BTC, ETH, etc.
            time_type: h1, h4, h12, h24 (time period)
        """
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/long_short",
                params={
                    "symbol": symbol,
                    "time_type": time_type  # REQUIRED!
                },
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("code") == "0":
                    ls_data = data.get("data", [])
                    
                    # First item is aggregated
                    if ls_data and len(ls_data) > 0:
                        first = ls_data[0]
                        return {
                            "symbol": symbol,
                            "time_type": time_type,
                            "long_rate": float(first.get("longRate", 50)),
                            "short_rate": float(first.get("shortRate", 50)),
                            "long_vol_usd": float(first.get("longVolUsd", 0)),
                            "short_vol_usd": float(first.get("shortVolUsd", 0)),
                            "total_vol_usd": float(first.get("totalVolUsd", 0)),
                            "exchanges": first.get("list", [])[:5],
                            "sentiment": "bullish" if first.get("longRate", 50) > 55 else ("bearish" if first.get("longRate", 50) < 45 else "neutral"),
                            "timestamp": datetime.utcnow().isoformat()
                        }
                        
            logger.warning(f"Coinglass L/S API error: {response.status_code}")
            return {"long_rate": 50, "short_rate": 50, "sentiment": "unknown"}
            
        except Exception as e:
            logger.error(f"❌ Coinglass L/S error: {e}")
            return {"long_rate": 50, "short_rate": 50, "sentiment": "unknown"}
    
    async def get_liquidation_history(self, symbol: str = "BTC", time_type: str = "h4") -> Dict[str, Any]:
        """
        Get historical liquidation data.
        Endpoint: /liquidation_history (REQUIRES symbol + time_type)
        
        Args:
            symbol: BTC, ETH, etc.
            time_type: h1, h4, h12 (NOTE: h24 often returns empty!)
            
        Response structure:
        - buyVolUsd = LONG liquidations (longs get liquidated when price drops)
        - sellVolUsd = SHORT liquidations (shorts get liquidated when price rises)
        """
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/liquidation_history",
                params={
                    "symbol": symbol,
                    "time_type": time_type  # REQUIRED! Use h4, h24 returns empty
                },
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("code") == "0":
                    liq_data = data.get("data", [])
                    
                    if liq_data:
                        total_long = 0  # buyVolUsd = long liquidations
                        total_short = 0  # sellVolUsd = short liquidations
                        
                        for entry in liq_data:
                            total_long += float(entry.get("buyVolUsd", 0))
                            total_short += float(entry.get("sellVolUsd", 0))
                        
                        total = total_long + total_short
                        dominant = "long" if total_long > total_short else "short"
                        
                        return {
                            "symbol": symbol,
                            "time_type": time_type,
                            "long_liquidations_usd": total_long,
                            "short_liquidations_usd": total_short,
                            "total_liquidations_usd": total,
                            "dominant_side": dominant,
                            "long_pct": round(total_long / total * 100, 1) if total > 0 else 0,
                            "short_pct": round(total_short / total * 100, 1) if total > 0 else 0,
                            "data_points": len(liq_data),
                            "timestamp": datetime.utcnow().isoformat()
                        }
                    else:
                        logger.info(f"Coinglass liquidations: no data for {symbol} {time_type}")
                        return {
                            "symbol": symbol,
                            "time_type": time_type,
                            "long_liquidations_usd": 0,
                            "short_liquidations_usd": 0,
                            "total_liquidations_usd": 0,
                            "dominant_side": "none",
                            "long_pct": 0,
                            "short_pct": 0,
                            "data_points": 0,
                            "timestamp": datetime.utcnow().isoformat()
                        }
                        
            logger.warning(f"Coinglass liquidations API error: {response.status_code}")
            return {}
            
        except Exception as e:
            logger.error(f"❌ Coinglass liquidations error: {e}")
            return {}
    
    async def get_perpetual_market(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get perpetual market data (prices, volumes, funding).
        Endpoint: /perpetual_market (REQUIRES symbol)
        Response: {"data": {"BTC": [list of exchanges]}}
        """
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/perpetual_market",
                params={"symbol": symbol},
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("code") == "0":
                    # Data structure: {"data": {"BTC": [exchanges]}}
                    all_data = data.get("data", {})
                    
                    # Get symbol's exchange list
                    exchanges = all_data.get(symbol, [])
                    
                    if exchanges and isinstance(exchanges, list):
                        # Aggregate from all exchanges
                        total_volume = 0
                        total_oi = 0
                        prices = []
                        
                        for ex in exchanges:
                            if isinstance(ex, dict):
                                total_volume += float(ex.get("totalVolUsd", 0))
                                total_oi += float(ex.get("openInterest", 0))
                                if ex.get("price"):
                                    prices.append(float(ex.get("price")))
                        
                        avg_price = sum(prices) / len(prices) if prices else 0
                        
                        # Get top exchange data
                        top_ex = exchanges[0] if exchanges else {}
                        
                        return {
                            "symbol": symbol,
                            "average_price": avg_price,
                            "total_volume_24h": total_volume,
                            "total_open_interest": total_oi,
                            "price_change_pct": float(top_ex.get("priceChangePercent", 0)),
                            "high_24h": float(top_ex.get("highPrice", 0)),
                            "low_24h": float(top_ex.get("lowPrice", 0)),
                            "funding_rate": float(top_ex.get("fundingRate", 0)),
                            "exchanges_count": len(exchanges),
                            "top_exchanges": [
                                {
                                    "name": ex.get("exchangeName"),
                                    "price": ex.get("price"),
                                    "volume": ex.get("totalVolUsd"),
                                    "oi": ex.get("openInterest"),
                                    "funding": ex.get("fundingRate")
                                }
                                for ex in exchanges[:5]
                            ],
                            "timestamp": datetime.utcnow().isoformat()
                        }
                        
            logger.warning(f"Coinglass market API error: {response.status_code}")
            return {}
            
        except Exception as e:
            logger.error(f"❌ Coinglass market error: {e}")
            return {}
    
    async def get_comprehensive_data(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get all available data for a symbol.
        Combines: funding, OI, L/S ratio, liquidations, market data.
        """
        try:
            import asyncio
            
            # Fetch all data in parallel
            funding, oi, ls_ratio, liquidations, market = await asyncio.gather(
                self.get_funding_rate(symbol),
                self.get_open_interest(symbol),
                self.get_long_short_ratio(symbol, "h1"),
                self.get_liquidation_history(symbol, "h4"),  # h4 has data, h24 is often empty
                self.get_perpetual_market(symbol),
                return_exceptions=True
            )
            
            # Handle exceptions
            if isinstance(funding, Exception):
                funding = self._default_funding_response()
            if isinstance(oi, Exception):
                oi = {}
            if isinstance(ls_ratio, Exception):
                ls_ratio = {"long_rate": 50, "short_rate": 50}
            if isinstance(liquidations, Exception):
                liquidations = {}
            if isinstance(market, Exception):
                market = {}
            
            # Calculate overall market sentiment
            signals = []
            
            # Funding signal
            if funding.get("signal") == "SHORT_OPPORTUNITY":
                signals.append(-1)  # bearish for price
            elif funding.get("signal") == "LONG_OPPORTUNITY":
                signals.append(1)  # bullish for price
            else:
                signals.append(0)
            
            # L/S ratio signal
            long_rate = ls_ratio.get("long_rate", 50)
            if long_rate > 60:
                signals.append(-1)  # too many longs = bearish
            elif long_rate < 40:
                signals.append(1)  # too many shorts = bullish
            else:
                signals.append(0)
            
            # Liquidation signal
            if liquidations.get("dominant_side") == "long" and liquidations.get("long_pct", 0) > 70:
                signals.append(-1)  # massive long liquidations = bearish
            elif liquidations.get("dominant_side") == "short" and liquidations.get("short_pct", 0) > 70:
                signals.append(1)  # massive short liquidations = bullish
            else:
                signals.append(0)
            
            avg_signal = sum(signals) / len(signals) if signals else 0
            
            if avg_signal > 0.3:
                overall = "BULLISH"
            elif avg_signal < -0.3:
                overall = "BEARISH"
            else:
                overall = "NEUTRAL"
            
            return {
                "symbol": symbol,
                "overall_sentiment": overall,
                "signal_score": round(avg_signal, 2),
                "funding": funding,
                "open_interest": oi,
                "long_short_ratio": ls_ratio,
                "liquidations": liquidations,
                "market": market,
                "analysis": {
                    "funding_signal": funding.get("signal", "NO_DATA"),
                    "ls_sentiment": ls_ratio.get("sentiment", "unknown"),
                    "liq_dominant": liquidations.get("dominant_side", "unknown")
                },
                "timestamp": datetime.utcnow().isoformat()
            }
            
        except Exception as e:
            logger.error(f"❌ Coinglass comprehensive error: {e}")
            return {"error": str(e)}

    # ===========================================
    # SUMMARY FOR COUNCIL PROMPTS
    # ===========================================
    
    async def get_derivatives_summary(self, symbol: str = "BTC") -> str:
        """
        Generate a text summary for council prompts.
        Returns formatted string for LLM analysis.
        """
        data = await self.get_comprehensive_data(symbol)
        
        if data.get("error"):
            return f"⚠️ Coinglass data unavailable: {data['error']}"
        
        funding = data.get("funding", {})
        oi = data.get("open_interest", {})
        ls = data.get("long_short_ratio", {})
        liq = data.get("liquidations", {})
        market = data.get("market", {})
        
        summary = f"""
📊 COINGLASS DERIVATIVES DATA ({symbol})
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

💰 FUNDING RATE:
   • Average Rate: {funding.get('avg_rate_pct', 0):.4f}%
   • Annualized: {funding.get('annualized_rate_pct', 0):.2f}%
   • Signal: {funding.get('signal', 'N/A')}
   • Sentiment: {funding.get('sentiment', 'N/A')}
   • Price: ${funding.get('current_price', 0):,.2f}

📈 OPEN INTEREST:
   • Total: ${oi.get('open_interest_usd', 0):,.0f}
   • 1h Change: {oi.get('change_1h_pct', 0):.2f}%
   • 24h Change: {oi.get('change_24h_pct', 0):.2f}%
   • Volume 24h: ${oi.get('volume_24h_usd', 0):,.0f}

⚖️ LONG/SHORT RATIO ({ls.get('time_type', '1h')}):
   • Longs: {ls.get('long_rate', 50):.1f}%
   • Shorts: {ls.get('short_rate', 50):.1f}%
   • Sentiment: {ls.get('sentiment', 'N/A')}

🔥 LIQUIDATIONS ({liq.get('time_type', '24h')}):
   • Long Liqs: ${liq.get('long_liquidations_usd', 0):,.0f} ({liq.get('long_pct', 0):.1f}%)
   • Short Liqs: ${liq.get('short_liquidations_usd', 0):,.0f} ({liq.get('short_pct', 0):.1f}%)
   • Dominant: {liq.get('dominant_side', 'N/A')}

📉 MARKET DATA:
   • 24h High: ${market.get('high_24h', 0):,.2f}
   • 24h Low: ${market.get('low_24h', 0):,.2f}
   • Price Change: {market.get('price_change_pct', 0):.2f}%

🎯 OVERALL SIGNAL: {data.get('overall_sentiment', 'NEUTRAL')} (score: {data.get('signal_score', 0):.2f})
"""
        return summary.strip()


# Test function
async def test_client():
    """Test the fixed Coinglass client"""
    client = CoinglassClient()
    
    print("Testing BTC...")
    summary = await client.get_derivatives_summary("BTC")
    print(summary)
    
    print("\n\nTesting ETH...")
    summary = await client.get_derivatives_summary("ETH")
    print(summary)
    
    await client.close()


if __name__ == "__main__":
    import asyncio
    asyncio.run(test_client())
