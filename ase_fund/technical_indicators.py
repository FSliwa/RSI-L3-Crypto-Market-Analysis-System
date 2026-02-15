"""
ASE Investment Funds - Advanced Technical Indicators
Provides: Ichimoku, VWAP, Bollinger Bands, ATR, Supertrend, Volume Profile, Pivot Points, Market Structure

All indicators are calculated using pandas/numpy for efficiency.
"""

import logging
import numpy as np
import pandas as pd
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime

logger = logging.getLogger("ASEFundTechnicalIndicators")


@dataclass
class IchimokuCloud:
    """Ichimoku Cloud indicator values"""
    tenkan_sen: float  # Conversion Line (9 periods)
    kijun_sen: float   # Base Line (26 periods)
    senkou_span_a: float  # Leading Span A
    senkou_span_b: float  # Leading Span B
    chikou_span: float  # Lagging Span
    cloud_top: float
    cloud_bottom: float
    price_vs_cloud: str  # "above", "below", "inside"
    trend: str  # "bullish", "bearish", "neutral"
    tk_cross: str  # "bullish_cross", "bearish_cross", "none"
    
    def to_dict(self) -> Dict:
        return {
            'tenkan_sen': self.tenkan_sen,
            'kijun_sen': self.kijun_sen,
            'senkou_span_a': self.senkou_span_a,
            'senkou_span_b': self.senkou_span_b,
            'chikou_span': self.chikou_span,
            'cloud_top': self.cloud_top,
            'cloud_bottom': self.cloud_bottom,
            'price_vs_cloud': self.price_vs_cloud,
            'trend': self.trend,
            'tk_cross': self.tk_cross
        }


@dataclass
class BollingerBands:
    """Bollinger Bands indicator values"""
    upper: float
    middle: float  # SMA
    lower: float
    bandwidth: float  # (upper - lower) / middle
    percent_b: float  # (price - lower) / (upper - lower)
    squeeze: bool  # Low volatility squeeze
    z_score: float  # Standard deviations from mean
    
    def to_dict(self) -> Dict:
        return {
            'upper': self.upper,
            'middle': self.middle,
            'lower': self.lower,
            'bandwidth': self.bandwidth,
            'percent_b': self.percent_b,
            'squeeze': self.squeeze,
            'z_score': self.z_score
        }


@dataclass
class VolumeProfile:
    """Volume Profile indicator values"""
    poc: float  # Point of Control (highest volume price)
    vah: float  # Value Area High
    val: float  # Value Area Low
    value_area_pct: float  # % of volume in value area
    price_vs_poc: str  # "above", "below", "at"
    high_volume_nodes: List[float]  # HVN prices
    low_volume_nodes: List[float]   # LVN prices (potential breakout levels)
    
    def to_dict(self) -> Dict:
        return {
            'poc': self.poc,
            'vah': self.vah,
            'val': self.val,
            'value_area_pct': self.value_area_pct,
            'price_vs_poc': self.price_vs_poc,
            'high_volume_nodes': self.high_volume_nodes[:5],
            'low_volume_nodes': self.low_volume_nodes[:5]
        }


@dataclass
class MarketStructure:
    """Market Structure analysis"""
    trend: str  # "uptrend", "downtrend", "ranging"
    last_swing_high: float
    last_swing_low: float
    structure_break: bool  # BOS (Break of Structure)
    structure_break_type: str  # "bullish_bos", "bearish_bos", "none"
    change_of_character: bool  # CHoCH
    higher_highs: int  # Count of HH
    higher_lows: int   # Count of HL
    lower_highs: int   # Count of LH
    lower_lows: int    # Count of LL
    
    def to_dict(self) -> Dict:
        return {
            'trend': self.trend,
            'last_swing_high': self.last_swing_high,
            'last_swing_low': self.last_swing_low,
            'structure_break': self.structure_break,
            'structure_break_type': self.structure_break_type,
            'change_of_character': self.change_of_character,
            'higher_highs': self.higher_highs,
            'higher_lows': self.higher_lows,
            'lower_highs': self.lower_highs,
            'lower_lows': self.lower_lows
        }


