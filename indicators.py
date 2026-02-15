"""
Technical Indicators Calculator
RSI, ATR, Volume analysis (v2.0 - z divergence, failure swing, dynamic thresholds)
"""
import logging
from typing import List, Dict, Any
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


class IndicatorsCalculator:
    """
    Oblicza wskaźniki techniczne: RSI, ATR, Volume
    """
    
    @staticmethod
    def calculate_rsi(closes: List[float], period: int = 14) -> float:
        """
        Oblicz RSI (Relative Strength Index)
        
        Args:
            closes: Lista cen zamknięcia
            period: Okres RSI (domyślnie 14)
            
        Returns:
            Wartość RSI (0-100)
        """
        if len(closes) < period + 1:
            return 50.0  # Neutral jeśli za mało danych
        
        closes_array = np.array(closes)
        deltas = np.diff(closes_array)
        
        gains = np.where(deltas > 0, deltas, 0)
        losses = np.where(deltas < 0, -deltas, 0)
        
        avg_gain = np.mean(gains[-period:])
        avg_loss = np.mean(losses[-period:])
        
        if avg_loss == 0:
            return 100.0
        
        rs = avg_gain / avg_loss
        rsi = 100 - (100 / (1 + rs))
        
        return float(rsi)
    
    @staticmethod
    def calculate_atr(highs: List[float], lows: List[float], closes: List[float], period: int = 14) -> float:
        """
        Oblicz ATR (Average True Range)
        
        Args:
            highs: Lista high prices
            lows: Lista low prices
            closes: Lista close prices
            period: Okres ATR (domyślnie 14)
            
        Returns:
            Wartość ATR
        """
        if len(closes) < period + 1:
            # Fallback: zwróć prosty range
            if len(highs) > 0 and len(lows) > 0:
                return float(np.mean([h - l for h, l in zip(highs[-period:], lows[-period:])]))
            return 0.0
        
        highs_array = np.array(highs)
        lows_array = np.array(lows)
        closes_array = np.array(closes)
        
        # True Range
        tr1 = highs_array[1:] - lows_array[1:]
        tr2 = np.abs(highs_array[1:] - closes_array[:-1])
        tr3 = np.abs(lows_array[1:] - closes_array[:-1])
        
        true_range = np.maximum(tr1, np.maximum(tr2, tr3))
        
        # ATR = średnia z TR
        atr = np.mean(true_range[-period:])
        
        return float(atr)
    
    @staticmethod
    def calculate_volume_ratio(volumes: List[float], period: int = 20) -> float:
        """
        Oblicz volume ratio (current / average)
        
        Args:
            volumes: Lista wolumenów
            period: Okres średniej (domyślnie 20)
            
        Returns:
            Volume ratio
        """
        if len(volumes) < period + 1:
            return 1.0
        
        current_volume = volumes[-1]
        avg_volume = np.mean(volumes[-period-1:-1])  # Bez ostatniej świecy
        
        if avg_volume == 0:
            return 1.0
        
        return float(current_volume / avg_volume)
    
    @staticmethod
    def detect_rsi_divergence(prices: List[float], rsi_values: List[float], lookback: int = 10) -> str:
        """
        Wykryj divergence RSI vs cena
        
        Args:
            prices: Lista cen
            rsi_values: Lista wartości RSI
            lookback: Ile świec wstecz sprawdzać
            
        Returns:
            'bullish', 'bearish', 'none'
        """
        if len(prices) < lookback or len(rsi_values) < lookback:
            return 'none'
        
        recent_prices = prices[-lookback:]
        recent_rsi = rsi_values[-lookback:]
        
        # Bullish divergence: cena nowe low, RSI wyższe low
        price_low_idx = np.argmin(recent_prices)
        rsi_low_idx = np.argmin(recent_rsi)
        
        if price_low_idx > rsi_low_idx and recent_prices[-1] < recent_prices[rsi_low_idx]:
            if recent_rsi[-1] > recent_rsi[price_low_idx]:
                return 'bullish'
        
        # Bearish divergence: cena nowe high, RSI niższe high
        price_high_idx = np.argmax(recent_prices)
        rsi_high_idx = np.argmax(recent_rsi)
        
        if price_high_idx > rsi_high_idx and recent_prices[-1] > recent_prices[rsi_high_idx]:
            if recent_rsi[-1] < recent_rsi[price_high_idx]:
                return 'bearish'
        
        return 'none'
    
    @staticmethod
    def is_rsi_rising(rsi_values: List[float], periods: int = 3) -> bool:
        """
        Sprawdź czy RSI rośnie przez ostatnie N świec
        
        Args:
            rsi_values: Lista wartości RSI
            periods: Ile świec sprawdzać
            
        Returns:
            True jeśli rośnie
        """
        if len(rsi_values) < periods:
            return False
        
        recent = rsi_values[-periods:]
        return all(recent[i] < recent[i+1] for i in range(len(recent)-1))
    
    @staticmethod
    def is_rsi_falling(rsi_values: List[float], periods: int = 3) -> bool:
        """
        Sprawdź czy RSI spada przez ostatnie N świec
        """
        if len(rsi_values) < periods:
            return False
        
        recent = rsi_values[-periods:]
        return all(recent[i] > recent[i+1] for i in range(len(recent)-1))
    
    # =========================================================================
    # NOWE FUNKCJE RSI (v2.0)
    # =========================================================================
    
    @staticmethod
    def detect_rsi_divergence_v2(prices: List[float], rsi_values: List[float], 
                                  lookback: int = 8, min_price_diff_pct: float = 0.001) -> str:
        """
        Ulepszone wykrywanie divergence RSI vs cena (v2.0)
        
        Args:
            prices: Lista cen
            rsi_values: Lista wartości RSI
            lookback: Ile świec wstecz sprawdzać (5-8 rekomendowane)
            min_price_diff_pct: Minimalna różnica cenowa %
            
        Returns:
            'bullish', 'bearish', 'none'
        """
        if len(prices) < lookback or len(rsi_values) < lookback:
            return 'none'
        
        recent_prices = prices[-lookback:]
        recent_rsi = rsi_values[-lookback:]
        
        current_price = recent_prices[-1]
        current_rsi = recent_rsi[-1]
        
        # Znajdź lokalne minima/maksima w cenach
        # Bullish divergence: cena nowe niższe low, RSI wyższe low
        price_min_idx = np.argmin(recent_prices[:-1])  # Exclude current
        price_min = recent_prices[price_min_idx]
        rsi_at_price_min = recent_rsi[price_min_idx]
        
        # Sprawdź bullish divergence
        if current_price < price_min * (1 - min_price_diff_pct):  # Nowe lower low
            if current_rsi > rsi_at_price_min:  # Ale RSI wyżej
                return 'bullish'
        
        # Bearish divergence: cena nowe wyższe high, RSI niższe high
        price_max_idx = np.argmax(recent_prices[:-1])
        price_max = recent_prices[price_max_idx]
        rsi_at_price_max = recent_rsi[price_max_idx]
        
        if current_price > price_max * (1 + min_price_diff_pct):  # Nowe higher high
            if current_rsi < rsi_at_price_max:  # Ale RSI niżej
                return 'bearish'
        
        return 'none'
    
    @staticmethod
    def detect_failure_swing(rsi_values: List[float], lookback: int = 10, 
                             oversold: float = 30.0, overbought: float = 70.0) -> str:
        """
        Wykryj failure swing pattern w RSI
        
        Bullish failure swing: RSI spada poniżej oversold, wraca powyżej,
                               robi wyższe low bez nowego low ceny
        
        Bearish failure swing: RSI rośnie powyżej overbought, spada poniżej,
                               robi niższe high bez nowego high ceny
        
        Args:
            rsi_values: Lista wartości RSI
            lookback: Ile świec wstecz sprawdzać
            oversold: Próg oversold
            overbought: Próg overbought
            
        Returns:
            'bullish', 'bearish', 'none'
        """
        if len(rsi_values) < lookback:
            return 'none'
        
        recent_rsi = rsi_values[-lookback:]
        current_rsi = recent_rsi[-1]
        
        # Szukaj bullish failure swing
        # Warunki: 
        # 1. RSI był poniżej oversold
        # 2. Wrócił powyżej oversold
        # 3. Zrobił retest (wyższe low) bez zejścia poniżej poprzedniego low
        went_oversold = any(r < oversold for r in recent_rsi[:-3])
        if went_oversold:
            # Znajdź ostatni punkt oversold
            for i in range(len(recent_rsi) - 4, -1, -1):
                if recent_rsi[i] < oversold:
                    # Sprawdź czy wrócił powyżej
                    if all(r >= oversold for r in recent_rsi[i+1:]):
                        # Sprawdź czy jest wyższe low (failure swing)
                        min_after = min(recent_rsi[i+1:])
                        if min_after > recent_rsi[i] and current_rsi > min_after:
                            return 'bullish'
                    break
        
        # Szukaj bearish failure swing
        went_overbought = any(r > overbought for r in recent_rsi[:-3])
        if went_overbought:
            for i in range(len(recent_rsi) - 4, -1, -1):
                if recent_rsi[i] > overbought:
                    if all(r <= overbought for r in recent_rsi[i+1:]):
                        max_after = max(recent_rsi[i+1:])
                        if max_after < recent_rsi[i] and current_rsi < max_after:
                            return 'bearish'
                    break
        
        return 'none'
    
    @staticmethod
    def get_dynamic_rsi_threshold(rsi_values: List[float], lookback: int = 20,
                                   base_oversold: float = 30.0, base_overbought: float = 70.0,
                                   extreme_oversold: float = 25.0, extreme_overbought: float = 75.0,
                                   adjustment: float = 5.0) -> Dict[str, float]:
        """
        Oblicz dynamiczne progi RSI na podstawie recent behavior
        
        Jeśli RSI był ekstremalnie oversold (<25) w ostatnich N świecach,
        podnieś próg long do 35 (czekaj na silniejsze odbicie).
        
        Args:
            rsi_values: Lista wartości RSI
            lookback: Ile świec wstecz sprawdzać
            base_oversold: Bazowy próg oversold
            base_overbought: Bazowy próg overbought
            extreme_oversold: Ekstremalny oversold
            extreme_overbought: Ekstremalny overbought
            adjustment: O ile przesunąć próg
            
        Returns:
            Dict z 'oversold_threshold' i 'overbought_threshold'
        """
        if len(rsi_values) < lookback:
            return {
                'oversold_threshold': base_oversold,
                'overbought_threshold': base_overbought
            }
        
        recent_rsi = rsi_values[-lookback:]
        min_rsi = min(recent_rsi)
        max_rsi = max(recent_rsi)
        
        # Dynamiczne progi
        oversold_threshold = base_oversold
        overbought_threshold = base_overbought
        
        # Jeśli był ekstremalny oversold → podnieś próg (czekaj na silniejsze odbicie)
        if min_rsi < extreme_oversold:
            oversold_threshold = base_oversold + adjustment  # np. 30 → 35
        
        # Jeśli był ekstremalny overbought → obniż próg (czekaj na silniejszy spadek)
        if max_rsi > extreme_overbought:
            overbought_threshold = base_overbought - adjustment  # np. 70 → 65
        
        return {
            'oversold_threshold': oversold_threshold,
            'overbought_threshold': overbought_threshold
        }
    
    @staticmethod
    def validate_rsi_structure(rsi_values: List[float], prices: List[float],
                                direction: str, lookback: int = 8,
                                oversold: float = 30.0, overbought: float = 70.0) -> Dict[str, Any]:
        """
        Sprawdź pełną strukturę RSI dla sygnału
        
        Returns:
            Dict z:
            - 'valid': bool - czy struktura jest poprawna
            - 'divergence': str - 'bullish'/'bearish'/'none'
            - 'failure_swing': str - 'bullish'/'bearish'/'none'
            - 'reason': str - opis
        """
        divergence = IndicatorsCalculator.detect_rsi_divergence_v2(prices, rsi_values, lookback)
        failure_swing = IndicatorsCalculator.detect_failure_swing(rsi_values, lookback, oversold, overbought)
        
        if direction == 'long':
            # Dla LONG potrzebujemy bullish divergence LUB bullish failure swing
            has_structure = (divergence == 'bullish') or (failure_swing == 'bullish')
            
            if divergence == 'bullish':
                reason = "Bullish RSI divergence detected"
            elif failure_swing == 'bullish':
                reason = "Bullish failure swing detected"
            else:
                reason = "No bullish RSI structure (missing divergence or failure swing)"
            
        else:  # short
            has_structure = (divergence == 'bearish') or (failure_swing == 'bearish')
            
            if divergence == 'bearish':
                reason = "Bearish RSI divergence detected"
            elif failure_swing == 'bearish':
                reason = "Bearish failure swing detected"
            else:
                reason = "No bearish RSI structure (missing divergence or failure swing)"
        
        return {
            'valid': has_structure,
            'divergence': divergence,
            'failure_swing': failure_swing,
            'reason': reason
        }

    
    # =================================================================
    # FILTR TRENDU (EMA)
    # =================================================================
    
    @staticmethod
    def calculate_ema(closes: List[float], period: int) -> float:
        if len(closes) < period:
            return closes[-1] if closes else 0.0
        
        closes_array = np.array(closes)
        multiplier = 2 / (period + 1)
        ema = np.mean(closes_array[:period])
        
        for price in closes_array[period:]:
            ema = (price - ema) * multiplier + ema
        
        return float(ema)
    
    @staticmethod
    def check_trend_filter(closes: List[float], ema_short: int = 50, ema_long: int = 200) -> dict:
        if len(closes) < ema_long:
            return {
                "trend": "neutral",
                "allow_long": True,
                "allow_short": True,
                "ema50": 0,
                "ema200": 0,
                "reason": "Insufficient data for trend filter"
            }
        
        ema50 = IndicatorsCalculator.calculate_ema(closes, ema_short)
        ema200 = IndicatorsCalculator.calculate_ema(closes, ema_long)
        current_price = closes[-1]
        
        if current_price > ema50 > ema200:
            return {
                "trend": "bullish",
                "allow_long": True,
                "allow_short": False,
                "ema50": ema50,
                "ema200": ema200,
                "reason": "Bullish trend"
            }
        elif current_price < ema50 < ema200:
            return {
                "trend": "bearish",
                "allow_long": False,
                "allow_short": True,
                "ema50": ema50,
                "ema200": ema200,
                "reason": "Bearish trend"
            }
        else:
            return {
                "trend": "neutral",
                "allow_long": True,
                "allow_short": True,
                "ema50": ema50,
                "ema200": ema200,
                "reason": "Neutral/ranging"
            }
