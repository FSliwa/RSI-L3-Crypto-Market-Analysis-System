"""
RSI + L3 Orderbook Signal Bot v3.0
==================================
ULEPSZONA WERSJA - Target: 60%+ Win Rate

Kluczowe zmiany:
1. Trend filter (EMA50)
2. MACD confirmation
3. RSI Failure Swing wymagany
4. Wyłączone LONG sygnały (0% WR)
5. Wyższy L3 score threshold
6. Lepsze SL/TP
7. Multi-Timeframe confirmation
8. Anti-spam protection
"""

import asyncio
import logging
import json
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional

# Import enhanced modules
from src.config.settings import ImprovedSettings
from enhanced_indicators import EnhancedIndicatorsCalculator
from src.core.l3_analyzer import L3OrderbookAnalyzer
from src.clients.database import SupabaseManager
from src.clients.binance import BinanceWebSocketClient, BinanceRESTClient

# Setup - clear any existing handlers first, then add filtered ones
class _NoWebsocketFilter(logging.Filter):
    def filter(self, record):
        return not record.name.startswith("websockets")

# Remove ALL existing root handlers (prevents duplicates and unfiltered handlers)
for _h in logging.root.handlers[:]:
    logging.root.removeHandler(_h)

_fmt = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
_fh = logging.FileHandler("rsi_l3_bot_v3.log")
_fh.setLevel(logging.INFO)
_fh.setFormatter(_fmt)
_fh.addFilter(_NoWebsocketFilter())
_sh = logging.StreamHandler()
_sh.setLevel(logging.INFO)
_sh.setFormatter(_fmt)
_sh.addFilter(_NoWebsocketFilter())
logging.root.setLevel(logging.INFO)
logging.root.addHandler(_fh)
logging.root.addHandler(_sh)

# Also disable the websockets logger entirely
logging.getLogger("websockets").disabled = True

logger = logging.getLogger(__name__)

settings = ImprovedSettings()


class PairTracker:
    """Tracker dla pojedynczej pary"""
    
    def __init__(self, pair: str):
        self.pair = pair
        self.candles_buffer: List[Dict] = []
        self.candles_5m_buffer: List[Dict] = []  # MTF buffer
        self.orderbook_snapshot: Dict = {'bids': [], 'asks': [], 'timestamp': 0}
        self.last_orderbook_save = datetime.now(timezone.utc)
        self.l3_analyzer = L3OrderbookAnalyzer()
        self.last_signal_time: Optional[datetime] = None
        self.consecutive_losses = 0


