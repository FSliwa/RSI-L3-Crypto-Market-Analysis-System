"""
Coinglass API Client for ASE Investment Funds
Fetches liquidation heatmaps and aggregated liquidation data
FREE API with key

API Documentation: https://docs.coinglass.com/
"""

import logging
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from datetime import datetime

import httpx

logger = logging.getLogger("CoinglassClient")


@dataclass
class LiquidationCluster:
    """Liquidation cluster at a price level"""
    price: float
    long_liquidations_usd: float
    short_liquidations_usd: float
    total_liquidations_usd: float
    side: str  # 'long' or 'short' - which side would be liquidated
    intensity: float  # 0-100 scale


@dataclass
class LiquidationHeatmap:
    """Aggregated liquidation heatmap data"""
    symbol: str
    current_price: float
    clusters: List[LiquidationCluster]
    nearest_long_liq: Optional[float]  # Price where longs get liquidated
    nearest_short_liq: Optional[float]  # Price where shorts get liquidated
    long_liq_volume_24h: float
    short_liq_volume_24h: float
    timestamp: datetime


class CoinglassClient:
    """
    Coinglass API Client for liquidation data
    
    Features:
    - Liquidation heatmaps
    - Aggregated liquidations 24h
    - Long/Short ratio
    - Open Interest
    """
    
    BASE_URL = "https://open-api.coinglass.com/public/v2"
    
    def __init__(self, api_key: str = None):
        self.api_key = api_key or "aa36cd1ee0544d4e94b3183fd53c83ea"
        self._http_client: Optional[httpx.AsyncClient] = None
        
    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=30.0)
        return self._http_client
    
    def _get_headers(self) -> Dict[str, str]:
        return {
            "accept": "application/json",
            "coinglassSecret": self.api_key
        }
    
    async def get_liquidation_heatmap(self, symbol: str = "BTC") -> Optional[LiquidationHeatmap]:
        """
        Get liquidation heatmap for a symbol.
        Shows price levels where liquidations are clustered.
        """
        try:
            client = await self._get_client()
            
            # Get liquidation data
            response = await client.get(
                f"{self.BASE_URL}/liquidation_map",
                params={"symbol": symbol, "interval": "24h"},
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                
                if data.get("success") and data.get("data"):
                    liq_data = data["data"]
                    
                    clusters = []
                    for level in liq_data.get("liqHeatMap", []):
                        clusters.append(LiquidationCluster(
                            price=float(level.get("price", 0)),
                            long_liquidations_usd=float(level.get("longLiqUsd", 0)),
                            short_liquidations_usd=float(level.get("shortLiqUsd", 0)),
                            total_liquidations_usd=float(level.get("longLiqUsd", 0)) + float(level.get("shortLiqUsd", 0)),
                            side="long" if float(level.get("longLiqUsd", 0)) > float(level.get("shortLiqUsd", 0)) else "short",
                            intensity=min(100, float(level.get("intensity", 0)))
                        ))
                    
                    # Sort by total liquidation volume
                    clusters.sort(key=lambda x: x.total_liquidations_usd, reverse=True)
                    
                    # Find nearest liquidation levels
                    current_price = float(liq_data.get("price", 0))
                    nearest_long = None
                    nearest_short = None
                    
                    for c in clusters:
                        if c.price < current_price and c.side == "long" and nearest_long is None:
                            nearest_long = c.price
                        if c.price > current_price and c.side == "short" and nearest_short is None:
                            nearest_short = c.price
                    
                    return LiquidationHeatmap(
                        symbol=symbol,
                        current_price=current_price,
                        clusters=clusters[:20],  # Top 20 clusters
                        nearest_long_liq=nearest_long,
                        nearest_short_liq=nearest_short,
                        long_liq_volume_24h=float(liq_data.get("longLiqUsd24h", 0)),
                        short_liq_volume_24h=float(liq_data.get("shortLiqUsd24h", 0)),
                        timestamp=datetime.utcnow()
                    )
                    
            logger.warning(f"Coinglass API returned {response.status_code}")
            return None
            
        except Exception as e:
            logger.error(f"❌ Coinglass error: {e}")
            return None
    
    async def get_aggregated_liquidations(self, symbol: str = "BTC") -> Dict[str, Any]:
        """Get aggregated liquidation data for 24h"""
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/liquidation_history",
                params={"symbol": symbol, "interval": "24h"},
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    return data.get("data", {})
                    
            return {}
            
        except Exception as e:
            logger.error(f"❌ Coinglass liquidations error: {e}")
            return {}
    
    async def get_long_short_ratio(self, symbol: str = "BTC") -> Dict[str, Any]:
        """Get long/short ratio across exchanges"""
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/long_short",
                params={"symbol": symbol},
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    ls_data = data.get("data", {})
                    
                    # Handle both dict and list responses
                    if isinstance(ls_data, list) and len(ls_data) > 0:
                        ls_data = ls_data[0] if isinstance(ls_data[0], dict) else {}
                    elif not isinstance(ls_data, dict):
                        ls_data = {}
                    
                    return {
                        "long_ratio": float(ls_data.get("longRate", 50)),
                        "short_ratio": float(ls_data.get("shortRate", 50)),
                        "long_short_ratio": float(ls_data.get("longShortRatio", 1.0)),
                        "exchanges": ls_data.get("list", []) if isinstance(ls_data, dict) else []
                    }
                    
            return {"long_ratio": 50, "short_ratio": 50, "long_short_ratio": 1.0}
            
        except Exception as e:
            logger.error(f"❌ Coinglass L/S ratio error: {e}")
            return {"long_ratio": 50, "short_ratio": 50, "long_short_ratio": 1.0}
    
    async def get_open_interest(self, symbol: str = "BTC") -> Dict[str, Any]:
        """Get aggregated open interest"""
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/open_interest",
                params={"symbol": symbol},
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    oi_data = data.get("data", {})
                    
                    # Handle both dict and list responses
                    if isinstance(oi_data, list):
                        # If API returns list, use first item or aggregate
                        if len(oi_data) > 0:
                            first_item = oi_data[0] if isinstance(oi_data[0], dict) else {}
                            return {
                                "open_interest_usd": float(first_item.get("openInterest", 0)),
                                "open_interest_change_24h": float(first_item.get("h24Change", 0)),
                                "exchanges": oi_data
                            }
                        return {}
                    elif isinstance(oi_data, dict):
                        return {
                            "open_interest_usd": float(oi_data.get("openInterest", 0)),
                            "open_interest_change_24h": float(oi_data.get("h24Change", 0)),
                            "exchanges": oi_data.get("list", [])
                        }
                    
            return {}
            
        except Exception as e:
            logger.error(f"❌ Coinglass OI error: {e}")
            return {}
    
    async def get_funding_rate(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get funding rate data across exchanges.
        Includes current rate, predicted rate, and 7-day history.
        """
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/funding",
                params={"symbol": symbol},
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    fr_data = data.get("data", {})
                    
                    # Handle both dict and list responses
                    exchanges = []
                    if isinstance(fr_data, list):
                        exchanges = fr_data
                    elif isinstance(fr_data, dict):
                        exchanges = fr_data.get("list", [])
                    
                    # Calculate aggregated funding rate
                    total_oi = 0
                    weighted_funding = 0
                    
                    for ex in exchanges:
                        if not isinstance(ex, dict):
                            continue
                        ex_oi = float(ex.get("openInterest", 0))
                        ex_funding = float(ex.get("rate", 0))
                        total_oi += ex_oi
                        weighted_funding += ex_oi * ex_funding
                    
                    # OI-Weighted Funding Rate
                    oi_weighted_rate = weighted_funding / total_oi if total_oi > 0 else 0
                    
                    # Annualized funding rate (8h funding * 3 * 365)
                    annualized_rate = oi_weighted_rate * 3 * 365
                    
                    # Funding rate interpretation
                    if oi_weighted_rate > 0.01:  # > 0.01% per 8h = very bullish
                        sentiment = "extremely_bullish"
                        signal = "SHORT_OPPORTUNITY"
                    elif oi_weighted_rate > 0.005:
                        sentiment = "bullish"
                        signal = "MILD_SHORT_BIAS"
                    elif oi_weighted_rate < -0.01:
                        sentiment = "extremely_bearish"
                        signal = "LONG_OPPORTUNITY"
                    elif oi_weighted_rate < -0.005:
                        sentiment = "bearish"
                        signal = "MILD_LONG_BIAS"
                    else:
                        sentiment = "neutral"
                        signal = "NEUTRAL"
                    
                    return {
                        "current_rate": float(fr_data.get("rate", 0)),
                        "predicted_rate": float(fr_data.get("predictedRate", 0)),
                        "oi_weighted_rate": round(oi_weighted_rate, 6),
                        "oi_weighted_rate_pct": round(oi_weighted_rate * 100, 4),
                        "annualized_rate_pct": round(annualized_rate * 100, 2),
                        "sentiment": sentiment,
                        "signal": signal,
                        "total_oi_usd": total_oi,
                        "exchanges": [
                            {
                                "name": ex.get("exchangeName", ""),
                                "rate": float(ex.get("rate", 0)),
                                "open_interest": float(ex.get("openInterest", 0))
                            }
                            for ex in exchanges[:5]
                        ]
                    }
                    
            return {"current_rate": 0, "oi_weighted_rate": 0, "sentiment": "unknown", "signal": "NO_DATA"}
            
        except Exception as e:
            logger.error(f"❌ Coinglass funding rate error: {e}")
            return {"current_rate": 0, "oi_weighted_rate": 0, "sentiment": "unknown", "signal": "NO_DATA"}
    
    async def get_funding_rate_history(self, symbol: str = "BTC", days: int = 7) -> Dict[str, Any]:
        """
        Get funding rate history for trend analysis.
        Returns 7-day funding rate trend and statistics.
        """
        try:
            client = await self._get_client()
            
            response = await client.get(
                f"{self.BASE_URL}/funding_history",
                params={"symbol": symbol, "interval": "8h", "limit": days * 3},
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    history = data.get("data", [])
                    
                    if history:
                        rates = [float(h.get("rate", 0)) for h in history]
                        
                        avg_rate = sum(rates) / len(rates)
                        max_rate = max(rates)
                        min_rate = min(rates)
                        
                        # Trend: compare first half vs second half
                        mid = len(rates) // 2
                        first_half_avg = sum(rates[:mid]) / mid if mid > 0 else 0
                        second_half_avg = sum(rates[mid:]) / (len(rates) - mid) if len(rates) > mid else 0
                        
                        if second_half_avg > first_half_avg * 1.2:
                            trend = "increasing"
                        elif second_half_avg < first_half_avg * 0.8:
                            trend = "decreasing"
                        else:
                            trend = "stable"
                        
                        # Positive/Negative count
                        positive_count = sum(1 for r in rates if r > 0)
                        negative_count = sum(1 for r in rates if r < 0)
                        
                        return {
                            "period_days": days,
                            "data_points": len(rates),
                            "avg_rate_pct": round(avg_rate * 100, 4),
                            "max_rate_pct": round(max_rate * 100, 4),
                            "min_rate_pct": round(min_rate * 100, 4),
                            "trend": trend,
                            "positive_periods": positive_count,
                            "negative_periods": negative_count,
                            "bullish_bias_pct": round(positive_count / len(rates) * 100, 1) if rates else 0,
                            "cumulative_funding_pct": round(sum(rates) * 100, 4)
                        }
                        
            return {"trend": "unknown", "avg_rate_pct": 0}
            
        except Exception as e:
            logger.error(f"❌ Coinglass funding history error: {e}")
            return {"trend": "unknown", "avg_rate_pct": 0}
    
    async def get_basis(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Get Basis (Spot-Perp Premium/Discount).
        Positive basis = Perp trading at premium (bullish)
        Negative basis = Perp trading at discount (bearish)
        """
        try:
            client = await self._get_client()
            
            # Get perpetual prices
            response = await client.get(
                f"{self.BASE_URL}/perpetual_market",
                params={"symbol": symbol},
                headers=self._get_headers()
            )
            
            if response.status_code == 200:
                data = response.json()
                if data.get("success"):
                    market_data = data.get("data", {})
                    
                    spot_price = float(market_data.get("spotPrice", 0))
                    perp_price = float(market_data.get("perpPrice", 0))
                    
                    if spot_price > 0 and perp_price > 0:
                        # Basis = (Perp - Spot) / Spot * 100
                        basis = ((perp_price - spot_price) / spot_price) * 100
                        
                        # Annualized basis (assuming 8h funding)
                        annualized_basis = basis * 3 * 365
                        
                        # Interpretation
                        if basis > 0.1:
                            signal = "CONTANGO_STRONG"  # Strong bullish, consider short perp
                            sentiment = "bullish_premium"
                        elif basis > 0.02:
                            signal = "CONTANGO_MILD"
                            sentiment = "mild_bullish"
                        elif basis < -0.1:
                            signal = "BACKWARDATION_STRONG"  # Strong bearish, consider long perp
                            sentiment = "bearish_discount"
                        elif basis < -0.02:
                            signal = "BACKWARDATION_MILD"
                            sentiment = "mild_bearish"
                        else:
                            signal = "NEUTRAL"
                            sentiment = "neutral"
                        
                        return {
                            "spot_price": spot_price,
                            "perp_price": perp_price,
                            "basis_pct": round(basis, 4),
                            "annualized_basis_pct": round(annualized_basis, 2),
                            "signal": signal,
                            "sentiment": sentiment,
                            "arbitrage_opportunity": abs(basis) > 0.1,
                            "direction": "short_perp_long_spot" if basis > 0.1 else "long_perp_short_spot" if basis < -0.1 else "none"
                        }
            
            # Fallback: calculate from other endpoints
            return {"basis_pct": 0, "signal": "NO_DATA", "sentiment": "unknown"}
            
        except Exception as e:
            logger.error(f"❌ Coinglass basis error: {e}")
            return {"basis_pct": 0, "signal": "NO_DATA", "sentiment": "unknown"}
    
    async def get_oi_weighted_funding(self, symbol: str = "BTC") -> Dict[str, Any]:
        """
        Calculate OI-Weighted Funding Rate.
        More accurate than simple average as it weights by exchange OI.
        """
        funding = await self.get_funding_rate(symbol)
        oi = await self.get_open_interest(symbol)
        
        return {
            "symbol": symbol,
            "oi_weighted_rate": funding.get("oi_weighted_rate", 0),
            "oi_weighted_rate_pct": funding.get("oi_weighted_rate_pct", 0),
            "annualized_rate_pct": funding.get("annualized_rate_pct", 0),
            "total_open_interest": oi.get("open_interest_usd", 0),
            "oi_change_24h_pct": oi.get("open_interest_change_24h", 0),
            "funding_signal": funding.get("signal", "NEUTRAL"),
            "funding_sentiment": funding.get("sentiment", "neutral"),
            "interpretation": self._interpret_oi_funding(
                funding.get("oi_weighted_rate", 0),
                oi.get("open_interest_change_24h", 0)
            )
        }
    
    def _interpret_oi_funding(self, funding_rate: float, oi_change: float) -> str:
        """Interpret OI + Funding combination"""
        if funding_rate > 0.01 and oi_change > 5:
            return "🔴 EXTREME GREED: High funding + Rising OI = Overleveraged longs, crash risk"
        elif funding_rate > 0.01 and oi_change < -5:
            return "⚠️ LONG CAPITULATION: High funding but OI dropping = Longs closing"
        elif funding_rate < -0.01 and oi_change > 5:
            return "🔴 EXTREME FEAR: Negative funding + Rising OI = Overleveraged shorts, squeeze risk"
        elif funding_rate < -0.01 and oi_change < -5:
            return "⚠️ SHORT CAPITULATION: Negative funding + OI dropping = Shorts closing"
        elif abs(funding_rate) < 0.005 and abs(oi_change) < 3:
            return "⚪ BALANCED: Low funding + Stable OI = Healthy market"
        else:
            return "📊 MIXED SIGNALS: Monitor for clearer direction"

    async def get_full_analysis(self, symbol: str = "BTC") -> Dict[str, Any]:
        """Get complete Coinglass analysis for a symbol"""
        heatmap = await self.get_liquidation_heatmap(symbol)
        ls_ratio = await self.get_long_short_ratio(symbol)
        oi = await self.get_open_interest(symbol)
        funding = await self.get_funding_rate(symbol)
        funding_history = await self.get_funding_rate_history(symbol)
        basis = await self.get_basis(symbol)
        oi_weighted = await self.get_oi_weighted_funding(symbol)
        
        result = {
            "symbol": symbol,
            "timestamp": datetime.utcnow().isoformat(),
            "long_short_ratio": ls_ratio,
            "open_interest": oi,
            "funding_rate": funding,
            "funding_history": funding_history,
            "basis": basis,
            "oi_weighted_funding": oi_weighted,
            "liquidation_heatmap": None,
            "liquidation_alert": None,
            "derivatives_summary": None
        }
        
        if heatmap:
            result["liquidation_heatmap"] = {
                "current_price": heatmap.current_price,
                "nearest_long_liq": heatmap.nearest_long_liq,
                "nearest_short_liq": heatmap.nearest_short_liq,
                "long_liq_24h_usd": heatmap.long_liq_volume_24h,
                "short_liq_24h_usd": heatmap.short_liq_volume_24h,
                "top_clusters": [
                    {
                        "price": c.price,
                        "total_usd": c.total_liquidations_usd,
                        "side": c.side,
                        "intensity": c.intensity
                    }
                    for c in heatmap.clusters[:5]
                ]
            }
            
            # Generate alert if price is near liquidation cluster
            if heatmap.nearest_long_liq:
                dist_to_long = abs(heatmap.current_price - heatmap.nearest_long_liq) / heatmap.current_price * 100
                if dist_to_long < 2:  # Within 2%
                    result["liquidation_alert"] = {
                        "type": "LONG_LIQUIDATION_RISK",
                        "distance_pct": dist_to_long,
                        "target_price": heatmap.nearest_long_liq,
                        "message": f"Price within {dist_to_long:.1f}% of major long liquidation zone at ${heatmap.nearest_long_liq:,.0f}"
                    }
            
            if heatmap.nearest_short_liq:
                dist_to_short = abs(heatmap.nearest_short_liq - heatmap.current_price) / heatmap.current_price * 100
                if dist_to_short < 2:
                    result["liquidation_alert"] = {
                        "type": "SHORT_SQUEEZE_POTENTIAL",
                        "distance_pct": dist_to_short,
                        "target_price": heatmap.nearest_short_liq,
                        "message": f"Price within {dist_to_short:.1f}% of major short liquidation zone at ${heatmap.nearest_short_liq:,.0f}"
                    }
        
        # Generate comprehensive derivatives summary for AI
        result["derivatives_summary"] = self._generate_derivatives_summary(result)
        
        return result
    
    def _generate_derivatives_summary(self, data: Dict[str, Any]) -> str:
        """Generate human-readable derivatives summary for AI Council"""
        lines = ["📊 DERIVATIVES ANALYSIS SUMMARY", "═" * 45]
        
        # Funding Rate
        fr = data.get("funding_rate", {})
        if fr:
            emoji = "🟢" if fr.get("signal") in ["LONG_OPPORTUNITY", "MILD_LONG_BIAS"] else "🔴" if fr.get("signal") in ["SHORT_OPPORTUNITY", "MILD_SHORT_BIAS"] else "⚪"
            lines.append(f"{emoji} FUNDING: {fr.get('oi_weighted_rate_pct', 0):.4f}% | {fr.get('sentiment', 'unknown').upper()} | Signal: {fr.get('signal', 'N/A')}")
        
        # Funding History Trend
        fh = data.get("funding_history", {})
        if fh.get("trend"):
            lines.append(f"📈 FUNDING TREND ({fh.get('period_days', 7)}d): {fh.get('trend', 'unknown').upper()} | Avg: {fh.get('avg_rate_pct', 0):.4f}% | Bullish bias: {fh.get('bullish_bias_pct', 0):.0f}%")
        
        # Basis
        basis = data.get("basis", {})
        if basis.get("basis_pct") is not None:
            emoji = "📈" if basis.get("basis_pct", 0) > 0 else "📉" if basis.get("basis_pct", 0) < 0 else "➡️"
            lines.append(f"{emoji} BASIS: {basis.get('basis_pct', 0):.4f}% | {basis.get('sentiment', 'neutral').upper()} | Annualized: {basis.get('annualized_basis_pct', 0):.2f}%")
            if basis.get("arbitrage_opportunity"):
                lines.append(f"   💰 ARBITRAGE: {basis.get('direction', 'none')}")
        
        # OI-Weighted Analysis
        oi_w = data.get("oi_weighted_funding", {})
        if oi_w.get("interpretation"):
            lines.append(f"🎯 OI+FUNDING: {oi_w.get('interpretation', '')}")
        
        # Long/Short Ratio
        lsr = data.get("long_short_ratio", {})
        if lsr:
            ratio = lsr.get("long_short_ratio", 1.0)
            emoji = "🟢" if ratio > 1.2 else "🔴" if ratio < 0.8 else "⚪"
            lines.append(f"{emoji} L/S RATIO: {ratio:.2f} | Longs: {lsr.get('long_ratio', 50):.1f}% | Shorts: {lsr.get('short_ratio', 50):.1f}%")
        
        # Open Interest
        oi = data.get("open_interest", {})
        if oi.get("open_interest_usd"):
            change = oi.get("open_interest_change_24h", 0)
            emoji = "📈" if change > 0 else "📉" if change < 0 else "➡️"
            lines.append(f"{emoji} OPEN INTEREST: ${oi.get('open_interest_usd', 0)/1e9:.2f}B | 24h: {change:+.1f}%")
        
        # Liquidation Alert
        liq_alert = data.get("liquidation_alert")
        if liq_alert:
            lines.append(f"⚠️ LIQUIDATION ALERT: {liq_alert.get('message', '')}")
        
        lines.append("═" * 45)
        return "\n".join(lines)
    
    async def close(self):
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()


# Singleton
_coinglass_client: Optional[CoinglassClient] = None

def get_coinglass_client() -> CoinglassClient:
    global _coinglass_client
    if _coinglass_client is None:
        _coinglass_client = CoinglassClient()
    return _coinglass_client

