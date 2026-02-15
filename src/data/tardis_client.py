"""
Tardis.dev L3 Orderbook Client
Real-time and historical orderbook data for microstructure analysis
"""

import asyncio
import logging
from typing import Dict, List, Any, Optional
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field
from collections import deque
import json
import httpx

logger = logging.getLogger("TardisClient")


@dataclass
class L3Order:
    """Single L3 order"""
    id: str
    side: str  # 'bid' or 'ask'
    price: float
    size: float
    timestamp: datetime
    exchange: str = "binance"


@dataclass
class OrderbookSnapshot:
    """Full L3 orderbook snapshot"""
    symbol: str
    timestamp: datetime
    bids: List[L3Order]
    asks: List[L3Order]
    exchange: str = "binance"
    
    @property
    def best_bid(self) -> float:
        return max([o.price for o in self.bids]) if self.bids else 0
    
    @property
    def best_ask(self) -> float:
        return min([o.price for o in self.asks]) if self.asks else 0
    
    @property
    def mid_price(self) -> float:
        return (self.best_bid + self.best_ask) / 2 if self.best_bid and self.best_ask else 0
    
    @property
    def spread(self) -> float:
        return self.best_ask - self.best_bid if self.best_bid and self.best_ask else 0
    
    @property
    def spread_bps(self) -> float:
        return (self.spread / self.mid_price) * 10000 if self.mid_price else 0


@dataclass
class Trade:
    """Single trade/execution"""
    id: str
    side: str  # 'buy' or 'sell' (taker side)
    price: float
    size: float
    timestamp: datetime
    is_buyer_maker: bool = False


@dataclass 
class OrderflowMetrics:
    """Calculated orderflow metrics for a timeframe"""
    timeframe: str  # '1m', '3m', '5m', '15m', '30m', '1h'
    start_time: datetime
    end_time: datetime
    
    # Volume metrics
    buy_volume: float = 0.0
    sell_volume: float = 0.0
    total_volume: float = 0.0
    
    # Delta & CVD
    delta: float = 0.0  # buy_volume - sell_volume
    cvd: float = 0.0    # Cumulative Volume Delta
    
    # Imbalance
    imbalance_ratio: float = 0.0  # (buy - sell) / (buy + sell)
    bid_depth: float = 0.0
    ask_depth: float = 0.0
    depth_imbalance: float = 0.0
    
    # VWAP
    vwap: float = 0.0
    vwap_deviation: float = 0.0  # current price vs VWAP
    
    # Trade flow
    trade_count: int = 0
    avg_trade_size: float = 0.0
    large_trades: int = 0  # trades > 2x average
    
    # Microstructure signals
    iceberg_detected: bool = False
    iceberg_confidence: float = 0.0
    spoofing_detected: bool = False
    spoofing_confidence: float = 0.0
    absorption_detected: bool = False
    absorption_confidence: float = 0.0
    sweep_detected: bool = False
    sweep_confidence: float = 0.0
    
    # Alert
    crash_warning: bool = False
    crash_confidence: float = 0.0
    pump_warning: bool = False
    pump_confidence: float = 0.0


