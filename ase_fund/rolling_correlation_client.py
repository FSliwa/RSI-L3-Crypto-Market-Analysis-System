"""
Rolling Correlation & Regime Shift Detection Client
Provides short-term rolling correlations (1h, 4h, 1d) and real-time regime shift detection.

Key Features:
1. Rolling correlations with configurable windows (1h, 4h, 1d, 7d)
2. Correlation velocity (how fast correlation is changing)
3. Regime shift detection (STABLE, BREAKOUT, BREAKDOWN, DECOUPLING)
4. Intraday correlation analysis optimized for 15-minute scalping
5. Cross-asset regime classification

Data Sources:
- Binance/CCXT for crypto prices
- Internal market client for multi-timeframe data
"""

import asyncio
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from enum import Enum
import logging
import statistics

logger = logging.getLogger("RollingCorrelationClient")


class CorrelationRegime(Enum):
    """Correlation regime classification"""
    STABLE = "STABLE"  # Correlation within normal range, no significant change
    STRENGTHENING = "STRENGTHENING"  # Correlation increasing (moving toward +1 or -1)
    WEAKENING = "WEAKENING"  # Correlation decreasing (moving toward 0)
    BREAKOUT = "BREAKOUT"  # Rapid positive correlation increase
    BREAKDOWN = "BREAKDOWN"  # Rapid correlation decrease / flip
    DECOUPLING = "DECOUPLING"  # Asset decoupling from reference (corr -> 0)
    INVERSE_FLIP = "INVERSE_FLIP"  # Correlation flipped sign (+ to - or vice versa)


@dataclass
class RollingCorrelation:
    """Single rolling correlation datapoint"""
    symbol: str
    reference: str  # e.g., "BTC", "DXY", "SPX"
    window: str  # "1h", "4h", "1d", "7d"
    correlation: float
    correlation_1h_ago: float = 0.0
    correlation_4h_ago: float = 0.0
    correlation_1d_ago: float = 0.0
    velocity_1h: float = 0.0  # Change per hour
    velocity_4h: float = 0.0  # Change per 4 hours
    regime: CorrelationRegime = CorrelationRegime.STABLE
    confidence: float = 0.0
    timestamp: datetime = field(default_factory=datetime.utcnow)


@dataclass
class CorrelationRegimeShift:
    """Detected regime shift event"""
    symbol: str
    reference: str
    old_regime: CorrelationRegime
    new_regime: CorrelationRegime
    old_correlation: float
    new_correlation: float
    shift_magnitude: float
    shift_duration_minutes: int
    confidence: float
    trading_implication: str
    timestamp: datetime = field(default_factory=datetime.utcnow)


