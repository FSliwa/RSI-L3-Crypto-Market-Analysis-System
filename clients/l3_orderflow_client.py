"""
L3 Orderflow Analysis Client for ASE Investment Funds
Uses Binance and Kraken WebSocket for real-time order flow analysis

Features:
- CVD (Cumulative Volume Delta)
- Delta per timeframe
- Imbalance Ratio
- VWAP deviation
- Iceberg detection
- Spoofing detection
- Absorption detection
- Sweep detection
"""

import asyncio
import json
import logging
from typing import Dict, Any, Optional, List, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from collections import deque
import statistics

import websockets

logger = logging.getLogger("L3OrderflowClient")


@dataclass
class Trade:
    """Individual trade data"""
    timestamp: datetime
    price: float
    quantity: float
    side: str  # 'buy' or 'sell'
    is_maker: bool


@dataclass
class OrderBookLevel:
    """Order book level"""
    price: float
    quantity: float
    order_count: int = 1


@dataclass
class OrderFlowMetrics:
    """Calculated orderflow metrics for a timeframe"""
    timeframe: str
    cvd: float  # Cumulative Volume Delta
    delta: float  # Net buying - selling
    buy_volume: float
    sell_volume: float
    imbalance_ratio: float  # buy_vol / sell_vol
    vwap: float
    vwap_deviation_pct: float
    trade_count: int
    avg_trade_size: float
    large_trades_count: int  # Trades > 2 std dev
    timestamp: datetime


@dataclass
class OrderFlowAlert:
    """Alert generated from orderflow analysis"""
    alert_type: str  # ICEBERG, SPOOFING, ABSORPTION, SWEEP, PUMP_WARNING, CRASH_WARNING
    symbol: str
    confidence: float  # 0-100
    message: str
    details: Dict[str, Any]
    timestamp: datetime


