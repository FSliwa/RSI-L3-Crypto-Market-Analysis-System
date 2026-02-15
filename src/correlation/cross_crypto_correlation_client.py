"""
Cross-Crypto Correlation Matrix Client
Calculates correlations between analyzed symbol and major cryptos (BTC, ETH, SOL, BNB, XRP)
Provides portfolio diversification analysis
"""
import asyncio
from typing import Dict, List, Any
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


class CrossCryptoCorrelationClient:
    """
    Calculates correlation matrix between analyzed symbol and major cryptos.
    Provides diversification score and portfolio optimization insights.
    """
    
    # Major cryptos for correlation analysis
    # EXPANDED: 5 → 15 crypto pairs
    MAJOR_CRYPTOS = ["BTC", "ETH", "SOL", "BNB", "XRP"]
    DEFI_CRYPTOS = ["UNI", "AAVE", "LINK", "MKR", "CRV"]
    L1_CRYPTOS = ["AVAX", "DOT", "ATOM", "NEAR", "APT"]
    
    # Combined list of all 15 cryptos
    ALL_CRYPTOS = MAJOR_CRYPTOS + DEFI_CRYPTOS + L1_CRYPTOS
    
    def __init__(self, market_client):
        self.market = market_client
        logger.info("🔗 Cross-Crypto Correlation Client initialized")
    
    def _calculate_correlation(self, prices1: List[float], prices2: List[float]) -> float:
        """Calculate Pearson correlation coefficient."""
        if len(prices1) != len(prices2) or len(prices1) < 10:
            return 0.0
        
        n = len(prices1)
        mean1 = sum(prices1) / n
        mean2 = sum(prices2) / n
        
        numerator = sum((prices1[i] - mean1) * (prices2[i] - mean2) for i in range(n))
        denom1 = sum((prices1[i] - mean1) ** 2 for i in range(n)) ** 0.5
        denom2 = sum((prices2[i] - mean2) ** 2 for i in range(n)) ** 0.5
        
        if denom1 == 0 or denom2 == 0:
            return 0.0
        
        return numerator / (denom1 * denom2)
    
    def _interpret_correlation(self, corr: float) -> str:
        """Interpret correlation value."""
        if corr > 0.8:
            return "VERY_HIGH - Highly correlated (poor diversification)"
        elif corr > 0.6:
            return "HIGH - Strongly correlated"
        elif corr > 0.4:
            return "MODERATE - Some correlation"
        elif corr > 0.2:
            return "LOW - Weakly correlated (good diversification)"
        elif corr > -0.2:
            return "VERY_LOW - Uncorrelated (excellent diversification)"
        else:
            return "NEGATIVE - Inverse correlation (hedge)"
    
    async def get_cross_crypto_correlations(self, symbol: str, current_prices: List[float]) -> Dict:
        """
        Calculate correlations between analyzed symbol and major cryptos.
        
        Args:
            symbol: Currently analyzed symbol (e.g., "ADA")
            current_prices: Last 30 daily prices of analyzed symbol
        
        Returns:
            Correlation matrix with all major cryptos
        """
        try:
            logger.info(f"🔗 Calculating cross-crypto correlations for {symbol}...")
            
            if len(current_prices) < 30:
                return {"error": "Insufficient price data (need 30+ days)"}
            
            correlations = {}
            
            # Fetch prices for each major crypto
            for major in self.ALL_CRYPTOS:  # Now 15 cryptos
                if major == symbol:
                    # Self-correlation is 1.0
                    correlations[major] = {
                        "correlation": 1.0,
                        "interpretation": "SELF",
                        "diversification_benefit": 0.0
                    }
                    continue
                
                try:
                    # Fetch 30-day 1d candles for major crypto
                    ohlcv = await self.market.fetch_ohlcv(
                        symbol=f"{major}/USDT",
                        timeframe="1d",
                        limit=30
                    )
                    
                    if not ohlcv or len(ohlcv) < 30:
                        continue
                    
                    # Extract closing prices
                    major_prices = [c[4] for c in ohlcv]  # Close price
                    
                    # Align lengths
                    min_len = min(len(current_prices), len(major_prices))
                    prices1 = current_prices[-min_len:]
                    prices2 = major_prices[-min_len:]
                    
                    # Calculate correlation
                    corr = self._calculate_correlation(prices1, prices2)
                    
                    correlations[major] = {
                        "correlation": corr,
                        "interpretation": self._interpret_correlation(corr),
                        "diversification_benefit": max(0, 1 - abs(corr))  # Higher = better diversification
                    }
                    
                except Exception as e:
                    logger.debug(f"Error fetching {major}: {e}")
            
            # Calculate portfolio diversification score
            if correlations:
                avg_correlation = sum(
                    abs(v["correlation"]) for v in correlations.values() if v["correlation"] != 1.0
                ) / max(1, len([v for v in correlations.values() if v["correlation"] != 1.0]))
                
                # Diversification score: 0 (perfect correlation) to 1 (no correlation)
                diversification_score = 1 - avg_correlation
                
                # Portfolio recommendation
                if diversification_score > 0.6:
                    recommendation = "EXCELLENT_DIVERSIFIER - Low correlation to major cryptos"
                elif diversification_score > 0.4:
                    recommendation = "GOOD_DIVERSIFIER - Moderate independence"
                elif diversification_score > 0.2:
                    recommendation = "WEAK_DIVERSIFIER - Follows major cryptos"
                else:
                    recommendation = "NOT_DIVERSIFIER - Highly correlated to basket"
            else:
                avg_correlation = 0
                diversification_score = 0
                recommendation = "INSUFFICIENT_DATA"
            
            result = {
                "symbol": symbol,
                "correlations": correlations,
                "portfolio_analysis": {
                    "avg_correlation_to_majors": avg_correlation,
                    "diversification_score": diversification_score,
                    "recommendation": recommendation
                },
                "trading_implications": self._get_trading_implications(correlations, diversification_score),
                "timestamp": datetime.utcnow().isoformat()
            }
            
            logger.info(f"✅ Cross-crypto correlations: Div score {diversification_score:.2f}, Rec: {recommendation}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Cross-crypto correlation error: {e}")
            return {"error": str(e)}
    
    def _get_trading_implications(self, correlations: Dict, div_score: float) -> Dict:
        """Generate trading implications from correlation analysis."""
        
        # Check BTC correlation specifically
        btc_corr = correlations.get("BTC", {}).get("correlation", 0)
        eth_corr = correlations.get("ETH", {}).get("correlation", 0)
        
        implications = {}
        
        # BTC correlation implications
        if btc_corr > 0.8:
            implications["btc_relationship"] = "Highly dependent on BTC - trade BTC instead for lower risk"
        elif btc_corr > 0.6:
            implications["btc_relationship"] = "Follows BTC but has alpha potential"
        elif btc_corr < 0.4:
            implications["btc_relationship"] = "Independent from BTC - true alt opportunity"
        
        # ETH correlation implications
        if eth_corr > 0.8:
            implications["eth_relationship"] = "ETH ecosystem play - consider ETH correlation risks"
        elif eth_corr < 0.3:
            implications["eth_relationship"] = "Independent from ETH - cross-chain diversification"
        
        # Portfolio sizing recommendation
        if div_score > 0.6:
            implications["position_sizing"] = "Can use normal/higher position size (good diversifier)"
        elif div_score > 0.4:
            implications["position_sizing"] = "Use moderate position size"
        elif div_score < 0.2:
            implications["position_sizing"] = "Reduce position size (redundant to existing holdings)"
        
        # Hedging recommendation
        if btc_corr < -0.3:
            implications["hedging"] = "Can act as portfolio hedge against BTC"
        elif any(v["correlation"] < -0.3 for v in correlations.values()):
            implications["hedging"] = "Inverse correlation to some majors - partial hedge"
        else:
            implications["hedging"] = "Not suitable as hedge (positive correlations)"
        
        return implications


# Factory function
async def get_cross_crypto_correlation_client(market_client):
    return CrossCryptoCorrelationClient(market_client)


