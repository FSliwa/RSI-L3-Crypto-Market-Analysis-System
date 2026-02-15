"""
ATR-Based Dynamic Stop System for ASE Fund
==========================================

Goal: Ensure trades last approximately 15 minutes regardless of market volatility.

Strategy:
1. Low volatility (ATR% < 0.3%) → Wider stops (more time to hit TP/SL)
2. High volatility (ATR% > 1.5%) → Tighter stops (faster movement)
3. Normal volatility → Standard stops

The system calculates expected time-to-hit based on recent price movement speed.

FIXED: Supports both dict format and CCXT list format [timestamp, open, high, low, close, volume]
"""

import logging
import numpy as np
from typing import Dict, Any, Optional, List, Tuple, Union
from dataclasses import dataclass
from datetime import datetime, timedelta

logger = logging.getLogger("ATRDynamicStops")

# Target trade duration in minutes
TARGET_DURATION_MINUTES = 15

# ATR period for calculations
ATR_PERIOD = 14

# Minimum/Maximum stop distances as ATR multipliers
MIN_ATR_MULTIPLIER = 0.5   # Very high volatility
MAX_ATR_MULTIPLIER = 4.0   # Very low volatility

# Risk:Reward ratios
DEFAULT_RR_RATIO = 1.5  # TP = 1.5x SL distance


def extract_ohlcv_values(candle: Union[Dict, List]) -> Tuple[float, float, float, float]:
    """
    Extract OHLCV values from either dict or CCXT list format.
    
    Dict format: {'open': x, 'high': x, 'low': x, 'close': x} or {'o': x, 'h': x, 'l': x, 'c': x}
    CCXT format: [timestamp, open, high, low, close, volume]
    
    Returns: (open, high, low, close)
    """
    if isinstance(candle, dict):
        o = candle.get('open', candle.get('o', 0))
        h = candle.get('high', candle.get('h', 0))
        l = candle.get('low', candle.get('l', 0))
        c = candle.get('close', candle.get('c', 0))
    elif isinstance(candle, (list, tuple)) and len(candle) >= 5:
        # CCXT format: [timestamp, open, high, low, close, volume]
        o = candle[1]
        h = candle[2]
        l = candle[3]
        c = candle[4]
    else:
        o, h, l, c = 0, 0, 0, 0
    
    return float(o), float(h), float(l), float(c)


@dataclass
class DynamicStopLevels:
    """Dynamic stop loss and take profit levels"""
    entry_price: float
    stop_loss: float
    take_profit: float
    
    # Distances
    sl_distance: float       # Absolute
    sl_distance_pct: float   # Percentage
    tp_distance: float
    tp_distance_pct: float
    
    # ATR info
    atr_value: float
    atr_pct: float
    atr_multiplier_used: float
    
    # Timing estimates
    expected_duration_minutes: float
    volatility_class: str  # "low", "normal", "high", "extreme"
    
    # Direction
    direction: str  # "LONG" or "SHORT"
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'entry_price': self.entry_price,
            'stop_loss': self.stop_loss,
            'take_profit': self.take_profit,
            'sl_distance': self.sl_distance,
            'sl_distance_pct': self.sl_distance_pct,
            'tp_distance': self.tp_distance,
            'tp_distance_pct': self.tp_distance_pct,
            'atr_value': self.atr_value,
            'atr_pct': self.atr_pct,
            'atr_multiplier_used': self.atr_multiplier_used,
            'expected_duration_minutes': self.expected_duration_minutes,
            'volatility_class': self.volatility_class,
            'direction': self.direction
        }


