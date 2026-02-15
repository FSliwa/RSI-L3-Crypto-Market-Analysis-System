"""
ASE Fund Commodities Correlation Client
Fetches commodities data and calculates correlations with crypto.

PRIORITY 2: 10 commodity pairs
- Precious: Gold, Silver, Platinum, Palladium
- Energy: WTI, Brent, Natural Gas
- Agricultural: Wheat, Corn, Soybeans
"""

import asyncio
from typing import Dict, List, Optional
import httpx
from datetime import datetime, timedelta
import numpy as np
import logging

logger = logging.getLogger(__name__)


class CommoditiesCorrelationClient:
    """Client for fetching commodities data and calculating correlations."""
    
    # Commodity symbols for Polygon.io
    PRECIOUS_METALS = {
        "XAUUSD": "Gold",
        "XAGUSD": "Silver",
        "XPTUSD": "Platinum",
        "XPDUSD": "Palladium"
    }
    
    ENERGY = {
        "CLc1": "WTI_Crude",
        "BZc1": "Brent_Crude",
        "NGc1": "Natural_Gas"
    }
    
    AGRICULTURAL = {
        "ZWc1": "Wheat",
        "ZCc1": "Corn",
        "ZSc1": "Soybeans"
    }
    
    def __init__(self, polygon_api_key: str = ""):
        self.polygon_api_key = polygon_api_key
        self.http_client = httpx.AsyncClient(timeout=30.0)
        self.base_url = "https://api.polygon.io"
        self.demo_mode = not polygon_api_key
        
    async def get_commodities_correlations(self, crypto_prices: List[float], lookback_days: int = 90) -> Dict:
        """Calculate correlations between crypto and commodities."""
        
        if self.demo_mode:
            return self._get_demo_correlations()
        
        correlations = {
            "precious_metals": {},
            "energy": {},
            "agricultural": {},
            "summary": {},
            "regime": "",
            "generated_at": datetime.utcnow().isoformat()
        }
        
        crypto_returns = self._calculate_returns(crypto_prices[-lookback_days:])
        
        try:
            # Precious metals
            for symbol, name in self.PRECIOUS_METALS.items():
                try:
                    prices = await self._fetch_commodity_prices(symbol, lookback_days)
                    if prices:
                        returns = self._calculate_returns(prices)
                        min_len = min(len(crypto_returns), len(returns))
                        if min_len > 10:
                            corr = self._calculate_pearson_correlation(
                                crypto_returns[-min_len:], returns[-min_len:]
                            )
                            correlations["precious_metals"][name] = {
                                "correlation": round(corr, 4),
                                "interpretation": self._interpret_correlation(corr),
                                "price": prices[-1] if prices else 0
                            }
                except Exception as e:
                    logger.warning(f"Error fetching {name}: {e}")
            
            # Energy
            for symbol, name in self.ENERGY.items():
                try:
                    prices = await self._fetch_commodity_prices(symbol, lookback_days)
                    if prices:
                        returns = self._calculate_returns(prices)
                        min_len = min(len(crypto_returns), len(returns))
                        if min_len > 10:
                            corr = self._calculate_pearson_correlation(
                                crypto_returns[-min_len:], returns[-min_len:]
                            )
                            correlations["energy"][name] = {
                                "correlation": round(corr, 4),
                                "interpretation": self._interpret_correlation(corr),
                                "price": prices[-1] if prices else 0
                            }
                except Exception as e:
                    logger.warning(f"Error fetching {name}: {e}")
            
            # Agricultural
            for symbol, name in self.AGRICULTURAL.items():
                try:
                    prices = await self._fetch_commodity_prices(symbol, lookback_days)
                    if prices:
                        returns = self._calculate_returns(prices)
                        min_len = min(len(crypto_returns), len(returns))
                        if min_len > 10:
                            corr = self._calculate_pearson_correlation(
                                crypto_returns[-min_len:], returns[-min_len:]
                            )
                            correlations["agricultural"][name] = {
                                "correlation": round(corr, 4),
                                "interpretation": self._interpret_correlation(corr),
                                "price": prices[-1] if prices else 0
                            }
                except Exception as e:
                    logger.warning(f"Error fetching {name}: {e}")
            
            # Summary
            all_corrs = []
            for category in ["precious_metals", "energy", "agricultural"]:
                for item in correlations[category].values():
                    if "correlation" in item:
                        all_corrs.append(item["correlation"])
            
            if all_corrs:
                correlations["summary"] = {
                    "avg_correlation": round(np.mean(all_corrs), 4),
                    "max_correlation": round(max(all_corrs), 4),
                    "min_correlation": round(min(all_corrs), 4),
                    "pairs_calculated": len(all_corrs)
                }
                
                # Determine regime
                avg = np.mean(all_corrs)
                gold_corr = correlations["precious_metals"].get("Gold", {}).get("correlation", 0)
                oil_corr = correlations["energy"].get("WTI_Crude", {}).get("correlation", 0)
                
                if gold_corr > 0.4:
                    correlations["regime"] = "INFLATION_HEDGE"
                elif oil_corr > 0.5:
                    correlations["regime"] = "ENERGY_DRIVEN"
                elif avg < 0:
                    correlations["regime"] = "COMMODITY_DECOUPLED"
                else:
                    correlations["regime"] = "COMMODITY_COUPLED"
                    
        except Exception as e:
            logger.error(f"Commodities correlation error: {e}")
            return self._get_demo_correlations()
        
        return correlations
    
    async def _fetch_commodity_prices(self, symbol: str, days: int) -> List[float]:
        """Fetch commodity prices from Polygon."""
        try:
            end_date = datetime.utcnow()
            start_date = end_date - timedelta(days=days)
            
            # Use forex/currencies endpoint for metals
            if symbol.startswith("X"):
                url = f"{self.base_url}/v2/aggs/ticker/C:{symbol}/range/1/day/{start_date.strftime('%Y-%m-%d')}/{end_date.strftime('%Y-%m-%d')}"
            else:
                # Use stocks endpoint for futures
                url = f"{self.base_url}/v2/aggs/ticker/{symbol}/range/1/day/{start_date.strftime('%Y-%m-%d')}/{end_date.strftime('%Y-%m-%d')}"
            
            response = await self.http_client.get(
                url,
                params={"apiKey": self.polygon_api_key}
            )
            
            if response.status_code == 200:
                data = response.json()
                results = data.get("results", [])
                return [r["c"] for r in results]  # closing prices
        except Exception as e:
            logger.warning(f"Failed to fetch {symbol}: {e}")
        
        return []
    
    def _calculate_returns(self, prices: List[float]) -> List[float]:
        """Calculate daily returns from prices."""
        if len(prices) < 2:
            return []
        return [(prices[i] - prices[i-1]) / prices[i-1] for i in range(1, len(prices))]
    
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
    
    def _interpret_correlation(self, corr: float) -> str:
        """Interpret correlation value."""
        if corr >= 0.7:
            return "Strong Positive"
        elif corr >= 0.4:
            return "Moderate Positive"
        elif corr >= 0.1:
            return "Weak Positive"
        elif corr > -0.1:
            return "No Correlation"
        elif corr > -0.4:
            return "Weak Negative"
        elif corr > -0.7:
            return "Moderate Negative"
        else:
            return "Strong Negative"
    
    def _get_demo_correlations(self) -> Dict:
        """Return demo correlations when API not available."""
        return {
            "precious_metals": {
                "Gold": {"correlation": 0.32, "interpretation": "Weak Positive", "price": 2650.0},
                "Silver": {"correlation": 0.28, "interpretation": "Weak Positive", "price": 31.5},
                "Platinum": {"correlation": 0.15, "interpretation": "Weak Positive", "price": 980.0},
                "Palladium": {"correlation": 0.08, "interpretation": "No Correlation", "price": 1100.0}
            },
            "energy": {
                "WTI_Crude": {"correlation": 0.22, "interpretation": "Weak Positive", "price": 72.5},
                "Brent_Crude": {"correlation": 0.20, "interpretation": "Weak Positive", "price": 76.0},
                "Natural_Gas": {"correlation": -0.05, "interpretation": "No Correlation", "price": 2.8}
            },
            "agricultural": {
                "Wheat": {"correlation": 0.05, "interpretation": "No Correlation", "price": 580.0},
                "Corn": {"correlation": 0.08, "interpretation": "No Correlation", "price": 450.0},
                "Soybeans": {"correlation": 0.12, "interpretation": "Weak Positive", "price": 1050.0}
            },
            "summary": {
                "avg_correlation": 0.15,
                "max_correlation": 0.32,
                "min_correlation": -0.05,
                "pairs_calculated": 10
            },
            "regime": "COMMODITY_DECOUPLED",
            "demo_mode": True,
            "generated_at": datetime.utcnow().isoformat()
        }


def get_commodities_correlation_client(polygon_api_key: str = "") -> CommoditiesCorrelationClient:
    """Factory function to get commodities correlation client."""
    return CommoditiesCorrelationClient(polygon_api_key)
