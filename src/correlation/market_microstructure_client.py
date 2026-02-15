"""
Market Microstructure Analysis Client
Tick-by-tick analysis, spread dynamics, market maker behavior
Provides institutional-grade execution quality insights
"""
import asyncio
from typing import Dict, List, Any, Deque
from datetime import datetime, timedelta
from collections import deque
import logging

logger = logging.getLogger(__name__)


class MarketMicrostructureClient:
    """
    Analyzes market microstructure for optimal execution.
    Tracks spread dynamics, market maker behavior, and order flow toxicity.
    """
    
    def __init__(self):
        self.tick_buffer = deque(maxlen=1000)  # Last 1000 ticks
        self.spread_history = deque(maxlen=500)  # Last 500 spread samples
        logger.info("🔬 Market Microstructure Client initialized")
    
    def analyze_spread_dynamics(self, orderbook: Any) -> Dict:
        """
        Analyze bid-ask spread dynamics.
        
        Args:
            orderbook: Current order book with bids/asks
        
        Returns:
            Spread analysis with dynamics
        """
        try:
            if not orderbook or not orderbook.bids or not orderbook.asks:
                return {"error": "No orderbook data"}
            
            # Calculate current spread
            best_bid = orderbook.bids[0].price if orderbook.bids else 0
            best_ask = orderbook.asks[0].price if orderbook.asks else 0
            
            if best_bid == 0 or best_ask == 0:
                return {"error": "Invalid prices"}
            
            spread_absolute = best_ask - best_bid
            spread_pct = (spread_absolute / best_bid) * 100
            mid_price = (best_bid + best_ask) / 2
            
            # Track spread over time
            self.spread_history.append({
                "timestamp": datetime.utcnow(),
                "spread_pct": spread_pct,
                "mid_price": mid_price
            })
            
            # Calculate spread statistics
            if len(self.spread_history) > 10:
                recent_spreads = [s["spread_pct"] for s in list(self.spread_history)[-100:]]
                avg_spread = sum(recent_spreads) / len(recent_spreads)
                spread_volatility = (sum((s - avg_spread) ** 2 for s in recent_spreads) / len(recent_spreads)) ** 0.5
                
                # Spread dynamics
                if spread_pct > avg_spread * 1.5:
                    spread_regime = "WIDENING - Low liquidity or high volatility"
                elif spread_pct < avg_spread * 0.7:
                    spread_regime = "TIGHTENING - High liquidity or market maker competition"
                else:
                    spread_regime = "STABLE - Normal market conditions"
            else:
                avg_spread = spread_pct
                spread_volatility = 0
                spread_regime = "INSUFFICIENT_HISTORY"
            
            # Market quality assessment
            if spread_pct < 0.05:
                market_quality = "EXCELLENT - Tight spread, low execution cost"
            elif spread_pct < 0.10:
                market_quality = "GOOD - Acceptable spread"
            elif spread_pct < 0.20:
                market_quality = "FAIR - Moderate execution cost"
            else:
                market_quality = "POOR - Wide spread, high cost"
            
            result = {
                "current_spread": {
                    "absolute": spread_absolute,
                    "percentage": spread_pct,
                    "bps": spread_pct * 100  # Basis points
                },
                "spread_statistics": {
                    "average_spread_pct": avg_spread,
                    "spread_volatility": spread_volatility,
                    "regime": spread_regime
                },
                "market_quality": market_quality,
                "execution_cost_estimate": {
                    "taker_cost_pct": spread_pct / 2,  # Half spread
                    "cost_per_100k": (spread_pct / 2) * 1000  # In USD for $100K order
                }
            }
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Spread dynamics error: {e}")
            return {"error": str(e)}
    
    def detect_market_maker_patterns(self, orderbook: Any, depth_levels: int = 100) -> Dict:
        """
        Detect market maker behavior patterns.
        
        Looks for:
        - Layered orders (MM quoting strategy)
        - Order clustering
        - Spoofing patterns (large orders that disappear)
        """
        try:
            if not orderbook or not orderbook.bids or not orderbook.asks:
                return {"error": "No orderbook data"}
            
            # Analyze bid side
            bid_sizes = [order.size for order in orderbook.bids[:depth_levels]]
            bid_prices = [order.price for order in orderbook.bids[:depth_levels]]
            
            # Analyze ask side
            ask_sizes = [order.size for order in orderbook.asks[:depth_levels]]
            ask_prices = [order.price for order in orderbook.asks[:depth_levels]]
            
            # Detect layering (many small orders at similar prices)
            def detect_layering(sizes, prices):
                if len(sizes) < 10:
                    return False
                
                # Check for many similar-sized orders
                avg_size = sum(sizes[:10]) / 10
                similar_count = sum(1 for s in sizes[:20] if abs(s - avg_size) / avg_size < 0.2)
                
                # If >60% of orders are similar size = likely MM layering
                return similar_count > 12
            
            bid_layering = detect_layering(bid_sizes, bid_prices)
            ask_layering = detect_layering(ask_sizes, ask_prices)
            
            # Detect large walls (potential spoofing)
            avg_bid_size = sum(bid_sizes[:20]) / 20 if len(bid_sizes) >= 20 else 0
            avg_ask_size = sum(ask_sizes[:20]) / 20 if len(ask_sizes) >= 20 else 0
            
            large_bid_walls = [
                {"price": bid_prices[i], "size": bid_sizes[i], "vs_avg": bid_sizes[i] / avg_bid_size}
                for i in range(min(20, len(bid_sizes)))
                if bid_sizes[i] > avg_bid_size * 3
            ]
            
            large_ask_walls = [
                {"price": ask_prices[i], "size": ask_sizes[i], "vs_avg": ask_sizes[i] / avg_ask_size}
                for i in range(min(20, len(ask_sizes)))
                if ask_sizes[i] > avg_ask_size * 3
            ]
            
            # Market maker activity score
            mm_activity_score = 0
            if bid_layering: mm_activity_score += 30
            if ask_layering: mm_activity_score += 30
            if len(large_bid_walls) > 0: mm_activity_score += 20
            if len(large_ask_walls) > 0: mm_activity_score += 20
            
            if mm_activity_score > 60:
                mm_presence = "HIGH - Active market making"
            elif mm_activity_score > 30:
                mm_presence = "MODERATE - Some MM activity"
            else:
                mm_presence = "LOW - Organic order flow"
            
            result = {
                "market_maker_patterns": {
                    "bid_layering_detected": bid_layering,
                    "ask_layering_detected": ask_layering,
                    "large_bid_walls": len(large_bid_walls),
                    "large_ask_walls": len(large_ask_walls),
                    "mm_presence": mm_presence,
                    "mm_activity_score": mm_activity_score
                },
                "walls": {
                    "bid_walls": large_bid_walls[:5],  # Top 5
                    "ask_walls": large_ask_walls[:5]   # Top 5
                },
                "interpretation": self._interpret_mm_patterns(bid_layering, ask_layering, large_bid_walls, large_ask_walls)
            }
            
            return result
            
        except Exception as e:
            logger.error(f"❌ MM pattern detection error: {e}")
            return {"error": str(e)}
    
    def _interpret_mm_patterns(self, bid_layering, ask_layering, bid_walls, ask_walls):
        """Interpret market maker patterns for trading."""
        
        if bid_layering and not ask_layering:
            return "MMs supporting downside - Bullish bias"
        elif ask_layering and not bid_layering:
            return "MMs capping upside - Bearish bias"
        elif len(bid_walls) > len(ask_walls) * 1.5:
            return "Strong bid support from MMs - Bullish"
        elif len(ask_walls) > len(bid_walls) * 1.5:
            return "Heavy ask resistance from MMs - Bearish"
        elif bid_layering and ask_layering:
            return "MMs providing liquidity both sides - Neutral/Ranging"
        else:
            return "Organic order flow - No clear MM bias"
    
    async def get_full_microstructure_analysis(self, symbol: str, orderbook: Any) -> Dict:
        """
        Complete market microstructure analysis.
        
        Args:
            symbol: Trading symbol
            orderbook: Current order book
        
        Returns:
            Comprehensive microstructure analysis
        """
        try:
            logger.info(f"🔬 Analyzing market microstructure for {symbol}...")
            
            # 1. Spread dynamics
            spread_analysis = self.analyze_spread_dynamics(orderbook)
            
            # 2. Market maker patterns
            mm_patterns = self.detect_market_maker_patterns(orderbook, depth_levels=100)
            
            # 3. Overall assessment
            spread_quality = spread_analysis.get("market_quality", "UNKNOWN")
            mm_presence = mm_patterns.get("market_maker_patterns", {}).get("mm_presence", "UNKNOWN")
            
            # Execution quality score (0-100)
            exec_score = 50  # Base
            
            if "EXCELLENT" in spread_quality:
                exec_score += 25
            elif "GOOD" in spread_quality:
                exec_score += 15
            elif "POOR" in spread_quality:
                exec_score -= 20
            
            if "HIGH" in mm_presence:
                exec_score += 15  # Good liquidity
            elif "LOW" in mm_presence:
                exec_score -= 10  # May have slippage
            
            # Final assessment
            if exec_score >= 80:
                overall_quality = "EXCELLENT - Optimal execution conditions"
            elif exec_score >= 65:
                overall_quality = "GOOD - Favorable execution"
            elif exec_score >= 50:
                overall_quality = "FAIR - Acceptable execution"
            else:
                overall_quality = "POOR - Caution on large orders"
            
            result = {
                "symbol": symbol,
                "spread_dynamics": spread_analysis,
                "market_maker_patterns": mm_patterns,
                "execution_quality": {
                    "score": exec_score,
                    "assessment": overall_quality
                },
                "trading_recommendations": {
                    "optimal_order_type": "LIMIT" if exec_score < 60 else "MARKET",
                    "execution_strategy": "TWAP" if exec_score < 50 else ("VWAP" if exec_score < 70 else "AGGRESSIVE"),
                    "size_limits": "$100K+" if exec_score >= 80 else ("$50K" if exec_score >= 60 else "$25K max")
                },
                "timestamp": datetime.utcnow().isoformat()
            }
            
            logger.info(f"✅ Microstructure: Exec score {exec_score}/100, Quality: {overall_quality}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Microstructure analysis error: {e}")
            return {"error": str(e)}


# Factory function
async def get_market_microstructure_client():
    return MarketMicrostructureClient()