class ATRDynamicStopCalculator:
    """
    Calculates dynamic TP/SL based on ATR and target trade duration.
    
    The key insight: If we know how fast price is moving (via ATR),
    we can set stops at distances that will be reached in ~15 minutes.
    """
    
    def __init__(self, target_duration_minutes: int = TARGET_DURATION_MINUTES):
        self.target_duration = target_duration_minutes
    
    def calculate_atr(self, ohlcv: List[Union[Dict, List]], period: int = ATR_PERIOD) -> Tuple[float, float]:
        """
        Calculate ATR and ATR% from OHLCV data.
        Supports both dict and CCXT list format.
        
        Returns: (atr_value, atr_pct)
        """
        if len(ohlcv) < period + 1:
            return 0.0, 0.0
        
        try:
            # Extract data using helper function
            highs = []
            lows = []
            closes = []
            
            for candle in ohlcv:
                o, h, l, c = extract_ohlcv_values(candle)
                highs.append(h)
                lows.append(l)
                closes.append(c)
            
            # Calculate True Range
            true_ranges = []
            for i in range(1, len(ohlcv)):
                tr1 = highs[i] - lows[i]
                tr2 = abs(highs[i] - closes[i-1])
                tr3 = abs(lows[i] - closes[i-1])
                true_ranges.append(max(tr1, tr2, tr3))
            
            # ATR = average of last 'period' true ranges
            if len(true_ranges) >= period:
                atr = sum(true_ranges[-period:]) / period
            else:
                atr = sum(true_ranges) / len(true_ranges) if true_ranges else 0
            
            current_price = closes[-1] if closes else 1
            atr_pct = (atr / current_price) * 100 if current_price > 0 else 0
            
            return atr, atr_pct
            
        except Exception as e:
            logger.error(f"ATR calculation error: {e}")
            return 0.0, 0.0
    
    def calculate_price_velocity(self, ohlcv: List[Union[Dict, List]], lookback_minutes: int = 60) -> float:
        """
        Calculate average price movement per minute.
        Uses the range (high-low) of each candle to estimate movement speed.
        
        Returns: average price change per minute (absolute)
        """
        if not ohlcv or len(ohlcv) < 2:
            return 0.0
        
        try:
            # Use last 'lookback_minutes' candles (assuming 1-minute candles)
            recent = ohlcv[-lookback_minutes:] if len(ohlcv) > lookback_minutes else ohlcv
            
            # Sum of all candle ranges
            total_range = 0
            for candle in recent:
                _, high, low, _ = extract_ohlcv_values(candle)
                total_range += abs(high - low)
            
            # Average movement per candle (per minute)
            avg_movement_per_minute = total_range / len(recent)
            
            return avg_movement_per_minute
            
        except Exception as e:
            logger.error(f"Price velocity calculation error: {e}")
            return 0.0
    
    def classify_volatility(self, atr_pct: float) -> str:
        """
        Classify market volatility based on ATR%.
        
        Crypto volatility ranges:
        - < 0.3%: Very low (consolidation)
        - 0.3% - 0.8%: Normal
        - 0.8% - 2.0%: High
        - > 2.0%: Extreme (major news, flash crash)
        """
        if atr_pct < 0.3:
            return "low"
        elif atr_pct < 0.8:
            return "normal"
        elif atr_pct < 2.0:
            return "high"
        else:
            return "extreme"
    
    def calculate_optimal_stop_distance(
        self,
        price_velocity: float,
        target_minutes: int,
        atr_value: float,
        direction: str = "LONG"
    ) -> Tuple[float, float]:
        """
        Calculate optimal SL distance to achieve target trade duration.
        
        Logic:
        - If price moves X units per minute
        - And we want trade to last ~15 minutes
        - Then SL distance ≈ X * 15 / safety_factor
        
        Returns: (sl_distance, atr_multiplier_used)
        """
        if price_velocity <= 0 or atr_value <= 0:
            # Fallback to standard 1.5 ATR
            return atr_value * 1.5, 1.5
        
        # Expected distance traveled in target_minutes
        expected_travel = price_velocity * target_minutes
        
        # SL should be slightly beyond expected random walk
        # Use 1.2x safety factor (we don't want to get stopped out by noise)
        sl_distance = expected_travel * 1.2
        
        # Express as ATR multiplier
        atr_multiplier = sl_distance / atr_value
        
        # Clamp to reasonable range
        atr_multiplier = max(MIN_ATR_MULTIPLIER, min(MAX_ATR_MULTIPLIER, atr_multiplier))
        
        # Recalculate final SL distance
        final_sl_distance = atr_value * atr_multiplier
        
        return final_sl_distance, atr_multiplier
    
    def calculate_dynamic_stops(
        self,
        entry_price: float,
        direction: str,
        ohlcv: List[Union[Dict, List]],
        rr_ratio: float = DEFAULT_RR_RATIO,
        target_minutes: int = None
    ) -> Optional[DynamicStopLevels]:
        """
        Main method: Calculate dynamic TP/SL for ~15 minute trades.
        
        Args:
            entry_price: Current price / entry price
            direction: "LONG" or "SHORT"
            ohlcv: List of OHLCV data (dict or CCXT list format)
            rr_ratio: Risk:Reward ratio (TP = SL * rr_ratio)
            target_minutes: Override default target duration
        
        Returns:
            DynamicStopLevels with optimized SL/TP
        """
        if not entry_price or entry_price <= 0:
            logger.error("Invalid entry price")
            return None
        
        if not ohlcv or len(ohlcv) < ATR_PERIOD:
            logger.warning(f"Insufficient OHLCV data ({len(ohlcv) if ohlcv else 0} candles)")
            return None
        
        target = target_minutes or self.target_duration
        
        # Step 1: Calculate ATR
        atr_value, atr_pct = self.calculate_atr(ohlcv)
        
        if atr_value <= 0:
            logger.warning("ATR calculation failed, using fallback")
            atr_value = entry_price * 0.01  # 1% fallback
            atr_pct = 1.0
        
        # Step 2: Calculate price velocity
        price_velocity = self.calculate_price_velocity(ohlcv, lookback_minutes=60)
        
        # Step 3: Classify volatility
        volatility_class = self.classify_volatility(atr_pct)
        
        # Step 4: Calculate optimal SL distance
        sl_distance, atr_multiplier = self.calculate_optimal_stop_distance(
            price_velocity, target, atr_value, direction
        )
        
        # Step 5: Calculate TP distance based on RR ratio
        tp_distance = sl_distance * rr_ratio
        
        # Step 6: Calculate actual price levels
        if direction.upper() == "LONG":
            stop_loss = entry_price - sl_distance
            take_profit = entry_price + tp_distance
        else:  # SHORT
            stop_loss = entry_price + sl_distance
            take_profit = entry_price - tp_distance
        
        # Step 7: Estimate expected duration
        if price_velocity > 0:
            expected_minutes = sl_distance / price_velocity
        else:
            expected_minutes = target
        
        # Calculate percentages
        sl_distance_pct = (sl_distance / entry_price) * 100
        tp_distance_pct = (tp_distance / entry_price) * 100
        
        return DynamicStopLevels(
            entry_price=round(entry_price, 8),
            stop_loss=round(stop_loss, 8),
            take_profit=round(take_profit, 8),
            sl_distance=round(sl_distance, 8),
            sl_distance_pct=round(sl_distance_pct, 4),
            tp_distance=round(tp_distance, 8),
            tp_distance_pct=round(tp_distance_pct, 4),
            atr_value=round(atr_value, 8),
            atr_pct=round(atr_pct, 4),
            atr_multiplier_used=round(atr_multiplier, 2),
            expected_duration_minutes=round(expected_minutes, 1),
            volatility_class=volatility_class,
            direction=direction.upper()
        )
    
    def get_volatility_adjusted_stops(
        self,
        entry_price: float,
        direction: str,
        atr_pct: float,
        atr_value: float = None
    ) -> Dict[str, Any]:
        """
        Quick method when you only have ATR% (no full OHLCV).
        Uses volatility-based multiplier lookup table.
        """
        if atr_value is None:
            atr_value = entry_price * (atr_pct / 100)
        
        # Volatility-based multiplier
        if atr_pct < 0.3:
            multiplier = 3.0
        elif atr_pct < 0.8:
            multiplier = 1.5
        elif atr_pct < 2.0:
            multiplier = 0.8
        else:
            multiplier = 0.5
        
        sl_distance = atr_value * multiplier
        tp_distance = sl_distance * DEFAULT_RR_RATIO
        
        if direction.upper() == "LONG":
            stop_loss = entry_price - sl_distance
            take_profit = entry_price + tp_distance
        else:
            stop_loss = entry_price + sl_distance
            take_profit = entry_price - tp_distance
        
        return {
            'entry_price': entry_price,
            'stop_loss': round(stop_loss, 8),
            'take_profit': round(take_profit, 8),
            'sl_distance_pct': round((sl_distance / entry_price) * 100, 4),
            'tp_distance_pct': round((tp_distance / entry_price) * 100, 4),
            'atr_multiplier': multiplier,
            'volatility_class': self.classify_volatility(atr_pct),
            'direction': direction.upper()
        }


