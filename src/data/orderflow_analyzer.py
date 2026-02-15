"""
Orderflow Microstructure Analyzer
Detects: Iceberg, Spoofing, Absorption, Sweeps
Calculates: CVD, Delta, Imbalance, VWAP deviation
Alerts: CRASH WARNING / PUMP INCOMING
"""

import logging
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field
from collections import deque
import numpy as np

from .tardis_client import (
    TardisClient, 
    BinanceOrderbookFallback,
    OrderbookSnapshot, 
    Trade, 
    OrderflowMetrics,
    L3Order
)

logger = logging.getLogger("OrderflowAnalyzer")


@dataclass
class IcebergSignal:
    """Iceberg order detection result"""
    detected: bool = False
    confidence: float = 0.0
    side: str = ""  # 'bid' or 'ask'
    price_level: float = 0.0
    estimated_size: float = 0.0
    refill_count: int = 0
    description: str = ""


@dataclass
class SpoofingSignal:
    """Spoofing detection result"""
    detected: bool = False
    confidence: float = 0.0
    side: str = ""
    price_level: float = 0.0
    wall_size: float = 0.0
    cancel_speed_ms: float = 0.0
    description: str = ""


@dataclass
class AbsorptionSignal:
    """Absorption detection result"""
    detected: bool = False
    confidence: float = 0.0
    side: str = ""  # which side is absorbing
    price_level: float = 0.0
    volume_absorbed: float = 0.0
    price_movement: float = 0.0  # how much price moved despite volume
    description: str = ""


@dataclass
class SweepSignal:
    """Sweep/Breakout detection result"""
    detected: bool = False
    confidence: float = 0.0
    direction: str = ""  # 'up' or 'down'
    levels_cleared: int = 0
    volume: float = 0.0
    speed_ms: float = 0.0
    description: str = ""


@dataclass
class CrashPumpAlert:
    """Crash or Pump warning"""
    crash_warning: bool = False
    crash_confidence: float = 0.0
    pump_warning: bool = False
    pump_confidence: float = 0.0
    primary_signal: str = ""  # Main reason for alert
    supporting_signals: List[str] = field(default_factory=list)
    urgency: str = "low"  # 'low', 'medium', 'high', 'extreme'
    description: str = ""