class RollingCorrelationClient:
    """
    Rolling Correlation & Regime Shift Detection for Titan V4.
    
    Optimized for 15-minute scalping with:
    - 1h, 4h, 1d rolling windows
    - Real-time regime shift detection
    - Intraday correlation velocity tracking
    - Cross-asset regime classification
    """
    
    # Reference assets for correlation
    CRYPTO_REFERENCES = ["BTC", "ETH"]
    MACRO_REFERENCES = ["DXY", "SPX", "VIX", "GOLD"]
    
    # Window configurations (candles)
    WINDOW_CONFIG = {
        "1h": {"timeframe": "1m", "candles": 60},     # 60 x 1min = 1 hour
        "4h": {"timeframe": "5m", "candles": 48},     # 48 x 5min = 4 hours
        "1d": {"timeframe": "15m", "candles": 96},    # 96 x 15min = 24 hours
        "7d": {"timeframe": "1h", "candles": 168},    # 168 x 1h = 7 days
    }
    
    # Regime shift thresholds
    REGIME_THRESHOLDS = {
        "breakout": 0.15,           # Correlation change > 0.15 in window = breakout
        "breakdown": -0.15,         # Correlation change < -0.15 = breakdown
        "decoupling": 0.3,          # Absolute corr < 0.3 AND was > 0.6 = decoupling
        "inverse_flip": 0.0,        # Sign change = inverse flip
        "velocity_high": 0.05,      # Change > 0.05/hour = high velocity
        "velocity_extreme": 0.10,   # Change > 0.10/hour = extreme velocity
    }
    
    def __init__(self, market_client=None):
        self.market = market_client
        self._correlation_history: Dict[str, List[RollingCorrelation]] = {}
        self._regime_shifts: List[CorrelationRegimeShift] = []
        logger.info("📊 Rolling Correlation Client initialized")
    
    def _calculate_pearson_correlation(self, prices1: List[float], prices2: List[float]) -> float:
        """Calculate Pearson correlation coefficient."""
        if len(prices1) != len(prices2) or len(prices1) < 5:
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
    
    def _calculate_returns(self, prices: List[float]) -> List[float]:
        """Calculate percentage returns from prices."""
        if len(prices) < 2:
            return []
        return [(prices[i] - prices[i-1]) / prices[i-1] if prices[i-1] != 0 else 0 
                for i in range(1, len(prices))]
    
    def _detect_regime(
        self, 
        current_corr: float, 
        prev_corr_1h: float, 
        prev_corr_4h: float,
        prev_corr_1d: float
    ) -> Tuple[CorrelationRegime, float]:
        """
        Detect correlation regime based on current and historical correlations.
        
        Returns:
            Tuple of (regime, confidence)
        """
        # Calculate changes
        change_1h = current_corr - prev_corr_1h if prev_corr_1h != 0 else 0
        change_4h = current_corr - prev_corr_4h if prev_corr_4h != 0 else 0
        change_1d = current_corr - prev_corr_1d if prev_corr_1d != 0 else 0
        
        velocity = change_1h  # Hourly velocity
        
        # Check for sign flip (inverse flip)
        if prev_corr_1h != 0 and (current_corr * prev_corr_1h < 0):
            return CorrelationRegime.INVERSE_FLIP, 0.9
        
        # Check for decoupling
        if abs(current_corr) < 0.3 and abs(prev_corr_1d) > 0.6:
            return CorrelationRegime.DECOUPLING, 0.85
        
        # Check for breakout (rapid increase)
        if change_4h > self.REGIME_THRESHOLDS["breakout"]:
            confidence = min(1.0, abs(change_4h) / 0.3)
            return CorrelationRegime.BREAKOUT, confidence
        
        # Check for breakdown (rapid decrease)
        if change_4h < self.REGIME_THRESHOLDS["breakdown"]:
            confidence = min(1.0, abs(change_4h) / 0.3)
            return CorrelationRegime.BREAKDOWN, confidence
        
        # Check for strengthening (correlation moving away from 0)
        if abs(current_corr) > abs(prev_corr_4h) and abs(change_4h) > 0.05:
            return CorrelationRegime.STRENGTHENING, 0.7
        
        # Check for weakening (correlation moving toward 0)
        if abs(current_corr) < abs(prev_corr_4h) and abs(change_4h) > 0.05:
            return CorrelationRegime.WEAKENING, 0.7
        
        # Default: stable
        return CorrelationRegime.STABLE, 0.5
    
    def _generate_trading_implication(
        self, 
        regime: CorrelationRegime, 
        reference: str,
        current_corr: float
    ) -> str:
        """Generate trading implication based on regime and reference asset."""
        
        implications = {
            CorrelationRegime.STABLE: f"Normal {reference} correlation - standard position sizing",
            CorrelationRegime.STRENGTHENING: f"Increasing {reference} dependence - monitor {reference} closely for entry/exit",
            CorrelationRegime.WEAKENING: f"Decreasing {reference} correlation - asset trading independently",
            CorrelationRegime.BREAKOUT: f"ALERT: Sudden {reference} correlation spike - check {reference} for leading signal",
            CorrelationRegime.BREAKDOWN: f"ALERT: {reference} correlation breaking down - potential independent move",
            CorrelationRegime.DECOUPLING: f"CRITICAL: Asset decoupling from {reference} - watch for new regime",
            CorrelationRegime.INVERSE_FLIP: f"CRITICAL: Correlation flipped sign - {reference} now INVERSE indicator!",
        }
        
        base_implication = implications.get(regime, "Unknown regime")
        
        # Add directional context
        if reference in ["DXY"]:
            if current_corr < -0.5:
                base_implication += " | DXY↑ = Crypto↓ relationship strong"
            elif current_corr > 0.3:
                base_implication += " | WARNING: Unusual positive DXY correlation"
        elif reference in ["SPX", "QQQ"]:
            if current_corr > 0.6:
                base_implication += " | Risk-on trade: follows equities"
            elif current_corr < 0.3:
                base_implication += " | Decoupled from equities - independent catalyst"
        elif reference == "BTC":
            if current_corr > 0.85:
                base_implication += " | High BTC beta - follows BTC closely"
            elif current_corr < 0.5:
                base_implication += " | Low BTC correlation - altcoin-specific move"
        
        return base_implication
    
    async def _fetch_reference_prices(
        self, 
        reference: str, 
        timeframe: str, 
        limit: int
    ) -> List[float]:
        """Fetch prices for a reference asset."""
        try:
            # For crypto references
            if reference in ["BTC", "ETH", "SOL", "BNB"]:
                symbol = f"{reference}USDT"
                ohlcv = await self.market.fetch_ohlcv(
                    symbol=f"{reference}/USDT",
                    timeframe=timeframe,
                    limit=limit
                )
                if ohlcv:
                    return [c[4] for c in ohlcv]  # Close prices
            
            # For macro references (would need Yahoo Finance or similar)
            # For now, return empty - macro correlations use daily data from other clients
            return []
            
        except Exception as e:
            logger.debug(f"Error fetching {reference} prices: {e}")
            return []
    
    async def calculate_rolling_correlations(
        self,
        symbol: str,
        current_prices_1m: List[float],
        current_prices_5m: List[float],
        current_prices_15m: List[float],
        current_prices_1h: List[float],
    ) -> Dict[str, Any]:
        """
        Calculate rolling correlations for multiple windows.
        
        Args:
            symbol: Asset symbol (e.g., "ADA")
            current_prices_1m: Last 60+ 1-minute prices
            current_prices_5m: Last 50+ 5-minute prices
            current_prices_15m: Last 100+ 15-minute prices
            current_prices_1h: Last 168+ 1-hour prices
        
        Returns:
            Comprehensive rolling correlation analysis
        """
        try:
            logger.info(f"📊 Calculating rolling correlations for {symbol}...")
            
            results = {
                "symbol": symbol,
                "timestamp": datetime.utcnow().isoformat(),
                "rolling_correlations": {},
                "regime_analysis": {},
                "velocity_analysis": {},
                "trading_signals": [],
                "regime_shifts": [],
                "summary": {}
            }
            
            # Process each reference asset
            for reference in self.CRYPTO_REFERENCES:
                if reference == symbol.replace("USDT", ""):
                    continue
                
                ref_correlations = {}
                
                # Fetch reference prices for each timeframe
                ref_prices_1m = await self._fetch_reference_prices(reference, "1m", 60)
                ref_prices_5m = await self._fetch_reference_prices(reference, "5m", 48)
                ref_prices_15m = await self._fetch_reference_prices(reference, "15m", 96)
                ref_prices_1h = await self._fetch_reference_prices(reference, "1h", 168)
                
                # Calculate correlations for each window
                correlations = {}
                
                # 1H Window (using 1m data)
                if len(current_prices_1m) >= 60 and len(ref_prices_1m) >= 60:
                    returns1 = self._calculate_returns(current_prices_1m[-60:])
                    returns2 = self._calculate_returns(ref_prices_1m[-60:])
                    if returns1 and returns2:
                        min_len = min(len(returns1), len(returns2))
                        correlations["1h"] = self._calculate_pearson_correlation(
                            returns1[-min_len:], returns2[-min_len:]
                        )
                
                # 4H Window (using 5m data)
                if len(current_prices_5m) >= 48 and len(ref_prices_5m) >= 48:
                    returns1 = self._calculate_returns(current_prices_5m[-48:])
                    returns2 = self._calculate_returns(ref_prices_5m[-48:])
                    if returns1 and returns2:
                        min_len = min(len(returns1), len(returns2))
                        correlations["4h"] = self._calculate_pearson_correlation(
                            returns1[-min_len:], returns2[-min_len:]
                        )
                
                # 1D Window (using 15m data)
                if len(current_prices_15m) >= 96 and len(ref_prices_15m) >= 96:
                    returns1 = self._calculate_returns(current_prices_15m[-96:])
                    returns2 = self._calculate_returns(ref_prices_15m[-96:])
                    if returns1 and returns2:
                        min_len = min(len(returns1), len(returns2))
                        correlations["1d"] = self._calculate_pearson_correlation(
                            returns1[-min_len:], returns2[-min_len:]
                        )
                
                # 7D Window (using 1h data)
                if len(current_prices_1h) >= 168 and len(ref_prices_1h) >= 168:
                    returns1 = self._calculate_returns(current_prices_1h[-168:])
                    returns2 = self._calculate_returns(ref_prices_1h[-168:])
                    if returns1 and returns2:
                        min_len = min(len(returns1), len(returns2))
                        correlations["7d"] = self._calculate_pearson_correlation(
                            returns1[-min_len:], returns2[-min_len:]
                        )
                
                if correlations:
                    ref_correlations = correlations
                    
                    # Calculate velocity (rate of change)
                    velocity = {}
                    if "1h" in correlations and "4h" in correlations:
                        velocity["1h_vs_4h"] = correlations["1h"] - correlations["4h"]
                    if "4h" in correlations and "1d" in correlations:
                        velocity["4h_vs_1d"] = correlations["4h"] - correlations["1d"]
                    if "1d" in correlations and "7d" in correlations:
                        velocity["1d_vs_7d"] = correlations["1d"] - correlations["7d"]
                    
                    # Detect regime
                    current = correlations.get("1h", correlations.get("4h", 0))
                    prev_1h = correlations.get("4h", current)  # Use 4h as proxy for 1h-ago
                    prev_4h = correlations.get("1d", current)  # Use 1d as proxy for 4h-ago
                    prev_1d = correlations.get("7d", current)  # Use 7d as proxy for 1d-ago
                    
                    regime, confidence = self._detect_regime(current, prev_1h, prev_4h, prev_1d)
                    implication = self._generate_trading_implication(regime, reference, current)
                    
                    results["rolling_correlations"][reference] = {
                        "correlations": correlations,
                        "velocity": velocity,
                        "current": current,
                        "regime": regime.value,
                        "regime_confidence": confidence,
                        "trading_implication": implication
                    }
                    
                    # Track regime shifts
                    if regime in [CorrelationRegime.BREAKOUT, CorrelationRegime.BREAKDOWN, 
                                  CorrelationRegime.DECOUPLING, CorrelationRegime.INVERSE_FLIP]:
                        results["regime_shifts"].append({
                            "reference": reference,
                            "regime": regime.value,
                            "correlation": current,
                            "confidence": confidence,
                            "implication": implication
                        })
                        results["trading_signals"].append(
                            f"⚠️ {reference} REGIME SHIFT: {regime.value} (corr: {current:.2f})"
                        )
            
            # Generate summary
            all_regimes = [v.get("regime", "STABLE") for v in results["rolling_correlations"].values()]
            critical_shifts = len([r for r in all_regimes if r in ["BREAKOUT", "BREAKDOWN", "DECOUPLING", "INVERSE_FLIP"]])
            
            btc_corr = results["rolling_correlations"].get("BTC", {}).get("current", 0)
            eth_corr = results["rolling_correlations"].get("ETH", {}).get("current", 0)
            
            results["summary"] = {
                "btc_correlation_1h": btc_corr,
                "eth_correlation_1h": eth_corr,
                "critical_regime_shifts": critical_shifts,
                "overall_regime": "ALERT" if critical_shifts > 0 else "STABLE",
                "independence_score": 1 - (abs(btc_corr) + abs(eth_corr)) / 2,
                "interpretation": self._generate_summary_interpretation(
                    btc_corr, eth_corr, critical_shifts
                )
            }
            
            logger.info(f"📊 Rolling correlations calculated: BTC={btc_corr:.2f}, ETH={eth_corr:.2f}, Shifts={critical_shifts}")
            
            return results
            
        except Exception as e:
            logger.error(f"Rolling correlation calculation failed: {e}")
            return {
                "symbol": symbol,
                "error": str(e),
                "rolling_correlations": {},
                "regime_shifts": [],
                "summary": {"overall_regime": "ERROR"}
            }
    
    def _generate_summary_interpretation(
        self, 
        btc_corr: float, 
        eth_corr: float, 
        critical_shifts: int
    ) -> str:
        """Generate human-readable summary interpretation."""
        
        parts = []
        
        # BTC correlation interpretation
        if abs(btc_corr) > 0.8:
            parts.append(f"HIGH BTC beta ({btc_corr:.2f}) - follows BTC closely")
        elif abs(btc_corr) > 0.5:
            parts.append(f"MODERATE BTC correlation ({btc_corr:.2f})")
        else:
            parts.append(f"LOW BTC correlation ({btc_corr:.2f}) - trades independently")
        
        # ETH correlation interpretation
        if abs(eth_corr) > 0.7 and abs(btc_corr) < 0.5:
            parts.append("ETH-linked (DeFi/L2 behavior)")
        
        # Regime shift warning
        if critical_shifts > 0:
            parts.append(f"⚠️ {critical_shifts} CORRELATION REGIME SHIFT(S) DETECTED!")
        
        # Independence assessment
        avg_corr = (abs(btc_corr) + abs(eth_corr)) / 2
        if avg_corr < 0.4:
            parts.append("Asset is INDEPENDENT - use asset-specific analysis")
        elif avg_corr > 0.7:
            parts.append("Asset is DEPENDENT on majors - monitor BTC/ETH for direction")
        
        return " | ".join(parts)
    
    async def get_intraday_correlation_velocity(
        self,
        symbol: str,
        current_prices_1m: List[float]
    ) -> Dict[str, Any]:
        """
        Calculate intraday correlation velocity for scalping decisions.
        
        Returns how fast the BTC correlation is changing, which is critical
        for 15-minute scalping decisions.
        """
        try:
            btc_prices = await self._fetch_reference_prices("BTC", "1m", 60)
            
            if len(current_prices_1m) < 30 or len(btc_prices) < 30:
                return {"error": "Insufficient data for intraday analysis"}
            
            # Calculate rolling correlation in 10-minute windows
            correlations = []
            window_size = 10
            
            for i in range(0, len(current_prices_1m) - window_size, 5):
                window_asset = current_prices_1m[i:i+window_size]
                window_btc = btc_prices[i:i+window_size] if len(btc_prices) > i+window_size else []
                
                if len(window_asset) == window_size and len(window_btc) == window_size:
                    ret_asset = self._calculate_returns(window_asset)
                    ret_btc = self._calculate_returns(window_btc)
                    if ret_asset and ret_btc:
                        min_len = min(len(ret_asset), len(ret_btc))
                        corr = self._calculate_pearson_correlation(ret_asset[-min_len:], ret_btc[-min_len:])
                        correlations.append(corr)
            
            if len(correlations) < 3:
                return {"error": "Insufficient correlation data points"}
            
            # Calculate velocity (change rate)
            velocity = (correlations[-1] - correlations[0]) / len(correlations)
            acceleration = (correlations[-1] - 2*correlations[len(correlations)//2] + correlations[0]) / (len(correlations)**2)
            
            # Stability assessment
            std_dev = statistics.stdev(correlations) if len(correlations) > 1 else 0
            
            # Trading signal based on velocity
            if abs(velocity) > 0.1:
                signal = "HIGH_VELOCITY - Correlation changing rapidly, expect regime shift"
            elif abs(velocity) > 0.05:
                signal = "MODERATE_VELOCITY - Correlation drifting, monitor closely"
            else:
                signal = "STABLE_VELOCITY - Correlation stable, normal trading"
            
            return {
                "symbol": symbol,
                "current_btc_correlation": correlations[-1] if correlations else 0,
                "correlation_30min_ago": correlations[0] if correlations else 0,
                "velocity_per_10min": velocity,
                "acceleration": acceleration,
                "stability": 1 - min(std_dev, 1),
                "volatility": std_dev,
                "signal": signal,
                "datapoints": len(correlations),
                "interpretation": self._interpret_velocity(velocity, correlations[-1] if correlations else 0)
            }
            
        except Exception as e:
            logger.error(f"Intraday velocity calculation failed: {e}")
            return {"error": str(e)}
    
    def _interpret_velocity(self, velocity: float, current_corr: float) -> str:
        """Interpret correlation velocity for trading decisions."""
        
        if velocity > 0.1:
            if current_corr > 0.7:
                return "STRENGTHENING toward BTC - Expect to follow BTC more closely"
            else:
                return "COUPLING with BTC - Asset becoming more BTC-dependent"
        elif velocity < -0.1:
            if current_corr < 0.3:
                return "DECOUPLING from BTC - Asset trading independently (watch for idiosyncratic move)"
            else:
                return "WEAKENING from BTC - Reducing BTC dependence"
        else:
            if abs(current_corr) > 0.7:
                return "STABLE HIGH correlation - Asset follows BTC"
            elif abs(current_corr) < 0.3:
                return "STABLE LOW correlation - Asset trades independently"
            else:
                return "STABLE MODERATE correlation - Normal market behavior"


# Singleton pattern
_rolling_correlation_client: Optional[RollingCorrelationClient] = None


async def get_rolling_correlation_client(market_client=None) -> RollingCorrelationClient:
    """Get or create the Rolling Correlation Client singleton."""
    global _rolling_correlation_client
    if _rolling_correlation_client is None:
        from data.market import market
        _rolling_correlation_client = RollingCorrelationClient(market_client or market)
    return _rolling_correlation_client
