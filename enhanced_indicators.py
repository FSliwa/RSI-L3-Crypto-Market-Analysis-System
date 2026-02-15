"""
Enhanced Technical Indicators v3.0
RSI, ATR, EMA, MACD, Volume + Trend Filter + MTF Support

Target: 60%+ Win Rate
"""
import logging
from typing import List, Dict, Any, Optional, Tuple
import numpy as np

logger = logging.getLogger(__name__)


class EnhancedIndicatorsCalculator:
    """
    Rozszerzone wskaźniki techniczne z filtrami dla wyższego win rate
    """
    
    # =========================================================================
    # PODSTAWOWE WSKAŹNIKI
    # =========================================================================
    
    @staticmethod
    def calculate_rsi(closes: List[float], period: int = 14) -> float:
        """Klasyczny RSI"""
        if len(closes) < period + 1:
            return 50.0
        
        closes_array = np.array(closes)
        deltas = np.diff(closes_array)
        
        gains = np.where(deltas > 0, deltas, 0)
        losses = np.where(deltas < 0, -deltas, 0)
        
        # Wilder's smoothing (bardziej precyzyjne niż SMA)
        avg_gain = np.mean(gains[:period])
        avg_loss = np.mean(losses[:period])
        
        for i in range(period, len(gains)):
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        
        if avg_loss == 0:
            return 100.0
        
        rs = avg_gain / avg_loss
        return 100 - (100 / (1 + rs))
    
    @staticmethod
    def calculate_atr(highs: List[float], lows: List[float], 
                      closes: List[float], period: int = 14) -> float:
        """Average True Range"""
        if len(closes) < period + 1:
            if len(highs) > 0 and len(lows) > 0:
                return float(np.mean([h - l for h, l in zip(highs[-period:], lows[-period:])]))
            return 0.0
        
        highs_array = np.array(highs)
        lows_array = np.array(lows)
        closes_array = np.array(closes)
        
        tr1 = highs_array[1:] - lows_array[1:]
        tr2 = np.abs(highs_array[1:] - closes_array[:-1])
        tr3 = np.abs(lows_array[1:] - closes_array[:-1])
        
        true_range = np.maximum(tr1, np.maximum(tr2, tr3))
        return float(np.mean(true_range[-period:]))
    
    # =========================================================================
    # NOWE: TREND INDICATORS
    # =========================================================================
    
    @staticmethod
    def calculate_ema(closes: List[float], period: int) -> float:
        """Exponential Moving Average"""
        if len(closes) < period:
            return closes[-1] if closes else 0.0
        
        closes_array = np.array(closes)
        multiplier = 2 / (period + 1)
        
        # Start with SMA
        ema = np.mean(closes_array[:period])
        
        # Calculate EMA
        for price in closes_array[period:]:
            ema = (price - ema) * multiplier + ema
        
        return float(ema)
    
    @staticmethod
    def calculate_ema_series(closes: List[float], period: int) -> List[float]:
        """Pełna seria EMA (dla wykresu)"""
        if len(closes) < period:
            return [closes[-1]] * len(closes) if closes else []
        
        closes_array = np.array(closes)
        multiplier = 2 / (period + 1)
        
        ema_series = []
        ema = np.mean(closes_array[:period])
        
        # Wypełnij początkowymi wartościami
        ema_series.extend([ema] * period)
        
        for price in closes_array[period:]:
            ema = (price - ema) * multiplier + ema
            ema_series.append(ema)
        
        return ema_series
    
    def get_trend_direction(self, closes: List[float], 
                            ema_period: int = 50) -> Dict[str, Any]:
        """
        Określ kierunek trendu na podstawie EMA
        
        Returns:
            Dict z 'trend' ('up', 'down', 'sideways'), 'ema_value', 'price_vs_ema'
        """
        if len(closes) < ema_period:
            return {'trend': 'unknown', 'ema_value': 0, 'price_vs_ema': 0}
        
        current_price = closes[-1]
        ema = self.calculate_ema(closes, ema_period)
        
        price_vs_ema = (current_price - ema) / ema * 100  # % powyżej/poniżej EMA
        
        # Trend direction
        if price_vs_ema > 0.5:
            trend = 'up'
        elif price_vs_ema < -0.5:
            trend = 'down'
        else:
            trend = 'sideways'
        
        return {
            'trend': trend,
            'ema_value': ema,
            'price_vs_ema': price_vs_ema,
            'current_price': current_price
        }
    
    def is_trend_aligned(self, closes: List[float], direction: str,
                         ema_period: int = 50) -> bool:
        """
        Sprawdź czy trade jest zgodny z trendem
        
        Args:
            closes: Lista cen
            direction: 'long' lub 'short'
            ema_period: Okres EMA trendu
            
        Returns:
            True jeśli zgodne z trendem
        """
        trend_info = self.get_trend_direction(closes, ema_period)
        
        if direction == 'long':
            return trend_info['trend'] == 'up'
        elif direction == 'short':
            return trend_info['trend'] == 'down'
        
        return False
    
    # =========================================================================
    # NOWE: MACD
    # =========================================================================
    
    def calculate_macd(self, closes: List[float], 
                       fast: int = 12, slow: int = 26, 
                       signal: int = 9) -> Dict[str, float]:
        """
        MACD indicator
        
        Returns:
            Dict z 'macd', 'signal', 'histogram'
        """
        if len(closes) < slow + signal:
            return {'macd': 0, 'signal': 0, 'histogram': 0}
        
        ema_fast = self.calculate_ema(closes, fast)
        ema_slow = self.calculate_ema(closes, slow)
        
        macd_line = ema_fast - ema_slow
        
        # Oblicz signal line (EMA z MACD)
        # Potrzebujemy serii MACD
        macd_series = []
        for i in range(slow, len(closes) + 1):
            ef = self.calculate_ema(closes[:i], fast)
            es = self.calculate_ema(closes[:i], slow)
            macd_series.append(ef - es)
        
        if len(macd_series) >= signal:
            signal_line = self.calculate_ema(macd_series, signal)
        else:
            signal_line = macd_line
        
        histogram = macd_line - signal_line
        
        return {
            'macd': macd_line,
            'signal': signal_line,
            'histogram': histogram
        }
    
    def is_macd_aligned(self, closes: List[float], direction: str) -> bool:
        """
        Sprawdź czy MACD potwierdza kierunek
        
        Args:
            closes: Lista cen
            direction: 'long' lub 'short'
            
        Returns:
            True jeśli MACD potwierdza
        """
        macd = self.calculate_macd(closes)
        
        if direction == 'long':
            # MACD > Signal line lub histogram rośnie
            return macd['histogram'] > 0 or macd['macd'] > macd['signal']
        elif direction == 'short':
            # MACD < Signal line lub histogram spada
            return macd['histogram'] < 0 or macd['macd'] < macd['signal']
        
        return False
    
    # =========================================================================
    # NOWE: MOMENTUM (Rate of Change)
    # =========================================================================
    
    @staticmethod
    def calculate_roc(closes: List[float], period: int = 10) -> float:
        """Rate of Change (momentum)"""
        if len(closes) < period + 1:
            return 0.0
        
        current = closes[-1]
        past = closes[-period - 1]
        
        if past == 0:
            return 0.0
        
        return ((current - past) / past) * 100
    
    def get_momentum_direction(self, closes: List[float]) -> str:
        """
        Określ kierunek momentum
        
        Returns:
            'bullish', 'bearish', 'neutral'
        """
        roc = self.calculate_roc(closes, 10)
        
        if roc > 0.5:
            return 'bullish'
        elif roc < -0.5:
            return 'bearish'
        else:
            return 'neutral'
    
    # =========================================================================
    # ULEPSZONE: RSI DIVERGENCE
    # =========================================================================
    
    def detect_rsi_divergence(self, prices: List[float], 
                               rsi_values: List[float], 
                               lookback: int = 10) -> Dict[str, Any]:
        """
        Ulepszone wykrywanie divergence RSI vs cena
        
        Returns:
            Dict z 'type', 'strength', 'valid'
        """
        if len(prices) < lookback or len(rsi_values) < lookback:
            return {'type': 'none', 'strength': 0, 'valid': False}
        
        recent_prices = prices[-lookback:]
        recent_rsi = rsi_values[-lookback:]
        
        # Znajdź lokalne minima/maksima
        price_lows = self._find_local_extrema(recent_prices, 'min')
        price_highs = self._find_local_extrema(recent_prices, 'max')
        rsi_lows = self._find_local_extrema(recent_rsi, 'min')
        rsi_highs = self._find_local_extrema(recent_rsi, 'max')
        
        # Bullish divergence: cena lower low, RSI higher low
        bullish = False
        if len(price_lows) >= 2 and len(rsi_lows) >= 2:
            if recent_prices[price_lows[-1]] < recent_prices[price_lows[-2]]:
                if recent_rsi[rsi_lows[-1]] > recent_rsi[rsi_lows[-2]]:
                    bullish = True
        
        # Bearish divergence: cena higher high, RSI lower high
        bearish = False
        if len(price_highs) >= 2 and len(rsi_highs) >= 2:
            if recent_prices[price_highs[-1]] > recent_prices[price_highs[-2]]:
                if recent_rsi[rsi_highs[-1]] < recent_rsi[rsi_highs[-2]]:
                    bearish = True
        
        if bullish:
            return {'type': 'bullish', 'strength': 1, 'valid': True}
        elif bearish:
            return {'type': 'bearish', 'strength': 1, 'valid': True}
        else:
            return {'type': 'none', 'strength': 0, 'valid': False}
    
    @staticmethod
    def _find_local_extrema(data: List[float], extrema_type: str) -> List[int]:
        """Znajdź indeksy lokalnych minimów/maksimów"""
        extrema = []
        for i in range(1, len(data) - 1):
            if extrema_type == 'min':
                if data[i] < data[i-1] and data[i] < data[i+1]:
                    extrema.append(i)
            else:  # max
                if data[i] > data[i-1] and data[i] > data[i+1]:
                    extrema.append(i)
        return extrema
    
    # =========================================================================
    # ULEPSZONE: RSI FAILURE SWING
    # =========================================================================
    
    def detect_failure_swing(self, rsi_values: List[float], 
                              direction: str,
                              oversold: float = 30, 
                              overbought: float = 70) -> Dict[str, Any]:
        """
        Wykryj failure swing pattern w RSI
        
        Bullish Failure Swing:
        1. RSI spada poniżej 30 (oversold)
        2. RSI odbija powyżej 30
        3. RSI cofa się ale NIE spada poniżej poprzedniego low
        4. RSI przebija poprzedni swing high
        
        Returns:
            Dict z 'detected', 'type', 'strength'
        """
        if len(rsi_values) < 10:
            return {'detected': False, 'type': 'none', 'strength': 0}
        
        recent_rsi = rsi_values[-10:]
        
        if direction == 'long':
            # Szukaj bullish failure swing
            # Czy RSI było poniżej oversold?
            was_oversold = any(r < oversold for r in recent_rsi[:5])
            if not was_oversold:
                return {'detected': False, 'type': 'none', 'strength': 0}
            
            # Znajdź swing low po oversold
            oversold_indices = [i for i, r in enumerate(recent_rsi) if r < oversold]
            if not oversold_indices:
                return {'detected': False, 'type': 'none', 'strength': 0}
            
            first_low_idx = oversold_indices[0]
            first_low = min(recent_rsi[first_low_idx:first_low_idx+3])
            
            # Czy później było higher low (nie spadło poniżej first_low)?
            remaining = recent_rsi[first_low_idx+3:]
            if len(remaining) < 2:
                return {'detected': False, 'type': 'none', 'strength': 0}
            
            second_low = min(remaining)
            
            if second_low > first_low:
                # Mamy higher low - potencjalny failure swing
                return {
                    'detected': True, 
                    'type': 'bullish', 
                    'strength': (second_low - first_low) / first_low
                }
        
        elif direction == 'short':
            # Szukaj bearish failure swing
            was_overbought = any(r > overbought for r in recent_rsi[:5])
            if not was_overbought:
                return {'detected': False, 'type': 'none', 'strength': 0}
            
            overbought_indices = [i for i, r in enumerate(recent_rsi) if r > overbought]
            if not overbought_indices:
                return {'detected': False, 'type': 'none', 'strength': 0}
            
            first_high_idx = overbought_indices[0]
            first_high = max(recent_rsi[first_high_idx:first_high_idx+3])
            
            remaining = recent_rsi[first_high_idx+3:]
            if len(remaining) < 2:
                return {'detected': False, 'type': 'none', 'strength': 0}
            
            second_high = max(remaining)
            
            if second_high < first_high:
                return {
                    'detected': True, 
                    'type': 'bearish', 
                    'strength': (first_high - second_high) / first_high
                }
        
        return {'detected': False, 'type': 'none', 'strength': 0}
    
    # =========================================================================
    # NOWE: VOLATILITY FILTER
    # =========================================================================
    
    def check_volatility(self, highs: List[float], lows: List[float], 
                         closes: List[float],
                         min_atr_pct: float = 0.001, 
                         max_atr_pct: float = 0.03) -> Dict[str, Any]:
        """
        Sprawdź czy zmienność jest w akceptowalnym zakresie
        
        Returns:
            Dict z 'acceptable', 'atr', 'atr_pct', 'reason'
        """
        atr = self.calculate_atr(highs, lows, closes)
        current_price = closes[-1] if closes else 0
        
        if current_price == 0:
            return {'acceptable': False, 'atr': 0, 'atr_pct': 0, 'reason': 'No price data'}
        
        atr_pct = atr / current_price
        
        if atr_pct < min_atr_pct:
            return {
                'acceptable': False, 
                'atr': atr, 
                'atr_pct': atr_pct,
                'reason': f'Volatility too low ({atr_pct*100:.3f}% < {min_atr_pct*100:.3f}%)'
            }
        
        if atr_pct > max_atr_pct:
            return {
                'acceptable': False, 
                'atr': atr, 
                'atr_pct': atr_pct,
                'reason': f'Volatility too high ({atr_pct*100:.3f}% > {max_atr_pct*100:.3f}%)'
            }
        
        return {
            'acceptable': True, 
            'atr': atr, 
            'atr_pct': atr_pct,
            'reason': 'Volatility OK'
        }
    
    # =========================================================================
    # VOLUME ANALYSIS
    # =========================================================================
    
    @staticmethod
    def calculate_volume_ratio(volumes: List[float], period: int = 20) -> float:
        """Volume ratio vs average"""
        if len(volumes) < period + 1:
            return 1.0
        
        current_volume = volumes[-1]
        avg_volume = np.mean(volumes[-period-1:-1])
        
        if avg_volume == 0:
            return 1.0
        
        return float(current_volume / avg_volume)
    
    def is_volume_sufficient(self, volumes: List[float], 
                              min_ratio: float = 1.2) -> bool:
        """Sprawdź czy volume jest wystarczający"""
        ratio = self.calculate_volume_ratio(volumes)
        return ratio >= min_ratio
    
    # =========================================================================
    # COMPOSITE SIGNAL CHECK
    # =========================================================================
    
    def validate_signal(self, candles: List[Dict], direction: str,
                        rsi_threshold_oversold: float = 30,
                        rsi_threshold_overbought: float = 70,
                        require_trend: bool = True,
                        require_macd: bool = True,
                        require_volume: bool = True) -> Dict[str, Any]:
        """
        Kompleksowa walidacja sygnału
        
        Returns:
            Dict z 'valid', 'score', 'reasons', 'rejections'
        """
        closes = [c['close'] for c in candles]
        highs = [c['high'] for c in candles]
        lows = [c['low'] for c in candles]
        volumes = [c['volume'] for c in candles]
        
        score = 0
        reasons = []
        rejections = []
        
        # 1. RSI Check
        rsi = self.calculate_rsi(closes)
        if direction == 'long':
            if rsi <= rsi_threshold_oversold:
                score += 2
                reasons.append(f"RSI oversold ({rsi:.1f})")
            else:
                rejections.append(f"RSI not oversold ({rsi:.1f} > {rsi_threshold_oversold})")
        elif direction == 'short':
            if rsi >= rsi_threshold_overbought:
                score += 2
                reasons.append(f"RSI overbought ({rsi:.1f})")
            else:
                rejections.append(f"RSI not overbought ({rsi:.1f} < {rsi_threshold_overbought})")
        
        # 2. Trend Check
        if require_trend:
            if self.is_trend_aligned(closes, direction):
                score += 3
                trend_info = self.get_trend_direction(closes)
                reasons.append(f"Trend aligned ({trend_info['trend']})")
            else:
                rejections.append("Trend not aligned")
        
        # 3. MACD Check
        if require_macd:
            if self.is_macd_aligned(closes, direction):
                score += 2
                reasons.append("MACD confirmed")
            else:
                rejections.append("MACD not aligned")
        
        # 4. Volume Check
        if require_volume:
            if self.is_volume_sufficient(volumes):
                score += 1
                ratio = self.calculate_volume_ratio(volumes)
                reasons.append(f"Volume OK ({ratio:.2f}x)")
            else:
                rejections.append("Volume insufficient")
        
        # 5. Volatility Check
        vol_check = self.check_volatility(highs, lows, closes)
        if vol_check['acceptable']:
            score += 1
            reasons.append(f"Volatility OK ({vol_check['atr_pct']*100:.2f}%)")
        else:
            rejections.append(vol_check['reason'])
        
        # 6. RSI Failure Swing (bonus)
        # Oblicz historię RSI
        rsi_history = []
        for i in range(20, len(closes)):
            rsi_history.append(self.calculate_rsi(closes[:i+1]))
        
        failure_swing = self.detect_failure_swing(
            rsi_history, direction, 
            rsi_threshold_oversold, rsi_threshold_overbought
        )
        if failure_swing['detected']:
            score += 2
            reasons.append(f"RSI Failure Swing ({failure_swing['type']})")
        
        # 7. Divergence (bonus)
        divergence = self.detect_rsi_divergence(closes[-20:], rsi_history[-20:] if len(rsi_history) >= 20 else rsi_history)
        if divergence['valid']:
            if (direction == 'long' and divergence['type'] == 'bullish') or \
               (direction == 'short' and divergence['type'] == 'bearish'):
                score += 2
                reasons.append(f"RSI Divergence ({divergence['type']})")
        
        # Determine if valid
        min_score = 5  # Minimum score to be valid
        valid = score >= min_score and len(rejections) == 0
        
        return {
            'valid': valid,
            'score': score,
            'min_score': min_score,
            'reasons': reasons,
            'rejections': rejections,
            'rsi': rsi,
            'trend': self.get_trend_direction(closes),
            'macd': self.calculate_macd(closes)
        }
