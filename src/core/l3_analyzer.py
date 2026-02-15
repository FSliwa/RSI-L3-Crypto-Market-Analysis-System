"""
L3 Orderbook Analyzer (v2.0)
Detects patterns: imbalance, stacked orders, icebergs, spoofing, absorption
+ NOWE: Ważony scoring, order pulling detection, imbalance momentum
"""
import logging
from typing import Dict, List, Any
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from src.config.settings import settings

logger = logging.getLogger(__name__)


class L3OrderbookAnalyzer:
    """
    Analizuje L3 (lub L2) orderbook i wykrywa patterny
    v2.0: Dodano ważony scoring patternów
    """
    
    def __init__(self):
        # Tracking dla icebergs i spoofing
        self.refill_tracker = defaultdict(lambda: {
            'refill_count': 0,
            'last_qty': 0.0,
            'last_update': datetime.now(timezone.utc)
        })
        
        self.large_orders_tracker = {}  # {price: {'qty': X, 'first_seen': timestamp}}
        
        # Trade buffer dla absorption i delta
        self.trades_buffer: List[Dict] = []
        self.max_trades_buffer = 1000
        
        # NOWE: Historia imbalance dla momentum tracking
        self.imbalance_history: List[Dict] = []  # [{'timestamp': X, 'imbalance': Y}]
        self.max_imbalance_history = 20
        
        # NOWE: Order pulling tracker
        self.order_pulling_tracker: Dict[str, Dict] = {}  # {price_key: {'qty': X, 'first_seen': ts, 'pulled': bool}}
    
    # ORDER FLOW IMBALANCE
    
    def calculate_imbalance(self, orderbook: Dict[str, Any], range_pct: float = None) -> Dict[str, float]:
        """
        Oblicz order flow imbalance w zakresie ±range_pct od mid price
        
        Args:
            orderbook: Dict z 'bids' i 'asks' [[price, qty], ...]
            range_pct: Zakres % (domyślnie z config)
            
        Returns:
            Dict z 'imbalance_ratio', 'bid_volume', 'ask_volume', 'mid_price'
        """
        if range_pct is None:
            range_pct = settings.ORDERBOOK_RANGE_PCT
        
        bids = orderbook.get('bids', [])
        asks = orderbook.get('asks', [])
        
        if not bids or not asks:
            logger.debug(f"⚠️ Empty orderbook: bids={len(bids)}, asks={len(asks)}")
            return {
                'imbalance_ratio': 0.0,
                'bid_volume': 0.0,
                'ask_volume': 0.0,
                'mid_price': 0.0
            }
        
        # Mid price
        best_bid = bids[0][0]
        best_ask = asks[0][0]
        mid_price = (best_bid + best_ask) / 2
        
        # Range
        lower_bound = mid_price * (1 - range_pct)
        upper_bound = mid_price * (1 + range_pct)
        
        # Sum volumes w range
        bid_volume = sum([qty for price, qty in bids if lower_bound <= price <= upper_bound])
        ask_volume = sum([qty for price, qty in asks if lower_bound <= price <= upper_bound])
        
        # DEBUG: Log jeśli volume = 0
        if bid_volume == 0 and ask_volume == 0:
            logger.debug(f"⚠️ Zero volumes in range ±{range_pct*100:.1f}% (${mid_price:.2f}, {lower_bound:.2f}-{upper_bound:.2f})")
            logger.debug(f"   Bid levels: {len(bids)}, Ask levels: {len(asks)}")
            logger.debug(f"   Best bid: {bids[0][0]:.2f}, Best ask: {asks[0][0]:.2f}")
            if len(bids) > 0:
                logger.debug(f"   Bid range: {bids[-1][0]:.2f} - {bids[0][0]:.2f}")
            if len(asks) > 0:
                logger.debug(f"   Ask range: {asks[0][0]:.2f} - {asks[-1][0]:.2f}")
        
        # Imbalance ratio
        total = bid_volume + ask_volume
        if total == 0:
            imbalance_ratio = 0.0
        else:
            imbalance_ratio = (bid_volume - ask_volume) / total
        
        return {
            'imbalance_ratio': imbalance_ratio,
            'bid_volume': bid_volume,
            'ask_volume': ask_volume,
            'mid_price': mid_price
        }
    
    # STACKED ORDERS
    
    def detect_stacked_orders(self, orderbook: Dict[str, Any], multiplier: float = None) -> Dict[str, List[float]]:
        """
        Wykryj duże zlecenia (stacked) - poziomy z qty > multiplier * avg
        
        Args:
            orderbook: Dict z orderbook
            multiplier: Mnożnik średniej (domyślnie z config)
            
        Returns:
            Dict z 'stacked_bids' i 'stacked_asks' (listy cen)
        """
        if multiplier is None:
            multiplier = settings.STACKED_MULTIPLIER
        
        bids = orderbook.get('bids', [])[:settings.ORDERBOOK_DEPTH]
        asks = orderbook.get('asks', [])[:settings.ORDERBOOK_DEPTH]
        
        # Średnia quantity
        if len(bids) > 0:
            avg_bid_qty = sum([qty for _, qty in bids]) / len(bids)
        else:
            avg_bid_qty = 0.0
        
        if len(asks) > 0:
            avg_ask_qty = sum([qty for _, qty in asks]) / len(asks)
        else:
            avg_ask_qty = 0.0
        
        # Znajdź stacked
        stacked_bids = [price for price, qty in bids if qty > avg_bid_qty * multiplier]
        stacked_asks = [price for price, qty in asks if qty > avg_ask_qty * multiplier]
        
        return {
            'stacked_bids': stacked_bids,
            'stacked_asks': stacked_asks
        }
    
    # ICEBERG DETECTION (refills)
    
    def update_refill_tracker(self, orderbook: Dict[str, Any]):
        """
        Aktualizuj tracker refills dla icebergs
        Wywołuj przy każdym orderbook update
        """
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=30)
        
        # Sprawdź top 20 poziomów bid i ask
        all_levels = []
        for price, qty in orderbook.get('bids', [])[:20]:
            all_levels.append(('bid', price, qty))
        for price, qty in orderbook.get('asks', [])[:20]:
            all_levels.append(('ask', price, qty))
        
        for side, price, qty in all_levels:
            key = f"{side}_{price}"
            
            if key in self.refill_tracker:
                # Sprawdź czy quantity została zredukowana i potem zwiększona (refill)
                last_qty = self.refill_tracker[key]['last_qty']
                
                if qty > last_qty * 1.1:  # Wzrost o >10% = potencjalny refill
                    self.refill_tracker[key]['refill_count'] += 1
                    self.refill_tracker[key]['last_update'] = now
                
                self.refill_tracker[key]['last_qty'] = qty
            else:
                # Nowy poziom
                self.refill_tracker[key] = {
                    'refill_count': 0,
                    'last_qty': qty,
                    'last_update': now
                }
        
        # Cleanup starych wpisów
        keys_to_delete = []
        for key, data in self.refill_tracker.items():
            if data['last_update'] < cutoff:
                keys_to_delete.append(key)
        
        for key in keys_to_delete:
            del self.refill_tracker[key]
    
    def detect_icebergs(self) -> Dict[str, List[float]]:
        """
        Wykryj poziomy z icebergami (refill_count >= threshold)
        
        Returns:
            Dict z 'iceberg_bids' i 'iceberg_asks' (listy cen)
        """
        iceberg_bids = []
        iceberg_asks = []
        
        for key, data in self.refill_tracker.items():
            if data['refill_count'] >= settings.ICEBERG_REFILL_COUNT:
                side, price_str = key.split('_')
                price = float(price_str)
                
                if side == 'bid':
                    iceberg_bids.append(price)
                else:
                    iceberg_asks.append(price)
        
        return {
            'iceberg_bids': iceberg_bids,
            'iceberg_asks': iceberg_asks
        }
    
    # SPOOFING DETECTION
    
    def track_large_orders(self, orderbook: Dict[str, Any]):
        """
        Śledź duże zlecenia - czy znikają bez wykonania (spoofing)
        """
        now = datetime.now(timezone.utc)
        
        # Znajdź duże zlecenia (>5x średnia)
        bids = orderbook.get('bids', [])[:20]
        asks = orderbook.get('asks', [])[:20]
        
        if len(bids) > 0:
            avg_bid = sum([q for _, q in bids]) / len(bids)
        else:
            avg_bid = 0.0
        
        if len(asks) > 0:
            avg_ask = sum([q for _, q in asks]) / len(asks)
        else:
            avg_ask = 0.0
        
        current_prices = set()
        
        for price, qty in bids:
            if qty > avg_bid * 5:
                key = f"bid_{price}"
                current_prices.add(key)
                if key not in self.large_orders_tracker:
                    self.large_orders_tracker[key] = {
                        'qty': qty,
                        'first_seen': now
                    }
        
        for price, qty in asks:
            if qty > avg_ask * 5:
                key = f"ask_{price}"
                current_prices.add(key)
                if key not in self.large_orders_tracker:
                    self.large_orders_tracker[key] = {
                        'qty': qty,
                        'first_seen': now
                    }
        
        # Sprawdź które znikły
        spoofed = []
        keys_to_delete = []
        
        for key, data in self.large_orders_tracker.items():
            if key not in current_prices:
                # Znikło - sprawdź czy <10 sekund (spoofing)
                time_alive = (now - data['first_seen']).total_seconds()
                if time_alive < settings.SPOOFING_TIMEOUT:
                    spoofed.append(key)
                keys_to_delete.append(key)
        
        for key in keys_to_delete:
            del self.large_orders_tracker[key]
        
        return len(spoofed) > 0
    
    # ABSORPTION
    
    def add_trade(self, trade: Dict[str, Any]):
        """
        Dodaj trade do bufora (dla absorption i delta)
        
        Args:
            trade: Dict z 'price', 'quantity', 'side', 'timestamp'
        """
        self.trades_buffer.append(trade)
        
        # Ogranicz rozmiar bufora
        if len(self.trades_buffer) > self.max_trades_buffer:
            self.trades_buffer = self.trades_buffer[-self.max_trades_buffer:]
    
    def detect_absorption(self, orderbook: Dict[str, Any], lookback_seconds: int = 60) -> Dict[str, bool]:
        """
        Wykryj absorption (cena nie spada mimo sellów / nie rośnie mimo buyów)
        
        Args:
            orderbook: Aktualny orderbook
            lookback_seconds: Ile sekund wstecz analizować
            
        Returns:
            Dict z 'bullish_absorption', 'bearish_absorption'
        """
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=lookback_seconds)
        
        # Filtruj recent trades
        recent_trades = [
            t for t in self.trades_buffer
            if datetime.fromtimestamp(t['timestamp'] / 1000, tz=timezone.utc) > cutoff
        ]
        
        if len(recent_trades) < 10:
            return {'bullish_absorption': False, 'bearish_absorption': False}
        
        # Oblicz sell pressure i buy pressure
        sell_volume = sum([t['quantity'] for t in recent_trades if t['side'] == 'sell'])
        buy_volume = sum([t['quantity'] for t in recent_trades if t['side'] == 'buy'])
        
        # Price movement
        first_price = recent_trades[0]['price']
        last_price = recent_trades[-1]['price']
        price_change_pct = (last_price - first_price) / first_price
        
        # Bullish absorption: dużo sellów, ale cena nie spada (bids absorbują)
        bullish_absorption = (sell_volume > buy_volume * 1.5) and (price_change_pct > -0.001)
        
        # Bearish absorption: dużo buyów, ale cena nie rośnie (asks absorbują)
        bearish_absorption = (buy_volume > sell_volume * 1.5) and (price_change_pct < 0.001)
        
        return {
            'bullish_absorption': bullish_absorption,
            'bearish_absorption': bearish_absorption
        }
    
    # CUMULATIVE VOLUME DELTA
    
    def calculate_cumulative_delta(self, lookback_seconds: int = 60) -> float:
        """
        Oblicz cumulative volume delta (buy - sell) w ostatnich N sekundach
        
        Args:
            lookback_seconds: Ile sekund wstecz
            
        Returns:
            Delta (positive = więcej buyów, negative = więcej sellów)
        """
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=lookback_seconds)
        
        recent_trades = [
            t for t in self.trades_buffer
            if datetime.fromtimestamp(t['timestamp'] / 1000, tz=timezone.utc) > cutoff
        ]
        
        buy_volume = sum([t['quantity'] for t in recent_trades if t['side'] == 'buy'])
        sell_volume = sum([t['quantity'] for t in recent_trades if t['side'] == 'sell'])
        
        return buy_volume - sell_volume
    
    # =========================================================================
    # NOWE FUNKCJE v2.0: ORDER PULLING, IMBALANCE MOMENTUM, SCORING
    # =========================================================================
    
    def detect_order_pulling(self, orderbook: Dict[str, Any]) -> Dict[str, Any]:
        """
        Wykryj order pulling (duże zlecenie pojawia się i znika bez wykonania)
        To silny negatywny filtr - wysokie ryzyko spoofingu
        
        Returns:
            Dict z 'pulling_detected', 'count', 'details'
        """
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=settings.ORDER_PULLING_TIMEOUT)
        
        bids = orderbook.get('bids', [])[:20]
        asks = orderbook.get('asks', [])[:20]
        
        # Oblicz średnie
        avg_bid = sum([q for _, q in bids]) / len(bids) if bids else 0.0
        avg_ask = sum([q for _, q in asks]) / len(asks) if asks else 0.0
        
        # Próg dla "dużego" zlecenia: 5x średnia
        large_threshold_bid = avg_bid * 5
        large_threshold_ask = avg_ask * 5
        
        current_large_orders = set()
        
        # Śledź duże zlecenia po stronie bid
        for price, qty in bids:
            if qty > large_threshold_bid:
                key = f"bid_{price}"
                current_large_orders.add(key)
                if key not in self.order_pulling_tracker:
                    self.order_pulling_tracker[key] = {
                        'qty': qty,
                        'first_seen': now,
                        'pulled': False
                    }
        
        # Śledź duże zlecenia po stronie ask
        for price, qty in asks:
            if qty > large_threshold_ask:
                key = f"ask_{price}"
                current_large_orders.add(key)
                if key not in self.order_pulling_tracker:
                    self.order_pulling_tracker[key] = {
                        'qty': qty,
                        'first_seen': now,
                        'pulled': False
                    }
        
        # Sprawdź które znikły (pulled)
        pulled_orders = []
        keys_to_delete = []
        
        for key, data in self.order_pulling_tracker.items():
            # Jeśli zlecenie znikło
            if key not in current_large_orders:
                time_alive = (now - data['first_seen']).total_seconds()
                
                # Jeśli znikło w <30 sekund (bez wykonania = pulled)
                if time_alive < settings.ORDER_PULLING_TIMEOUT:
                    pulled_orders.append({
                        'key': key,
                        'qty': data['qty'],
                        'time_alive': time_alive
                    })
                
                keys_to_delete.append(key)
            
            # Cleanup starych
            elif (now - data['first_seen']).total_seconds() > settings.ORDER_PULLING_TIMEOUT * 2:
                keys_to_delete.append(key)
        
        for key in keys_to_delete:
            if key in self.order_pulling_tracker:
                del self.order_pulling_tracker[key]
        
        return {
            'pulling_detected': len(pulled_orders) > 0,
            'count': len(pulled_orders),
            'details': pulled_orders
        }
    
    def track_imbalance_momentum(self, orderbook: Dict[str, Any]) -> Dict[str, Any]:
        """
        Śledź momentum imbalance (czy rośnie przez ostatnie N updates)
        
        Returns:
            Dict z 'bullish_momentum', 'bearish_momentum', 'imbalance_trend'
        """
        # Oblicz aktualny imbalance
        current = self.calculate_imbalance(orderbook)
        
        # Zapisz do historii
        self.imbalance_history.append({
            'timestamp': datetime.now(timezone.utc),
            'imbalance': current['imbalance_ratio']
        })
        
        # Ogranicz historię
        if len(self.imbalance_history) > self.max_imbalance_history:
            self.imbalance_history = self.imbalance_history[-self.max_imbalance_history:]
        
        # Potrzebujemy min 3 updates do analizy momentum
        if len(self.imbalance_history) < 3:
            return {
                'bullish_momentum': False,
                'bearish_momentum': False,
                'imbalance_trend': 'neutral',
                'trend_strength': 0
            }
        
        # Sprawdź ostatnie 3 updates
        last_3 = [h['imbalance'] for h in self.imbalance_history[-3:]]
        
        # Bullish momentum: imbalance rośnie przez 3 updates
        bullish_momentum = all(last_3[i] < last_3[i+1] for i in range(len(last_3)-1)) and last_3[-1] > 0
        
        # Bearish momentum: imbalance spada przez 3 updates
        bearish_momentum = all(last_3[i] > last_3[i+1] for i in range(len(last_3)-1)) and last_3[-1] < 0
        
        # Trend strength (różnica między pierwszym a ostatnim)
        trend_strength = last_3[-1] - last_3[0]
        
        if bullish_momentum:
            trend = 'bullish'
        elif bearish_momentum:
            trend = 'bearish'
        else:
            trend = 'neutral'
        
        return {
            'bullish_momentum': bullish_momentum,
            'bearish_momentum': bearish_momentum,
            'imbalance_trend': trend,
            'trend_strength': trend_strength
        }
    
    def calculate_wide_imbalance(self, orderbook: Dict[str, Any]) -> Dict[str, float]:
        """
        Oblicz imbalance w szerszym zakresie ±0.6% (dla dodatkowego potwierdzenia)
        """
        return self.calculate_imbalance(orderbook, range_pct=settings.ORDERBOOK_RANGE_PCT_WIDE)
    
    def calculate_l3_score(self, orderbook: Dict[str, Any], direction: str, pair: str = "BTCUSDT") -> Dict[str, Any]:
        """
        Oblicz ważony score patternów L3 (GŁÓWNA FUNKCJA v2.0)
        
        Scoring:
        - Imbalance > 0.4 → +3 punkty (najsilniejszy predyktor)
        - Cumulative delta > threshold → +2 punkty
        - Absorption → +2 punkty
        - Stacked/Iceberg → +1 punkt
        - Brak spoofingu → +1 punkt
        - Wide imbalance (±0.6%) → +1 punkt
        - Imbalance momentum → +1 punkt
        
        Args:
            orderbook: Aktualny orderbook
            direction: 'long' lub 'short'
            pair: Trading pair (for delta threshold)
            
        Returns:
            Dict z 'total_score', 'breakdown', 'meets_threshold', 'veto_triggered'
        """
        from src.config import get_delta_threshold
        delta_threshold = get_delta_threshold(pair)
        
        score = 0
        breakdown = {}
        veto_triggered = False
        veto_reasons = []
        
        # Pobierz wszystkie metryki
        imbalance = self.calculate_imbalance(orderbook)
        wide_imbalance = self.calculate_wide_imbalance(orderbook)
        stacked = self.detect_stacked_orders(orderbook)
        icebergs = self.detect_icebergs()
        absorption = self.detect_absorption(orderbook)
        delta = self.calculate_cumulative_delta()
        order_pulling = self.detect_order_pulling(orderbook)
        momentum = self.track_imbalance_momentum(orderbook)
        spoofing_detected = self.track_large_orders(orderbook)
        
        # ===== VETO FILTERS (zatrzymują sygnał) =====
        
        # Order pulling jako veto-filter
        if order_pulling['pulling_detected']:
            veto_triggered = True
            veto_reasons.append(f"Order pulling detected ({order_pulling['count']} orders)")
        
        # Spoofing jako veto-filter
        if spoofing_detected:
            veto_triggered = True
            veto_reasons.append("Spoofing detected")
        
        # ===== SCORING =====
        
        if direction == 'long':
            # 1. Imbalance (bid-heavy) → +3 punkty
            if imbalance['imbalance_ratio'] > settings.IMBALANCE_THRESHOLD:
                score += settings.SCORE_IMBALANCE_STRONG
                breakdown['imbalance'] = {
                    'points': settings.SCORE_IMBALANCE_STRONG,
                    'value': imbalance['imbalance_ratio']
                }
            
            # 2. Cumulative delta (positive) → +2 punkty
            if delta > delta_threshold:
                score += settings.SCORE_CUMULATIVE_DELTA
                breakdown['cumulative_delta'] = {
                    'points': settings.SCORE_CUMULATIVE_DELTA,
                    'value': delta
                }
            
            # 3. Bullish absorption → +2 punkty
            if absorption['bullish_absorption']:
                score += settings.SCORE_ABSORPTION
                breakdown['absorption'] = {
                    'points': settings.SCORE_ABSORPTION,
                    'type': 'bullish'
                }
            
            # 4. Stacked bids / Iceberg bids → +1 punkt
            if len(stacked['stacked_bids']) > 0 or len(icebergs['iceberg_bids']) > 0:
                score += settings.SCORE_STACKED_ICEBERG
                breakdown['stacked_iceberg'] = {
                    'points': settings.SCORE_STACKED_ICEBERG,
                    'stacked': len(stacked['stacked_bids']),
                    'icebergs': len(icebergs['iceberg_bids'])
                }
            
            # 5. Wide imbalance (±0.6%) bullish → +1 punkt
            if wide_imbalance['imbalance_ratio'] > settings.IMBALANCE_THRESHOLD:
                score += settings.SCORE_WIDE_IMBALANCE
                breakdown['wide_imbalance'] = {
                    'points': settings.SCORE_WIDE_IMBALANCE,
                    'value': wide_imbalance['imbalance_ratio']
                }
            
            # 6. Bullish imbalance momentum → +1 punkt
            if momentum['bullish_momentum']:
                score += settings.SCORE_IMBALANCE_MOMENTUM
                breakdown['imbalance_momentum'] = {
                    'points': settings.SCORE_IMBALANCE_MOMENTUM,
                    'trend': 'bullish'
                }
            
            # 7. Brak spoofingu (już sprawdzone w veto, ale dodaj punkty)
            if not spoofing_detected:
                score += settings.SCORE_NO_SPOOFING
                breakdown['no_spoofing'] = {
                    'points': settings.SCORE_NO_SPOOFING
                }
        
        else:  # short
            # 1. Imbalance (ask-heavy) → +3 punkty
            if imbalance['imbalance_ratio'] < -settings.IMBALANCE_THRESHOLD:
                score += settings.SCORE_IMBALANCE_STRONG
                breakdown['imbalance'] = {
                    'points': settings.SCORE_IMBALANCE_STRONG,
                    'value': imbalance['imbalance_ratio']
                }
            
            # 2. Cumulative delta (negative) → +2 punkty
            if delta < -delta_threshold:
                score += settings.SCORE_CUMULATIVE_DELTA
                breakdown['cumulative_delta'] = {
                    'points': settings.SCORE_CUMULATIVE_DELTA,
                    'value': delta
                }
            
            # 3. Bearish absorption → +2 punkty
            if absorption['bearish_absorption']:
                score += settings.SCORE_ABSORPTION
                breakdown['absorption'] = {
                    'points': settings.SCORE_ABSORPTION,
                    'type': 'bearish'
                }
            
            # 4. Stacked asks / Iceberg asks → +1 punkt
            if len(stacked['stacked_asks']) > 0 or len(icebergs['iceberg_asks']) > 0:
                score += settings.SCORE_STACKED_ICEBERG
                breakdown['stacked_iceberg'] = {
                    'points': settings.SCORE_STACKED_ICEBERG,
                    'stacked': len(stacked['stacked_asks']),
                    'icebergs': len(icebergs['iceberg_asks'])
                }
            
            # 5. Wide imbalance (±0.6%) bearish → +1 punkt
            if wide_imbalance['imbalance_ratio'] < -settings.IMBALANCE_THRESHOLD:
                score += settings.SCORE_WIDE_IMBALANCE
                breakdown['wide_imbalance'] = {
                    'points': settings.SCORE_WIDE_IMBALANCE,
                    'value': wide_imbalance['imbalance_ratio']
                }
            
            # 6. Bearish imbalance momentum → +1 punkt
            if momentum['bearish_momentum']:
                score += settings.SCORE_IMBALANCE_MOMENTUM
                breakdown['imbalance_momentum'] = {
                    'points': settings.SCORE_IMBALANCE_MOMENTUM,
                    'trend': 'bearish'
                }
            
            # 7. Brak spoofingu
            if not spoofing_detected:
                score += settings.SCORE_NO_SPOOFING
                breakdown['no_spoofing'] = {
                    'points': settings.SCORE_NO_SPOOFING
                }
        
        meets_threshold = score >= settings.MIN_L3_SCORE_FOR_SIGNAL
        
        return {
            'total_score': score,
            'max_possible': 11,  # 3+2+2+1+1+1+1
            'breakdown': breakdown,
            'meets_threshold': meets_threshold and not veto_triggered,
            'threshold': settings.MIN_L3_SCORE_FOR_SIGNAL,
            'veto_triggered': veto_triggered,
            'veto_reasons': veto_reasons,
            'raw_metrics': {
                'imbalance_ratio': imbalance['imbalance_ratio'],
                'wide_imbalance_ratio': wide_imbalance['imbalance_ratio'],
                'cumulative_delta': delta,
                'bullish_absorption': absorption['bullish_absorption'],
                'bearish_absorption': absorption['bearish_absorption'],
                'stacked_bids': len(stacked['stacked_bids']),
                'stacked_asks': len(stacked['stacked_asks']),
                'iceberg_bids': len(icebergs['iceberg_bids']),
                'iceberg_asks': len(icebergs['iceberg_asks']),
                'imbalance_momentum': momentum['imbalance_trend'],
                'spoofing_detected': spoofing_detected,
                'order_pulling': order_pulling['pulling_detected']
            }
        }
    
    # FULL ANALYSIS (all patterns)
    
    def analyze(self, orderbook: Dict[str, Any]) -> Dict[str, Any]:
        """
        Wykonaj pełną analizę orderbooka
        
        Returns:
            Dict ze wszystkimi metrykami
        """
        # Update trackers
        self.update_refill_tracker(orderbook)
        spoofing_detected = self.track_large_orders(orderbook)
        
        # Oblicz wszystko
        imbalance = self.calculate_imbalance(orderbook)
        stacked = self.detect_stacked_orders(orderbook)
        icebergs = self.detect_icebergs()
        absorption = self.detect_absorption(orderbook)
        delta = self.calculate_cumulative_delta()
        
        return {
            'imbalance_ratio': imbalance['imbalance_ratio'],
            'bid_volume': imbalance['bid_volume'],
            'ask_volume': imbalance['ask_volume'],
            'mid_price': imbalance['mid_price'],
            'stacked_bids': stacked['stacked_bids'],
            'stacked_asks': stacked['stacked_asks'],
            'iceberg_bids': icebergs['iceberg_bids'],
            'iceberg_asks': icebergs['iceberg_asks'],
            'spoofing_detected': spoofing_detected,
            'bullish_absorption': absorption['bullish_absorption'],
            'bearish_absorption': absorption['bearish_absorption'],
            'cumulative_delta': delta
        }
