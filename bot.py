"""
RSI + L3 Orderbook Signal Generator Bot
Generuje sygnały tradingowe i zapisuje do Supabase (bez wykonywania trade'ów)
"""
import asyncio
import logging
import signal
import sys
from datetime import datetime, timezone
from typing import Dict, List, Any
import json

from config import settings, get_delta_threshold
from database import SupabaseManager
from binance_client import BinanceWebSocketClient, BinanceRESTClient
from indicators import IndicatorsCalculator
from l3_analyzer import L3OrderbookAnalyzer
from visualizer import get_visualizer

# Setup logging
# Only log to file to avoid duplication in systemd (stdout/stderr)
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(settings.LOG_FILE),
        logging.StreamHandler(sys.stdout)  # stdout instead of stderr for systemd
    ]
)
logger = logging.getLogger(__name__)


class PairTracker:
    """
    Tracker dla pojedynczej pary tradingowej
    Zawiera bufory, orderbook, analyzer
    """
    
    def __init__(self, pair: str):
        self.pair = pair
        self.candles_buffer: List[Dict] = []
        self.orderbook_snapshot: Dict = {'bids': [], 'asks': [], 'timestamp': 0}
        self.last_orderbook_save = datetime.now(timezone.utc)
        self.l3_analyzer = L3OrderbookAnalyzer()
        self.ws_client = BinanceWebSocketClient(pair=pair, use_futures=True)
        logger.info(f"✅ Initialized tracker for {pair}")


