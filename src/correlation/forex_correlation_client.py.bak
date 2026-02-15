"""
ASE Fund Forex Correlation Client
Fetches forex data and calculates correlations with crypto.

PRIORITY 2: 8 forex pairs
- Major: DXY, EUR/USD, GBP/USD, USD/JPY
- Commodity: AUD/USD, NZD/USD, USD/CHF, USD/CAD
"""

import asyncio
from typing import Dict, List, Optional
import httpx
from datetime import datetime, timedelta
import numpy as np
import logging

logger = logging.getLogger(__name__)


class ForexCorrelationClient:
    """Client for fetching forex data and calculating correlations."""
    
    # Forex pairs
    MAJOR_PAIRS = {
        "DXY": "US_Dollar_Index",
        "EUR/USD": "Euro",
        "GBP/USD": "British_Pound",
        "USD/JPY": "Japanese_Yen"
    }
    
    COMMODITY_FX = {
        "AUD/USD": "Australian_Dollar",
        "NZD/USD": "New_Zealand_Dollar",
        "USD/CHF": "Swiss_Franc",
        "USD/CAD": "Canadian_Dollar"
    }
    
    def __init__(self, alpha_vantage_key: str = ""):
        self.api_key = alpha_vantage_key
        self.http_client = httpx.AsyncClient(timeout=30.0)
        self.base_url = "https://www.alphavantage.co/query"
        self.demo_mode = not alpha_vantage_key
        
    async def get_forex_correlations(self, crypto_prices: List[float], lookback_days: int = 90) -> Dict:
        """Calculate correlations between crypto and forex pairs."""
        
        if self.demo_mode:
            return self._get_demo_correlations()
        
        correlations = {
            "major_pairs": {},
            "commodity_fx": {},
            "dxy_analysis": {},
            "summary": {},
            "regime": "",
            "generated_at": datetime.utcnow().isoformat()
        }
        
        crypto_returns = self._calculate_returns(crypto_prices[-lookback_days:])
        
        try:
            # Major pairs
            for symbol, name in self.MAJOR_PAIRS.items():
                try:
                    prices = await self._fetch_forex_prices(symbol, lookback_days)
                    if prices:
                        returns = self._calculate_returns(prices)
                        min_len = min(len(crypto_returns), len(returns))
                        if min_len > 10:
                            corr = self._calculate_pearson_correlation(
                                crypto_returns[-min_len:], returns[-min_len:]
                            )
                            correlations["major_pairs"][name] = {
                                "symbol": symbol,
                                "correlation": round(corr, 4),
                                "interpretation": self._interpret_correlation(corr),
                                "current_rate": prices[-1] if prices else 0
                            }
                except Exception as e:
                    logger.warning(f"Error fetching {name}: {e}")
            
            # Commodity FX
            for symbol, name in self.COMMODITY_FX.items():
                try:
                    prices = await self._fetch_forex_prices(symbol, lookback_days)
                    if prices:
                        returns = self._calculate_returns(prices)
                        min_len = min(len(crypto_returns), len(returns))
                        if min_len > 10:
                            corr = self._calculate_pearson_correlation(
                                crypto_returns[-min_len:], returns[-min_len:]
                            )
                            correlations["commodity_fx"][name] = {
                                "symbol": symbol,
                                "correlation": round(corr, 4),
                                "interpretation": self._interpret_correlation(corr),
                                "current_rate": prices[-1] if prices else 0
                            }
                except Exception as e:
                    logger.warning(f"Error fetching {name}: {e}")
            
            # DXY specific analysis (most important for crypto)
            dxy_corr = correlations["major_pairs"].get("US_Dollar_Index", {}).get("correlation", 0)
            correlations["dxy_analysis"] = {
                "correlation": dxy_corr,
                "impact": "HEADWIND" if dxy_corr < -0.3 else "TAILWIND" if dxy_corr > 0.3 else "NEUTRAL",
                "explanation": self._explain_dxy_impact(dxy_corr)
            }
            
            # Summary
            all_corrs = []
            for category in ["major_pairs", "commodity_fx"]:
                for item in correlations[category].values():
                    if "correlation" in item:
                        all_corrs.append(item["correlation"])
            
            if all_corrs:
                correlations["summary"] = {
                    "avg_correlation": round(np.mean(all_corrs), 4),
                    "max_correlation": round(max(all_corrs), 4),
                    "min_correlation": round(min(all_corrs), 4),
                    "pairs_calculated": len(all_corrs),
                    "dxy_regime": "STRONG_DOLLAR" if dxy_corr < -0.4 else "WEAK_DOLLAR" if dxy_corr > 0.4 else "NEUTRAL_DOLLAR"
                }
                
        except Exception as e:
            logger.error(f"Forex correlation error: {e}")
            return self._get_demo_correlations()
        
        return correlations
    
    async def _fetch_forex_prices(self, symbol: str, days: int) -> List[float]:
        """Fetch forex prices from Alpha Vantage."""
        try:
            if symbol == "DXY":
                # DXY is special, use a different endpoint or approximation
                return await self._fetch_dxy_approximation(days)
            
            # Parse forex pair
            from_currency = symbol[:3]
            to_currency = symbol[4:7]
            
            response = await self.http_client.get(
                self.base_url,
                params={
                    "function": "FX_DAILY",
                    "from_symbol": from_currency,
                    "to_symbol": to_currency,
                    "apikey": self.api_key,
                    "outputsize": "compact"
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                time_series = data.get("Time Series FX (Daily)", {})
                prices = []
                for date, values in sorted(time_series.items()):
                    prices.append(float(values["4. close"]))
                return prices[-days:] if len(prices) > days else prices
                
        except Exception as e:
            logger.warning(f"Failed to fetch {symbol}: {e}")
        
        return []
    
    async def _fetch_dxy_approximation(self, days: int) -> List[float]:
        """Approximate DXY using EUR/USD inverse."""
        eur_prices = await self._fetch_forex_prices("EUR/USD", days)
        if eur_prices:
            # DXY is heavily weighted by EUR (~58%), so inverse is reasonable approximation
            return [100 / p if p > 0 else 100 for p in eur_prices]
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
    
    def _explain_dxy_impact(self, corr: float) -> str:
        """Explain DXY impact on crypto."""
        if corr < -0.5:
            return "Strong inverse relationship: When USD strengthens, crypto typically falls. Watch Fed policy closely."
        elif corr < -0.3:
            return "Moderate inverse relationship: USD movements impact crypto negatively. Dollar strength is headwind."
        elif corr > 0.3:
            return "Unusual positive relationship: Crypto moving with dollar. May indicate crypto as safe haven."
        else:
            return "Weak relationship: Crypto largely decoupled from USD movements currently."
    
    def _get_demo_correlations(self) -> Dict:
        """Return demo correlations when API not available."""
        return {
            "major_pairs": {
                "US_Dollar_Index": {"symbol": "DXY", "correlation": -0.45, "interpretation": "Moderate Negative", "current_rate": 104.5},
                "Euro": {"symbol": "EUR/USD", "correlation": 0.42, "interpretation": "Moderate Positive", "current_rate": 1.085},
                "British_Pound": {"symbol": "GBP/USD", "correlation": 0.38, "interpretation": "Weak Positive", "current_rate": 1.265},
                "Japanese_Yen": {"symbol": "USD/JPY", "correlation": -0.35, "interpretation": "Weak Negative", "current_rate": 150.2}
            },
            "commodity_fx": {
                "Australian_Dollar": {"symbol": "AUD/USD", "correlation": 0.55, "interpretation": "Moderate Positive", "current_rate": 0.652},
                "New_Zealand_Dollar": {"symbol": "NZD/USD", "correlation": 0.48, "interpretation": "Moderate Positive", "current_rate": 0.605},
                "Swiss_Franc": {"symbol": "USD/CHF", "correlation": -0.28, "interpretation": "Weak Negative", "current_rate": 0.885},
                "Canadian_Dollar": {"symbol": "USD/CAD", "correlation": -0.32, "interpretation": "Weak Negative", "current_rate": 1.365}
            },
            "dxy_analysis": {
                "correlation": -0.45,
                "impact": "HEADWIND",
                "explanation": "Moderate inverse relationship: USD movements impact crypto negatively. Dollar strength is headwind."
            },
            "summary": {
                "avg_correlation": 0.05,
                "max_correlation": 0.55,
                "min_correlation": -0.45,
                "pairs_calculated": 8,
                "dxy_regime": "STRONG_DOLLAR"
            },
            "demo_mode": True,
            "generated_at": datetime.utcnow().isoformat()
        }


def get_forex_correlation_client(alpha_vantage_key: str = "") -> ForexCorrelationClient:
    """Factory function to get forex correlation client."""
    return ForexCorrelationClient(alpha_vantage_key)