# Singleton instance
_calculator = None

def get_atr_stop_calculator() -> ATRDynamicStopCalculator:
    """Get singleton instance of ATR stop calculator"""
    global _calculator
    if _calculator is None:
        _calculator = ATRDynamicStopCalculator()
    return _calculator


# Convenience function for use in orchestrator
def calculate_15min_dynamic_stops(
    entry_price: float,
    direction: str,
    ohlcv: List[Union[Dict, List]],
    rr_ratio: float = 1.5
) -> Optional[Dict[str, Any]]:
    """
    Calculate dynamic stops for ~15 minute trades.
    
    Supports both dict and CCXT list format for OHLCV data.
    
    Usage in orchestrator:
        from ase_fund.atr_dynamic_stops import calculate_15min_dynamic_stops
        
        stops = calculate_15min_dynamic_stops(
            entry_price=current_price,
            direction="LONG",
            ohlcv=one_minute_candles,  # Can be dicts or CCXT lists
            rr_ratio=1.5
        )
        
        if stops:
            signal['take_profit_price'] = stops['take_profit']
            signal['stop_loss_price'] = stops['stop_loss']
    
    Returns dict with: entry_price, stop_loss, take_profit, expected_duration_minutes, etc.
    """
    calc = get_atr_stop_calculator()
    result = calc.calculate_dynamic_stops(
        entry_price=entry_price,
        direction=direction,
        ohlcv=ohlcv,
        rr_ratio=rr_ratio,
        target_minutes=15
    )
    
    if result:
        return result.to_dict()
    return None


