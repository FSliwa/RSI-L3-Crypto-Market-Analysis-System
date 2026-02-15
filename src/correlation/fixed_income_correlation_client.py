"""
ASE Fund Fixed Income Correlation Client
Fetches treasury/bond data and calculates correlations with crypto.

PRIORITY 3: 7 fixed income pairs
- Treasuries: 2Y, 5Y, 10Y, 30Y
- Bond ETFs: TLT, HYG, LQD
"""

import asyncio
from typing import Dict, List, Optional
import httpx
from datetime import datetime, timedelta
import numpy as np
import logging

logger = logging.getLogger(__name__)


class FixedIncomeCorrelationClient:
    """Client for fetching fixed income data and calculating correlations."""
    
    # FRED series IDs for treasury yields
    TREASURY_YIELDS = {
        "DGS2": "Treasury_2Y",
        "DGS5": "Treasury_5Y",
        "DGS10": "Treasury_10Y",
        "DGS30": "Treasury_30Y"
    }
    
    # Bond ETFs (via Polygon or other provider)
    BOND_ETFS = {
        "TLT": "Long_Term_Treasury_ETF",
        "HYG": "High_Yield_Corporate_Bond_ETF",
        "LQD": "Investment_Grade_Corporate_Bond_ETF"
    }
    
    def __init__(self, fred_api_key: str = "", polygon_api_key: str = ""):
        self.fred_api_key = fred_api_key
        self.polygon_api_key = polygon_api_key
        self.http_client = httpx.AsyncClient(timeout=30.0)
        self.fred_base_url = "https://api.stlouisfed.org/fred/series/observations"
        self.polygon_base_url = "https://api.polygon.io"
        self.demo_mode = not fred_api_key and not polygon_api_key
        
    async def get_fixed_income_correlations(self, crypto_prices: List[float], lookback_days: int = 90) -> Dict:
        """Calculate correlations between crypto and fixed income."""
        
        if self.demo_mode:
            return self._get_demo_correlations()
        
        correlations = {
            "treasury_yields": {},
            "bond_etfs": {},
            "yield_curve_analysis": {},
            "summary": {},
            "regime": "",
            "generated_at": datetime.utcnow().isoformat()
        }
        
        crypto_returns = self._calculate_returns(crypto_prices[-lookback_days:])
        
        try:
            # Treasury yields from FRED
            for series_id, name in self.TREASURY_YIELDS.items():
                try:
                    yields = await self._fetch_treasury_yields(series_id, lookback_days)
                    if yields:
                        yield_changes = self._calculate_changes(yields)
                        min_len = min(len(crypto_returns), len(yield_changes))
                        if min_len > 10:
                            corr = self._calculate_pearson_correlation(
                                crypto_returns[-min_len:], yield_changes[-min_len:]
                            )
                            correlations["treasury_yields"][name] = {
                                "series_id": series_id,
                                "correlation": round(corr, 4),
                                "interpretation": self._interpret_correlation(corr),
                                "current_yield": yields[-1] if yields else 0
                            }
                except Exception as e:
                    logger.warning(f"Error fetching {name}: {e}")
            
            # Bond ETFs from Polygon
            for symbol, name in self.BOND_ETFS.items():
                try:
                    prices = await self._fetch_etf_prices(symbol, lookback_days)
                    if prices:
                        returns = self._calculate_returns(prices)
                        min_len = min(len(crypto_returns), len(returns))
                        if min_len > 10:
                            corr = self._calculate_pearson_correlation(
                                crypto_returns[-min_len:], returns[-min_len:]
                            )
                            correlations["bond_etfs"][name] = {
                                "symbol": symbol,
                                "correlation": round(corr, 4),
                                "interpretation": self._interpret_correlation(corr),
                                "current_price": prices[-1] if prices else 0
                            }
                except Exception as e:
                    logger.warning(f"Error fetching {name}: {e}")
            
            # Yield curve analysis
            y2 = correlations["treasury_yields"].get("Treasury_2Y", {}).get("current_yield", 0)
            y10 = correlations["treasury_yields"].get("Treasury_10Y", {}).get("current_yield", 0)
            
            if y2 and y10:
                spread = y10 - y2
                correlations["yield_curve_analysis"] = {
                    "2y_10y_spread": round(spread, 4),
                    "curve_shape": "INVERTED" if spread < 0 else "NORMAL" if spread > 0.5 else "FLAT",
                    "recession_signal": spread < 0,
                    "explanation": self._explain_yield_curve(spread)
                }
            
            # Summary
            all_corrs = []
            for category in ["treasury_yields", "bond_etfs"]:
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
                
                # Determine fixed income regime
                tlt_corr = correlations["bond_etfs"].get("Long_Term_Treasury_ETF", {}).get("correlation", 0)
                hyg_corr = correlations["bond_etfs"].get("High_Yield_Corporate_Bond_ETF", {}).get("correlation", 0)
                
                if tlt_corr < -0.3:
                    correlations["regime"] = "RISK_SEEKING"  # crypto up when bonds down
                elif hyg_corr > 0.5:
                    correlations["regime"] = "CREDIT_CORRELATED"  # crypto tracks credit
                elif tlt_corr > 0.3:
                    correlations["regime"] = "SAFE_HAVEN"  # crypto moving with treasuries
                else:
                    correlations["regime"] = "BOND_DECOUPLED"
                    
        except Exception as e:
            logger.error(f"Fixed income correlation error: {e}")
            return self._get_demo_correlations()
        
        return correlations
    
    async def _fetch_treasury_yields(self, series_id: str, days: int) -> List[float]:
        """Fetch treasury yields from FRED."""
        try:
            end_date = datetime.utcnow()
            start_date = end_date - timedelta(days=days)
            
            response = await self.http_client.get(
                self.fred_base_url,
                params={
                    "series_id": series_id,
                    "api_key": self.fred_api_key,
                    "file_type": "json",
                    "observation_start": start_date.strftime('%Y-%m-%d'),
                    "observation_end": end_date.strftime('%Y-%m-%d')
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                observations = data.get("observations", [])
                yields = []
                for obs in observations:
                    try:
                        val = float(obs.get("value", 0))
                        yields.append(val)
                    except:
                        pass
                return yields
                
        except Exception as e:
            logger.warning(f"Failed to fetch {series_id}: {e}")
        
        return []
    
    async def _fetch_etf_prices(self, symbol: str, days: int) -> List[float]:
        """Fetch ETF prices from Polygon."""
        try:
            end_date = datetime.utcnow()
            start_date = end_date - timedelta(days=days)
            
            url = f"{self.polygon_base_url}/v2/aggs/ticker/{symbol}/range/1/day/{start_date.strftime('%Y-%m-%d')}/{end_date.strftime('%Y-%m-%d')}"
            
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
    
    def _calculate_returns(self, prices: List[float]) -> List[float]:
        """Calculate daily returns from prices."""
        if len(prices) < 2:
            return []
        return [(prices[i] - prices[i-1]) / prices[i-1] for i in range(1, len(prices))]
    
    def _calculate_changes(self, values: List[float]) -> List[float]:
        """Calculate daily changes (for yields)."""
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
    
    def _explain_yield_curve(self, spread: float) -> str:
        """Explain yield curve shape."""
        if spread < -0.5:
            return "Deeply inverted curve: Strong recession signal. Risk assets typically underperform."
        elif spread < 0:
            return "Inverted curve: Recession warning. Historically precedes market downturns by 12-18 months."
        elif spread < 0.5:
            return "Flat curve: Economic uncertainty. Markets may lack direction."
        elif spread < 1.5:
            return "Normal curve: Healthy economic outlook. Supportive for risk assets."
        else:
            return "Steep curve: Strong growth expectations. Very bullish for risk assets."
    
    def _get_demo_correlations(self) -> Dict:
        """Return demo correlations when API not available."""
        return {
            "treasury_yields": {
                "Treasury_2Y": {"series_id": "DGS2", "correlation": -0.25, "interpretation": "Weak Negative", "current_yield": 4.35},
                "Treasury_5Y": {"series_id": "DGS5", "correlation": -0.28, "interpretation": "Weak Negative", "current_yield": 4.15},
                "Treasury_10Y": {"series_id": "DGS10", "correlation": -0.30, "interpretation": "Weak Negative", "current_yield": 4.25},
                "Treasury_30Y": {"series_id": "DGS30", "correlation": -0.22, "interpretation": "Weak Negative", "current_yield": 4.45}
            },
            "bond_etfs": {
                "Long_Term_Treasury_ETF": {"symbol": "TLT", "correlation": 0.18, "interpretation": "Weak Positive", "current_price": 92.5},
                "High_Yield_Corporate_Bond_ETF": {"symbol": "HYG", "correlation": 0.45, "interpretation": "Moderate Positive", "current_price": 78.2},
                "Investment_Grade_Corporate_Bond_ETF": {"symbol": "LQD", "correlation": 0.28, "interpretation": "Weak Positive", "current_price": 110.5}
            },
            "yield_curve_analysis": {
                "2y_10y_spread": -0.10,
                "curve_shape": "INVERTED",
                "recession_signal": True,
                "explanation": "Inverted curve: Recession warning. Historically precedes market downturns by 12-18 months."
            },
            "summary": {
                "avg_correlation": 0.01,
                "max_correlation": 0.45,
                "min_correlation": -0.30,
                "pairs_calculated": 7
            },
            "regime": "BOND_DECOUPLED",
            "demo_mode": True,
            "generated_at": datetime.utcnow().isoformat()
        }


def get_fixed_income_correlation_client(fred_api_key: str = "", polygon_api_key: str = "") -> FixedIncomeCorrelationClient:
    """Factory function to get fixed income correlation client."""
    return FixedIncomeCorrelationClient(fred_api_key, polygon_api_key)