class OrderflowAnalyzer:
    """
    Advanced orderflow microstructure analyzer
    Uses L3 orderbook data to detect market manipulation and predict moves
    """
    
    TIMEFRAMES = ['1m', '3m', '5m', '15m', '30m', '1h']
    
    def __init__(self, tardis_api_key: str = None):
        self.tardis = TardisClient(api_key=tardis_api_key) if tardis_api_key else None
        self.binance_fallback = BinanceOrderbookFallback()
        
        # Historical data for analysis
        self._trade_history: Dict[str, deque] = {}  # symbol -> trades (last 1h)
        self._orderbook_history: Dict[str, deque] = {}  # symbol -> snapshots
        self._metrics_cache: Dict[str, Dict[str, OrderflowMetrics]] = {}  # symbol -> tf -> metrics
        
        # Detection thresholds
        self.ICEBERG_REFILL_THRESHOLD = 3  # Min refills to detect iceberg
        self.ICEBERG_SIZE_RATIO = 0.3  # Visible size / total size ratio
        self.SPOOFING_CANCEL_MS = 500  # Orders cancelled within 500ms
        self.SPOOFING_SIZE_PERCENTILE = 95  # Top 5% size orders
        self.ABSORPTION_VOLUME_THRESHOLD = 2.0  # 2x average volume
        self.ABSORPTION_PRICE_THRESHOLD = 0.1  # Max 0.1% price move
        self.SWEEP_LEVELS_THRESHOLD = 3  # Min levels cleared
        self.SWEEP_SPEED_MS = 1000  # Within 1 second
        
        # Alert thresholds
        self.CRASH_DELTA_THRESHOLD = -0.6  # Strong selling
        self.PUMP_DELTA_THRESHOLD = 0.6  # Strong buying
        self.EXTREME_IMBALANCE = 0.7  # 70% one-sided
        
    async def analyze_symbol(
        self, 
        symbol: str,
        current_price: float = None
    ) -> Dict[str, Any]:
        """
        Full orderflow analysis for a symbol across all timeframes
        Returns comprehensive microstructure analysis
        """
        logger.info(f"📊 Analyzing orderflow for {symbol}...")
        
        # 1. Fetch data
        orderbook, trades = await self._fetch_data(symbol)
        
        if not trades:
            logger.warning(f"⚠️ No trade data for {symbol}")
            return self._empty_analysis(symbol)
        
        if current_price is None and orderbook:
            current_price = orderbook.mid_price
        
        # 2. Calculate metrics for each timeframe
        metrics_by_tf = {}
        for tf in self.TIMEFRAMES:
            metrics = self._calculate_metrics(symbol, trades, orderbook, tf, current_price)
            metrics_by_tf[tf] = metrics
        
        # 3. Detect patterns
        iceberg = self._detect_iceberg(trades, orderbook)
        spoofing = self._detect_spoofing(trades, orderbook)
        absorption = self._detect_absorption(trades, orderbook, current_price)
        sweep = self._detect_sweep(trades, current_price)
        
        # 4. Generate alerts
        alert = self._generate_alert(metrics_by_tf, iceberg, spoofing, absorption, sweep)
        
        # 5. Compile analysis
        analysis = {
            "symbol": symbol,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "current_price": current_price,
            
            # Orderbook state
            "orderbook": {
                "best_bid": orderbook.best_bid if orderbook else 0,
                "best_ask": orderbook.best_ask if orderbook else 0,
                "spread_bps": orderbook.spread_bps if orderbook else 0,
                "bid_depth": sum(o.size * o.price for o in orderbook.bids[:20]) if orderbook else 0,
                "ask_depth": sum(o.size * o.price for o in orderbook.asks[:20]) if orderbook else 0,
            },
            
            # Metrics by timeframe
            "metrics": {
                tf: {
                    "delta": m.delta,
                    "cvd": m.cvd,
                    "imbalance_ratio": m.imbalance_ratio,
                    "vwap": m.vwap,
                    "vwap_deviation": m.vwap_deviation,
                    "buy_volume": m.buy_volume,
                    "sell_volume": m.sell_volume,
                    "trade_count": m.trade_count,
                    "large_trades": m.large_trades
                } for tf, m in metrics_by_tf.items()
            },
            
            # Pattern detection
            "patterns": {
                "iceberg": {
                    "detected": iceberg.detected,
                    "confidence": iceberg.confidence,
                    "side": iceberg.side,
                    "price": iceberg.price_level,
                    "description": iceberg.description
                },
                "spoofing": {
                    "detected": spoofing.detected,
                    "confidence": spoofing.confidence,
                    "side": spoofing.side,
                    "description": spoofing.description
                },
                "absorption": {
                    "detected": absorption.detected,
                    "confidence": absorption.confidence,
                    "side": absorption.side,
                    "description": absorption.description
                },
                "sweep": {
                    "detected": sweep.detected,
                    "confidence": sweep.confidence,
                    "direction": sweep.direction,
                    "description": sweep.description
                }
            },
            
            # Alerts
            "alert": {
                "crash_warning": alert.crash_warning,
                "crash_confidence": alert.crash_confidence,
                "pump_warning": alert.pump_warning,
                "pump_confidence": alert.pump_confidence,
                "urgency": alert.urgency,
                "primary_signal": alert.primary_signal,
                "supporting_signals": alert.supporting_signals,
                "description": alert.description
            },
            
            # Summary for agent consumption
            "summary": self._generate_summary(metrics_by_tf, iceberg, spoofing, absorption, sweep, alert)
        }
        
        # Log alerts
        if alert.crash_warning:
            logger.warning(f"🔴 CRASH WARNING for {symbol}: {alert.crash_confidence:.0f}% - {alert.description}")
        if alert.pump_warning:
            logger.warning(f"🟢 PUMP WARNING for {symbol}: {alert.pump_confidence:.0f}% - {alert.description}")
        
        return analysis
    
    async def _fetch_data(self, symbol: str) -> Tuple[Optional[OrderbookSnapshot], List[Trade]]:
        """Fetch orderbook and trades from Tardis or fallback to Binance"""
        orderbook = None
        trades = []
        
        # Try Tardis first
        if self.tardis and self.tardis.api_key:
            try:
                orderbook = await self.tardis.get_orderbook_snapshot(symbol)
                trades = await self.tardis.get_historical_trades(
                    symbol,
                    start_time=datetime.now(timezone.utc) - timedelta(hours=1)
                )
                if orderbook and trades:
                    logger.debug(f"✅ Tardis data fetched: {len(trades)} trades")
                    return orderbook, trades
            except Exception as e:
                logger.warning(f"⚠️ Tardis fetch failed, using fallback: {e}")
        
        # Fallback to Binance
        try:
            orderbook = await self.binance_fallback.get_orderbook(symbol)
            trades = await self.binance_fallback.get_recent_trades(symbol, limit=1000)
            logger.debug(f"✅ Binance fallback data: {len(trades)} trades")
        except Exception as e:
            logger.error(f"❌ All data sources failed: {e}")
        
        return orderbook, trades
    
    def _calculate_metrics(
        self, 
        symbol: str, 
        trades: List[Trade], 
        orderbook: Optional[OrderbookSnapshot],
        timeframe: str,
        current_price: float
    ) -> OrderflowMetrics:
        """Calculate orderflow metrics for a specific timeframe"""
        
        # Parse timeframe to minutes
        tf_minutes = {
            '1m': 1, '3m': 3, '5m': 5, '15m': 15, '30m': 30, '1h': 60
        }.get(timeframe, 5)
        
        now = datetime.now(timezone.utc)
        start_time = now - timedelta(minutes=tf_minutes)
        
        # Filter trades for timeframe
        tf_trades = [t for t in trades if t.timestamp >= start_time]
        
        if not tf_trades:
            return OrderflowMetrics(
                timeframe=timeframe,
                start_time=start_time,
                end_time=now
            )
        
        # Calculate volumes
        buy_volume = sum(t.size * t.price for t in tf_trades if t.side == 'buy')
        sell_volume = sum(t.size * t.price for t in tf_trades if t.side == 'sell')
        total_volume = buy_volume + sell_volume
        
        # Delta & CVD
        delta = buy_volume - sell_volume
        
        # Normalize delta to -1 to 1 range
        if total_volume > 0:
            normalized_delta = delta / total_volume
        else:
            normalized_delta = 0
        
        # Imbalance ratio
        imbalance_ratio = (buy_volume - sell_volume) / (buy_volume + sell_volume) if total_volume > 0 else 0
        
        # VWAP
        total_value = sum(t.price * t.size for t in tf_trades)
        total_size = sum(t.size for t in tf_trades)
        vwap = total_value / total_size if total_size > 0 else current_price
        vwap_deviation = ((current_price - vwap) / vwap * 100) if vwap > 0 else 0
        
        # Trade analysis
        trade_count = len(tf_trades)
        avg_trade_size = total_size / trade_count if trade_count > 0 else 0
        large_trades = sum(1 for t in tf_trades if t.size > avg_trade_size * 2)
        
        # Orderbook depth
        bid_depth = sum(o.size * o.price for o in orderbook.bids[:20]) if orderbook else 0
        ask_depth = sum(o.size * o.price for o in orderbook.asks[:20]) if orderbook else 0
        depth_imbalance = (bid_depth - ask_depth) / (bid_depth + ask_depth) if (bid_depth + ask_depth) > 0 else 0
        
        return OrderflowMetrics(
            timeframe=timeframe,
            start_time=start_time,
            end_time=now,
            buy_volume=buy_volume,
            sell_volume=sell_volume,
            total_volume=total_volume,
            delta=normalized_delta,
            cvd=delta,  # Cumulative in USD
            imbalance_ratio=imbalance_ratio,
            bid_depth=bid_depth,
            ask_depth=ask_depth,
            depth_imbalance=depth_imbalance,
            vwap=vwap,
            vwap_deviation=vwap_deviation,
            trade_count=trade_count,
            avg_trade_size=avg_trade_size,
            large_trades=large_trades
        )
    
    def _detect_iceberg(
        self, 
        trades: List[Trade], 
        orderbook: Optional[OrderbookSnapshot]
    ) -> IcebergSignal:
        """
        Detect iceberg orders - large orders hidden as small visible pieces
        Pattern: Same price level repeatedly refilling after being hit
        """
        if not trades or len(trades) < 10:
            return IcebergSignal()
        
        # Group trades by price level (rounded to 0.1%)
        price_groups: Dict[float, List[Trade]] = {}
        for trade in trades[-500:]:  # Last 500 trades
            rounded_price = round(trade.price, int(-np.log10(trade.price * 0.001)))
            if rounded_price not in price_groups:
                price_groups[rounded_price] = []
            price_groups[rounded_price].append(trade)
        
        # Find levels with repeated executions (potential iceberg)
        iceberg_candidates = []
        for price, level_trades in price_groups.items():
            if len(level_trades) >= self.ICEBERG_REFILL_THRESHOLD:
                # Check if trades are from same side (consistent absorption)
                buy_count = sum(1 for t in level_trades if t.side == 'buy')
                sell_count = len(level_trades) - buy_count
                
                dominant_side = 'ask' if buy_count > sell_count else 'bid'
                dominant_count = max(buy_count, sell_count)
                total_volume = sum(t.size * t.price for t in level_trades)
                
                if dominant_count >= self.ICEBERG_REFILL_THRESHOLD:
                    confidence = min(90, 30 + (dominant_count - 3) * 10 + (total_volume / 100000) * 5)
                    iceberg_candidates.append({
                        'price': price,
                        'side': dominant_side,
                        'refills': dominant_count,
                        'volume': total_volume,
                        'confidence': confidence
                    })
        
        if not iceberg_candidates:
            return IcebergSignal()
        
        # Return strongest iceberg signal
        best = max(iceberg_candidates, key=lambda x: x['confidence'])
        
        return IcebergSignal(
            detected=True,
            confidence=best['confidence'],
            side=best['side'],
            price_level=best['price'],
            estimated_size=best['volume'],
            refill_count=best['refills'],
            description=f"Iceberg detected at ${best['price']:.2f} ({best['side']}), {best['refills']} refills, ${best['volume']:,.0f} absorbed"
        )
    
    def _detect_spoofing(
        self, 
        trades: List[Trade], 
        orderbook: Optional[OrderbookSnapshot]
    ) -> SpoofingSignal:
        """
        Detect spoofing - large fake orders placed and quickly cancelled
        Pattern: Large orders appear and disappear without execution
        
        Note: Full spoofing detection requires L3 order updates, not just trades
        This is a simplified heuristic based on trade patterns
        """
        if not orderbook or not trades:
            return SpoofingSignal()
        
        # Heuristic: Check for unusually large orders in orderbook
        # that are far from recent trade prices (likely fake walls)
        recent_trades = trades[-100:]
        if not recent_trades:
            return SpoofingSignal()
        
        avg_trade_price = np.mean([t.price for t in recent_trades])
        trade_volume_avg = np.mean([t.size * t.price for t in recent_trades])
        
        spoofing_signals = []
        
        # Check bid side for fake walls
        for bid in orderbook.bids[:10]:
            order_value = bid.size * bid.price
            distance_pct = (avg_trade_price - bid.price) / avg_trade_price * 100
            
            # Large order far from current price = suspicious
            if order_value > trade_volume_avg * 10 and distance_pct > 0.5:
                confidence = min(80, 20 + (order_value / trade_volume_avg) * 2 + distance_pct * 10)
                spoofing_signals.append({
                    'side': 'bid',
                    'price': bid.price,
                    'size': order_value,
                    'distance': distance_pct,
                    'confidence': confidence
                })
        
        # Check ask side
        for ask in orderbook.asks[:10]:
            order_value = ask.size * ask.price
            distance_pct = (ask.price - avg_trade_price) / avg_trade_price * 100
            
            if order_value > trade_volume_avg * 10 and distance_pct > 0.5:
                confidence = min(80, 20 + (order_value / trade_volume_avg) * 2 + distance_pct * 10)
                spoofing_signals.append({
                    'side': 'ask',
                    'price': ask.price,
                    'size': order_value,
                    'distance': distance_pct,
                    'confidence': confidence
                })
        
        if not spoofing_signals:
            return SpoofingSignal()
        
        best = max(spoofing_signals, key=lambda x: x['confidence'])
        
        return SpoofingSignal(
            detected=True,
            confidence=best['confidence'],
            side=best['side'],
            price_level=best['price'],
            wall_size=best['size'],
            description=f"Potential spoof wall at ${best['price']:.2f} ({best['side']}), ${best['size']:,.0f} size, {best['distance']:.1f}% from price"
        )
    
    def _detect_absorption(
        self, 
        trades: List[Trade], 
        orderbook: Optional[OrderbookSnapshot],
        current_price: float
    ) -> AbsorptionSignal:
        """
        Detect absorption - large volume absorbed without price movement
        Pattern: High volume but price stays at same level (strong support/resistance)
        """
        if not trades or len(trades) < 50:
            return AbsorptionSignal()
        
        recent_trades = trades[-200:]
        
        # Calculate volume in windows
        window_size = 20
        windows = []
        
        for i in range(0, len(recent_trades) - window_size, window_size):
            window = recent_trades[i:i+window_size]
            volume = sum(t.size * t.price for t in window)
            price_start = window[0].price
            price_end = window[-1].price
            price_change_pct = abs((price_end - price_start) / price_start * 100) if price_start else 0
            
            windows.append({
                'volume': volume,
                'price_change': price_change_pct,
                'side': 'buy' if sum(1 for t in window if t.side == 'buy') > len(window)/2 else 'sell'
            })
        
        if not windows:
            return AbsorptionSignal()
        
        avg_volume = np.mean([w['volume'] for w in windows])
        
        # Find absorption: high volume + low price change
        absorption_windows = [
            w for w in windows 
            if w['volume'] > avg_volume * self.ABSORPTION_VOLUME_THRESHOLD 
            and w['price_change'] < self.ABSORPTION_PRICE_THRESHOLD
        ]
        
        if not absorption_windows:
            return AbsorptionSignal()
        
        # Calculate absorption strength
        total_absorbed = sum(w['volume'] for w in absorption_windows)
        dominant_side = 'bid' if sum(1 for w in absorption_windows if w['side'] == 'sell') > len(absorption_windows)/2 else 'ask'
        
        confidence = min(90, 40 + (len(absorption_windows) * 10) + (total_absorbed / avg_volume / 10))
        
        return AbsorptionSignal(
            detected=True,
            confidence=confidence,
            side=dominant_side,
            price_level=current_price,
            volume_absorbed=total_absorbed,
            description=f"Absorption detected: ${total_absorbed:,.0f} absorbed by {dominant_side}s without price movement"
        )
    
    def _detect_sweep(
        self, 
        trades: List[Trade], 
        current_price: float
    ) -> SweepSignal:
        """
        Detect sweep - rapid clearing of multiple price levels
        Pattern: Fast execution across many levels in one direction
        """
        if not trades or len(trades) < 50:
            return SweepSignal()
        
        recent_trades = trades[-100:]
        
        # Look for rapid price movement with high volume
        for i in range(len(recent_trades) - 10):
            window = recent_trades[i:i+10]
            
            # Calculate price movement
            prices = [t.price for t in window]
            price_range = max(prices) - min(prices)
            price_range_pct = (price_range / min(prices) * 100) if min(prices) else 0
            
            # Calculate time span
            time_span = (window[-1].timestamp - window[0].timestamp).total_seconds() * 1000
            
            # Calculate volume
            volume = sum(t.size * t.price for t in window)
            
            # Detect sweep: large price move + fast + high volume
            if price_range_pct > 0.3 and time_span < self.SWEEP_SPEED_MS:
                direction = 'up' if window[-1].price > window[0].price else 'down'
                levels_cleared = int(price_range_pct / 0.1)  # Approximate levels
                
                confidence = min(95, 50 + (price_range_pct * 20) + (volume / 100000) * 5)
                
                return SweepSignal(
                    detected=True,
                    confidence=confidence,
                    direction=direction,
                    levels_cleared=levels_cleared,
                    volume=volume,
                    speed_ms=time_span,
                    description=f"Sweep {direction}: {levels_cleared} levels cleared in {time_span:.0f}ms, ${volume:,.0f} volume"
                )
        
        return SweepSignal()
    
    def _generate_alert(
        self,
        metrics: Dict[str, OrderflowMetrics],
        iceberg: IcebergSignal,
        spoofing: SpoofingSignal,
        absorption: AbsorptionSignal,
        sweep: SweepSignal
    ) -> CrashPumpAlert:
        """
        Generate CRASH WARNING or PUMP INCOMING alert based on all signals
        """
        alert = CrashPumpAlert()
        crash_score = 0
        pump_score = 0
        signals = []
        
        # 1. Check delta across timeframes
        for tf, m in metrics.items():
            if m.delta < self.CRASH_DELTA_THRESHOLD:
                crash_score += 20
                signals.append(f"Strong selling in {tf} (delta: {m.delta:.2f})")
            elif m.delta > self.PUMP_DELTA_THRESHOLD:
                pump_score += 20
                signals.append(f"Strong buying in {tf} (delta: {m.delta:.2f})")
        
        # 2. Check imbalance
        m_5m = metrics.get('5m', OrderflowMetrics(timeframe='5m', start_time=datetime.now(), end_time=datetime.now()))
        if abs(m_5m.imbalance_ratio) > self.EXTREME_IMBALANCE:
            if m_5m.imbalance_ratio < 0:
                crash_score += 25
                signals.append(f"Extreme sell imbalance: {m_5m.imbalance_ratio:.0%}")
            else:
                pump_score += 25
                signals.append(f"Extreme buy imbalance: {m_5m.imbalance_ratio:.0%}")
        
        # 3. Check VWAP deviation
        if m_5m.vwap_deviation < -1.0:  # Price below VWAP by 1%+
            crash_score += 15
            signals.append(f"Price below VWAP: {m_5m.vwap_deviation:.2f}%")
        elif m_5m.vwap_deviation > 1.0:
            pump_score += 15
            signals.append(f"Price above VWAP: {m_5m.vwap_deviation:.2f}%")
        
        # 4. Pattern signals
        if iceberg.detected:
            if iceberg.side == 'bid':
                pump_score += int(iceberg.confidence * 0.3)
                signals.append(f"Iceberg buy wall detected ({iceberg.confidence:.0f}%)")
            else:
                crash_score += int(iceberg.confidence * 0.3)
                signals.append(f"Iceberg sell wall detected ({iceberg.confidence:.0f}%)")
        
        if absorption.detected:
            if absorption.side == 'bid':
                pump_score += int(absorption.confidence * 0.2)
                signals.append(f"Bid absorption - support holding ({absorption.confidence:.0f}%)")
            else:
                crash_score += int(absorption.confidence * 0.2)
                signals.append(f"Ask absorption - resistance holding ({absorption.confidence:.0f}%)")
        
        if sweep.detected:
            if sweep.direction == 'up':
                pump_score += int(sweep.confidence * 0.4)
                signals.append(f"Upward sweep detected ({sweep.confidence:.0f}%)")
            else:
                crash_score += int(sweep.confidence * 0.4)
                signals.append(f"Downward sweep detected ({sweep.confidence:.0f}%)")
        
        if spoofing.detected:
            # Spoofing is manipulation - the opposite of wall is likely direction
            if spoofing.side == 'bid':  # Fake support = likely crash
                crash_score += int(spoofing.confidence * 0.2)
                signals.append(f"Fake bid wall (spoof) detected ({spoofing.confidence:.0f}%)")
            else:  # Fake resistance = likely pump
                pump_score += int(spoofing.confidence * 0.2)
                signals.append(f"Fake ask wall (spoof) detected ({spoofing.confidence:.0f}%)")
        
        # 5. Determine alert
        if crash_score >= 50:
            alert.crash_warning = True
            alert.crash_confidence = min(95, crash_score)
            alert.urgency = 'extreme' if crash_score >= 80 else 'high' if crash_score >= 60 else 'medium'
            alert.primary_signal = signals[0] if signals else "Multiple bearish signals"
            alert.description = f"CRASH WARNING: {crash_score}% confidence. {'; '.join(signals[:3])}"
        
        if pump_score >= 50:
            alert.pump_warning = True
            alert.pump_confidence = min(95, pump_score)
            alert.urgency = 'extreme' if pump_score >= 80 else 'high' if pump_score >= 60 else 'medium'
            alert.primary_signal = signals[0] if signals else "Multiple bullish signals"
            alert.description = f"PUMP INCOMING: {pump_score}% confidence. {'; '.join(signals[:3])}"
        
        alert.supporting_signals = signals
        
        return alert
    
    def _generate_summary(
        self,
        metrics: Dict[str, OrderflowMetrics],
        iceberg: IcebergSignal,
        spoofing: SpoofingSignal,
        absorption: AbsorptionSignal,
        sweep: SweepSignal,
        alert: CrashPumpAlert
    ) -> str:
        """Generate human-readable summary for agents"""
        lines = ["=== ORDERFLOW MICROSTRUCTURE ANALYSIS ==="]
        
        # Metrics summary
        m_5m = metrics.get('5m', OrderflowMetrics(timeframe='5m', start_time=datetime.now(), end_time=datetime.now()))
        m_15m = metrics.get('15m', OrderflowMetrics(timeframe='15m', start_time=datetime.now(), end_time=datetime.now()))
        m_1h = metrics.get('1h', OrderflowMetrics(timeframe='1h', start_time=datetime.now(), end_time=datetime.now()))
        
        lines.append(f"\n📊 DELTA (buy-sell imbalance):")
        lines.append(f"   5m: {m_5m.delta:+.2f} | 15m: {m_15m.delta:+.2f} | 1h: {m_1h.delta:+.2f}")
        
        lines.append(f"\n📈 CVD (Cumulative Volume Delta):")
        lines.append(f"   5m: ${m_5m.cvd:+,.0f} | 15m: ${m_15m.cvd:+,.0f} | 1h: ${m_1h.cvd:+,.0f}")
        
        lines.append(f"\n⚖️ VWAP Deviation: {m_5m.vwap_deviation:+.2f}%")
        lines.append(f"   Depth Imbalance: {m_5m.depth_imbalance:+.2f} (positive = more bids)")
        
        # Pattern detection
        patterns = []
        if iceberg.detected:
            patterns.append(f"🧊 ICEBERG: {iceberg.description}")
        if spoofing.detected:
            patterns.append(f"🎭 SPOOFING: {spoofing.description}")
        if absorption.detected:
            patterns.append(f"🧽 ABSORPTION: {absorption.description}")
        if sweep.detected:
            patterns.append(f"🌊 SWEEP: {sweep.description}")
        
        if patterns:
            lines.append(f"\n🔍 PATTERNS DETECTED:")
            for p in patterns:
                lines.append(f"   {p}")
        else:
            lines.append(f"\n🔍 No significant patterns detected")
        
        # Alert
        if alert.crash_warning or alert.pump_warning:
            lines.append(f"\n🚨 ALERT:")
            lines.append(f"   {alert.description}")
        
        return "\n".join(lines)
    
    def _empty_analysis(self, symbol: str) -> Dict[str, Any]:
        """Return empty analysis when no data available"""
        return {
            "symbol": symbol,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error": "No orderflow data available",
            "metrics": {},
            "patterns": {},
            "alert": {"crash_warning": False, "pump_warning": False},
            "summary": "⚠️ No orderflow data available for analysis"
        }
    
    async def close(self):
        """Cleanup"""
        if self.tardis:
            await self.tardis.close()
        await self.binance_fallback.close()


# Global instance
orderflow_analyzer: OrderflowAnalyzer = None

async def get_orderflow_analyzer(tardis_api_key: str = None) -> OrderflowAnalyzer:
    """Get or create orderflow analyzer singleton"""
    global orderflow_analyzer
    if orderflow_analyzer is None:
        orderflow_analyzer = OrderflowAnalyzer(tardis_api_key=tardis_api_key)
    return orderflow_analyzer