@dataclass
class PivotPoints:
    """Pivot Points for S/R levels"""
    pivot: float
    r1: float
    r2: float
    r3: float
    s1: float
    s2: float
    s3: float
    price_zone: str  # "above_r1", "between_p_r1", "between_s1_p", "below_s1", etc.
    
    def to_dict(self) -> Dict:
        return {
            'pivot': self.pivot,
            'resistance': {'r1': self.r1, 'r2': self.r2, 'r3': self.r3},
            'support': {'s1': self.s1, 's2': self.s2, 's3': self.s3},
            'price_zone': self.price_zone
        }


@dataclass
class Supertrend:
    """Supertrend indicator"""
    value: float
    direction: int  # 1 = bullish, -1 = bearish
    trend: str  # "bullish", "bearish"
    support: float  # If bullish
    resistance: float  # If bearish
    
    def to_dict(self) -> Dict:
        return {
            'value': self.value,
            'direction': self.direction,
            'trend': self.trend,
            'support': self.support,
            'resistance': self.resistance
        }


class TechnicalIndicators:
    """
    Advanced Technical Indicators Calculator for ASE Fund.
    All methods work with OHLCV data as list of dicts or pandas DataFrame.
    """
    
    def __init__(self):
        logger.info("📊 Technical Indicators initialized")
    
    def _to_dataframe(self, ohlcv: List) -> pd.DataFrame:
        """
        Convert OHLCV list to pandas DataFrame.
        Supports both formats:
        - CCXT format: [[timestamp, open, high, low, close, volume], ...]
        - Dict format: [{'open': X, 'high': Y, ...}, ...]
        """
        if isinstance(ohlcv, pd.DataFrame):
            return ohlcv
        
        if not ohlcv or len(ohlcv) == 0:
            return pd.DataFrame()
        
        # Check format
        first_item = ohlcv[0]
        
        # Format 1: CCXT list format [timestamp, o, h, l, c, v]
        if isinstance(first_item, (list, tuple)) and len(first_item) >= 6:
            df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        # Format 2: Dict format
        elif isinstance(first_item, dict):
            df = pd.DataFrame(ohlcv)
            # Map various column names to standard
            column_map = {
                'o': 'open', 'h': 'high', 'l': 'low', 'c': 'close', 'v': 'volume',
                'Open': 'open', 'High': 'high', 'Low': 'low', 'Close': 'close', 'Volume': 'volume',
                'time': 'timestamp', 'date': 'timestamp', 't': 'timestamp'
            }
            df = df.rename(columns=column_map)
        else:
            logger.error(f"Unknown OHLCV format: {type(first_item)}")
            return pd.DataFrame()
        
        # Ensure numeric columns
        for col in ['open', 'high', 'low', 'close', 'volume']:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        
        # Remove NaN rows
        df = df.dropna(subset=['open', 'high', 'low', 'close'])
        
        return df
    
    def calculate_ichimoku(self, ohlcv: List[Dict], 
                           tenkan_period: int = 9,
                           kijun_period: int = 26,
                           senkou_b_period: int = 52) -> Optional[IchimokuCloud]:
        """
        Calculate Ichimoku Cloud indicator.
        
        Args:
            ohlcv: OHLCV data
            tenkan_period: Conversion line period (default 9)
            kijun_period: Base line period (default 26)
            senkou_b_period: Leading Span B period (default 52)
        """
        try:
            df = self._to_dataframe(ohlcv)
            if len(df) < senkou_b_period:
                return None
            
            high = df['high']
            low = df['low']
            close = df['close']
            
            # Tenkan-sen (Conversion Line)
            tenkan_high = high.rolling(window=tenkan_period).max()
            tenkan_low = low.rolling(window=tenkan_period).min()
            tenkan_sen = (tenkan_high + tenkan_low) / 2
            
            # Kijun-sen (Base Line)
            kijun_high = high.rolling(window=kijun_period).max()
            kijun_low = low.rolling(window=kijun_period).min()
            kijun_sen = (kijun_high + kijun_low) / 2
            
            # Senkou Span A (Leading Span A)
            senkou_span_a = ((tenkan_sen + kijun_sen) / 2).shift(kijun_period)
            
            # Senkou Span B (Leading Span B)
            senkou_b_high = high.rolling(window=senkou_b_period).max()
            senkou_b_low = low.rolling(window=senkou_b_period).min()
            senkou_span_b = ((senkou_b_high + senkou_b_low) / 2).shift(kijun_period)
            
            # Chikou Span (Lagging Span)
            chikou_span = close.shift(-kijun_period)
            
            # Current values
            current_tenkan = tenkan_sen.iloc[-1]
            current_kijun = kijun_sen.iloc[-1]
            current_senkou_a = senkou_span_a.iloc[-1] if not pd.isna(senkou_span_a.iloc[-1]) else senkou_span_a.dropna().iloc[-1]
            current_senkou_b = senkou_span_b.iloc[-1] if not pd.isna(senkou_span_b.iloc[-1]) else senkou_span_b.dropna().iloc[-1]
            current_chikou = close.iloc[-1]  # Use current close for display
            current_price = close.iloc[-1]
            
            # Cloud boundaries
            cloud_top = max(current_senkou_a, current_senkou_b)
            cloud_bottom = min(current_senkou_a, current_senkou_b)
            
            # Price vs Cloud
            if current_price > cloud_top:
                price_vs_cloud = "above"
            elif current_price < cloud_bottom:
                price_vs_cloud = "below"
            else:
                price_vs_cloud = "inside"
            
            # Trend determination
            if current_senkou_a > current_senkou_b and current_price > cloud_top:
                trend = "bullish"
            elif current_senkou_a < current_senkou_b and current_price < cloud_bottom:
                trend = "bearish"
            else:
                trend = "neutral"
            
            # TK Cross
            prev_tenkan = tenkan_sen.iloc[-2]
            prev_kijun = kijun_sen.iloc[-2]
            
            if prev_tenkan < prev_kijun and current_tenkan > current_kijun:
                tk_cross = "bullish_cross"
            elif prev_tenkan > prev_kijun and current_tenkan < current_kijun:
                tk_cross = "bearish_cross"
            else:
                tk_cross = "none"
            
            return IchimokuCloud(
                tenkan_sen=round(current_tenkan, 8),
                kijun_sen=round(current_kijun, 8),
                senkou_span_a=round(current_senkou_a, 8),
                senkou_span_b=round(current_senkou_b, 8),
                chikou_span=round(current_chikou, 8),
                cloud_top=round(cloud_top, 8),
                cloud_bottom=round(cloud_bottom, 8),
                price_vs_cloud=price_vs_cloud,
                trend=trend,
                tk_cross=tk_cross
            )
            
        except Exception as e:
            logger.error(f"Ichimoku calculation error: {e}")
            return None
    
    def calculate_vwap(self, ohlcv: List[Dict]) -> Optional[Dict[str, Any]]:
        """
        Calculate VWAP (Volume Weighted Average Price).
        Also calculates VWAP bands (standard deviation bands).
        """
        try:
            df = self._to_dataframe(ohlcv)
            if len(df) < 2:
                return None
            
            # Typical price
            typical_price = (df['high'] + df['low'] + df['close']) / 3
            
            # VWAP
            cumulative_tp_vol = (typical_price * df['volume']).cumsum()
            cumulative_vol = df['volume'].cumsum()
            vwap = cumulative_tp_vol / cumulative_vol
            
            # VWAP Standard Deviation Bands
            squared_diff = ((typical_price - vwap) ** 2 * df['volume']).cumsum()
            variance = squared_diff / cumulative_vol
            std_dev = np.sqrt(variance)
            
            current_vwap = vwap.iloc[-1]
            current_std = std_dev.iloc[-1]
            current_price = df['close'].iloc[-1]
            
            # Distance from VWAP
            vwap_distance_pct = ((current_price - current_vwap) / current_vwap) * 100
            
            return {
                'vwap': round(current_vwap, 8),
                'upper_band_1': round(current_vwap + current_std, 8),
                'upper_band_2': round(current_vwap + 2 * current_std, 8),
                'lower_band_1': round(current_vwap - current_std, 8),
                'lower_band_2': round(current_vwap - 2 * current_std, 8),
                'price_vs_vwap': 'above' if current_price > current_vwap else 'below',
                'distance_pct': round(vwap_distance_pct, 2),
                'std_dev': round(current_std, 8)
            }
            
        except Exception as e:
            logger.error(f"VWAP calculation error: {e}")
            return None
    
    def calculate_bollinger_bands(self, ohlcv: List[Dict], 
                                   period: int = 20, 
                                   std_dev: float = 2.0) -> Optional[BollingerBands]:
        """
        Calculate Bollinger Bands with squeeze detection.
        """
        try:
            df = self._to_dataframe(ohlcv)
            if len(df) < period:
                return None
            
            close = df['close']
            
            # Middle Band (SMA)
            middle = close.rolling(window=period).mean()
            
            # Standard Deviation
            rolling_std = close.rolling(window=period).std()
            
            # Upper and Lower Bands
            upper = middle + (rolling_std * std_dev)
            lower = middle - (rolling_std * std_dev)
            
            current_price = close.iloc[-1]
            current_upper = upper.iloc[-1]
            current_middle = middle.iloc[-1]
            current_lower = lower.iloc[-1]
            
            # Bandwidth
            bandwidth = (current_upper - current_lower) / current_middle
            
            # %B
            percent_b = (current_price - current_lower) / (current_upper - current_lower) if (current_upper - current_lower) > 0 else 0.5
            
            # Z-Score
            z_score = (current_price - current_middle) / rolling_std.iloc[-1] if rolling_std.iloc[-1] > 0 else 0
            
            # Squeeze detection (bandwidth < 20-period average bandwidth)
            avg_bandwidth = ((upper - lower) / middle).rolling(window=period).mean().iloc[-1]
            squeeze = bandwidth < avg_bandwidth * 0.8
            
            return BollingerBands(
                upper=round(current_upper, 8),
                middle=round(current_middle, 8),
                lower=round(current_lower, 8),
                bandwidth=round(bandwidth, 4),
                percent_b=round(percent_b, 4),
                squeeze=squeeze,
                z_score=round(z_score, 2)
            )
            
        except Exception as e:
            logger.error(f"Bollinger Bands calculation error: {e}")
            return None
    
    def calculate_atr(self, ohlcv: List[Dict], period: int = 14) -> Optional[Dict[str, Any]]:
        """
        Calculate ATR (Average True Range) for volatility measurement.
        """
        try:
            df = self._to_dataframe(ohlcv)
            if len(df) < period + 1:
                return None
            
            high = df['high']
            low = df['low']
            close = df['close']
            
            # True Range
            tr1 = high - low
            tr2 = abs(high - close.shift(1))
            tr3 = abs(low - close.shift(1))
            tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
            
            # ATR
            atr = tr.rolling(window=period).mean()
            
            current_atr = atr.iloc[-1]
            current_price = close.iloc[-1]
            atr_pct = (current_atr / current_price) * 100
            
            # ATR-based levels
            atr_stop_long = current_price - (current_atr * 1.5)
            atr_stop_short = current_price + (current_atr * 1.5)
            atr_target_long = current_price + (current_atr * 2.0)
            atr_target_short = current_price - (current_atr * 2.0)
            
            # Volatility classification
            avg_atr = atr.rolling(window=20).mean().iloc[-1]
            if current_atr > avg_atr * 1.5:
                volatility = "high"
            elif current_atr < avg_atr * 0.7:
                volatility = "low"
            else:
                volatility = "normal"
            
            return {
                'atr': round(current_atr, 8),
                'atr_pct': round(atr_pct, 2),
                'volatility': volatility,
                'stop_long': round(atr_stop_long, 8),
                'stop_short': round(atr_stop_short, 8),
                'target_long': round(atr_target_long, 8),
                'target_short': round(atr_target_short, 8),
                'atr_multiplier_1_5': round(current_atr * 1.5, 8),
                'atr_multiplier_2': round(current_atr * 2.0, 8),
                'atr_multiplier_3': round(current_atr * 3.0, 8)
            }
            
        except Exception as e:
            logger.error(f"ATR calculation error: {e}")
            return None
    
    def calculate_supertrend(self, ohlcv: List[Dict], 
                              period: int = 10, 
                              multiplier: float = 3.0) -> Optional[Supertrend]:
        """
        Calculate Supertrend indicator for trend following.
        """
        try:
            df = self._to_dataframe(ohlcv)
            if len(df) < period + 1:
                return None
            
            high = df['high']
            low = df['low']
            close = df['close']
            
            # ATR
            tr1 = high - low
            tr2 = abs(high - close.shift(1))
            tr3 = abs(low - close.shift(1))
            tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
            atr = tr.rolling(window=period).mean()
            
            # HL2 (median price)
            hl2 = (high + low) / 2
            
            # Upper and Lower Bands
            upper_band = hl2 + (multiplier * atr)
            lower_band = hl2 - (multiplier * atr)
            
            # Supertrend calculation
            supertrend = pd.Series(index=df.index, dtype=float)
            direction = pd.Series(index=df.index, dtype=int)
            
            for i in range(period, len(df)):
                if i == period:
                    supertrend.iloc[i] = upper_band.iloc[i]
                    direction.iloc[i] = -1
                else:
                    if close.iloc[i] > supertrend.iloc[i-1]:
                        supertrend.iloc[i] = lower_band.iloc[i]
                        direction.iloc[i] = 1
                    elif close.iloc[i] < supertrend.iloc[i-1]:
                        supertrend.iloc[i] = upper_band.iloc[i]
                        direction.iloc[i] = -1
                    else:
                        supertrend.iloc[i] = supertrend.iloc[i-1]
                        direction.iloc[i] = direction.iloc[i-1]
                        
                        if direction.iloc[i] == 1 and lower_band.iloc[i] > supertrend.iloc[i]:
                            supertrend.iloc[i] = lower_band.iloc[i]
                        elif direction.iloc[i] == -1 and upper_band.iloc[i] < supertrend.iloc[i]:
                            supertrend.iloc[i] = upper_band.iloc[i]
            
            current_st = supertrend.iloc[-1]
            current_dir = direction.iloc[-1]
            current_price = close.iloc[-1]
            
            return Supertrend(
                value=round(current_st, 8),
                direction=int(current_dir),
                trend="bullish" if current_dir == 1 else "bearish",
                support=round(current_st, 8) if current_dir == 1 else 0,
                resistance=round(current_st, 8) if current_dir == -1 else 0
            )
            
        except Exception as e:
            logger.error(f"Supertrend calculation error: {e}")
            return None
    
    def calculate_volume_profile(self, ohlcv: List[Dict], 
                                  num_bins: int = 24,
                                  value_area_pct: float = 0.70) -> Optional[VolumeProfile]:
        """
        Calculate Volume Profile with POC, VAH, VAL.
        """
        try:
            df = self._to_dataframe(ohlcv)
            if len(df) < 10:
                return None
            
            # Price range
            price_min = df['low'].min()
            price_max = df['high'].max()
            price_range = price_max - price_min
            
            if price_range == 0:
                return None
            
            # Create price bins
            bin_size = price_range / num_bins
            bins = np.linspace(price_min, price_max, num_bins + 1)
            
            # Calculate volume at each price level
            volume_at_price = np.zeros(num_bins)
            
            for _, row in df.iterrows():
                # Distribute volume across price levels touched
                row_low = row['low']
                row_high = row['high']
                row_volume = row['volume']
                
                for i in range(num_bins):
                    bin_low = bins[i]
                    bin_high = bins[i + 1]
                    
                    if row_low <= bin_high and row_high >= bin_low:
                        # This candle touched this bin
                        overlap = min(row_high, bin_high) - max(row_low, bin_low)
                        candle_range = row_high - row_low if row_high != row_low else 1
                        proportion = overlap / candle_range
                        volume_at_price[i] += row_volume * proportion
            
            # POC (Point of Control)
            poc_idx = np.argmax(volume_at_price)
            poc = (bins[poc_idx] + bins[poc_idx + 1]) / 2
            
            # Value Area (70% of volume)
            total_volume = np.sum(volume_at_price)
            target_volume = total_volume * value_area_pct
            
            # Expand from POC until value area reached
            va_low_idx = poc_idx
            va_high_idx = poc_idx
            va_volume = volume_at_price[poc_idx]
            
            while va_volume < target_volume:
                # Expand to the side with more volume
                lower_vol = volume_at_price[va_low_idx - 1] if va_low_idx > 0 else 0
                upper_vol = volume_at_price[va_high_idx + 1] if va_high_idx < num_bins - 1 else 0
                
                if lower_vol > upper_vol and va_low_idx > 0:
                    va_low_idx -= 1
                    va_volume += lower_vol
                elif va_high_idx < num_bins - 1:
                    va_high_idx += 1
                    va_volume += upper_vol
                else:
                    break
            
            vah = bins[va_high_idx + 1]
            val = bins[va_low_idx]
            
            # HVN and LVN detection
            avg_volume = np.mean(volume_at_price)
            hvn_threshold = avg_volume * 1.5
            lvn_threshold = avg_volume * 0.5
            
            high_volume_nodes = []
            low_volume_nodes = []
            
            for i in range(num_bins):
                price_level = (bins[i] + bins[i + 1]) / 2
                if volume_at_price[i] > hvn_threshold:
                    high_volume_nodes.append(round(price_level, 8))
                elif volume_at_price[i] < lvn_threshold:
                    low_volume_nodes.append(round(price_level, 8))
            
            current_price = df['close'].iloc[-1]
            
            return VolumeProfile(
                poc=round(poc, 8),
                vah=round(vah, 8),
                val=round(val, 8),
                value_area_pct=round(va_volume / total_volume * 100, 1),
                price_vs_poc='above' if current_price > poc else 'below' if current_price < poc else 'at',
                high_volume_nodes=sorted(high_volume_nodes, reverse=True),
                low_volume_nodes=sorted(low_volume_nodes, reverse=True)
            )
            
        except Exception as e:
            logger.error(f"Volume Profile calculation error: {e}")
            return None
    
    def calculate_pivot_points(self, ohlcv: List[Dict], 
                                method: str = "standard") -> Optional[PivotPoints]:
        """
        Calculate Pivot Points (Standard, Fibonacci, Camarilla).
        Uses previous period (daily recommended).
        """
        try:
            df = self._to_dataframe(ohlcv)
            if len(df) < 2:
                return None
            
            # Previous candle data
            prev_high = df['high'].iloc[-2]
            prev_low = df['low'].iloc[-2]
            prev_close = df['close'].iloc[-2]
            current_price = df['close'].iloc[-1]
            
            if method == "standard":
                # Standard Pivot Points
                pivot = (prev_high + prev_low + prev_close) / 3
                r1 = 2 * pivot - prev_low
                r2 = pivot + (prev_high - prev_low)
                r3 = prev_high + 2 * (pivot - prev_low)
                s1 = 2 * pivot - prev_high
                s2 = pivot - (prev_high - prev_low)
                s3 = prev_low - 2 * (prev_high - pivot)
                
            elif method == "fibonacci":
                pivot = (prev_high + prev_low + prev_close) / 3
                r1 = pivot + 0.382 * (prev_high - prev_low)
                r2 = pivot + 0.618 * (prev_high - prev_low)
                r3 = pivot + 1.0 * (prev_high - prev_low)
                s1 = pivot - 0.382 * (prev_high - prev_low)
                s2 = pivot - 0.618 * (prev_high - prev_low)
                s3 = pivot - 1.0 * (prev_high - prev_low)
                
            else:  # camarilla
                pivot = (prev_high + prev_low + prev_close) / 3
                r1 = prev_close + 1.1 * (prev_high - prev_low) / 12
                r2 = prev_close + 1.1 * (prev_high - prev_low) / 6
                r3 = prev_close + 1.1 * (prev_high - prev_low) / 4
                s1 = prev_close - 1.1 * (prev_high - prev_low) / 12
                s2 = prev_close - 1.1 * (prev_high - prev_low) / 6
                s3 = prev_close - 1.1 * (prev_high - prev_low) / 4
            
            # Determine price zone
            if current_price > r3:
                price_zone = "above_r3"
            elif current_price > r2:
                price_zone = "between_r2_r3"
            elif current_price > r1:
                price_zone = "between_r1_r2"
            elif current_price > pivot:
                price_zone = "between_p_r1"
            elif current_price > s1:
                price_zone = "between_s1_p"
            elif current_price > s2:
                price_zone = "between_s2_s1"
            elif current_price > s3:
                price_zone = "between_s3_s2"
            else:
                price_zone = "below_s3"
            
            return PivotPoints(
                pivot=round(pivot, 8),
                r1=round(r1, 8),
                r2=round(r2, 8),
                r3=round(r3, 8),
                s1=round(s1, 8),
                s2=round(s2, 8),
                s3=round(s3, 8),
                price_zone=price_zone
            )
            
        except Exception as e:
            logger.error(f"Pivot Points calculation error: {e}")
            return None
    
    def calculate_market_structure(self, ohlcv: List[Dict], 
                                    swing_lookback: int = 5) -> Optional[MarketStructure]:
        """
        Calculate Market Structure (HH, HL, LH, LL, BOS, CHoCH).
        """
        try:
            df = self._to_dataframe(ohlcv)
            if len(df) < swing_lookback * 3:
                return None
            
            high = df['high'].values
            low = df['low'].values
            close = df['close'].values
            
            # Find swing highs and lows
            swing_highs = []
            swing_lows = []
            
            for i in range(swing_lookback, len(df) - swing_lookback):
                # Swing High
                is_swing_high = True
                for j in range(1, swing_lookback + 1):
                    if high[i] <= high[i - j] or high[i] <= high[i + j]:
                        is_swing_high = False
                        break
                if is_swing_high:
                    swing_highs.append((i, high[i]))
                
                # Swing Low
                is_swing_low = True
                for j in range(1, swing_lookback + 1):
                    if low[i] >= low[i - j] or low[i] >= low[i + j]:
                        is_swing_low = False
                        break
                if is_swing_low:
                    swing_lows.append((i, low[i]))
            
            if len(swing_highs) < 2 or len(swing_lows) < 2:
                return MarketStructure(
                    trend="ranging",
                    last_swing_high=swing_highs[-1][1] if swing_highs else close[-1],
                    last_swing_low=swing_lows[-1][1] if swing_lows else close[-1],
                    structure_break=False,
                    structure_break_type="none",
                    change_of_character=False,
                    higher_highs=0, higher_lows=0, lower_highs=0, lower_lows=0
                )
            
            # Count HH, HL, LH, LL
            higher_highs = 0
            lower_highs = 0
            higher_lows = 0
            lower_lows = 0
            
            for i in range(1, len(swing_highs)):
                if swing_highs[i][1] > swing_highs[i-1][1]:
                    higher_highs += 1
                else:
                    lower_highs += 1
            
            for i in range(1, len(swing_lows)):
                if swing_lows[i][1] > swing_lows[i-1][1]:
                    higher_lows += 1
                else:
                    lower_lows += 1
            
            # Determine trend
            if higher_highs >= 2 and higher_lows >= 2:
                trend = "uptrend"
            elif lower_highs >= 2 and lower_lows >= 2:
                trend = "downtrend"
            else:
                trend = "ranging"
            
            # Structure Break (BOS)
            last_swing_high = swing_highs[-1][1]
            last_swing_low = swing_lows[-1][1]
            current_price = close[-1]
            
            structure_break = False
            structure_break_type = "none"
            
            if trend == "downtrend" and current_price > last_swing_high:
                structure_break = True
                structure_break_type = "bullish_bos"
            elif trend == "uptrend" and current_price < last_swing_low:
                structure_break = True
                structure_break_type = "bearish_bos"
            
            # Change of Character (CHoCH)
            choch = structure_break  # Simplified: BOS = CHoCH
            
            return MarketStructure(
                trend=trend,
                last_swing_high=round(last_swing_high, 8),
                last_swing_low=round(last_swing_low, 8),
                structure_break=structure_break,
                structure_break_type=structure_break_type,
                change_of_character=choch,
                higher_highs=higher_highs,
                higher_lows=higher_lows,
                lower_highs=lower_highs,
                lower_lows=lower_lows
            )
            
        except Exception as e:
            logger.error(f"Market Structure calculation error: {e}")
            return None
    
    async def calculate_all(self, ohlcv: List[Dict], 
                            symbol: str = "UNKNOWN") -> Dict[str, Any]:
        """
        Calculate ALL technical indicators at once.
        Returns a comprehensive dict for AI Council consumption.
        """
        result = {
            'symbol': symbol,
            'timestamp': datetime.utcnow().isoformat(),
            'indicators': {}
        }
        
        # Calculate all indicators
        ichimoku = self.calculate_ichimoku(ohlcv)
        if ichimoku:
            result['indicators']['ichimoku'] = ichimoku.to_dict()
        
        vwap = self.calculate_vwap(ohlcv)
        if vwap:
            result['indicators']['vwap'] = vwap
        
        bollinger = self.calculate_bollinger_bands(ohlcv)
        if bollinger:
            result['indicators']['bollinger'] = bollinger.to_dict()
        
        atr = self.calculate_atr(ohlcv)
        if atr:
            result['indicators']['atr'] = atr
        
        supertrend = self.calculate_supertrend(ohlcv)
        if supertrend:
            result['indicators']['supertrend'] = supertrend.to_dict()
        
        volume_profile = self.calculate_volume_profile(ohlcv)
        if volume_profile:
            result['indicators']['volume_profile'] = volume_profile.to_dict()
        
        pivot_points = self.calculate_pivot_points(ohlcv)
        if pivot_points:
            result['indicators']['pivot_points'] = pivot_points.to_dict()
        
        market_structure = self.calculate_market_structure(ohlcv)
        if market_structure:
            result['indicators']['market_structure'] = market_structure.to_dict()
        
        # Generate summary for AI
        result['summary'] = self._generate_summary(result['indicators'])
        
        return result
    
    def _generate_summary(self, indicators: Dict) -> str:
        """Generate human-readable summary for AI Council"""
        lines = ["📊 TECHNICAL ANALYSIS SUMMARY", "═" * 40]
        
        if 'ichimoku' in indicators:
            ich = indicators['ichimoku']
            lines.append(f"☁️ ICHIMOKU: {ich['trend'].upper()} | Price {ich['price_vs_cloud']} cloud | TK Cross: {ich['tk_cross']}")
        
        if 'bollinger' in indicators:
            bb = indicators['bollinger']
            squeeze = "🔴 SQUEEZE!" if bb['squeeze'] else ""
            lines.append(f"📏 BOLLINGER: %B={bb['percent_b']:.2f} | Z-Score={bb['z_score']:.1f} | BW={bb['bandwidth']:.3f} {squeeze}")
        
        if 'supertrend' in indicators:
            st = indicators['supertrend']
            lines.append(f"📈 SUPERTREND: {st['trend'].upper()} @ ${st['value']:,.2f}")
        
        if 'vwap' in indicators:
            vw = indicators['vwap']
            lines.append(f"💰 VWAP: ${vw['vwap']:,.2f} | Price {vw['price_vs_vwap']} ({vw['distance_pct']:+.2f}%)")
        
        if 'atr' in indicators:
            at = indicators['atr']
            lines.append(f"📊 ATR: ${at['atr']:,.4f} ({at['atr_pct']:.2f}%) | Volatility: {at['volatility'].upper()}")
        
        if 'volume_profile' in indicators:
            vp = indicators['volume_profile']
            lines.append(f"📊 VOLUME PROFILE: POC=${vp['poc']:,.2f} | VAH=${vp['vah']:,.2f} | VAL=${vp['val']:,.2f}")
        
        if 'pivot_points' in indicators:
            pp = indicators['pivot_points']
            lines.append(f"🎯 PIVOTS: P=${pp['pivot']:,.2f} | Zone: {pp['price_zone']}")
        
        if 'market_structure' in indicators:
            ms = indicators['market_structure']
            bos = "🔥 BOS!" if ms['structure_break'] else ""
            lines.append(f"📐 STRUCTURE: {ms['trend'].upper()} | HH:{ms['higher_highs']} HL:{ms['higher_lows']} LH:{ms['lower_highs']} LL:{ms['lower_lows']} {bos}")
        
        lines.append("═" * 40)
        return "\n".join(lines)


# Singleton instance
_indicators: TechnicalIndicators = None

def get_technical_indicators() -> TechnicalIndicators:
    """Get singleton instance"""
    global _indicators
    if _indicators is None:
        _indicators = TechnicalIndicators()
    return _indicators

