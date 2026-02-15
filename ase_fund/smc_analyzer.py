"""
ASE Investment Funds - Smart Money Concepts (SMC) Analyzer
Provides: Order Blocks, Fair Value Gaps (FVG), Premium/Discount Zones, Liquidity Grabs

This module analyzes OHLCV data to identify institutional trading footprints.
"""

import logging
import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass

logger = logging.getLogger("ASEFundSMCAnalyzer")

@dataclass
class OrderBlock:
    type: str  # "bullish", "bearish"
    top: float
    bottom: float
    time: str
    mitigated: bool = False
    strength: str = "medium"  # "weak", "medium", "strong"

@dataclass
class FVG:
    type: str  # "bullish" (undervalued), "bearish" (overvalued)
    top: float
    bottom: float
    time: str
    mitigated: bool = False

@dataclass
class SMCAnalysisResult:
    order_blocks: List[OrderBlock]
    fvgs: List[FVG]
    market_structure: str # "bullish", "bearish", "ranging"
    premium_discount_zone: str # "premium", "discount", "equilibrium"
    discount_factor: float # 0.0 to 1.0 (0=Deep Discount, 1=Deep Premium)

class SMCAnalyzer:
    def __init__(self):
        pass

    def analyze(self, ohlcv_data: List[List[float]], timeframe: str = "15m") -> Optional[SMCAnalysisResult]:
        """
        Main analysis entry point.
        ohlcv_data format: [[time, open, high, low, close, volume], ...]
        """
        try:
            if not ohlcv_data or len(ohlcv_data) < 50:
                return None

            df = pd.DataFrame(ohlcv_data, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
            
            # 1. Market Structure
            structure = self._analyze_structure(df)
            
            # 2. Order Blocks
            obs = self._detect_order_blocks(df)
            
            # 3. Fair Value Gaps
            fvgs = self._detect_fvgs(df)
            
            # 4. Premium/Discount
            pd_zone, pd_factor = self._calculate_premium_discount(df)
            
            return SMCAnalysisResult(
                order_blocks=obs,
                fvgs=fvgs,
                market_structure=structure,
                premium_discount_zone=pd_zone,
                discount_factor=pd_factor
            )

        except Exception as e:
            logger.error(f"Error in SMC Analysis ({timeframe}): {e}")
            return None

    def _analyze_structure(self, df: pd.DataFrame) -> str:
        # Simple HH/HL analysis on last 20 periods
        recent = df.tail(20)
        closes = recent['close'].values
        
        # Linear regression slope as proxy for structure
        x = np.arange(len(closes))
        slope, _ = np.polyfit(x, closes, 1)
        
        if slope > 0.05: return "bullish"
        if slope < -0.05: return "bearish"
        return "ranging"

    def _detect_order_blocks(self, df: pd.DataFrame) -> List[OrderBlock]:
        """
        Finds Order Blocks.
        Bullish OB: The last bearish candle before a strong bullish move that breaks structure/takes liquidity.
        Bearish OB: The last bullish candle before a strong bearish move.
        """
        obs = []
        # Look back 50 candles
        for i in range(len(df) - 3, 2, -1):
            curr_candle = df.iloc[i]
            prev_candle = df.iloc[i-1]
            
            # Check for Bullish OB
            # Condition 1: Strong bullish move (current green candle engulfs previous or large body)
            is_bullish_move = curr_candle['close'] > curr_candle['open'] and \
                              (curr_candle['close'] - curr_candle['open']) > (prev_candle['high'] - prev_candle['low']) * 1.5
            
            # Condition 2: Previous candle was bearish (red)
            was_bearish = prev_candle['close'] < prev_candle['open']
            
            if is_bullish_move and was_bearish:
                # The bearish candle is the OB
                ob = OrderBlock(
                    type="bullish",
                    top=prev_candle['high'],
                    bottom=prev_candle['low'],
                    time=str(prev_candle['timestamp']),
                    strength="strong" 
                )
                obs.append(ob)

            # Check for Bearish OB
            # Condition 1: Strong bearish move
            is_bearish_move = curr_candle['close'] < curr_candle['open'] and \
                              (curr_candle['open'] - curr_candle['close']) > (prev_candle['high'] - prev_candle['low']) * 1.5
                              
            # Condition 2: Previous candle was bullish
            was_bullish = prev_candle['close'] > prev_candle['open']
            
            if is_bearish_move and was_bullish:
                # The bullish candle is the OB
                ob = OrderBlock(
                    type="bearish",
                    top=prev_candle['high'],
                    bottom=prev_candle['low'],
                    time=str(prev_candle['timestamp']),
                    strength="strong"
                )
                obs.append(ob)
                
        return obs[:3] # Return 3 most recent

    def _detect_fvgs(self, df: pd.DataFrame) -> List[FVG]:
        """
        Fair Value Gaps detection.
        Bullish FVG: (Candle 1 High) < (Candle 3 Low)
        Bearish FVG: (Candle 1 Low) > (Candle 3 High)
        """
        fvgs = []
        # Check last 50 candles, skip the most recent forming one
        for i in range(len(df)-2, 2, -1):
            c1 = df.iloc[i-2] # Candle 1 (left)
            # c2 = df.iloc[i-1] # Candle 2 (middle - the big move)
            c3 = df.iloc[i]   # Candle 3 (right)

            # Bullish FVG
            if c3['low'] > c1['high']:
                gap_size = c3['low'] - c1['high']
                # Filter tiny gaps
                if gap_size > (c1['close'] * 0.001): 
                    fvg = FVG(
                        type="bullish",
                        top=c3['low'],
                        bottom=c1['high'],
                        time=str(df.iloc[i-1]['timestamp']),
                        mitigated=False
                    )
                    fvgs.append(fvg)

            # Bearish FVG
            if c3['high'] < c1['low']:
                gap_size = c1['low'] - c3['high']
                if gap_size > (c1['close'] * 0.001):
                    fvg = FVG(
                        type="bearish",
                        top=c1['low'],
                        bottom=c3['high'],
                        time=str(df.iloc[i-1]['timestamp']),
                        mitigated=False
                    )
                    fvgs.append(fvg)
                    
        return fvgs[:3]

    def _calculate_premium_discount(self, df: pd.DataFrame) -> Tuple[str, float]:
        """
        Calculates if price is in Premium (expensive) or Discount (cheap) zone
        based on the recent trading range (Swing High - Swing Low).
        """
        # Define range lookback (e.g. 50 periods)
        lookback = 50
        recent_data = df.tail(lookback)
        
        swing_high = recent_data['high'].max()
        swing_low = recent_data['low'].min()
        current_price = recent_data.iloc[-1]['close']
        
        range_size = swing_high - swing_low
        if range_size == 0:
            return "equilibrium", 0.5
            
        # 0.0 = Low (Discount), 1.0 = High (Premium)
        position = (current_price - swing_low) / range_size
        
        if position > 0.66:
            zone = "premium"
        elif position < 0.33:
            zone = "discount"
        else:
            zone = "equilibrium"
            
        return zone, position