class RSIOrderbookSignalBot:
    """
    Bot generujący sygnały tradingowe (LONG/SHORT) w czasie rzeczywistym
    Multi-pair support: równoległa analiza wielu par
    """
    
    def __init__(self, pairs: List[str] = None):
        logger.info("=" * 80)
        logger.info("🚀 RSI + L3 Orderbook Signal Generator Bot (Multi-Pair)")
        logger.info("=" * 80)
        
        # Database
        self.db = SupabaseManager()
        logger.info("✅ Supabase connected")
        
        # Components (shared)
        self.indicators = IndicatorsCalculator()
        self.visualizer = get_visualizer()
        
        # Multi-pair trackers
        self.pairs = pairs or settings.TRADING_PAIRS
        self.trackers: Dict[str, PairTracker] = {}
        
        for pair in self.pairs:
            tracker = PairTracker(pair)
            self.trackers[pair] = tracker
            
            # Assign callbacks (with pair context)
            tracker.ws_client.on_kline = lambda kline, p=pair: asyncio.create_task(self.handle_kline(p, kline))
            tracker.ws_client.on_depth = lambda depth, p=pair: asyncio.create_task(self.handle_depth(p, depth))
            tracker.ws_client.on_trade = lambda trade, p=pair: asyncio.create_task(self.handle_trade(p, trade))
        
        # Running flag
        self.running = False
        
        logger.info(f"📊 Trading Pairs: {', '.join(self.pairs)}")
        logger.info(f"⏱️  Timeframe: {settings.TIMEFRAME}")
        logger.info(f"🎯 RSI Oversold: {settings.RSI_OVERSOLD} | Overbought: {settings.RSI_OVERBOUGHT}")
        logger.info(f"📈 Imbalance Threshold: ±{settings.IMBALANCE_THRESHOLD}")
        logger.info("=" * 80)
    
    # WEBSOCKET CALLBACKS (Multi-Pair)
    
    async def handle_kline(self, pair: str, kline: Dict[str, Any]):
        """
        Callback dla nowej zamkniętej świecy (per pair)
        """
        if not kline['is_closed']:
            return
        
        tracker = self.trackers[pair]
        
        # Dodaj do bufora
        tracker.candles_buffer.append({
            'timestamp': kline['timestamp'],
            'open': kline['open'],
            'high': kline['high'],
            'low': kline['low'],
            'close': kline['close'],
            'volume': kline['volume']
        })
        
        # Ogranicz buffer do 500 świec
        if len(tracker.candles_buffer) > 500:
            tracker.candles_buffer = tracker.candles_buffer[-500:]
        
        logger.info(f"🕯️  [{pair}] New candle closed @ {kline['close']:.2f}")
        
        # Sprawdź czy mamy wystarczająco danych
        if len(tracker.candles_buffer) < 100:
            logger.debug(f"⏳ [{pair}] Collecting data... ({len(tracker.candles_buffer)}/100 candles)")
            return
        
        # Wykonaj analizę dla tej pary
        await self.analyze_and_generate_signal(pair)
    
    async def handle_depth(self, pair: str, depth: Dict[str, Any]):
        """
        Callback dla orderbook updates (per pair)
        """
        tracker = self.trackers[pair]
        tracker.orderbook_snapshot = depth
        
        # Update L3 analyzer trackers
        tracker.l3_analyzer.update_refill_tracker(depth)
        tracker.l3_analyzer.track_large_orders(depth)
        
        # Zapisz snapshot co N sekund
        now = datetime.now(timezone.utc)
        if (now - tracker.last_orderbook_save).total_seconds() >= settings.ORDERBOOK_SNAPSHOT_INTERVAL:
            await self.save_orderbook_snapshot(pair)
            tracker.last_orderbook_save = now
    
    async def handle_trade(self, pair: str, trade: Dict[str, Any]):
        """
        Callback dla aggregate trades (per pair)
        """
        tracker = self.trackers[pair]
        tracker.l3_analyzer.add_trade(trade)
    
    # ANALYSIS & SIGNAL GENERATION (Multi-Pair)
    
    async def analyze_and_generate_signal(self, pair: str):
        """
        Główna logika: oblicz wskaźniki, sprawdź warunki, generuj sygnał
        v2.0: Ważony scoring L3 + obligatoryjne RSI divergence/failure swing
        """
        try:
            tracker = self.trackers[pair]
            
            # Przygotuj dane
            closes = [c['close'] for c in tracker.candles_buffer]
            highs = [c['high'] for c in tracker.candles_buffer]
            lows = [c['low'] for c in tracker.candles_buffer]
            volumes = [c['volume'] for c in tracker.candles_buffer]
            
            # Oblicz wskaźniki bazowe
            rsi = self.indicators.calculate_rsi(closes, settings.RSI_PERIOD)
            atr = self.indicators.calculate_atr(highs, lows, closes, settings.ATR_PERIOD)
            volume_ratio = self.indicators.calculate_volume_ratio(volumes, settings.VOLUME_MA_PERIOD)
            
            # Oblicz historyczne RSI dla divergence/failure swing
            rsi_history = []
            for i in range(min(30, len(closes))):
                idx = len(closes) - 30 + i
                if idx >= settings.RSI_PERIOD + 1:
                    rsi_val = self.indicators.calculate_rsi(closes[:idx+1], settings.RSI_PERIOD)
                    rsi_history.append(rsi_val)
            
            # Dynamiczne progi RSI
            dynamic_thresholds = self.indicators.get_dynamic_rsi_threshold(
                rsi_history,
                lookback=settings.RSI_DYNAMIC_LOOKBACK,
                base_oversold=settings.RSI_OVERSOLD,
                base_overbought=settings.RSI_OVERBOUGHT,
                extreme_oversold=settings.RSI_EXTREME_OVERSOLD,
                extreme_overbought=settings.RSI_EXTREME_OVERBOUGHT,
                adjustment=settings.RSI_DYNAMIC_ADJUSTMENT
            )
            
            # L3 analiza (stare metryki dla logów)
            l3_metrics = tracker.l3_analyzer.analyze(tracker.orderbook_snapshot)
            
            logger.info(f"📊 [{pair}] RSI={rsi:.2f} | ATR={atr:.2f} | Vol={volume_ratio:.2f}")
            logger.info(f"📖 [{pair}] Imbalance={l3_metrics['imbalance_ratio']:.3f} | Delta={l3_metrics['cumulative_delta']:.2f}")
            logger.info(f"🎯 [{pair}] Dynamic RSI: OS={dynamic_thresholds['oversold_threshold']:.1f} | OB={dynamic_thresholds['overbought_threshold']:.1f}")
            
            # Sprawdź warunki LONG
            long_signal = self.check_long_conditions_v2(
                pair, rsi, volume_ratio, closes, rsi_history, dynamic_thresholds
            )
            if long_signal and long_signal.get('valid'):
                await self.generate_signal_v2(pair, 'long', rsi, atr, volume_ratio, long_signal)
                return
            
            # Sprawdź warunki SHORT
            short_signal = self.check_short_conditions_v2(
                pair, rsi, volume_ratio, closes, rsi_history, dynamic_thresholds
            )
            if short_signal and short_signal.get('valid'):
                await self.generate_signal_v2(pair, 'short', rsi, atr, volume_ratio, short_signal)
                return
            
        except Exception as e:
            logger.error(f"❌ [{pair}] Error in analysis: {e}", exc_info=True)
    
    def check_long_conditions_v2(self, pair: str, rsi: float, volume_ratio: float, 
                                  closes: List[float], rsi_history: List[float],
                                  dynamic_thresholds: Dict) -> Dict[str, Any]:
        """
        Sprawdź warunki wejścia LONG (v2.0 - ważony scoring + RSI structure)
        """
        tracker = self.trackers[pair]
        reasons = []
        
        # ===== 0. FILTR TRENDU (EMA50/200) =====
        if hasattr(settings, 'TREND_FILTER_ENABLED') and settings.TREND_FILTER_ENABLED:
            trend = self.indicators.check_trend_filter(closes)
            if not trend['allow_long']:
                logger.debug(f"🚫 [{pair}] LONG rejected: {trend['reason']}")
                return None
            if trend['trend'] == 'bullish':
                reasons.append(f"Trend: {trend['reason']}")
        
        # ===== 1. RSI oversold (dynamiczny próg) =====
        oversold_threshold = dynamic_thresholds['oversold_threshold']
        
        if rsi > oversold_threshold:
            logger.debug(f"🚫 [{pair}] LONG rejected: RSI {rsi:.2f} not oversold (threshold: {oversold_threshold:.1f})")
            return None
        
        reasons.append(f"RSI oversold ({rsi:.2f} < {oversold_threshold:.1f})")
        
        # ===== 2. Obligatoryjna struktura RSI (divergence LUB failure swing) =====
        if settings.RSI_FAILURE_SWING_REQUIRED:
            rsi_structure = self.indicators.validate_rsi_structure(
                rsi_history, 
                closes[-len(rsi_history):] if len(closes) >= len(rsi_history) else closes,
                direction='long',
                lookback=settings.RSI_DIVERGENCE_LOOKBACK,
                oversold=settings.RSI_OVERSOLD,
                overbought=settings.RSI_OVERBOUGHT
            )
            
            if not rsi_structure['valid']:
                logger.debug(f"🚫 [{pair}] LONG rejected: {rsi_structure['reason']}")
                return None
            
            reasons.append(rsi_structure['reason'])
        else:
            rsi_structure = {'valid': True, 'divergence': 'none', 'failure_swing': 'none', 'reason': 'RSI structure check disabled'}
        
        # ===== 3. Ważony scoring L3 (minimum 5 punktów) =====
        l3_score = tracker.l3_analyzer.calculate_l3_score(tracker.orderbook_snapshot, 'long', pair=pair)
        
        if l3_score['veto_triggered']:
            reasons_str = ", ".join(l3_score['veto_reasons'])
            logger.debug(f"🚫 [{pair}] LONG rejected: VETO - {reasons_str}")
            return None
        
        if not l3_score['meets_threshold']:
            logger.debug(f"🚫 [{pair}] LONG rejected: L3 score insufficient ({l3_score['total_score']}/{l3_score['threshold']})")
            return None
        
        reasons.append(f"L3 Score: {l3_score['total_score']}/{l3_score['max_possible']}")
        
        # Dodaj breakdown do reasons
        for pattern, data in l3_score['breakdown'].items():
            if 'value' in data:
                reasons.append(f"  {pattern}: +{data['points']} (value: {data['value']:.3f})")
            else:
                reasons.append(f"  {pattern}: +{data['points']}")
        
        # ===== 4. Volume ratio =====
        if volume_ratio < 1.0:
            logger.debug(f"🚫 [{pair}] LONG rejected: Low volume ratio ({volume_ratio:.2f})")
            return None
        
        reasons.append(f"Volume ratio OK ({volume_ratio:.2f})")
        
        return {
            'valid': True,
            'reasons': reasons,
            'l3_score': l3_score,
            'rsi_structure': rsi_structure
        }
    
    def check_short_conditions_v2(self, pair: str, rsi: float, volume_ratio: float,
                                   closes: List[float], rsi_history: List[float],
                                   dynamic_thresholds: Dict) -> Dict[str, Any]:
        """
        Sprawdź warunki wejścia SHORT (v2.0 - ważony scoring + RSI structure)
        """
        tracker = self.trackers[pair]
        reasons = []
        
        # ===== 0. FILTR TRENDU (EMA50/200) =====
        if hasattr(settings, 'TREND_FILTER_ENABLED') and settings.TREND_FILTER_ENABLED:
            trend = self.indicators.check_trend_filter(closes)
            if not trend['allow_short']:
                logger.debug(f"🚫 [{pair}] SHORT rejected: {trend['reason']}")
                return None
            if trend['trend'] == 'bearish':
                reasons.append(f"Trend: {trend['reason']}")
        
        # ===== 1. RSI overbought (dynamiczny próg) =====
        overbought_threshold = dynamic_thresholds['overbought_threshold']
        
        if rsi < overbought_threshold:
            logger.info(f"🚫 [{pair}] SHORT rejected: RSI {rsi:.2f} not overbought (threshold: {overbought_threshold:.1f})")
            return None
        
        reasons.append(f"RSI overbought ({rsi:.2f} > {overbought_threshold:.1f})")
        
        # ===== 2. Obligatoryjna struktura RSI =====
        if settings.RSI_FAILURE_SWING_REQUIRED:
            rsi_structure = self.indicators.validate_rsi_structure(
                rsi_history,
                closes[-len(rsi_history):] if len(closes) >= len(rsi_history) else closes,
                direction='short',
                lookback=settings.RSI_DIVERGENCE_LOOKBACK,
                oversold=settings.RSI_OVERSOLD,
                overbought=settings.RSI_OVERBOUGHT
            )
            
            if not rsi_structure['valid']:
                logger.debug(f"🚫 [{pair}] SHORT rejected: {rsi_structure['reason']}")
                return None
            
            reasons.append(rsi_structure['reason'])
        else:
            rsi_structure = {'valid': True, 'divergence': 'none', 'failure_swing': 'none', 'reason': 'RSI structure check disabled'}
        
        # ===== 3. Ważony scoring L3 =====
        l3_score = tracker.l3_analyzer.calculate_l3_score(tracker.orderbook_snapshot, 'short', pair=pair)
        
        if l3_score['veto_triggered']:
            reasons_str = ", ".join(l3_score['veto_reasons'])
            logger.info(f"🚫 [{pair}] SHORT rejected: VETO - {reasons_str}")
            return None
        
        if not l3_score['meets_threshold']:
            logger.info(f"🚫 [{pair}] SHORT rejected: L3 score insufficient ({l3_score['total_score']}/{l3_score['threshold']})")
            return None
        
        reasons.append(f"L3 Score: {l3_score['total_score']}/{l3_score['max_possible']}")
        
        for pattern, data in l3_score['breakdown'].items():
            if 'value' in data:
                reasons.append(f"  {pattern}: +{data['points']} (value: {data['value']:.3f})")
            else:
                reasons.append(f"  {pattern}: +{data['points']}")
        
        # ===== 4. Volume ratio =====
        if volume_ratio < 1.0:
            logger.info(f"🚫 [{pair}] SHORT rejected: Low volume ratio ({volume_ratio:.2f})")
            return None
        
        reasons.append(f"Volume ratio OK ({volume_ratio:.2f})")
        
        return {
            'valid': True,
            'reasons': reasons,
            'l3_score': l3_score,
            'rsi_structure': rsi_structure
        }
    
    async def generate_signal_v2(self, pair: str, direction: str, rsi: float, atr: float,
                                 volume_ratio: float, signal_data: Dict):
        """
        Generuj i zapisz sygnał do Supabase (v3.0 - PEŁNY FORMAT ASE Fund)
        """
        tracker = self.trackers[pair]
        signal_time = datetime.now(timezone.utc)
        l3_score = signal_data['l3_score']
        rsi_structure = signal_data['rsi_structure']
        
        # Get current price from latest candle (more reliable than mid_price)
        if tracker.candles_buffer:
            current_price = float(tracker.candles_buffer[-1]['close'])
        else:
            current_price = l3_score['raw_metrics'].get('mid_price', 0) or tracker.orderbook_snapshot.get('mid_price', 0)
        
        # Safety check
        if current_price <= 0:
            logger.error(f"❌ Invalid current_price: {current_price}, skipping signal")
            return
        
        # === RISK MANAGEMENT CALCULATIONS ===
        # Zakładamy przykładowy equity i parametry (można później pobierać z .env)
        EQUITY_USD = 15000.0  # Total portfolio value
        AVAILABLE_BALANCE_USD = 14000.0  # Available to trade
        MAX_POSITION_SIZE_PCT = 10.0  # Max 10% per trade
        LEVERAGE = 200.0  # Leverage used
        
        # SL/TP calculations based on ATR
        SL_MULTIPLIER = 3.6  # 3.6x ATR for stop loss
        TP_MULTIPLIER = 10.8  # 10.8x ATR for take profit (3:1 R:R)
        
        sl_distance_pct = (atr * SL_MULTIPLIER / current_price) * 100
        tp_distance_pct = (atr * TP_MULTIPLIER / current_price) * 100
        
        if direction == 'long':
            stop_loss_price = current_price - (atr * SL_MULTIPLIER)
            take_profit_price = current_price + (atr * TP_MULTIPLIER)
        else:  # short
            stop_loss_price = current_price + (atr * SL_MULTIPLIER)
            take_profit_price = current_price - (atr * TP_MULTIPLIER)
        
        # Position sizing
        position_size_usd = (EQUITY_USD * MAX_POSITION_SIZE_PCT / 100)
        margin_required_usd = position_size_usd  # For simplicity, assuming 1:1 at 200x leverage means margin = position/200
        calculated_position_size_tokens = position_size_usd / current_price
        effective_exposure_usd = position_size_usd * LEVERAGE
        
        # Risk calculations
        max_loss_usd = position_size_usd * (sl_distance_pct / 100)
        expected_profit_usd = position_size_usd * (tp_distance_pct / 100)
        risk_reward_ratio = tp_distance_pct / sl_distance_pct if sl_distance_pct > 0 else 0
        
        # Kelly Criterion (simplified: f = (p*b - q)/b where p=win rate, q=loss rate, b=win/loss ratio)
        # Assume 55% win rate for L3 signals
        win_rate = 0.55
        loss_rate = 0.45
        kelly_f = (win_rate * risk_reward_ratio - loss_rate) / risk_reward_ratio if risk_reward_ratio > 0 else 0
        kelly_f = max(0, min(kelly_f, 0.25))  # Cap at 25%
        
        position_risk_pct = (max_loss_usd / EQUITY_USD) * 100
        
        # Confidence score (based on L3 score and RSI extremes)
        confidence_base = min((l3_score['total_score'] / l3_score['max_possible']) * 100, 100)
        
        # Boost confidence for extreme RSI
        rsi_extreme_bonus = 0
        if (direction == 'long' and rsi < 35) or (direction == 'short' and rsi > 65):
            rsi_extreme_bonus = 10
        
        confidence_score = int(min(confidence_base + rsi_extreme_bonus, 100))
        
        # AI Analysis summary
        ai_summary = f"""[RSI L3 ORDERBOOK BOT ANALYSIS]
Signal Type: {direction.upper()}
L3 Score: {l3_score['total_score']}/{l3_score['max_possible']} (threshold: {l3_score['threshold']})
Confidence: {confidence_score}%

TECHNICAL INDICATORS:
- RSI: {rsi:.2f} ({rsi_structure.get('divergence', 'none')} divergence)
- ATR: {atr:.2f}
- Volume Ratio: {volume_ratio:.2f}x average

L3 ORDERBOOK METRICS:
- Cumulative Delta: {l3_score['raw_metrics']['cumulative_delta']:.2f}
- Imbalance Ratio: {l3_score['raw_metrics']['imbalance_ratio']:.4f}
- Wide Spread Imbalance: {l3_score['raw_metrics'].get('wide_imbalance_ratio', 0):.4f}

DETECTED PATTERNS:
"""
        for pattern, data in l3_score['breakdown'].items():
            if data['points'] > 0:
                if 'value' in data:
                    ai_summary += f"- {pattern}: +{data['points']} points (value: {data['value']:.3f})\n"
                else:
                    ai_summary += f"- {pattern}: +{data['points']} points\n"
        
        ai_summary += f"\nRISK STRUCTURE: {rsi_structure.get('failure_swing', 'none')} failure swing"
        
        # Prepare data for rsi_l3_signals table (RSI L3 dedicated table)
        patterns_matched = l3_score['total_score']
        
        db_signal_data = {
            'pair': pair.replace('USDT', ''),  # ETHUSDT, BTCUSDT
            'signal_time': signal_time.isoformat(),
            'direction': 'buy' if direction == 'long' else 'sell',  # long/short
            'rsi_value': round(rsi, 4),
            'imbalance_ratio': round(l3_score['raw_metrics']['imbalance_ratio'], 4),
            'volume_ratio': round(volume_ratio, 4),
            'patterns_matched': patterns_matched,
            'executed': False,
            'trade_id': None,
            'rejection_reason': None,
            # Extended fields for TP/SL/Entry
            'entry_price': round(current_price, 8),
            'stop_loss_price': round(stop_loss_price, 8),
            'take_profit_price': round(take_profit_price, 8),
            'stop_loss_pct': round(sl_distance_pct, 4),
            'take_profit_pct': round(tp_distance_pct, 4),
            'risk_reward_ratio': round(risk_reward_ratio, 4),
            'leverage': round(LEVERAGE, 2),
            'position_size_usd': round(position_size_usd, 2),
            'confidence_score': confidence_score
        }
        
        # Zapisz do Supabase tylko jeśli confidence >= 60
        if confidence_score >= 60:
            try:
                await self.db.log_signal(db_signal_data)
                
                # Log
                emoji = "🟢" if direction == 'long' else "🔴"
                logger.info("=" * 80)
                logger.info(f"{emoji} {direction.upper()} SIGNAL GENERATED (RSI L3)")
                logger.info(f"⏰ Time: {signal_time.strftime('%Y-%m-%d %H:%M:%S UTC')}")
                logger.info(f"💰 Entry: ${current_price:.2f}")
                logger.info(f"🛑 SL: ${stop_loss_price:.2f} ({sl_distance_pct:.2f}%)")
                logger.info(f"🎯 TP: ${take_profit_price:.2f} ({tp_distance_pct:.2f}%)")
                logger.info(f"📊 R:R: {risk_reward_ratio:.2f}:1")
                logger.info(f"📈 Position: {calculated_position_size_tokens:.4f} {pair.replace('USDT','')} (${position_size_usd:.2f})")
                logger.info(f"💪 Leverage: {LEVERAGE:.0f}x | Exposure: ${effective_exposure_usd:,.0f}")
                logger.info(f"🎲 Kelly: {kelly_f:.2%} | Risk: {position_risk_pct:.2f}% equity")
                logger.info(f"📖 L3 Score: {l3_score['total_score']}/{l3_score['max_possible']} | Confidence: {confidence_score}%")
                logger.info(f"💾 Signal saved to rsi_l3_signals")
                logger.info("=" * 80)
                
                # Generate chart
                try:
                    chart_path = self.visualizer.generate_signal_chart(
                        candles=tracker.candles_buffer,
                        signal={
                            'direction': direction,
                            'pair': pair,
                            'rsi': rsi,
                            'reasons': signal_data.get('reasons', [])
                        },
                        l3_metrics=l3_score,
                        save=True
                    )
                    if chart_path:
                        logger.info(f"📊 [{pair}] Chart generated: {chart_path}")
                except Exception as chart_error:
                    logger.warning(f"⚠️  [{pair}] Chart generation failed: {chart_error}")
                    
            except Exception as e:
                logger.error(f"❌ Błąd zapisu sygnału: {e}")
                import traceback
                traceback.print_exc()
        else:
            logger.debug(f"🚫 Signal rejected: confidence {confidence_score}% < 60%")
    
    # Zachowaj stare metody dla kompatybilności wstecznej
    def check_long_conditions(self, rsi: float, volume_ratio: float, l3: Dict, closes: List[float]) -> Dict[str, Any]:
        """
        Sprawdź warunki wejścia LONG
        
        Returns:
            Dict z 'valid' (bool) i 'reasons' (list) lub None
        """
        reasons = []
        
        # 1. RSI oversold lub bullish divergence
        rsi_condition = False
        if rsi <= settings.RSI_OVERSOLD:
            reasons.append(f"RSI oversold ({rsi:.2f})")
            rsi_condition = True
        
        # 2. RSI trend (rośnie lub >50)
        rsi_values = [self.indicators.calculate_rsi(closes[:i+1], settings.RSI_PERIOD) 
                      for i in range(-5, 0)]
        rsi_rising = self.indicators.is_rsi_rising(rsi_values, periods=3)
        rsi_centerline = rsi > 50
        
        if not rsi_condition:
            return None
        
        if not (rsi_rising or rsi_centerline):
            return None
        
        if rsi_rising:
            reasons.append("RSI rising")
        if rsi_centerline:
            reasons.append("RSI > 50")
        
        # 3. L3 potwierdzenie (minimum 2 z 4)
        l3_patterns = 0
        
        if l3['imbalance_ratio'] > settings.IMBALANCE_THRESHOLD:
            reasons.append(f"Bid imbalance ({l3['imbalance_ratio']:.3f})")
            l3_patterns += 1
        
        if len(l3['stacked_bids']) > 0 or len(l3['iceberg_bids']) > 0:
            reasons.append(f"Stacked/Iceberg bids ({len(l3['stacked_bids'])}/{len(l3['iceberg_bids'])})")
            l3_patterns += 1
        
        if l3['bullish_absorption']:
            reasons.append("Bullish absorption")
            l3_patterns += 1
        
        if l3['cumulative_delta'] > 0:
            reasons.append(f"Positive delta ({l3['cumulative_delta']:.2f})")
            l3_patterns += 1
        
        if l3_patterns < 2:
            logger.debug(f"🚫 LONG rejected: L3 patterns insufficient ({l3_patterns}/2)")
            return None
        
        # 4. Volume ratio
        if volume_ratio < 1.0:
            logger.debug(f"🚫 LONG rejected: Low volume ratio ({volume_ratio:.2f})")
            return None
        
        reasons.append(f"Volume ratio OK ({volume_ratio:.2f})")
        
        # 5. Brak spoofingu
        if l3['spoofing_detected']:
            logger.debug(f"🚫 LONG rejected: Spoofing detected")
            return None
        
        return {
            'valid': True,
            'reasons': reasons,
            'l3_patterns': l3_patterns
        }
    
    def check_short_conditions(self, rsi: float, volume_ratio: float, l3: Dict, closes: List[float]) -> Dict[str, Any]:
        """
        Sprawdź warunki wejścia SHORT (lustrzane do LONG)
        """
        reasons = []
        
        # 1. RSI overbought
        if rsi < settings.RSI_OVERBOUGHT:
            return None
        
        reasons.append(f"RSI overbought ({rsi:.2f})")
        
        # 2. RSI trend (spada lub <50)
        rsi_values = [self.indicators.calculate_rsi(closes[:i+1], settings.RSI_PERIOD) 
                      for i in range(-5, 0)]
        rsi_falling = self.indicators.is_rsi_falling(rsi_values, periods=3)
        rsi_centerline = rsi < 50
        
        if not (rsi_falling or rsi_centerline):
            return None
        
        if rsi_falling:
            reasons.append("RSI falling")
        if rsi_centerline:
            reasons.append("RSI < 50")
        
        # 3. L3 potwierdzenie
        l3_patterns = 0
        
        if l3['imbalance_ratio'] < -settings.IMBALANCE_THRESHOLD:
            reasons.append(f"Ask imbalance ({l3['imbalance_ratio']:.3f})")
            l3_patterns += 1
        
        if len(l3['stacked_asks']) > 0:
            reasons.append(f"Stacked asks ({len(l3['stacked_asks'])})")
            l3_patterns += 1
        
        if l3['bearish_absorption']:
            reasons.append("Bearish absorption")
            l3_patterns += 1
        
        if l3['cumulative_delta'] < 0:
            reasons.append(f"Negative delta ({l3['cumulative_delta']:.2f})")
            l3_patterns += 1
        
        if l3_patterns < 2:
            logger.debug(f"🚫 SHORT rejected: L3 patterns insufficient ({l3_patterns}/2)")
            return None
        
        # 4. Volume
        if volume_ratio < 1.0:
            logger.debug(f"🚫 SHORT rejected: Low volume ratio ({volume_ratio:.2f})")
            return None
        
        reasons.append(f"Volume ratio OK ({volume_ratio:.2f})")
        
        return {
            'valid': True,
            'reasons': reasons,
            'l3_patterns': l3_patterns
        }
    
    async def generate_signal(self, direction: str, rsi: float, atr: float, volume_ratio: float, l3: Dict):
        """
        Generuj i zapisz sygnał do Supabase
        
        Args:
            direction: 'long' lub 'short'
            rsi: wartość RSI
            atr: wartość ATR
            volume_ratio: ratio wolumenu
            l3: metryki L3
        """
        signal_time = datetime.now(timezone.utc)
        current_price = self.orderbook_snapshot.get('mid_price', l3['mid_price'])
        
        # Oblicz ile patternów się zgadza
        patterns_matched = 0
        if abs(l3['imbalance_ratio']) > settings.IMBALANCE_THRESHOLD:
            patterns_matched += 1
        if len(l3['stacked_bids']) > 0 or len(l3['stacked_asks']) > 0:
            patterns_matched += 1
        if len(l3['iceberg_bids']) > 0 or len(l3['iceberg_asks']) > 0:
            patterns_matched += 1
        if l3['bullish_absorption'] or l3['bearish_absorption']:
            patterns_matched += 1
        if l3['cumulative_delta'] != 0:
            patterns_matched += 1
        if not l3['spoofing_detected']:
            patterns_matched += 1
        
        # Przygotuj dane sygnału
        signal_data = {
            'pair': settings.TRADING_PAIR,
            'signal_time': signal_time.isoformat(),
            'direction': direction,
            'rsi_value': round(rsi, 4),
            'imbalance_ratio': round(l3['imbalance_ratio'], 4),
            'volume_ratio': round(volume_ratio, 4),
            'patterns_matched': patterns_matched,
            'executed': True,  # Sygnał został wygenerowany
            'trade_id': None,  # Brak trade'u (tylko sygnał)
            'rejection_reason': None
        }
        
        # Zapisz do Supabase
        try:
            await self.db.log_signal(signal_data)
            
            # Log
            emoji = "🟢" if direction == 'long' else "🔴"
            logger.info("=" * 80)
            logger.info(f"{emoji} {'LONG' if direction == 'long' else 'SHORT'} SIGNAL GENERATED")
            logger.info(f"⏰ Time: {signal_time.strftime('%Y-%m-%d %H:%M:%S UTC')}")
            logger.info(f"💰 Price: ${current_price:.2f}")
            logger.info(f"📊 RSI: {rsi:.2f} | ATR: {atr:.2f} | Vol Ratio: {volume_ratio:.2f}")
            logger.info(f"📖 Imbalance: {l3['imbalance_ratio']:.3f} | Delta: {l3['cumulative_delta']:.2f}")
            logger.info(f"✅ L3 Patterns Matched: {patterns_matched}/6")
            logger.info(f"💾 Signal saved to Supabase")
            logger.info("=" * 80)
            
        except Exception as e:
            logger.error(f"❌ Failed to save signal: {e}", exc_info=True)
    
    async def save_orderbook_snapshot(self, pair: str):
        """
        Zapisz snapshot orderbooka do Supabase (per pair)
        """
        tracker = self.trackers[pair]
        
        if not tracker.orderbook_snapshot.get('bids') or not tracker.orderbook_snapshot.get('asks'):
            logger.debug(f"[{pair}] Skipping orderbook snapshot - empty orderbook")
            return
        
        try:
            l3 = tracker.l3_analyzer.analyze(tracker.orderbook_snapshot)
            
            snapshot_data = {
                'pair': pair,
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'bids': json.dumps(tracker.orderbook_snapshot['bids'][:10]),
                'asks': json.dumps(tracker.orderbook_snapshot['asks'][:10]),
                'imbalance_ratio': round(l3['imbalance_ratio'], 4),
                'bid_volume_sum': float(l3['bid_volume']),
                'ask_volume_sum': float(l3['ask_volume']),
                'mid_price': float(l3['mid_price']),
                'spread': float(tracker.orderbook_snapshot['asks'][0][0] - tracker.orderbook_snapshot['bids'][0][0]) if tracker.orderbook_snapshot['bids'] and tracker.orderbook_snapshot['asks'] else 0.0,
                'stacked_bids': [str(p) for p in l3['stacked_bids']],
                'stacked_asks': [str(p) for p in l3['stacked_asks']],
                'iceberg_levels': [str(p) for p in l3['iceberg_bids'] + l3['iceberg_asks']],
                'spoofing_detected': l3['spoofing_detected']
            }
            
            await self.db.save_orderbook_snapshot(snapshot_data)
            logger.debug(f"📸 [{pair}] Orderbook snapshot saved")
            
        except Exception as e:
            logger.error(f"❌ [{pair}] Failed to save orderbook snapshot: {e}")
    
    # =========================================================================
    # STARTUP & SHUTDOWN
    # =========================================================================
    
    async def start(self):
        """
        Uruchom bota (wszystkie pary równolegle)
        """
        self.running = True
        
        # Health check
        if not self.db.health_check():
            logger.error("❌ Supabase health check failed!")
            return
        
        logger.info("✅ Supabase health check passed")
        
        # Pobierz historyczne klines dla każdej pary
        logger.info("📥 Fetching historical klines for all pairs...")
        async with BinanceRESTClient(use_futures=True) as rest:
            for pair in self.pairs:
                tracker = self.trackers[pair]
                historical = await rest.get_historical_klines(
                    pair.upper(),
                    settings.TIMEFRAME,
                    limit=100
                )
                tracker.candles_buffer = historical
                logger.info(f"✅ [{pair}] Loaded {len(historical)} historical candles")
        
        # Uruchom WebSocket streams dla wszystkich par równolegle
        logger.info(f"🔌 Starting WebSocket streams for {len(self.pairs)} pairs...")
        tasks = []
        for pair in self.pairs:
            tracker = self.trackers[pair]
            tasks.append(tracker.ws_client.start())
        
        await asyncio.gather(*tasks, return_exceptions=True)
    
    async def stop(self):
        """
        Zatrzymaj bota (wszystkie pary)
        """
        logger.info("🛑 Stopping bot...")
        self.running = False
        
        # Zatrzymaj wszystkie WebSocket streamy
        tasks = []
        for pair in self.pairs:
            tracker = self.trackers[pair]
            tasks.append(tracker.ws_client.stop())
        
        await asyncio.gather(*tasks, return_exceptions=True)
        logger.info("✅ Bot stopped gracefully")


# =========================================================================
# MAIN
# =========================================================================

async def main():
    """
    Main entry point
    """
    bot = RSIOrderbookSignalBot()
    
    # Graceful shutdown handler
    def signal_handler(sig, frame):
        logger.info(f"\n⚠️  Received signal {sig}, shutting down...")
        asyncio.create_task(bot.stop())
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Start bot
    try:
        await bot.start()
    except Exception as e:
        logger.error(f"❌ Fatal error: {e}", exc_info=True)
        await bot.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\n👋 Goodbye!")
