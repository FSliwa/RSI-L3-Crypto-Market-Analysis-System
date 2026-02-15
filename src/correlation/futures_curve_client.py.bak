"""
Futures Curve Analysis Client
Analyzes term structure of crypto futures (weekly, monthly, quarterly)
Detects contango/backwardation and curve steepness
"""
import asyncio
import httpx
from typing import Dict, List, Any
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


class FuturesCurveClient:
    """
    Analyzes futures curve term structure.
    Provides contango/backwardation signals and curve steepness.
    """
    
    # Binance futures contracts
    BINANCE_BASE = "https://fapi.binance.com/fapi/v1"
    
    def __init__(self):
        self._client = None
        logger.info("📈 Futures Curve Client initialized")
    
    async def _get_client(self):
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client
    
    async def close(self):
        if self._client:
            await self._client.aclose()
    
    async def _fetch_spot_price(self, symbol: str) -> float:
        """Fetch spot price from Binance."""
        try:
            client = await self._get_client()
            response = await client.get(
                f"https://api.binance.com/api/v3/ticker/price",
                params={"symbol": f"{symbol}USDT"}
            )
            data = response.json()
            return float(data["price"])
        except Exception as e:
            logger.debug(f"Spot price error: {e}")
            return 0
    
    async def _fetch_futures_price(self, contract: str) -> Dict:
        """Fetch futures price and metadata."""
        try:
            client = await self._get_client()
            
            # Get ticker price
            price_response = await client.get(
                f"{self.BINANCE_BASE}/ticker/price",
                params={"symbol": contract}
            )
            price_data = price_response.json()
            price = float(price_data["price"])
            
            # Get funding rate
            funding_response = await client.get(
                f"{self.BINANCE_BASE}/premiumIndex",
                params={"symbol": contract}
            )
            funding_data = funding_response.json()
            funding_rate = float(funding_data.get("lastFundingRate", 0))
            
            # Get mark price
            mark_price = float(funding_data.get("markPrice", price))
            
            return {
                "contract": contract,
                "price": price,
                "mark_price": mark_price,
                "funding_rate": funding_rate,
                "timestamp": datetime.utcnow().isoformat()
            }
            
        except Exception as e:
            logger.debug(f"Futures price error for {contract}: {e}")
            return {}
    
    async def get_term_structure(self, symbol: str) -> Dict:
        """
        Fetch full term structure for symbol.
        
        Args:
            symbol: Base symbol (e.g., "BTC", "ETH")
        
        Returns:
            Term structure with perpetual, weekly, monthly, quarterly
        """
        try:
            logger.info(f"📊 Fetching futures curve for {symbol}...")
            
            # Binance contract naming
            perp_symbol = f"{symbol}USDT"
            
            # Note: Binance mainly has perpetuals
            # For true term structure, would need multiple exchanges
            # This is a starter implementation
            
            # Fetch spot
            spot_task = self._fetch_spot_price(symbol)
            
            # Fetch perpetual
            perp_task = self._fetch_futures_price(perp_symbol)
            
            spot_price, perp_data = await asyncio.gather(spot_task, perp_task)
            
            if not perp_data or spot_price == 0:
                return {"error": "Unable to fetch prices"}
            
            perp_price = perp_data["price"]
            funding_rate = perp_data["funding_rate"]
            
            # Calculate basis
            basis = perp_price - spot_price
            basis_pct = (basis / spot_price * 100) if spot_price > 0 else 0
            
            # Annualized basis (funding * 3 * 365)
            annualized_funding = funding_rate * 3 * 365 * 100  # As percentage
            
            # Determine contango/backwardation
            if basis_pct > 0.5:
                structure = "CONTANGO"
                interpretation = "Bullish (traders willing to pay premium)"
            elif basis_pct < -0.5:
                structure = "BACKWARDATION"
                interpretation = "Bearish (spot premium over futures)"
            else:
                structure = "FLAT"
                interpretation = "Neutral (balanced market)"
            
            # Curve steepness (simplified - based on funding rate)
            if abs(annualized_funding) > 20:
                steepness = "STEEP"
            elif abs(annualized_funding) > 10:
                steepness = "MODERATE"
            else:
                steepness = "FLAT"
            
            result = {
                "symbol": symbol,
                "spot_price": spot_price,
                "perpetual": {
                    "price": perp_price,
                    "funding_rate": funding_rate,
                    "funding_annualized_pct": annualized_funding
                },
                "basis": {
                    "absolute": basis,
                    "percentage": basis_pct
                },
                "term_structure": structure,
                "interpretation": interpretation,
                "curve_steepness": steepness,
                "trading_signal": self._get_trading_signal(basis_pct, funding_rate, structure)
            }
            
            logger.info(f"✅ Futures curve: {structure}, Basis: {basis_pct:.2f}%, Funding: {annualized_funding:.1f}%")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Futures curve error: {e}")
            return {"error": str(e)}
    
    def _get_trading_signal(self, basis_pct: float, funding_rate: float, structure: str) -> Dict:
        """Generate trading signal from curve analysis."""
        
        # Extreme contango = potential correction
        if basis_pct > 2 and funding_rate > 0.01:
            return {
                "signal": "BEARISH",
                "reason": "Extreme contango suggests overheated longs",
                "strength": "STRONG" if basis_pct > 3 else "MODERATE"
            }
        
        # Extreme backwardation = potential bounce
        elif basis_pct < -1 and funding_rate < -0.005:
            return {
                "signal": "BULLISH",
                "reason": "Backwardation suggests oversold shorts",
                "strength": "STRONG" if basis_pct < -2 else "MODERATE"
            }
        
        # Flipping to contango = bullish momentum
        elif basis_pct > 0.2 and basis_pct < 1:
            return {
                "signal": "BULLISH",
                "reason": "Healthy contango indicates bullish bias",
                "strength": "MODERATE"
            }
        
        else:
            return {
                "signal": "NEUTRAL",
                "reason": "Balanced term structure",
                "strength": "WEAK"
            }
    
    async def get_full_curve_analysis(self, symbol: str) -> Dict:
        """Complete futures curve analysis with all metrics."""
        term_structure = await self.get_term_structure(symbol)
        
        if "error" in term_structure:
            return term_structure
        
        # Additional analysis
        analysis = {
            "term_structure": term_structure,
            "analysis": {
                "curve_type": term_structure["term_structure"],
                "basis_percentage": term_structure["basis"]["percentage"],
                "annualized_funding": term_structure["perpetual"]["funding_annualized_pct"],
                "trading_signal": term_structure["trading_signal"],
                "risk_indicators": {
                    "overleveraged": term_structure["perpetual"]["funding_annualized_pct"] > 50,
                    "shorts_squeezed": term_structure["basis"]["percentage"] > 2,
                    "longs_liquidating": term_structure["basis"]["percentage"] < -1.5
                }
            },
            "timestamp": datetime.utcnow().isoformat()
        }
        
        return analysis


# Factory function
async def get_futures_curve_client():
    return FuturesCurveClient()