class ImprovedRSIL3Bot:
    """
    Bot v3.0 z ulepszeniami dla 60%+ win rate
    """
    
    def __init__(self, pairs: List[str] = None):
        logger.info("=" * 80)
        logger.info("🚀 RSI + L3 Orderbook Bot v3.0 (IMPROVED)")
        logger.info("=" * 80)
        
        # Database
        self.db = SupabaseManager()
        
        # Enhanced indicators
        self.indicators = EnhancedIndicatorsCalculator()
        
        # Trackers
        self.pairs = pairs or settings.TRADING_PAIRS
        self.trackers: Dict[str, PairTracker] = {}
        
        for pair in self.pairs:
            self.trackers[pair] = PairTracker(pair)
        
        # Running flag
        self.running = False
        
        # Log configuration
        self._log_config()
    
    def _log_config(self):
        """Log current configuration"""
        logger.info("📋 Configuration v3.0:")
        logger.info(f"   • Trading Pairs: {', '.join(self.pairs)}")
        logger.info(f"   • RSI Thresholds: OS={settings.RSI_OVERSOLD}, OB={settings.RSI_OVERBOUGHT}")
        logger.info(f"   • Trend Filter: {'ON' if settings.TREND_FILTER_ENABLED else 'OFF'}")
        logger.info(f"   • MACD Confirmation: {'ON' if settings.REQUIRE_MACD_ALIGNMENT else 'OFF'}")
        logger.info(f"   • MTF Enabled: {'ON' if settings.MTF_ENABLED else 'OFF'}")
        logger.info(f"   • LONG Signals: {'ON' if settings.ALLOW_LONG_SIGNALS else 'OFF'}")
        logger.info(f"   • SHORT Signals: {'ON' if settings.ALLOW_SHORT_SIGNALS else 'OFF'}")
        logger.info(f"   • Min L3 Score: {settings.MIN_L3_SCORE_FOR_SIGNAL}")
        logger.info(f"   • SL: {settings.SL_MULTIPLIER_BASE}x ATR | TP: {settings.TP_MULTIPLIER_BASE}x ATR")
        logger.info("=" * 80)
    
    # =========================================================================
    # SIGNAL VALIDATION
    # =========================================================================
    
    def validate_signal_v3(self, pair: str, direction: str) -> Dict[str, Any]:
        """
        Kompleksowa walidacja sygnału v3.0
        
        Returns:
            Dict z 'valid', 'score', 'reasons', 'rejections'
        """
        tracker = self.trackers[pair]
        candles = tracker.candles_buffer
        
        if len(candles) < 100:
            return {'valid': False, 'score': 0, 'reasons': [], 'rejections': ['Insufficient data']}
        
        closes = [c['close'] for c in candles]
        highs = [c['high'] for c in candles]
        lows = [c['low'] for c in candles]
        volumes = [c['volume'] for c in candles]
        
        score = 0
        reasons = []
        rejections = []
        
        # =================================================================
        # CHECK 1: Direction allowed?
        # =================================================================
        if direction == 'long' and not settings.ALLOW_LONG_SIGNALS:
            return {'valid': False, 'score': 0, 'reasons': [], 'rejections': ['LONG signals disabled']}
        
        if direction == 'short' and not settings.ALLOW_SHORT_SIGNALS:
            return {'valid': False, 'score': 0, 'reasons': [], 'rejections': ['SHORT signals disabled']}
        
        # =================================================================
        # CHECK 2: Anti-spam — WYŁĄCZONY (v5.0)
        # =================================================================
        # Anti-spam disabled — filtrowanie oparte wyłącznie o confidence score >= 15
        
        # =================================================================
        # CHECK 3: Consecutive losses protection
        # =================================================================
        if tracker.consecutive_losses >= settings.MAX_CONSECUTIVE_LOSSES:
            return {
                'valid': False, 'score': 0, 'reasons': [],
                'rejections': [f'Max consecutive losses reached ({tracker.consecutive_losses})']
            }
        
        # =================================================================
        # CHECK 4: RSI Condition
        # =================================================================
        rsi = self.indicators.calculate_rsi(closes, settings.RSI_PERIOD)
        
        if direction == 'long':
            if rsi > settings.RSI_OVERSOLD + 5:
                rejections.append(f'RSI not oversold ({rsi:.1f} > {settings.RSI_OVERSOLD + 5})')
            else:
                score += 2
                reasons.append(f'RSI oversold ({rsi:.1f})')
        elif direction == 'short':
            if rsi < settings.RSI_OVERBOUGHT - 5:
                rejections.append(f'RSI not overbought ({rsi:.1f} < {settings.RSI_OVERBOUGHT - 5})')
            else:
                score += 2
                reasons.append(f'RSI overbought ({rsi:.1f})')
        
        # Early exit if RSI fails
        if rejections:
            return {'valid': False, 'score': score, 'reasons': reasons, 'rejections': rejections}
        
        # =================================================================
        # CHECK 5: Trend Alignment (EMA50)
        # =================================================================
        if settings.TREND_FILTER_ENABLED and settings.REQUIRE_TREND_ALIGNMENT:
            trend_info = self.indicators.get_trend_direction(closes, settings.EMA_TREND_PERIOD)
            
            if direction == 'long' and trend_info['trend'] != 'up':
                rejections.append(f"Trend not up ({trend_info['trend']})")
            elif direction == 'short' and trend_info['trend'] != 'down':
                rejections.append(f"Trend not down ({trend_info['trend']})")
            else:
                score += settings.SCORE_TREND_ALIGNMENT
                reasons.append(f"Trend aligned ({trend_info['trend']})")
        
        # Early exit if trend fails
        if rejections:
            return {'valid': False, 'score': score, 'reasons': reasons, 'rejections': rejections}
        
        # =================================================================
        # CHECK 6: MACD Confirmation
        # =================================================================
        if settings.REQUIRE_MACD_ALIGNMENT:
            if self.indicators.is_macd_aligned(closes, direction):
                score += 2
                reasons.append('MACD confirmed')
            else:
                rejections.append('MACD not aligned')
                return {'valid': False, 'score': score, 'reasons': reasons, 'rejections': rejections}
        
        # =================================================================
        # CHECK 7: RSI Failure Swing (wymagany)
        # =================================================================
        if settings.RSI_FAILURE_SWING_REQUIRED:
            # Oblicz RSI history
            rsi_history = []
            for i in range(settings.RSI_PERIOD + 1, len(closes)):
                rsi_history.append(self.indicators.calculate_rsi(closes[:i+1], settings.RSI_PERIOD))
            
            failure_swing = self.indicators.detect_failure_swing(
                rsi_history, direction,
                settings.RSI_OVERSOLD, settings.RSI_OVERBOUGHT
            )
            
            if failure_swing['detected']:
                score += 2
                reasons.append(f"RSI Failure Swing ({failure_swing['type']})")
            else:
                rejections.append('RSI Failure Swing not detected')
                return {'valid': False, 'score': score, 'reasons': reasons, 'rejections': rejections}
        
        # =================================================================
        # CHECK 8: L3 Orderbook Score
        # =================================================================
        l3_score = tracker.l3_analyzer.calculate_l3_score(
            tracker.orderbook_snapshot, direction, pair=pair
        )
        
        if l3_score['veto_triggered']:
            rejections.append(f"L3 VETO: {', '.join(l3_score['veto_reasons'])}")
            return {'valid': False, 'score': score, 'reasons': reasons, 'rejections': rejections}
        
        if l3_score['total_score'] < settings.MIN_L3_SCORE_FOR_SIGNAL:
            rejections.append(f"L3 score too low ({l3_score['total_score']}/{settings.MIN_L3_SCORE_FOR_SIGNAL})")
            return {'valid': False, 'score': score, 'reasons': reasons, 'rejections': rejections}
        
        score += l3_score['total_score']
        reasons.append(f"L3 Score: {l3_score['total_score']}")
        
        # =================================================================
        # CHECK 9: Volume
        # =================================================================
        volume_ratio = self.indicators.calculate_volume_ratio(volumes, settings.VOLUME_MA_PERIOD)
        
        if volume_ratio < settings.VOLUME_RATIO_MIN:
            rejections.append(f"Volume too low ({volume_ratio:.2f} < {settings.VOLUME_RATIO_MIN})")
            return {'valid': False, 'score': score, 'reasons': reasons, 'rejections': rejections}
        
        score += 1
        reasons.append(f"Volume OK ({volume_ratio:.2f}x)")
        
        # =================================================================
        # CHECK 10: Volatility Filter
        # =================================================================
        vol_check = self.indicators.check_volatility(
            highs, lows, closes,
            settings.MIN_ATR_THRESHOLD, settings.MAX_ATR_THRESHOLD
        )
        
        if not vol_check['acceptable']:
            rejections.append(vol_check['reason'])
            return {'valid': False, 'score': score, 'reasons': reasons, 'rejections': rejections}
        
        score += 1
        reasons.append(f"Volatility OK ({vol_check['atr_pct']*100:.2f}%)")
        
        # =================================================================
        # BONUS: RSI Divergence
        # =================================================================
        rsi_history = []
        for i in range(settings.RSI_PERIOD + 1, len(closes)):
            rsi_history.append(self.indicators.calculate_rsi(closes[:i+1], settings.RSI_PERIOD))
        
        divergence = self.indicators.detect_rsi_divergence(
            closes[-20:], 
            rsi_history[-20:] if len(rsi_history) >= 20 else rsi_history
        )
        
        if divergence['valid']:
            if (direction == 'long' and divergence['type'] == 'bullish') or \
               (direction == 'short' and divergence['type'] == 'bearish'):
                score += 2
                reasons.append(f"RSI Divergence ({divergence['type']})")
        
        # =================================================================
        # FINAL DECISION
        # =================================================================
        # FINAL DECISION - v5.0: Score >= 15 (top ~25% sygnałów)
        min_total_score = 15  # v5.0: Tylko najwyższej jakości sygnały
        # max_total_score removed — no upper cap (v4.0 paradox filter disabled)
        valid = (score >= min_total_score and len(rejections) == 0)
        
        if score < min_total_score and len(rejections) == 0:
            rejections.append(f"Score too low ({score} < {min_total_score}) - quality filter v5.0")
        
        return {
            'valid': valid,
            'score': score,
            'min_score': min_total_score,
            'reasons': reasons,
            'rejections': rejections,
            'l3_score': l3_score,
            'rsi': rsi,
            'volume_ratio': volume_ratio
        }
    
    # =========================================================================
    # SIGNAL GENERATION
    # =========================================================================
    
    async def analyze_and_generate_signal(self, pair: str):
        """Główna logika analizy i generowania sygnału"""
        try:
            tracker = self.trackers[pair]
            
            if len(tracker.candles_buffer) < 50:
                logger.debug(f"⏳ [{pair}] Collecting data... ({len(tracker.candles_buffer)}/50)")
                return
            
            closes = [c['close'] for c in tracker.candles_buffer]
            rsi = self.indicators.calculate_rsi(closes, settings.RSI_PERIOD)
            
            # Log current state
            logger.info(f"📊 [{pair}] RSI={rsi:.2f}")
            
            # Check SHORT first (better WR)
            if settings.ALLOW_SHORT_SIGNALS and rsi >= settings.RSI_OVERBOUGHT - 5:
                validation = self.validate_signal_v3(pair, 'short')
                
                if validation['valid']:
                    await self.generate_signal(pair, 'short', validation)
                    return
                elif validation['rejections']:
                    logger.debug(f"🚫 [{pair}] SHORT rejected: {validation['rejections'][0]}")
            
            # Check LONG (currently disabled)
            if settings.ALLOW_LONG_SIGNALS and rsi <= settings.RSI_OVERSOLD + 5:
                validation = self.validate_signal_v3(pair, 'long')
                
                if validation['valid']:
                    await self.generate_signal(pair, 'long', validation)
                    return
                elif validation['rejections']:
                    logger.debug(f"🚫 [{pair}] LONG rejected: {validation['rejections'][0]}")
        
        except Exception as e:
            logger.error(f"❌ [{pair}] Analysis error: {e}", exc_info=True)
    
    async def generate_signal(self, pair: str, direction: str, validation: Dict):
        """Generuj i zapisz sygnał"""
        tracker = self.trackers[pair]
        signal_time = datetime.now(timezone.utc)
        
        closes = [c['close'] for c in tracker.candles_buffer]
        current_price = closes[-1]
        
        # Calculate SL/TP (ATR-based)
        highs = [c['high'] for c in tracker.candles_buffer]
        lows = [c['low'] for c in tracker.candles_buffer]
        atr = self.indicators.calculate_atr(highs, lows, closes)
        
        if settings.USE_FIXED_SL_TP:
            # Fixed % mode
            if direction == 'long':
                stop_loss = current_price * (1 - settings.FIXED_SL_PCT / 100)
                take_profit = current_price * (1 + settings.FIXED_TP_PCT / 100)
            else:  # short
                stop_loss = current_price * (1 + settings.FIXED_SL_PCT / 100)
                take_profit = current_price * (1 - settings.FIXED_TP_PCT / 100)
            sl_info = f"{settings.FIXED_SL_PCT}%"
            tp_info = f"{settings.FIXED_TP_PCT}%"
        else:
            # ATR-based mode (domyślnie)
            if direction == 'long':
                stop_loss = current_price - (atr * settings.SL_MULTIPLIER_BASE)
                take_profit = current_price + (atr * settings.TP_MULTIPLIER_BASE)
            else:
                stop_loss = current_price + (atr * settings.SL_MULTIPLIER_BASE)
                take_profit = current_price - (atr * settings.TP_MULTIPLIER_BASE)
            sl_info = f"{settings.SL_MULTIPLIER_BASE}x ATR"
            tp_info = f"{settings.TP_MULTIPLIER_BASE}x ATR"
        
        # Prepare signal data
        sl_pct = round(abs(current_price - stop_loss) / current_price * 100, 4)
        tp_pct = round(abs(take_profit - current_price) / current_price * 100, 4)
        rr_ratio = round(tp_pct / sl_pct, 2) if sl_pct > 0 else 0.0
        signal_data = {
            'pair': pair.replace('USDT', ''),
            'signal_time': signal_time.isoformat(),
            'direction': 'buy' if direction == 'long' else 'sell',
            'entry_price': round(current_price, 2),
            'stop_loss_price': round(stop_loss, 2),
            'take_profit_price': round(take_profit, 2),
            'stop_loss_pct': sl_pct,
            'take_profit_pct': tp_pct,
            'risk_reward_ratio': rr_ratio,
            'rsi_value': round(validation['rsi'], 2),
            'volume_ratio': round(validation['volume_ratio'], 2),
            'confidence_score': validation['score'],
            'patterns_matched': validation['l3_score']['total_score'],
            'imbalance_ratio': round(validation['l3_score']['raw_metrics']['imbalance_ratio'], 4),
        }
        
        # Save to Supabase
        try:
            # Signal already validated by validate_signal_v3 (score >= 8, no rejections)
            
            log_result = self.db.log_signal(signal_data)
            if asyncio.iscoroutine(log_result):
                await log_result
            
            # Update tracker
            tracker.last_signal_time = signal_time
            
            # Log
            emoji = "🟢" if direction == 'long' else "🔴"
            logger.info("=" * 80)
            logger.info(f"{emoji} {direction.upper()} SIGNAL v3.0 - {pair}")
            logger.info(f"⏰ Time: {signal_time.strftime('%Y-%m-%d %H:%M:%S UTC')}")
            logger.info(f"💰 Entry: ${current_price:.2f}")
            logger.info(f"🛑 SL: ${stop_loss:.2f} ({sl_info})")
            logger.info(f"🎯 TP: ${take_profit:.2f} ({tp_info})")
            logger.info(f"📏 ATR: {atr:.2f}")
            logger.info(f"📊 Score: {validation['score']} | RSI: {validation['rsi']:.1f}")
            logger.info(f"📖 L3 Score: {validation['l3_score']['total_score']}")
            logger.info(f"📋 Reasons: {', '.join(validation['reasons'])}")
            logger.info("=" * 80)
            
        except Exception as e:
            logger.error(f"❌ Failed to save signal: {e}")
    
    # =========================================================================
    # WEBSOCKET CALLBACKS
    # =========================================================================
    
    async def handle_kline(self, pair: str, kline: Dict):
        """Handle new kline"""
        if not kline['is_closed']:
            return
        
        tracker = self.trackers[pair]
        
        tracker.candles_buffer.append({
            'timestamp': kline['timestamp'],
            'open': kline['open'],
            'high': kline['high'],
            'low': kline['low'],
            'close': kline['close'],
            'volume': kline['volume']
        })
        
        if len(tracker.candles_buffer) > 500:
            tracker.candles_buffer = tracker.candles_buffer[-500:]
        
        await self.analyze_and_generate_signal(pair)
    
    async def handle_depth(self, pair: str, depth: Dict):
        """Handle orderbook update"""
        tracker = self.trackers[pair]
        tracker.orderbook_snapshot = depth
        tracker.l3_analyzer.update_refill_tracker(depth)
        tracker.l3_analyzer.track_large_orders(depth)
    
    async def handle_trade(self, pair: str, trade: Dict):
        """Handle trade"""
        tracker = self.trackers[pair]
        tracker.l3_analyzer.add_trade(trade)
    
    # =========================================================================
    # START / STOP
    # =========================================================================
    
    async def start(self):
        """Uruchom bota"""
        self.running = True
        
        # Health check Supabase
        logger.info("🔍 Performing Supabase health check...")
        health_result = self.db.health_check()
        if asyncio.iscoroutine(health_result):
            health_result = await health_result
        if not health_result:
            logger.error("❌ Supabase health check failed!")
            return
        
        logger.info("✅ Supabase health check passed")
        
        # Pobierz historyczne klines
        logger.info("📥 Fetching historical klines for all pairs...")
        async with BinanceRESTClient(use_futures=True) as rest:
            for pair in self.pairs:
                tracker = self.trackers[pair]
                from src.config.settings import settings as base_settings
                historical = await rest.get_historical_klines(
                    pair.upper(),
                    base_settings.TIMEFRAME,
                    limit=100
                )
                tracker.candles_buffer = historical
                logger.info(f"✅ [{pair}] Loaded {len(historical)} historical candles")
        
        # Uruchom WebSocket streams
        logger.info(f"🔌 Starting WebSocket streams for {len(self.pairs)} pairs...")
        
        for pair in self.pairs:
            tracker = self.trackers[pair]
            tracker.ws_client = BinanceWebSocketClient(pair=pair, use_futures=True)
            tracker.ws_client.on_kline = lambda kline, p=pair: asyncio.create_task(self.handle_kline(p, kline))
            tracker.ws_client.on_depth = lambda depth, p=pair: asyncio.create_task(self.handle_depth(p, depth))
            tracker.ws_client.on_trade = lambda trade, p=pair: asyncio.create_task(self.handle_trade(p, trade))
        
        tasks = [tracker.ws_client.start() for tracker in self.trackers.values()]
        await asyncio.gather(*tasks, return_exceptions=True)
    
    async def stop(self):
        """Zatrzymaj bota"""
        logger.info("🛑 Stopping bot...")
        self.running = False
        
        tasks = [tracker.ws_client.stop() for tracker in self.trackers.values() if hasattr(tracker, 'ws_client')]
        await asyncio.gather(*tasks, return_exceptions=True)
        logger.info("✅ Bot stopped gracefully")