# Example usage and testing
if __name__ == "__main__":
    # Test with CCXT format (list)
    sample_ohlcv_ccxt = [
        [1706700000000, 3400, 3420, 3390, 3415, 1000],  # [timestamp, open, high, low, close, volume]
        [1706700060000, 3415, 3430, 3400, 3425, 1100],
        [1706700120000, 3425, 3445, 3410, 3440, 900],
    ] * 20
    
    # Test with dict format
    sample_ohlcv_dict = [
        {'open': 3400, 'high': 3420, 'low': 3390, 'close': 3415, 'volume': 1000},
        {'open': 3415, 'high': 3430, 'low': 3400, 'close': 3425, 'volume': 1100},
        {'open': 3425, 'high': 3445, 'low': 3410, 'close': 3440, 'volume': 900},
    ] * 20
    
    calc = ATRDynamicStopCalculator()
    
    # Test CCXT format
    result_ccxt = calc.calculate_dynamic_stops(
        entry_price=3440,
        direction="LONG",
        ohlcv=sample_ohlcv_ccxt
    )
    
    if result_ccxt:
        print("=== CCXT Format Test ===")
        print(f"Entry: ${result_ccxt.entry_price}")
        print(f"Stop Loss: ${result_ccxt.stop_loss} ({result_ccxt.sl_distance_pct:.2f}%)")
        print(f"Take Profit: ${result_ccxt.take_profit} ({result_ccxt.tp_distance_pct:.2f}%)")
        print(f"Expected Duration: ~{result_ccxt.expected_duration_minutes} minutes")
        print(f"Volatility: {result_ccxt.volatility_class}")
    
    # Test dict format
    result_dict = calc.calculate_dynamic_stops(
        entry_price=3440,
        direction="LONG",
        ohlcv=sample_ohlcv_dict
    )
    
    if result_dict:
        print("\n=== Dict Format Test ===")
        print(f"Entry: ${result_dict.entry_price}")
        print(f"Stop Loss: ${result_dict.stop_loss} ({result_dict.sl_distance_pct:.2f}%)")
        print(f"Take Profit: ${result_dict.take_profit} ({result_dict.tp_distance_pct:.2f}%)")