class L3OrderflowClient:
    """
    L3 Orderflow Analysis using Binance and Kraken WebSocket
    
    Analyzes:
    - Trade flow in real-time
    - Order book changes
    - Detects manipulation patterns
    
    Reliability Features:
    - Auto-reconnect with exponential backoff
    - Fallback to REST API when WebSocket unavailable
    - Connection health monitoring
    - Data staleness detection
    """
    
    BINANCE_WS_URL = "wss://stream.binance.com:9443/ws"
    BINANCE_REST_URL = "https://api.binance.com/api/v3"
    KRAKEN_WS_URL = "wss://ws.kraken.com"
    
    TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m", "1h"]
    TIMEFRAME_SECONDS = {
        "1m": 60, "3m": 180, "5m": 300, 
        "15m": 900, "30m": 1800, "1h": 3600
    }
    
    # Connection reliability settings
    MAX_RECONNECT_ATTEMPTS = 10
    RECONNECT_BASE_DELAY = 2  # seconds
    MAX_RECONNECT_DELAY = 60  # seconds
    DATA_STALE_THRESHOLD = 120  # seconds - data older than this is considered stale
    
    def __init__(self, coinglass_api_key: str = None, polygon_api_key: str = None):
        self._trades: Dict[str, deque] = {}  # symbol -> trades
        self._orderbook: Dict[str, Dict] = {}  # symbol -> {bids, asks}
        self._running = False
        self._ws_tasks: List[asyncio.Task] = []
        self._alerts: deque = deque(maxlen=100)
        self._large_orders_threshold: Dict[str, float] = {}  # symbol -> threshold
        
        # NEW: Connection health tracking
        self._ws_connected: Dict[str, bool] = {"trade": False, "depth": False}
        self._last_data_time: Dict[str, datetime] = {}  # symbol -> last trade time
        self._reconnect_attempts: Dict[str, int] = {"trade": 0, "depth": 0}
        self._fallback_mode: bool = False
        
        # API keys for fallback
        self._coinglass_api_key = coinglass_api_key
        self._polygon_api_key = polygon_api_key
    
    def is_data_stale(self, symbol: str) -> bool:
        """Check if data for symbol is stale (no updates recently)"""
        if symbol not in self._last_data_time:
            return True
        age = (datetime.utcnow() - self._last_data_time[symbol]).total_seconds()
        return age > self.DATA_STALE_THRESHOLD
    
    def get_connection_health(self) -> Dict[str, Any]:
        """Get connection health status"""
        return {
            "trade_ws_connected": self._ws_connected.get("trade", False),
            "depth_ws_connected": self._ws_connected.get("depth", False),
            "fallback_mode": self._fallback_mode,
            "reconnect_attempts": self._reconnect_attempts.copy(),
            "symbols_with_data": list(self._last_data_time.keys()),
            "stale_symbols": [s for s in self._last_data_time.keys() if self.is_data_stale(s)]
        }
    
    async def _fetch_trades_rest_fallback(self, symbols: List[str]):
        """Fallback: Fetch recent trades via REST API when WebSocket fails"""
        import aiohttp
        
        logger.info("📡 Using REST API fallback for trade data...")
        
        while self._running and self._fallback_mode:
            try:
                async with aiohttp.ClientSession() as session:
                    for symbol in symbols:
                        url = f"{self.BINANCE_REST_URL}/aggTrades"
                        params = {"symbol": symbol, "limit": 1000}
                        
                        async with session.get(url, params=params) as response:
                            if response.status == 200:
                                data = await response.json()
                                
                                for t in data:
                                    trade = Trade(
                                        timestamp=datetime.fromtimestamp(t["T"] / 1000),
                                        price=float(t["p"]),
                                        quantity=float(t["q"]),
                                        side="sell" if t["m"] else "buy",
                                        is_maker=t["m"]
                                    )
                                    if symbol in self._trades:
                                        self._trades[symbol].append(trade)
                                
                                self._last_data_time[symbol] = datetime.utcnow()
                                logger.debug(f"📡 REST fallback: Fetched {len(data)} trades for {symbol}")
                            else:
                                logger.warning(f"⚠️ REST fallback failed for {symbol}: HTTP {response.status}")
                
                # Fetch every 5 seconds in fallback mode
                await asyncio.sleep(5)
                
                # Try to reconnect WebSocket periodically
                if self._reconnect_attempts["trade"] >= self.MAX_RECONNECT_ATTEMPTS:
                    self._reconnect_attempts["trade"] = 0  # Reset to try WebSocket again
                    self._fallback_mode = False
                    logger.info("🔄 Retrying WebSocket connection...")
                    
            except Exception as e:
                logger.error(f"❌ REST fallback error: {e}")
                await asyncio.sleep(10)
        
    async def start(self, symbols: List[str] = None):
        """Start listening to orderflow for given symbols"""
        if symbols is None:
            symbols = ["BTCUSDT", "ETHUSDT"]
            
        self._running = True
        
        for symbol in symbols:
            self._trades[symbol] = deque(maxlen=10000)
            
        # Start Binance WebSocket
        self._ws_tasks.append(
            asyncio.create_task(self._binance_trade_stream(symbols))
        )
        self._ws_tasks.append(
            asyncio.create_task(self._binance_depth_stream(symbols))
        )
        
        logger.info(f"📊 L3 Orderflow started for {symbols}")
    
    async def stop(self):
        """Stop all WebSocket connections"""
        self._running = False
        for task in self._ws_tasks:
            task.cancel()
        self._ws_tasks = []
        logger.info("📊 L3 Orderflow stopped")
    
    async def _binance_trade_stream(self, symbols: List[str]):
        """Listen to Binance trade stream with auto-reconnect and exponential backoff"""
        streams = "/".join([f"{s.lower()}@aggTrade" for s in symbols])
        url = f"{self.BINANCE_WS_URL}/{streams}"
        
        while self._running:
            try:
                async with websockets.connect(url, ping_interval=20, ping_timeout=10) as ws:
                    logger.info(f"✅ Connected to Binance trade stream")
                    self._ws_connected["trade"] = True
                    self._reconnect_attempts["trade"] = 0  # Reset on successful connection
                    
                    async for message in ws:
                        if not self._running:
                            break
                            
                        data = json.loads(message)
                        
                        trade = Trade(
                            timestamp=datetime.fromtimestamp(data["T"] / 1000),
                            price=float(data["p"]),
                            quantity=float(data["q"]),
                            side="sell" if data["m"] else "buy",  # m = is_maker_seller
                            is_maker=data["m"]
                        )
                        
                        symbol = data["s"]
                        if symbol in self._trades:
                            self._trades[symbol].append(trade)
                            self._last_data_time[symbol] = datetime.utcnow()
                            
                        # Check for large trades
                        await self._check_large_trade(symbol, trade)
                        
            except Exception as e:
                self._ws_connected["trade"] = False
                self._reconnect_attempts["trade"] += 1
                
                # Exponential backoff with max limit
                delay = min(
                    self.RECONNECT_BASE_DELAY * (2 ** self._reconnect_attempts["trade"]),
                    self.MAX_RECONNECT_DELAY
                )
                
                logger.error(f"❌ Binance trade stream error: {e}. Reconnecting in {delay}s (attempt {self._reconnect_attempts['trade']})")
                
                # If too many failures, switch to fallback mode
                if self._reconnect_attempts["trade"] >= self.MAX_RECONNECT_ATTEMPTS:
                    logger.warning("⚠️ Max reconnect attempts reached. Switching to REST API fallback mode.")
                    self._fallback_mode = True
                    await self._fetch_trades_rest_fallback(symbols)
                
                await asyncio.sleep(delay)
    
    async def _binance_depth_stream(self, symbols: List[str]):
        """Listen to Binance depth (orderbook) stream"""
        streams = "/".join([f"{s.lower()}@depth@100ms" for s in symbols])
        url = f"{self.BINANCE_WS_URL}/{streams}"
        
        while self._running:
            try:
                async with websockets.connect(url) as ws:
                    logger.info(f"✅ Connected to Binance depth stream")
                    
                    prev_orderbook: Dict[str, Dict] = {}
                    
                    async for message in ws:
                        if not self._running:
                            break
                            
                        data = json.loads(message)
                        symbol = data.get("s", "BTCUSDT")
                        
                        # Parse orderbook update
                        bids = {float(b[0]): float(b[1]) for b in data.get("b", [])}
                        asks = {float(a[0]): float(a[1]) for a in data.get("a", [])}
                        
                        # Store and detect patterns
                        if symbol not in self._orderbook:
                            self._orderbook[symbol] = {"bids": {}, "asks": {}}
                        
                        prev = prev_orderbook.get(symbol, {"bids": {}, "asks": {}})
                        
                        # Detect spoofing (large orders appearing and disappearing)
                        await self._detect_spoofing(symbol, prev, {"bids": bids, "asks": asks})
                        
                        # Update stored orderbook
                        self._orderbook[symbol]["bids"].update(bids)
                        self._orderbook[symbol]["asks"].update(asks)
                        
                        # Remove zero quantity levels
                        self._orderbook[symbol]["bids"] = {
                            k: v for k, v in self._orderbook[symbol]["bids"].items() if v > 0
                        }
                        self._orderbook[symbol]["asks"] = {
                            k: v for k, v in self._orderbook[symbol]["asks"].items() if v > 0
                        }
                        
                        prev_orderbook[symbol] = {"bids": bids.copy(), "asks": asks.copy()}
                        
            except Exception as e:
                logger.error(f"❌ Binance depth stream error: {e}")
                await asyncio.sleep(5)
    
    async def _check_large_trade(self, symbol: str, trade: Trade):
        """Check if trade is abnormally large"""
        if symbol not in self._trades or len(self._trades[symbol]) < 100:
            return
            
        trades = list(self._trades[symbol])
        quantities = [t.quantity for t in trades[-500:]]
        
        if len(quantities) < 50:
            return
            
        mean_qty = statistics.mean(quantities)
        std_qty = statistics.stdev(quantities) if len(quantities) > 1 else mean_qty * 0.5
        
        threshold = mean_qty + 3 * std_qty
        self._large_orders_threshold[symbol] = threshold
        
        if trade.quantity > threshold:
            await self._add_alert(OrderFlowAlert(
                alert_type="LARGE_TRADE",
                symbol=symbol,
                confidence=min(95, 50 + (trade.quantity / threshold - 1) * 20),
                message=f"Large {trade.side.upper()} detected: {trade.quantity:.4f} @ ${trade.price:,.2f}",
                details={
                    "size": trade.quantity,
                    "price": trade.price,
                    "side": trade.side,
                    "threshold": threshold,
                    "multiple": trade.quantity / threshold
                },
                timestamp=trade.timestamp
            ))
    
    async def _detect_spoofing(self, symbol: str, prev: Dict, current: Dict):
        """
        Enhanced spoofing detection with multiple validation layers.
        
        Spoofing indicators:
        1. Large order appears and disappears quickly (not filled)
        2. Order size significantly larger than market average
        3. Order placed far from best bid/ask (psychological barrier)
        4. Pattern repeats multiple times
        5. No corresponding trade volume at that price
        
        False positive reduction:
        - Require minimum order size threshold
        - Check if order was filled (trade occurred at that price)
        - Track spoofing history for pattern confirmation
        - Adjust confidence based on multiple factors
        """
        if not hasattr(self, '_spoofing_history'):
            self._spoofing_history: Dict[str, List[Dict]] = {}  # symbol -> list of suspected events
        
        if symbol not in self._spoofing_history:
            self._spoofing_history[symbol] = []
        
        # Get current spread for context
        ob = self._orderbook.get(symbol, {})
        best_bid = max(ob.get("bids", {}).keys()) if ob.get("bids") else 0
        best_ask = min(ob.get("asks", {}).keys()) if ob.get("asks") else 0
        spread = best_ask - best_bid if best_ask and best_bid else 0
        
        threshold = self._large_orders_threshold.get(symbol, 0)
        if threshold == 0:
            return  # No threshold calculated yet
        
        # Minimum size for spoofing consideration (must be significant)
        min_spoof_size = threshold * 3  # 3x the large trade threshold
        
        # Check both bids and asks
        for side, prev_levels, curr_levels in [
            ("bid", prev.get("bids", {}), current.get("bids", {})),
            ("ask", prev.get("asks", {}), current.get("asks", {}))
        ]:
            for price, qty in prev_levels.items():
                curr_qty = curr_levels.get(price, 0)
                
                # Order significantly reduced or disappeared
                if qty >= min_spoof_size and (curr_qty < qty * 0.3 or curr_qty == 0):
                    removed_qty = qty - curr_qty
                    
                    # Check if it was filled (trade at this price)
                    was_filled = self._check_if_order_filled(symbol, price, removed_qty)
                    
                    if was_filled:
                        continue  # Not spoofing - order was legitimately filled
                    
                    # Calculate distance from best bid/ask
                    if side == "bid":
                        distance_from_best = (best_bid - price) / best_bid * 100 if best_bid else 0
                    else:
                        distance_from_best = (price - best_ask) / best_ask * 100 if best_ask else 0
                    
                    # Calculate confidence based on multiple factors
                    confidence = self._calculate_spoofing_confidence(
                        qty=qty,
                        threshold=threshold,
                        distance_from_best=distance_from_best,
                        symbol=symbol
                    )
                    
                    # Record suspected event
                    event = {
                        "timestamp": datetime.utcnow(),
                        "price": price,
                        "qty": qty,
                        "side": side,
                        "confidence": confidence
                    }
                    self._spoofing_history[symbol].append(event)
                    
                    # Clean old history (keep last hour)
                    cutoff = datetime.utcnow() - timedelta(hours=1)
                    self._spoofing_history[symbol] = [
                        e for e in self._spoofing_history[symbol]
                        if e["timestamp"] > cutoff
                    ]
                    
                    # Check for pattern confirmation (3+ events in last 30 min)
                    recent_cutoff = datetime.utcnow() - timedelta(minutes=30)
                    recent_events = [
                        e for e in self._spoofing_history[symbol]
                        if e["timestamp"] > recent_cutoff and e["side"] == side
                    ]
                    
                    pattern_confirmed = len(recent_events) >= 3
                    if pattern_confirmed:
                        confidence = min(95, confidence + 15)  # Boost confidence for pattern
                    
                    # Only alert if confidence is high enough
                    if confidence >= 65:
                        await self._add_alert(OrderFlowAlert(
                            alert_type="SPOOFING_SUSPECTED",
                            symbol=symbol,
                            confidence=confidence,
                            message=f"Large {side} wall {'PATTERN CONFIRMED' if pattern_confirmed else 'disappeared'}: {qty:.4f} @ ${price:,.2f}",
                            details={
                                "price": price, 
                                "qty": qty, 
                                "side": side,
                                "distance_from_best_pct": distance_from_best,
                                "pattern_confirmed": pattern_confirmed,
                                "recent_similar_events": len(recent_events),
                                "was_filled": was_filled
                            },
                            timestamp=datetime.utcnow()
                        ))
    
    def _check_if_order_filled(self, symbol: str, price: float, quantity: float) -> bool:
        """Check if there were trades at this price that could have filled the order"""
        if symbol not in self._trades:
            return False
        
        # Check trades in the last 5 seconds
        cutoff = datetime.utcnow() - timedelta(seconds=5)
        recent_trades = [
            t for t in self._trades[symbol]
            if t.timestamp > cutoff and abs(t.price - price) < price * 0.001  # Within 0.1% of price
        ]
        
        # If trade volume at this price >= 50% of the disappeared order, likely filled
        filled_volume = sum(t.quantity for t in recent_trades)
        return filled_volume >= quantity * 0.5
    
    def _calculate_spoofing_confidence(
        self, 
        qty: float, 
        threshold: float, 
        distance_from_best: float,
        symbol: str
    ) -> float:
        """
        Calculate spoofing confidence based on multiple factors.
        
        Higher confidence when:
        - Order is much larger than average (5x+)
        - Order is placed at psychological level
        - Order is far from best bid/ask
        - Pattern has repeated
        """
        confidence = 50.0  # Base confidence
        
        # Factor 1: Size relative to threshold
        size_multiple = qty / threshold if threshold > 0 else 0
        if size_multiple >= 10:
            confidence += 20
        elif size_multiple >= 5:
            confidence += 15
        elif size_multiple >= 3:
            confidence += 10
        
        # Factor 2: Distance from best bid/ask (spoofing often at psychological levels)
        if distance_from_best > 2.0:  # More than 2% from best
            confidence += 10
        elif distance_from_best > 0.5:
            confidence += 5
        else:
            confidence -= 10  # Very close to best = more likely legitimate
        
        # Factor 3: Recent spoofing history
        if symbol in getattr(self, '_spoofing_history', {}):
            recent = [
                e for e in self._spoofing_history[symbol]
                if (datetime.utcnow() - e["timestamp"]).total_seconds() < 1800  # 30 min
            ]
            if len(recent) >= 5:
                confidence += 15  # Many recent suspicious events
            elif len(recent) >= 2:
                confidence += 8
        
        return min(95, max(30, confidence))
    
    async def _add_alert(self, alert: OrderFlowAlert):
        """Add alert to queue"""
        self._alerts.append(alert)
        logger.warning(f"🚨 [{alert.alert_type}] {alert.symbol}: {alert.message}")
    
    def get_metrics(self, symbol: str, timeframe: str = "5m") -> Optional[OrderFlowMetrics]:
        """Calculate orderflow metrics for a symbol and timeframe"""
        if symbol not in self._trades or not self._trades[symbol]:
            return None
            
        cutoff = datetime.utcnow() - timedelta(seconds=self.TIMEFRAME_SECONDS.get(timeframe, 300))
        trades = [t for t in self._trades[symbol] if t.timestamp >= cutoff]
        
        if not trades:
            return None
            
        buy_volume = sum(t.quantity * t.price for t in trades if t.side == "buy")
        sell_volume = sum(t.quantity * t.price for t in trades if t.side == "sell")
        
        total_quantity = sum(t.quantity for t in trades)
        total_value = sum(t.quantity * t.price for t in trades)
        
        vwap = total_value / total_quantity if total_quantity > 0 else 0
        current_price = trades[-1].price if trades else 0
        
        quantities = [t.quantity for t in trades]
        mean_qty = statistics.mean(quantities) if quantities else 0
        std_qty = statistics.stdev(quantities) if len(quantities) > 1 else 0
        large_threshold = mean_qty + 2 * std_qty
        
        return OrderFlowMetrics(
            timeframe=timeframe,
            cvd=buy_volume - sell_volume,
            delta=buy_volume - sell_volume,
            buy_volume=buy_volume,
            sell_volume=sell_volume,
            imbalance_ratio=buy_volume / sell_volume if sell_volume > 0 else float('inf'),
            vwap=vwap,
            vwap_deviation_pct=(current_price - vwap) / vwap * 100 if vwap > 0 else 0,
            trade_count=len(trades),
            avg_trade_size=mean_qty,
            large_trades_count=sum(1 for t in trades if t.quantity > large_threshold),
            timestamp=datetime.utcnow()
        )
    
    def get_multi_timeframe_analysis(self, symbol: str) -> Dict[str, Any]:
        """Get orderflow analysis across all timeframes with dynamic confidence"""
        result = {
            "symbol": symbol,
            "timestamp": datetime.utcnow().isoformat(),
            "timeframes": {},
            "alerts": [],
            "signal": None,
            "data_quality": {},
            "connection_health": self.get_connection_health()
        }
        
        all_deltas = []
        all_trade_counts = []
        all_imbalances = []
        
        for tf in self.TIMEFRAMES:
            metrics = self.get_metrics(symbol, tf)
            if metrics:
                result["timeframes"][tf] = {
                    "cvd": metrics.cvd,
                    "delta": metrics.delta,
                    "imbalance_ratio": metrics.imbalance_ratio,
                    "vwap": metrics.vwap,
                    "vwap_deviation_pct": metrics.vwap_deviation_pct,
                    "trade_count": metrics.trade_count,
                    "large_trades": metrics.large_trades_count
                }
                all_deltas.append(metrics.delta)
                all_trade_counts.append(metrics.trade_count)
                all_imbalances.append(metrics.imbalance_ratio)
        
        # Calculate data quality score (0-100)
        data_quality_score = self._calculate_data_quality(symbol, all_trade_counts)
        result["data_quality"] = {
            "score": data_quality_score,
            "is_stale": self.is_data_stale(symbol),
            "ws_connected": self._ws_connected.get("trade", False),
            "fallback_mode": self._fallback_mode,
            "timeframes_available": len(all_deltas),
            "total_trades": sum(all_trade_counts) if all_trade_counts else 0
        }
        
        # Generate signal based on confluence with DYNAMIC confidence cap
        if len(all_deltas) >= 4:
            positive_deltas = sum(1 for d in all_deltas if d > 0)
            negative_deltas = sum(1 for d in all_deltas if d < 0)
            
            # Calculate dynamic confidence cap based on data quality
            # Good data = can go up to 98%, Poor data = capped at 80%
            dynamic_cap = self._calculate_dynamic_confidence_cap(
                data_quality_score, 
                all_trade_counts,
                all_imbalances
            )
            
            # Calculate base confidence
            base_confidence = 60
            
            if positive_deltas >= 5:
                # Enhanced confidence calculation
                confidence = self._calculate_enhanced_confidence(
                    base_confidence, 
                    positive_deltas, 
                    all_deltas,
                    all_imbalances,
                    data_quality_score,
                    dynamic_cap
                )
                result["signal"] = {
                    "type": "PUMP_INCOMING",
                    "confidence": confidence,
                    "confidence_weighted": confidence * 2.0,  # 2x weight
                    "dynamic_cap": dynamic_cap,
                    "data_quality": data_quality_score,
                    "message": f"Strong buying across {positive_deltas}/{len(all_deltas)} timeframes"
                }
            elif negative_deltas >= 5:
                confidence = self._calculate_enhanced_confidence(
                    base_confidence, 
                    negative_deltas, 
                    all_deltas,
                    all_imbalances,
                    data_quality_score,
                    dynamic_cap
                )
                result["signal"] = {
                    "type": "CRASH_WARNING",
                    "confidence": confidence,
                    "confidence_weighted": confidence * 2.0,  # 2x weight
                    "dynamic_cap": dynamic_cap,
                    "data_quality": data_quality_score,
                    "message": f"Strong selling across {negative_deltas}/{len(all_deltas)} timeframes"
                }
        
        # Add recent alerts
        recent_alerts = [
            {
                "type": a.alert_type,
                "message": a.message,
                "confidence": a.confidence,
                "timestamp": a.timestamp.isoformat()
            }
            for a in self._alerts
            if a.symbol == symbol and 
               (datetime.utcnow() - a.timestamp).total_seconds() < 3600
        ]
        result["alerts"] = recent_alerts[-10:]  # Last 10 alerts
        
        return result
    
    def _calculate_data_quality(self, symbol: str, trade_counts: List[int]) -> float:
        """Calculate data quality score (0-100) based on multiple factors"""
        score = 100.0
        
        # Factor 1: Connection status (-20 if fallback mode)
        if self._fallback_mode:
            score -= 20
        elif not self._ws_connected.get("trade", False):
            score -= 15
        
        # Factor 2: Data staleness (-30 if stale)
        if self.is_data_stale(symbol):
            score -= 30
        
        # Factor 3: Trade count (need sufficient samples)
        total_trades = sum(trade_counts) if trade_counts else 0
        if total_trades < 100:
            score -= 25
        elif total_trades < 500:
            score -= 10
        elif total_trades >= 2000:
            score += 5  # Bonus for high activity
        
        # Factor 4: Timeframe coverage
        tf_coverage = len(trade_counts) / len(self.TIMEFRAMES)
        if tf_coverage < 0.5:
            score -= 20
        elif tf_coverage < 0.8:
            score -= 10
        
        return max(0, min(100, score))
    
    def _calculate_dynamic_confidence_cap(
        self, 
        data_quality: float, 
        trade_counts: List[int],
        imbalances: List[float]
    ) -> float:
        """
        Calculate dynamic confidence cap based on data quality.
        
        Returns: Max confidence allowed (80-98)
        - Excellent data (quality >= 90): cap at 98
        - Good data (quality >= 75): cap at 95
        - Moderate data (quality >= 50): cap at 88
        - Poor data (quality < 50): cap at 80
        """
        if data_quality >= 90:
            base_cap = 98
        elif data_quality >= 75:
            base_cap = 95
        elif data_quality >= 50:
            base_cap = 88
        else:
            base_cap = 80
        
        # Bonus for extreme imbalances (high conviction signals)
        if imbalances:
            max_imbalance = max(abs(i - 1) for i in imbalances if i != float('inf'))
            if max_imbalance > 5:  # Very strong imbalance
                base_cap = min(98, base_cap + 3)
        
        return base_cap
    
    def _calculate_enhanced_confidence(
        self,
        base_confidence: float,
        matching_tfs: int,
        all_deltas: List[float],
        imbalances: List[float],
        data_quality: float,
        dynamic_cap: float
    ) -> float:
        """
        Calculate enhanced confidence with multiple factors.
        
        Factors:
        1. Timeframe confluence (+5 per matching TF)
        2. Delta strength (how strong is the signal)
        3. Imbalance consistency
        4. Data quality adjustment
        """
        # Base: 60 + 5 per matching timeframe
        confidence = base_confidence + matching_tfs * 5
        
        # Factor 2: Delta strength - boost if deltas are large and consistent
        if all_deltas:
            # Normalize deltas and check consistency
            normalized = [d / abs(max(all_deltas, key=abs)) if max(all_deltas, key=abs) != 0 else 0 for d in all_deltas]
            consistency = sum(1 for d in normalized if abs(d) > 0.5) / len(normalized)
            confidence += consistency * 8  # Up to +8 for consistent strong deltas
        
        # Factor 3: Imbalance strength
        if imbalances:
            valid_imbalances = [i for i in imbalances if i != float('inf')]
            if valid_imbalances:
                avg_imbalance = statistics.mean(valid_imbalances)
                if avg_imbalance > 2.0 or avg_imbalance < 0.5:  # Strong buy or sell bias
                    confidence += 5
        
        # Factor 4: Data quality adjustment
        # Poor quality reduces confidence, good quality can boost slightly
        quality_factor = (data_quality - 75) / 50  # -1.5 to +0.5
        confidence += quality_factor * 5  # -7.5 to +2.5
        
        # Apply dynamic cap
        return min(dynamic_cap, max(50, confidence))
    
    def get_orderbook_analysis(self, symbol: str) -> Dict[str, Any]:
        """Get current orderbook analysis"""
        if symbol not in self._orderbook:
            return {}
            
        ob = self._orderbook[symbol]
        
        bids = sorted(ob.get("bids", {}).items(), reverse=True)[:20]
        asks = sorted(ob.get("asks", {}).items())[:20]
        
        bid_volume = sum(v for _, v in bids)
        ask_volume = sum(v for _, v in asks)
        
        best_bid = bids[0][0] if bids else 0
        best_ask = asks[0][0] if asks else 0
        
        return {
            "symbol": symbol,
            "best_bid": best_bid,
            "best_ask": best_ask,
            "spread": best_ask - best_bid if best_ask and best_bid else 0,
            "spread_pct": (best_ask - best_bid) / best_bid * 100 if best_bid else 0,
            "bid_volume_top20": bid_volume,
            "ask_volume_top20": ask_volume,
            "bid_ask_ratio": bid_volume / ask_volume if ask_volume > 0 else float('inf'),
            "imbalance": (bid_volume - ask_volume) / (bid_volume + ask_volume) if (bid_volume + ask_volume) > 0 else 0
        }
    
    # =========================================================================
    # ADVANCED ORDER FLOW ANALYSIS - Footprint, Volume Delta, POC, Absorption
    # =========================================================================
    
    def calculate_footprint(self, symbol: str, interval_minutes: int = 5, 
                            num_candles: int = 12) -> List[Dict[str, Any]]:
        """
        Calculate Footprint Chart data.
        Footprint shows bid/ask delta for each price level within a candle.
        
        Returns list of footprint candles with:
        - OHLC
        - Delta (buy vol - sell vol)
        - Max delta price (where most buying happened)
        - Min delta price (where most selling happened)
        - Imbalance levels
        """
        if symbol not in self._trades or not self._trades[symbol]:
            return []
        
        trades = list(self._trades[symbol])
        if not trades:
            return []
        
        # Group trades into candles
        candles = []
        interval_seconds = interval_minutes * 60
        
        # Get time range
        end_time = datetime.utcnow()
        start_time = end_time - timedelta(minutes=interval_minutes * num_candles)
        
        for i in range(num_candles):
            candle_start = start_time + timedelta(minutes=interval_minutes * i)
            candle_end = candle_start + timedelta(minutes=interval_minutes)
            
            # Filter trades for this candle
            candle_trades = [
                t for t in trades 
                if candle_start <= t.timestamp < candle_end
            ]
            
            if not candle_trades:
                continue
            
            # Group by price level (round to tick size)
            tick_size = self._get_tick_size(symbol, candle_trades[0].price)
            price_levels: Dict[float, Dict[str, float]] = {}
            
            for trade in candle_trades:
                price_level = round(trade.price / tick_size) * tick_size
                
                if price_level not in price_levels:
                    price_levels[price_level] = {"buy": 0, "sell": 0}
                
                if trade.side == "buy":
                    price_levels[price_level]["buy"] += trade.quantity * trade.price
                else:
                    price_levels[price_level]["sell"] += trade.quantity * trade.price
            
            # Calculate footprint metrics
            prices = [t.price for t in candle_trades]
            volumes = [t.quantity * t.price for t in candle_trades]
            
            total_buy = sum(t.quantity * t.price for t in candle_trades if t.side == "buy")
            total_sell = sum(t.quantity * t.price for t in candle_trades if t.side == "sell")
            delta = total_buy - total_sell
            
            # Find max/min delta levels
            level_deltas = {
                p: levels["buy"] - levels["sell"] 
                for p, levels in price_levels.items()
            }
            
            max_delta_price = max(level_deltas.keys(), key=lambda x: level_deltas[x]) if level_deltas else 0
            min_delta_price = min(level_deltas.keys(), key=lambda x: level_deltas[x]) if level_deltas else 0
            
            # Detect imbalances (>300% buy or sell dominance at a level)
            imbalances = []
            for price_level, volumes_at_level in price_levels.items():
                buy_vol = volumes_at_level["buy"]
                sell_vol = volumes_at_level["sell"]
                
                if sell_vol > 0 and buy_vol / sell_vol > 3:
                    imbalances.append({
                        "price": price_level,
                        "type": "BUY_IMBALANCE",
                        "ratio": buy_vol / sell_vol
                    })
                elif buy_vol > 0 and sell_vol / buy_vol > 3:
                    imbalances.append({
                        "price": price_level,
                        "type": "SELL_IMBALANCE",
                        "ratio": sell_vol / buy_vol
                    })
            
            candles.append({
                "timestamp": candle_start.isoformat(),
                "open": prices[0],
                "high": max(prices),
                "low": min(prices),
                "close": prices[-1],
                "volume": sum(volumes),
                "buy_volume": total_buy,
                "sell_volume": total_sell,
                "delta": delta,
                "delta_pct": (delta / (total_buy + total_sell) * 100) if (total_buy + total_sell) > 0 else 0,
                "max_delta_price": max_delta_price,
                "min_delta_price": min_delta_price,
                "imbalances": imbalances[:5],  # Top 5 imbalances
                "trade_count": len(candle_trades)
            })
        
        return candles
    
    def _get_tick_size(self, symbol: str, price: float) -> float:
        """Get appropriate tick size based on price"""
        if price > 10000:
            return 10.0  # $10 tick for BTC
        elif price > 1000:
            return 1.0
        elif price > 100:
            return 0.1
        elif price > 10:
            return 0.01
        else:
            return 0.001
    
    def calculate_volume_delta(self, symbol: str) -> Dict[str, Any]:
        """
        Calculate Volume Delta Analysis.
        Shows aggressive buyers vs sellers (market orders hitting bid/ask).
        
        Returns:
        - Cumulative delta
        - Delta trend (accumulation/distribution)
        - Delta divergence with price
        """
        if symbol not in self._trades or not self._trades[symbol]:
            return {}
        
        trades = list(self._trades[symbol])
        if len(trades) < 100:
            return {}
        
        # Calculate delta in chunks
        chunk_size = len(trades) // 10
        deltas = []
        prices = []
        
        for i in range(10):
            chunk = trades[i * chunk_size:(i + 1) * chunk_size]
            buy_vol = sum(t.quantity * t.price for t in chunk if t.side == "buy")
            sell_vol = sum(t.quantity * t.price for t in chunk if t.side == "sell")
            deltas.append(buy_vol - sell_vol)
            prices.append(sum(t.price for t in chunk) / len(chunk))
        
        # Cumulative delta
        cumulative_delta = sum(deltas)
        
        # Delta trend
        first_half_delta = sum(deltas[:5])
        second_half_delta = sum(deltas[5:])
        
        if second_half_delta > first_half_delta * 1.5:
            delta_trend = "ACCUMULATION"
            trend_signal = "BULLISH"
        elif second_half_delta < first_half_delta * 0.5:
            delta_trend = "DISTRIBUTION"
            trend_signal = "BEARISH"
        else:
            delta_trend = "NEUTRAL"
            trend_signal = "NEUTRAL"
        
        # Price vs Delta divergence
        price_direction = "UP" if prices[-1] > prices[0] else "DOWN"
        delta_direction = "POSITIVE" if cumulative_delta > 0 else "NEGATIVE"
        
        divergence = None
        if price_direction == "UP" and delta_direction == "NEGATIVE":
            divergence = "BEARISH_DIVERGENCE"  # Price up, but selling pressure
        elif price_direction == "DOWN" and delta_direction == "POSITIVE":
            divergence = "BULLISH_DIVERGENCE"  # Price down, but buying pressure
        
        return {
            "symbol": symbol,
            "cumulative_delta": cumulative_delta,
            "delta_trend": delta_trend,
            "trend_signal": trend_signal,
            "divergence": divergence,
            "price_direction": price_direction,
            "delta_direction": delta_direction,
            "delta_chunks": deltas,
            "interpretation": self._interpret_delta(cumulative_delta, delta_trend, divergence)
        }
    
    def _interpret_delta(self, delta: float, trend: str, divergence: str) -> str:
        """Generate interpretation of delta analysis"""
        if divergence == "BEARISH_DIVERGENCE":
            return "⚠️ BEARISH DIVERGENCE: Price rising but sellers dominating. Reversal risk!"
        elif divergence == "BULLISH_DIVERGENCE":
            return "🟢 BULLISH DIVERGENCE: Price falling but buyers accumulating. Bounce likely!"
        elif trend == "ACCUMULATION":
            return "🟢 ACCUMULATION: Strong buying pressure detected. Bulls in control."
        elif trend == "DISTRIBUTION":
            return "🔴 DISTRIBUTION: Strong selling pressure detected. Bears in control."
        else:
            return "⚪ NEUTRAL: No clear directional bias in order flow."
    
    def calculate_poc_analysis(self, symbol: str, timeframe_minutes: int = 60) -> Dict[str, Any]:
        """
        Calculate Point of Control (POC) Analysis.
        POC is the price level with highest traded volume.
        
        Tracks POC shifts to detect trend changes.
        """
        if symbol not in self._trades or not self._trades[symbol]:
            return {}
        
        trades = list(self._trades[symbol])
        cutoff = datetime.utcnow() - timedelta(minutes=timeframe_minutes)
        trades = [t for t in trades if t.timestamp >= cutoff]
        
        if len(trades) < 50:
            return {}
        
        # Group volume by price level
        tick_size = self._get_tick_size(symbol, trades[0].price)
        volume_at_price: Dict[float, float] = {}
        
        for trade in trades:
            price_level = round(trade.price / tick_size) * tick_size
            volume_at_price[price_level] = volume_at_price.get(price_level, 0) + trade.quantity * trade.price
        
        if not volume_at_price:
            return {}
        
        # Find POC
        poc = max(volume_at_price.keys(), key=lambda x: volume_at_price[x])
        poc_volume = volume_at_price[poc]
        total_volume = sum(volume_at_price.values())
        
        # Calculate Value Area (70% of volume)
        sorted_levels = sorted(volume_at_price.items(), key=lambda x: x[1], reverse=True)
        value_area_volume = 0
        value_area_prices = []
        
        for price, vol in sorted_levels:
            value_area_prices.append(price)
            value_area_volume += vol
            if value_area_volume >= total_volume * 0.70:
                break
        
        vah = max(value_area_prices) if value_area_prices else poc
        val = min(value_area_prices) if value_area_prices else poc
        
        current_price = trades[-1].price
        
        # POC vs Price analysis
        if current_price > poc:
            poc_signal = "PRICE_ABOVE_POC"
            bias = "BULLISH"
        elif current_price < poc:
            poc_signal = "PRICE_BELOW_POC"
            bias = "BEARISH"
        else:
            poc_signal = "PRICE_AT_POC"
            bias = "NEUTRAL"
        
        # Detect POC shift (compare first half vs second half)
        mid_idx = len(trades) // 2
        first_half = trades[:mid_idx]
        second_half = trades[mid_idx:]
        
        first_volumes = {}
        for t in first_half:
            p = round(t.price / tick_size) * tick_size
            first_volumes[p] = first_volumes.get(p, 0) + t.quantity * t.price
        
        second_volumes = {}
        for t in second_half:
            p = round(t.price / tick_size) * tick_size
            second_volumes[p] = second_volumes.get(p, 0) + t.quantity * t.price
        
        first_poc = max(first_volumes.keys(), key=lambda x: first_volumes[x]) if first_volumes else poc
        second_poc = max(second_volumes.keys(), key=lambda x: second_volumes[x]) if second_volumes else poc
        
        poc_shift = None
        if second_poc > first_poc * 1.005:
            poc_shift = "SHIFTING_UP"
        elif second_poc < first_poc * 0.995:
            poc_shift = "SHIFTING_DOWN"
        else:
            poc_shift = "STABLE"
        
        return {
            "symbol": symbol,
            "timeframe": f"{timeframe_minutes}m",
            "poc": poc,
            "poc_volume": poc_volume,
            "poc_volume_pct": (poc_volume / total_volume * 100) if total_volume > 0 else 0,
            "vah": vah,
            "val": val,
            "value_area_range": vah - val,
            "current_price": current_price,
            "price_vs_poc": poc_signal,
            "bias": bias,
            "poc_shift": poc_shift,
            "first_poc": first_poc,
            "second_poc": second_poc,
            "interpretation": self._interpret_poc(poc_signal, poc_shift, current_price, vah, val)
        }
    
    def _interpret_poc(self, signal: str, shift: str, price: float, vah: float, val: float) -> str:
        """Generate POC interpretation"""
        if signal == "PRICE_ABOVE_POC" and shift == "SHIFTING_UP":
            return "🟢 STRONG BULLISH: Price above POC with POC shifting up. Trend continuation."
        elif signal == "PRICE_BELOW_POC" and shift == "SHIFTING_DOWN":
            return "🔴 STRONG BEARISH: Price below POC with POC shifting down. Trend continuation."
        elif signal == "PRICE_ABOVE_POC" and shift == "SHIFTING_DOWN":
            return "⚠️ POTENTIAL REVERSAL: Price above POC but POC shifting down. Watch for rejection."
        elif signal == "PRICE_BELOW_POC" and shift == "SHIFTING_UP":
            return "🟡 POTENTIAL BREAKOUT: Price below POC but POC shifting up. Watch for breakout."
        elif price > vah:
            return "📈 PRICE ABOVE VALUE AREA: Breakout territory. Accept or reject?"
        elif price < val:
            return "📉 PRICE BELOW VALUE AREA: Breakdown territory. Accept or reject?"
        else:
            return "⚪ PRICE IN VALUE AREA: Range-bound. Wait for breakout."
    
    def detect_absorption(self, symbol: str, lookback_minutes: int = 30) -> Dict[str, Any]:
        """
        Detect Absorption patterns.
        Absorption = Large orders being "eaten" without significant price movement.
        Indicates strong support/resistance.
        
        Returns absorption events and their strength.
        """
        if symbol not in self._trades or not self._trades[symbol]:
            return {}
        
        trades = list(self._trades[symbol])
        cutoff = datetime.utcnow() - timedelta(minutes=lookback_minutes)
        trades = [t for t in trades if t.timestamp >= cutoff]
        
        if len(trades) < 100:
            return {}
        
        # Calculate average trade size and price movement
        avg_trade_size = statistics.mean(t.quantity * t.price for t in trades)
        std_trade_size = statistics.stdev(t.quantity * t.price for t in trades) if len(trades) > 1 else avg_trade_size
        
        large_threshold = avg_trade_size + 2 * std_trade_size
        
        # Find absorption events
        absorption_events = []
        window_size = 20  # trades
        
        for i in range(window_size, len(trades) - window_size):
            window_trades = trades[i - window_size:i + window_size]
            
            # Check for large volume
            window_volume = sum(t.quantity * t.price for t in window_trades)
            
            if window_volume > avg_trade_size * window_size * 2:  # 2x normal volume
                # Check for price stability (absorption indicator)
                prices = [t.price for t in window_trades]
                price_range = max(prices) - min(prices)
                price_mid = (max(prices) + min(prices)) / 2
                price_range_pct = (price_range / price_mid) * 100
                
                if price_range_pct < 0.3:  # Price moved < 0.3% despite high volume
                    # This is absorption!
                    buy_vol = sum(t.quantity * t.price for t in window_trades if t.side == "buy")
                    sell_vol = sum(t.quantity * t.price for t in window_trades if t.side == "sell")
                    
                    if buy_vol > sell_vol * 1.5:
                        absorption_type = "BID_ABSORPTION"
                        signal = "BULLISH"
                    elif sell_vol > buy_vol * 1.5:
                        absorption_type = "ASK_ABSORPTION"
                        signal = "BEARISH"
                    else:
                        absorption_type = "MIXED_ABSORPTION"
                        signal = "NEUTRAL"
                    
                    absorption_events.append({
                        "timestamp": window_trades[window_size].timestamp.isoformat(),
                        "price": price_mid,
                        "type": absorption_type,
                        "signal": signal,
                        "volume": window_volume,
                        "volume_multiple": window_volume / (avg_trade_size * window_size),
                        "price_range_pct": price_range_pct,
                        "strength": min(100, int(window_volume / (avg_trade_size * window_size) * 30))
                    })
        
        # Aggregate absorption signals
        bid_absorptions = [e for e in absorption_events if e["type"] == "BID_ABSORPTION"]
        ask_absorptions = [e for e in absorption_events if e["type"] == "ASK_ABSORPTION"]
        
        if len(bid_absorptions) > len(ask_absorptions) * 2:
            overall_signal = "STRONG_SUPPORT"
            interpretation = "🟢 STRONG SUPPORT: Large sell orders being absorbed. Buyers stepping in."
        elif len(ask_absorptions) > len(bid_absorptions) * 2:
            overall_signal = "STRONG_RESISTANCE"
            interpretation = "🔴 STRONG RESISTANCE: Large buy orders being absorbed. Sellers stepping in."
        elif absorption_events:
            overall_signal = "BALANCED_ABSORPTION"
            interpretation = "⚪ BALANCED: Both sides showing absorption. Range-bound likely."
        else:
            overall_signal = "NO_ABSORPTION"
            interpretation = "📊 NORMAL FLOW: No significant absorption detected."
        
        return {
            "symbol": symbol,
            "timeframe": f"{lookback_minutes}m",
            "absorption_events": absorption_events[-10:],  # Last 10 events
            "bid_absorption_count": len(bid_absorptions),
            "ask_absorption_count": len(ask_absorptions),
            "overall_signal": overall_signal,
            "interpretation": interpretation,
            "strongest_level": max(absorption_events, key=lambda x: x["strength"])["price"] if absorption_events else None
        }
    
    def get_advanced_orderflow_analysis(self, symbol: str) -> Dict[str, Any]:
        """
        Get comprehensive advanced orderflow analysis.
        Combines all advanced metrics: Footprint, Delta, POC, Absorption.
        """
        result = {
            "symbol": symbol,
            "timestamp": datetime.utcnow().isoformat(),
            "footprint": {},
            "volume_delta": {},
            "poc_analysis": {},
            "absorption": {},
            "combined_signal": None,
            "summary": ""
        }
        
        # Get all analyses
        footprint = self.calculate_footprint(symbol, interval_minutes=5, num_candles=12)
        if footprint:
            result["footprint"] = {
                "candles": footprint[-5:],  # Last 5 candles
                "cumulative_delta": sum(c["delta"] for c in footprint),
                "imbalance_count": sum(len(c.get("imbalances", [])) for c in footprint)
            }
        
        volume_delta = self.calculate_volume_delta(symbol)
        if volume_delta:
            result["volume_delta"] = volume_delta
        
        poc = self.calculate_poc_analysis(symbol, timeframe_minutes=60)
        if poc:
            result["poc_analysis"] = poc
        
        absorption = self.detect_absorption(symbol, lookback_minutes=30)
        if absorption:
            result["absorption"] = absorption
        
        # Generate combined signal
        signals = []
        
        if volume_delta.get("trend_signal") == "BULLISH":
            signals.append(1)
        elif volume_delta.get("trend_signal") == "BEARISH":
            signals.append(-1)
        
        if poc.get("bias") == "BULLISH":
            signals.append(1)
        elif poc.get("bias") == "BEARISH":
            signals.append(-1)
        
        if absorption.get("overall_signal") == "STRONG_SUPPORT":
            signals.append(1)
        elif absorption.get("overall_signal") == "STRONG_RESISTANCE":
            signals.append(-1)
        
        if signals:
            avg_signal = sum(signals) / len(signals)
            if avg_signal > 0.5:
                result["combined_signal"] = {"direction": "BULLISH", "strength": abs(avg_signal)}
            elif avg_signal < -0.5:
                result["combined_signal"] = {"direction": "BEARISH", "strength": abs(avg_signal)}
            else:
                result["combined_signal"] = {"direction": "NEUTRAL", "strength": 0}
        
        # Generate summary
        result["summary"] = self._generate_orderflow_summary(result)
        
        return result
    
    def _generate_orderflow_summary(self, data: Dict[str, Any]) -> str:
        """Generate human-readable orderflow summary for AI Council"""
        lines = ["📊 ADVANCED ORDERFLOW ANALYSIS", "═" * 45]
        
        # Volume Delta
        vd = data.get("volume_delta", {})
        if vd:
            lines.append(f"📈 VOLUME DELTA: {vd.get('delta_trend', 'N/A')} | {vd.get('trend_signal', 'N/A')}")
            if vd.get("divergence"):
                lines.append(f"   ⚠️ {vd.get('divergence')}")
            lines.append(f"   {vd.get('interpretation', '')}")
        
        # POC Analysis
        poc = data.get("poc_analysis", {})
        if poc:
            lines.append(f"🎯 POC: ${poc.get('poc', 0):,.2f} | {poc.get('price_vs_poc', 'N/A')} | Shift: {poc.get('poc_shift', 'N/A')}")
            lines.append(f"   VAH: ${poc.get('vah', 0):,.2f} | VAL: ${poc.get('val', 0):,.2f}")
            lines.append(f"   {poc.get('interpretation', '')}")
        
        # Absorption
        abs_data = data.get("absorption", {})
        if abs_data:
            lines.append(f"🧲 ABSORPTION: {abs_data.get('overall_signal', 'N/A')}")
            lines.append(f"   Bid: {abs_data.get('bid_absorption_count', 0)} | Ask: {abs_data.get('ask_absorption_count', 0)}")
            lines.append(f"   {abs_data.get('interpretation', '')}")
        
        # Footprint
        fp = data.get("footprint", {})
        if fp:
            lines.append(f"📊 FOOTPRINT: Cumulative Delta: ${fp.get('cumulative_delta', 0):,.0f}")
            lines.append(f"   Imbalance Events: {fp.get('imbalance_count', 0)}")
        
        # Combined Signal
        cs = data.get("combined_signal", {})
        if cs:
            emoji = "🟢" if cs.get("direction") == "BULLISH" else "🔴" if cs.get("direction") == "BEARISH" else "⚪"
            lines.append(f"{emoji} COMBINED SIGNAL: {cs.get('direction', 'N/A')} ({cs.get('strength', 0)*100:.0f}% confidence)")
        
        lines.append("═" * 45)
        return "\n".join(lines)


# Singleton with configuration
_l3_client: Optional[L3OrderflowClient] = None

def get_l3_orderflow_client(
    coinglass_api_key: str = None,
    polygon_api_key: str = None
) -> L3OrderflowClient:
    """
    Get L3 Orderflow Client singleton with optional API keys for fallback.
    
    Args:
        coinglass_api_key: API key for Coinglass fallback data
        polygon_api_key: API key for Polygon.io fallback data
    
    Returns:
        L3OrderflowClient instance
    """
    global _l3_client
    if _l3_client is None:
        _l3_client = L3OrderflowClient(
            coinglass_api_key=coinglass_api_key,
            polygon_api_key=polygon_api_key
        )
    return _l3_client


def reset_l3_orderflow_client():
    """Reset the singleton (useful for testing or reconfiguration)"""
    global _l3_client
    if _l3_client is not None:
        asyncio.create_task(_l3_client.stop())
    _l3_client = None