class TardisClient:
    """
    Tardis.dev API client for L3 orderbook data
    https://docs.tardis.dev/
    """
    
    BASE_URL = "https://api.tardis.dev/v1"
    REPLAY_URL = "https://replay.tardis.dev/v1"
    
    def __init__(self, api_key: str = None):
        self.api_key = api_key or ""
        self.client = httpx.AsyncClient(timeout=60.0)
        self._trade_cache: Dict[str, deque] = {}  # symbol -> trades
        self._orderbook_cache: Dict[str, OrderbookSnapshot] = {}
        
    async def get_orderbook_snapshot(
        self, 
        symbol: str, 
        exchange: str = "binance",
        depth: int = 100
    ) -> Optional[OrderbookSnapshot]:
        """
        Get current L3 orderbook snapshot
        """
        try:
            # Tardis uses lowercase symbols without /
            tardis_symbol = symbol.lower().replace("/", "").replace("-", "")
            
            url = f"{self.BASE_URL}/orderbook-snapshot"
            params = {
                "exchange": exchange,
                "symbol": tardis_symbol,
                "depth": depth
            }
            
            headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            
            response = await self.client.get(url, params=params, headers=headers)
            
            if response.status_code == 200:
                data = response.json()
                return self._parse_orderbook(data, symbol, exchange)
            else:
                logger.warning(f"Tardis API error: {response.status_code}")
                return None
                
        except Exception as e:
            logger.error(f"❌ Tardis orderbook fetch failed: {e}")
            return None
    
    async def get_historical_trades(
        self,
        symbol: str,
        exchange: str = "binance",
        start_time: datetime = None,
        end_time: datetime = None,
        limit: int = 10000
    ) -> List[Trade]:
        """
        Get historical trades for orderflow analysis
        """
        try:
            if not start_time:
                start_time = datetime.now(timezone.utc) - timedelta(hours=1)
            if not end_time:
                end_time = datetime.now(timezone.utc)
            
            tardis_symbol = symbol.lower().replace("/", "").replace("-", "")
            
            url = f"{self.REPLAY_URL}/trades"
            params = {
                "exchange": exchange,
                "symbol": tardis_symbol,
                "from": start_time.isoformat(),
                "to": end_time.isoformat(),
                "limit": limit
            }
            
            headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            
            response = await self.client.get(url, params=params, headers=headers)
            
            if response.status_code == 200:
                data = response.json()
                return self._parse_trades(data, symbol)
            else:
                logger.warning(f"Tardis trades API error: {response.status_code}")
                return []
                
        except Exception as e:
            logger.error(f"❌ Tardis trades fetch failed: {e}")
            return []
    
    async def get_orderbook_changes(
        self,
        symbol: str,
        exchange: str = "binance",
        start_time: datetime = None,
        end_time: datetime = None
    ) -> List[Dict]:
        """
        Get L3 orderbook changes for spoofing/iceberg detection
        """
        try:
            if not start_time:
                start_time = datetime.now(timezone.utc) - timedelta(minutes=5)
            if not end_time:
                end_time = datetime.now(timezone.utc)
            
            tardis_symbol = symbol.lower().replace("/", "").replace("-", "")
            
            url = f"{self.REPLAY_URL}/book-changes"
            params = {
                "exchange": exchange,
                "symbol": tardis_symbol,
                "from": start_time.isoformat(),
                "to": end_time.isoformat()
            }
            
            headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            
            response = await self.client.get(url, params=params, headers=headers)
            
            if response.status_code == 200:
                return response.json()
            else:
                return []
                
        except Exception as e:
            logger.error(f"❌ Tardis book changes fetch failed: {e}")
            return []
    
    def _parse_orderbook(self, data: Dict, symbol: str, exchange: str) -> OrderbookSnapshot:
        """Parse Tardis orderbook response"""
        bids = []
        asks = []
        
        timestamp = datetime.fromisoformat(data.get('timestamp', datetime.now(timezone.utc).isoformat()).replace('Z', '+00:00'))
        
        for bid in data.get('bids', []):
            bids.append(L3Order(
                id=str(bid.get('id', '')),
                side='bid',
                price=float(bid.get('price', 0)),
                size=float(bid.get('amount', bid.get('size', 0))),
                timestamp=timestamp,
                exchange=exchange
            ))
        
        for ask in data.get('asks', []):
            asks.append(L3Order(
                id=str(ask.get('id', '')),
                side='ask',
                price=float(ask.get('price', 0)),
                size=float(ask.get('amount', ask.get('size', 0))),
                timestamp=timestamp,
                exchange=exchange
            ))
        
        return OrderbookSnapshot(
            symbol=symbol,
            timestamp=timestamp,
            bids=sorted(bids, key=lambda x: x.price, reverse=True),
            asks=sorted(asks, key=lambda x: x.price),
            exchange=exchange
        )
    
    def _parse_trades(self, data: List[Dict], symbol: str) -> List[Trade]:
        """Parse Tardis trades response"""
        trades = []
        
        for t in data:
            try:
                timestamp = datetime.fromisoformat(t.get('timestamp', '').replace('Z', '+00:00'))
                trades.append(Trade(
                    id=str(t.get('id', '')),
                    side='buy' if t.get('side', '').lower() == 'buy' else 'sell',
                    price=float(t.get('price', 0)),
                    size=float(t.get('amount', t.get('size', 0))),
                    timestamp=timestamp,
                    is_buyer_maker=t.get('side', '').lower() == 'sell'  # if taker sold, buyer was maker
                ))
            except Exception:
                continue
        
        return trades
    
    async def close(self):
        """Close HTTP client"""
        await self.client.aclose()


# Fallback: Use Binance WebSocket for L2 if Tardis unavailable
class BinanceOrderbookFallback:
    """
    Fallback to Binance REST API for orderbook data
    Free, but L2 only (aggregated levels)
    """
    
    BASE_URL = "https://api.binance.com/api/v3"
    
    def __init__(self):
        self.client = httpx.AsyncClient(timeout=30.0)
    
    async def get_orderbook(self, symbol: str, limit: int = 100) -> Optional[OrderbookSnapshot]:
        """Get L2 orderbook from Binance"""
        try:
            binance_symbol = symbol.upper().replace("/", "").replace("-", "")
            
            response = await self.client.get(
                f"{self.BASE_URL}/depth",
                params={"symbol": binance_symbol, "limit": limit}
            )
            
            if response.status_code == 200:
                data = response.json()
                timestamp = datetime.now(timezone.utc)
                
                bids = [L3Order(
                    id=f"bid_{i}",
                    side='bid',
                    price=float(b[0]),
                    size=float(b[1]),
                    timestamp=timestamp,
                    exchange='binance'
                ) for i, b in enumerate(data.get('bids', []))]
                
                asks = [L3Order(
                    id=f"ask_{i}",
                    side='ask',
                    price=float(a[0]),
                    size=float(a[1]),
                    timestamp=timestamp,
                    exchange='binance'
                ) for i, a in enumerate(data.get('asks', []))]
                
                return OrderbookSnapshot(
                    symbol=symbol,
                    timestamp=timestamp,
                    bids=bids,
                    asks=asks,
                    exchange='binance'
                )
            return None
            
        except Exception as e:
            logger.error(f"❌ Binance orderbook fallback failed: {e}")
            return None
    
    async def get_recent_trades(self, symbol: str, limit: int = 1000) -> List[Trade]:
        """Get recent trades from Binance"""
        try:
            binance_symbol = symbol.upper().replace("/", "").replace("-", "")
            
            response = await self.client.get(
                f"{self.BASE_URL}/trades",
                params={"symbol": binance_symbol, "limit": limit}
            )
            
            if response.status_code == 200:
                data = response.json()
                trades = []
                
                for t in data:
                    trades.append(Trade(
                        id=str(t.get('id', '')),
                        side='sell' if t.get('isBuyerMaker', False) else 'buy',
                        price=float(t.get('price', 0)),
                        size=float(t.get('qty', 0)),
                        timestamp=datetime.fromtimestamp(t.get('time', 0) / 1000, tz=timezone.utc),
                        is_buyer_maker=t.get('isBuyerMaker', False)
                    ))
                
                return trades
            return []
            
        except Exception as e:
            logger.error(f"❌ Binance trades fallback failed: {e}")
            return []
    
    async def close(self):
        await self.client.aclose()