# =========================================================================
# QUICK COMPARISON
# =========================================================================

def compare_versions():
    """Print comparison between v2 and v3"""
    print()
    print("=" * 70)
    print("RSI L3 Bot: v2.0 vs v3.0 COMPARISON")
    print("=" * 70)
    print()
    
    comparisons = [
        ("RSI Oversold", "40", "30", "Stricter"),
        ("RSI Overbought", "60", "70", "Stricter"),
        ("RSI Failure Swing", "OFF", "ON", "Required"),
        ("Trend Filter (EMA50)", "OFF", "ON", "Must align"),
        ("MACD Confirmation", "OFF", "ON", "Required"),
        ("LONG Signals", "ON", "ON", "With filters"),
        ("SHORT Signals", "ON", "ON", "With filters"),
        ("L3 Score Minimum", "3", "8", "Higher bar"),
        ("Volume Minimum", "1.0x", "1.2x", "Higher"),
        ("Imbalance Threshold", "0.15", "0.25", "Stricter"),
        ("SL", "1.3 ATR", "1.5 ATR", "ATR-based"),
        ("TP", "4.0 ATR", "3.0 ATR", "RR 1:2"),
        ("Anti-spam", "5 min", "OFF", "v5.0: disabled"),
        ("Max Consecutive Losses", "N/A", "3", "Protection"),
    ]
    
    print(f"{'Setting':<25} {'v2.0':<15} {'v3.0':<15} {'Change':<15}")
    print("-" * 70)
    
    for setting, v2, v3, change in comparisons:
        print(f"{setting:<25} {v2:<15} {v3:<15} {change:<15}")
    
    print()
    print("Expected Result: 6% WR → 60%+ WR")
    print("=" * 70)


# =========================================================================
# MAIN
# =========================================================================

import signal as sig

async def main():
    """Main entry point"""
    compare_versions()
    print()
    
    bot = ImprovedRSIL3Bot()
    
    def signal_handler(signum, frame):
        logger.info(f"\n⚠️  Received signal {signum}, shutting down...")
        asyncio.create_task(bot.stop())
    
    sig.signal(sig.SIGINT, signal_handler)
    sig.signal(sig.SIGTERM, signal_handler)
    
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
