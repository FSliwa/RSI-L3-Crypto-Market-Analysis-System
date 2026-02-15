"""
ASE Fund Volatility & Sentiment Correlation Client
Fetches volatility indices and sentiment data, calculates correlations with crypto.

PRIORITY 3: 5 volatility/sentiment pairs
- VIX, VVIX, MOVE
- Fear & Greed Index, AAII Sentiment
"""

import asyncio
from typing import Dict, List, Optional
import httpx
from datetime import datetime, timedelta
import numpy as np
import logging

logger = logging.getLogger(__name__)


class VolatilitySentimentCorrelationClient:
    """Client for fetching volatility/sentiment data and calculating correlations."""
    
    # Volatility indices (via CBOE or Yahoo Finance)
    VOLATILITY_INDICES = {
        "VIX": "CBOE_Volatility_Index",
        "VVIX": "VIX_of_VIX",
        "MOVE": "Bond_Volatility_Index"
    }
    
    # Sentiment indicators
    SENTIMENT_INDICATORS = {
        "FEAR_GREED": "Fear_Greed_Index",
        "AAII": "AAII_Investor_Sentiment"
    }
    
    def __init__(self, polygon_api_key: str = ""):
        self.polygon_api_key = polygon_api_key
        self.http_client = httpx.AsyncClient(timeout=30.0)
        self.polygon_base_url = "https://api.polygon.io"
        self.demo_mode = not polygon_api_key
        
    async def get_volatility_sentiment_correlations(self, crypto_prices: List[float], lookback_days: int = 90) -> Dict:
        """Calculate correlations between crypto and volatility/sentiment indicators."""
        
        if self.demo_mode:
            return self._get_demo_correlations()
        
        correlations = {
            "volatility_indices": {},
            "sentiment_indicators": {},
            "risk_regime_analysis": {},
            "summary": {},
            "regime": "",
            "generated_at": datetime.utcnow().isoformat()
        }
        
        crypto_returns = self._calculate_returns(crypto_prices[-lookback_days:])
        
        try:
            # VIX and volatility indices
            for symbol, name in self.VOLATILITY_INDICES.items():
                try:
                    # VIX is available as stock-like data
                    if symbol == "VIX":
                        symbol_lookup = "^VIX"  # or VIXY ETF as proxy
                    elif symbol == "VVIX":
                        symbol_lookup = "^VVIX"
                    else:
                        symbol_lookup = symbol
                    
                    prices = await self._fetch_index_data(symbol_lookup, lookback_days)
                    if prices:
                        returns = self._calculate_returns(prices)
                        min_len = min(len(crypto_returns), len(returns))
                        if min_len > 10:
                            corr = self._calculate_pearson_correlation(
                                crypto_returns[-min_len:], returns[-min_len:]
                            )
                            correlations["volatility_indices"][name] = {
                                "symbol": symbol,
                                "correlation": round(corr, 4),
                                "interpretation": self._interpret_volatility_correlation(corr),
                                "current_level": prices[-1] if prices else 0
                            }
                except Exception as e:
                    logger.warning(f"Error fetching {name}: {e}")
            
            # Fear & Greed Index (CNN) - typically needs special API or scraping
            # Using alternative sentiment data
            fear_greed = await self._fetch_fear_greed_index(lookback_days)
            if fear_greed:
                fg_changes = self._calculate_changes(fear_greed)
                min_len = min(len(crypto_returns), len(fg_changes))
                if min_len > 10:
                    corr = self._calculate_pearson_correlation(
                        crypto_returns[-min_len:], fg_changes[-min_len:]
                    )
                    correlations["sentiment_indicators"]["Fear_Greed_Index"] = {
                        "correlation": round(corr, 4),
                        "interpretation": self._interpret_sentiment_correlation(corr),
                        "current_level": fear_greed[-1] if fear_greed else 50,
                        "sentiment": self._classify_fear_greed(fear_greed[-1] if fear_greed else 50)
                    }
            
            # Risk regime analysis based on VIX
            vix_corr = correlations["volatility_indices"].get("CBOE_Volatility_Index", {}).get("correlation", 0)
            vix_level = correlations["volatility_indices"].get("CBOE_Volatility_Index", {}).get("current_level", 20)
            
            correlations["risk_regime_analysis"] = {
                "vix_level": vix_level,
                "vix_interpretation": self._interpret_vix_level(vix_level),
                "crypto_beta_to_fear": "HIGH" if vix_corr < -0.4 else "MODERATE" if vix_corr < -0.2 else "LOW",
                "market_regime": self._determine_market_regime(vix_level, vix_corr)
            }
            
            # Summary
            all_corrs = []
            for category in ["volatility_indices", "sentiment_indicators"]:
                for item in correlations[category].values():
                    if "correlation" in item:
                        all_corrs.append(item["correlation"])
            
            if all_corrs:
                correlations["summary"] = {
                    "avg_correlation": round(np.mean(all_corrs), 4),
                    "max_correlation": round(max(all_corrs), 4),
                    "min_correlation": round(min(all_corrs), 4),
                    "pairs_calculated": len(all_corrs),
                    "fear_sensitivity": "HIGH" if min(all_corrs) < -0.4 else "MODERATE" if min(all_corrs) < -0.2 else "LOW"
                }
                
                # Determine volatility regime
                if vix_corr < -0.5:
                    correlations["regime"] = "HIGH_BETA_RISK_ASSET"
                elif vix_corr > 0.3:
                    correlations["regime"] = "FEAR_HEDGE"
                elif vix_level > 30:
                    correlations["regime"] = "HIGH_VOLATILITY_ENVIRONMENT"
                else:
                    correlations["regime"] = "NORMAL_VOLATILITY"
                    
        except Exception as e:
            logger.error(f"Volatility/sentiment correlation error: {e}")
            return self._get_demo_correlations()
        
        return correlations
    
    async def _fetch_index_data(self, symbol: str, days: int) -> List[float]:
        """Fetch index data from Polygon."""
        try:
            end_date = datetime.utcnow()
            start_date = end_date - timedelta(days=days)
            
            # Clean symbol for API
            clean_symbol = symbol.replace("^", "")
            
            url = f"{self.polygon_base_url}/v2/aggs/ticker/I:{clean_symbol}/range/1/day/{start_date.strftime('%Y-%m-%d')}/{end_date.strftime('%Y-%m-%d')}"
            
            response = await self.http_client.get(
                url,
                params={"apiKey": self.polygon_api_key}
            )
            
            if response.status_code == 200:
                data = response.json()
                results = data.get("results", [])
                if results:
                    return [r["c"] for r in results]
            
            # Fallback: try as stock ticker
            url = f"{self.polygon_base_url}/v2/aggs/ticker/{clean_symbol}/range/1/day/{start_date.strftime('%Y-%m-%d')}/{end_date.strftime('%Y-%m-%d')}"
            response = await self.http_client.get(
                url,
                params={"apiKey": self.polygon_api_key}
            )
            
            if response.status_code == 200:
                data = response.json()
                results = data.get("results", [])
                return [r["c"] for r in results]
                
        except Exception as e:
            logger.warning(f"Failed to fetch {symbol}: {e}")
        
        return []
    
    async def _fetch_fear_greed_index(self, days: int) -> List[float]:
        """Fetch Fear & Greed Index (Alternative.me crypto version or CNN)."""
        try:
            # Alternative.me Crypto Fear & Greed API
            response = await self.http_client.get(
                "https://api.alternative.me/fng/",
                params={"limit": min(days, 365), "format": "json"}
            )
            
            if response.status_code == 200:
                data = response.json()
                if "data" in data:
                    # Returns most recent first, so reverse
                    values = [int(d["value"]) for d in reversed(data["data"])]
                    return values[-days:]
        except Exception as e:
            logger.warning(f"Failed to fetch Fear & Greed Index: {e}")
        
        return []
    
    def _calculate_returns(self, prices: List[float]) -> List[float]:
        """Calculate daily returns from prices."""
        if len(prices) < 2:
            return []
        return [(prices[i] - prices[i-1]) / prices[i-1] for i in range(1, len(prices))]
    
    def _calculate_changes(self, values: List[float]) -> List[float]:
        """Calculate daily changes."""
        if len(values) < 2:
            return []
        return [values[i] - values[i-1] for i in range(1, len(values))]
    
    def _calculate_pearson_correlation(self, x: List[float], y: List[float]) -> float:
        """Calculate Pearson correlation coefficient."""
        if len(x) != len(y) or len(x) < 2:
            return 0.0
        
        n = len(x)
        mean_x, mean_y = np.mean(x), np.mean(y)
        std_x, std_y = np.std(x), np.std(y)
        
        if std_x == 0 or std_y == 0:
            return 0.0
        
        covariance = sum((x[i] - mean_x) * (y[i] - mean_y) for i in range(n)) / n
        return covariance / (std_x * std_y)
    
    def _interpret_volatility_correlation(self, corr: float) -> str:
        """Interpret volatility correlation."""
        if corr < -0.5:
            return "Strong negative: Crypto falls hard when fear spikes"
        elif corr < -0.3:
            return "Moderate negative: Risk-off behavior, typical for risk assets"
        elif corr < -0.1:
            return "Weak negative: Some fear sensitivity"
        elif corr > 0.3:
            return "Positive: Unusual - crypto as fear hedge"
        else:
            return "Low sensitivity: Largely decoupled from volatility"
    
    def _interpret_sentiment_correlation(self, corr: float) -> str:
        """Interpret sentiment correlation."""
        if corr > 0.6:
            return "Strongly sentiment-driven: Price follows sentiment closely"
        elif corr > 0.3:
            return "Moderately sentiment-driven"
        elif corr < -0.3:
            return "Contrarian potential: Moves opposite to sentiment"
        else:
            return "Weakly sentiment-correlated"
    
    def _classify_fear_greed(self, value: float) -> str:
        """Classify Fear & Greed Index value."""
        if value <= 25:
            return "EXTREME_FEAR"
        elif value <= 45:
            return "FEAR"
        elif value <= 55:
            return "NEUTRAL"
        elif value <= 75:
            return "GREED"
        else:
            return "EXTREME_GREED"
    
    def _interpret_vix_level(self, vix: float) -> str:
        """Interpret VIX level."""
        if vix < 12:
            return "VERY_LOW_VOL: Complacency, potential reversal risk"
        elif vix < 20:
            return "NORMAL_VOL: Healthy market environment"
        elif vix < 30:
            return "ELEVATED_VOL: Caution warranted"
        elif vix < 40:
            return "HIGH_VOL: Fear in market, potential capitulation"
        else:
            return "EXTREME_VOL: Panic, potential buying opportunity"
    
    def _determine_market_regime(self, vix: float, vix_corr: float) -> str:
        """Determine overall market regime."""
        if vix < 15 and vix_corr < -0.2:
            return "RISK_ON_CALM"
        elif vix > 30:
            return "RISK_OFF_PANIC"
        elif vix_corr > 0.3:
            return "CRYPTO_AS_HEDGE"
        else:
            return "NORMAL_RISK"
    
    def _get_demo_correlations(self) -> Dict:
        """Return demo correlations when API not available."""
        return {
            "volatility_indices": {
                "CBOE_Volatility_Index": {"symbol": "VIX", "correlation": -0.42, "interpretation": "Moderate negative: Risk-off behavior, typical for risk assets", "current_level": 18.5},
                "VIX_of_VIX": {"symbol": "VVIX", "correlation": -0.35, "interpretation": "Moderate negative: Risk-off behavior, typical for risk assets", "current_level": 95.0},
                "Bond_Volatility_Index": {"symbol": "MOVE", "correlation": -0.28, "interpretation": "Weak negative: Some fear sensitivity", "current_level": 105.0}
            },
            "sentiment_indicators": {
                "Fear_Greed_Index": {"correlation": 0.55, "interpretation": "Moderately sentiment-driven", "current_level": 62, "sentiment": "GREED"}
            },
            "risk_regime_analysis": {
                "vix_level": 18.5,
                "vix_interpretation": "NORMAL_VOL: Healthy market environment",
                "crypto_beta_to_fear": "MODERATE",
                "market_regime": "NORMAL_RISK"
            },
            "summary": {
                "avg_correlation": -0.125,
                "max_correlation": 0.55,
                "min_correlation": -0.42,
                "pairs_calculated": 4,
                "fear_sensitivity": "MODERATE"
            },
            "regime": "NORMAL_VOLATILITY",
            "demo_mode": True,
            "generated_at": datetime.utcnow().isoformat()
        }


def get_volatility_sentiment_correlation_client(polygon_api_key: str = "") -> VolatilitySentimentCorrelationClient:
    """Factory function to get volatility/sentiment correlation client."""
    return VolatilitySentimentCorrelationClient(polygon_api_key)
