"""
Position Manager - Zarządzanie pozycjami i ryzykiem
====================================================
Łączy sygnały z RSI L3 z executorem (Drift/Jupiter).
Zarządza otwartymi pozycjami, SL/TP, i risk management.
"""

import asyncio
import logging
from typing import Dict, Optional, Any, List
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, field

from .base_executor import BaseExecutor, Position, OrderSide, TradeResult, PositionStatus

logger = logging.getLogger(__name__)


@dataclass
class ManagedPosition:
    """Pozycja z dodatkowymi informacjami zarządzania"""
    position: Position
    signal_id: str  # ID sygnału z RSI L3
    opened_at: datetime
    max_hold_time: timedelta
    trailing_stop_enabled: bool = False
    trailing_stop_distance: float = 0.0
    highest_price: float = 0.0  # Dla trailing stop long
    lowest_price: float = float('inf')  # Dla trailing stop short
    

class PositionManager:
    """
    Zarządza pozycjami na podstawie sygnałów RSI L3.
    
    Funkcje:
    - Otwieranie pozycji na podstawie sygnałów
    - Automatyczne SL/TP
    - Trailing stop
    - Max hold time
    - Risk per trade
    
    Usage:
        from executor import SolanaWallet, DriftExecutor, PositionManager
        
        wallet = SolanaWallet()
        executor = DriftExecutor(wallet)
        manager = PositionManager(executor, config)
        
        await manager.start()
        
        # Na sygnał z RSI L3:
        await manager.process_signal(signal)
    """
    
    def __init__(
        self,
        executor: BaseExecutor,
        config: Dict[str, Any] = None
    ):
        self.executor = executor
        self.config = config or self._default_config()
        
        # Managed positions
        self.positions: Dict[str, ManagedPosition] = {}
        
        # Running flag
        self.running = False
        self._monitor_task = None
    
    def _default_config(self) -> Dict[str, Any]:
        """Domyślna konfiguracja"""
        return {
            # Risk management
            "risk_per_trade": 0.40,  # 40% kapitału na transakcję
            "min_margin_percent": 0.30,  # Min 30% marginu aby wejść w transakcję
            "max_positions": 2,  # Max 2 pozycje jednocześnie
            "max_position_size_usd": 10000,  # Max $10000 per position
            
            # SL/TP
            "use_atr_sl_tp": True,
            "sl_atr_multiplier": 1.5,
            "tp_atr_multiplier": 3.0,
            "fixed_sl_percent": 0.5,  # 0.5% if not using ATR
            "fixed_tp_percent": 1.0,  # 1% if not using ATR
            
            # Trailing stop
            "trailing_stop_enabled": False,
            "trailing_stop_activation": 0.5,  # Activate at 0.5% profit
            "trailing_stop_distance": 0.3,  # Trail by 0.3%
            
            # Hold time
            "max_hold_time_minutes": 30,
            
            # Leverage - MAX dla BTC/ETH
            "leverage": 100,  # 100x leverage (max dla BTC-PERP, ETH-PERP)
        }
    
    async def start(self):
        """Uruchom position manager"""
        logger.info("🚀 Position Manager starting...")
        
        # Connect executor
        if not self.executor.connected:
            await self.executor.connect()
        
        self.running = True
        
        # Start position monitor
        self._monitor_task = asyncio.create_task(self._monitor_positions())
        
        logger.info("✅ Position Manager running")
    
    async def stop(self):
        """Zatrzymaj position manager"""
        logger.info("🛑 Position Manager stopping...")
        
        self.running = False
        
        if self._monitor_task:
            self._monitor_task.cancel()
        
        # Close all positions
        await self.close_all_positions("Manager stopped")
        
        await self.executor.disconnect()
        
        logger.info("✅ Position Manager stopped")
    
    async def process_signal(self, signal: Dict[str, Any]) -> Optional[TradeResult]:
        """
        Przetwórz sygnał z RSI L3 i otwórz pozycję jeśli warunki spełnione.
        
        Args:
            signal: Dict z kluczami:
                - pair: "BTCUSDT" lub "ETHUSDT"
                - signal_type: "BUY" lub "SELL"  
                - entry_price: float
                - stop_loss: float
                - take_profit: float
                - atr: float (opcjonalne)
                - signal_id: str
                
        Returns:
            TradeResult lub None
        """
        try:
            pair = signal.get("pair", "")
            signal_type = signal.get("signal_type", "").upper()
            entry_price = signal.get("entry_price", 0)
            stop_loss = signal.get("stop_loss")
            take_profit = signal.get("take_profit")
            atr = signal.get("atr", 0)
            signal_id = signal.get("signal_id", str(datetime.now().timestamp()))
            
            logger.info(f"📨 Processing signal: {signal_type} {pair} @ {entry_price}")
            
            # Check if we can open new position
            if len(self.positions) >= self.config["max_positions"]:
                logger.warning(f"⚠️ Max positions reached ({self.config['max_positions']})")
                return None
            
            # Check if already have position for this pair
            symbol = self._pair_to_symbol(pair)
            if symbol in self.positions:
                logger.warning(f"⚠️ Already have position for {symbol}")
                return None
            
            # Determine side
            side = OrderSide.LONG if signal_type == "BUY" else OrderSide.SHORT
            
            # Calculate position size
            account_info = await self.executor.get_account_info()
            equity = account_info.get("equity", 0)
            collateral = account_info.get("collateral", equity)
            
            if equity <= 0:
                logger.error("❌ No equity available")
                return None
            
            # ============================================================
            # CHECK: Minimum margin requirement (30%)
            # ============================================================
            min_margin_pct = self.config.get("min_margin_percent", 0.30)
            used_margin = account_info.get("used_margin", 0)
            available_margin_pct = (collateral - used_margin) / collateral if collateral > 0 else 0
            
            if available_margin_pct < min_margin_pct:
                logger.warning(f"⚠️ Insufficient margin: {available_margin_pct*100:.1f}% < {min_margin_pct*100:.1f}% required")
                logger.warning(f"   Collateral: ${collateral:.2f}, Used: ${used_margin:.2f}")
                return None
            
            logger.info(f"✅ Margin check passed: {available_margin_pct*100:.1f}% available")
            
            # Calculate SL/TP if not provided
            if not stop_loss or not take_profit:
                if self.config["use_atr_sl_tp"] and atr > 0:
                    if side == OrderSide.LONG:
                        stop_loss = entry_price - (atr * self.config["sl_atr_multiplier"])
                        take_profit = entry_price + (atr * self.config["tp_atr_multiplier"])
                    else:
                        stop_loss = entry_price + (atr * self.config["sl_atr_multiplier"])
                        take_profit = entry_price - (atr * self.config["tp_atr_multiplier"])
                else:
                    # Fixed percentage
                    sl_pct = self.config["fixed_sl_percent"] / 100
                    tp_pct = self.config["fixed_tp_percent"] / 100
                    
                    if side == OrderSide.LONG:
                        stop_loss = entry_price * (1 - sl_pct)
                        take_profit = entry_price * (1 + tp_pct)
                    else:
                        stop_loss = entry_price * (1 + sl_pct)
                        take_profit = entry_price * (1 - tp_pct)
            
            # Calculate size based on risk
            position_size = self.executor.calculate_position_size(
                account_balance=equity,
                risk_percent=self.config["risk_per_trade"],
                entry_price=entry_price,
                stop_loss_price=stop_loss,
                leverage=self.config["leverage"]
            )
            
            # Cap at max position size
            max_size = self.config["max_position_size_usd"] / entry_price
            position_size = min(position_size, max_size)
            
            logger.info(f"   📊 Size: {position_size:.6f} | SL: {stop_loss:.2f} | TP: {take_profit:.2f}")
            
            # Open position
            result = await self.executor.open_position(
                symbol=symbol,
                side=side,
                size=position_size,
                leverage=self.config["leverage"],
                stop_loss=stop_loss,
                take_profit=take_profit
            )
            
            if result.success:
                # Track managed position
                position = Position(
                    id=result.position_id or signal_id,
                    symbol=symbol,
                    side=side,
                    size=position_size,
                    entry_price=result.fill_price or entry_price,
                    leverage=self.config["leverage"],
                    margin=position_size * entry_price / self.config["leverage"],
                    stop_loss=stop_loss,
                    take_profit=take_profit,
                    opened_at=datetime.now(timezone.utc),
                )
                
                self.positions[symbol] = ManagedPosition(
                    position=position,
                    signal_id=signal_id,
                    opened_at=datetime.now(timezone.utc),
                    max_hold_time=timedelta(minutes=self.config["max_hold_time_minutes"]),
                    trailing_stop_enabled=self.config["trailing_stop_enabled"],
                    trailing_stop_distance=self.config["trailing_stop_distance"],
                    highest_price=result.fill_price or entry_price,
                    lowest_price=result.fill_price or entry_price,
                )
                
                logger.info(f"✅ Position tracked: {symbol}")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Error processing signal: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def _monitor_positions(self):
        """Background task - monitoruj pozycje"""
        logger.info("👁️ Position monitor started")
        
        while self.running:
            try:
                await self._check_positions()
                await asyncio.sleep(5)  # Check every 5 seconds
                
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"❌ Monitor error: {e}")
                await asyncio.sleep(10)
    
    async def _check_positions(self):
        """Sprawdź wszystkie pozycje - TP/SL/Max hold time"""
        for symbol, managed in list(self.positions.items()):
            try:
                # Check max hold time
                elapsed = datetime.now(timezone.utc) - managed.opened_at
                if elapsed > managed.max_hold_time:
                    logger.info(f"⏰ Max hold time reached for {symbol}")
                    await self.close_position(symbol, "Max hold time")
                    continue
                
                # Get current price
                current_price = await self.executor.get_market_price(symbol)
                
                if current_price <= 0:
                    continue
                
                position = managed.position
                
                # ============================================================
                # CHECK TAKE PROFIT
                # ============================================================
                if position.take_profit:
                    tp_hit = False
                    if position.side == OrderSide.LONG and current_price >= position.take_profit:
                        tp_hit = True
                    elif position.side == OrderSide.SHORT and current_price <= position.take_profit:
                        tp_hit = True
                    
                    if tp_hit:
                        pnl_pct = abs(current_price - position.entry_price) / position.entry_price * 100
                        logger.info(f"🎯 TP HIT for {symbol}! Price: ${current_price:.2f} | TP: ${position.take_profit:.2f} | PnL: +{pnl_pct:.2f}%")
                        await self.close_position(symbol, f"TP hit at ${current_price:.2f}")
                        continue
                
                # ============================================================
                # CHECK STOP LOSS
                # ============================================================
                if position.stop_loss:
                    sl_hit = False
                    if position.side == OrderSide.LONG and current_price <= position.stop_loss:
                        sl_hit = True
                    elif position.side == OrderSide.SHORT and current_price >= position.stop_loss:
                        sl_hit = True
                    
                    if sl_hit:
                        pnl_pct = abs(current_price - position.entry_price) / position.entry_price * 100
                        logger.info(f"🛑 SL HIT for {symbol}! Price: ${current_price:.2f} | SL: ${position.stop_loss:.2f} | PnL: -{pnl_pct:.2f}%")
                        await self.close_position(symbol, f"SL hit at ${current_price:.2f}")
                        continue
                
                # Update highest/lowest for trailing stop
                if position.side == OrderSide.LONG:
                    managed.highest_price = max(managed.highest_price, current_price)
                else:
                    managed.lowest_price = min(managed.lowest_price, current_price)
                
                # Check trailing stop
                if managed.trailing_stop_enabled:
                    await self._check_trailing_stop(symbol, managed, current_price)
                
            except Exception as e:
                logger.error(f"❌ Error checking {symbol}: {e}")
    
    async def _check_trailing_stop(
        self,
        symbol: str,
        managed: ManagedPosition,
        current_price: float
    ):
        """Sprawdź i zaktualizuj trailing stop"""
        position = managed.position
        
        if position.side == OrderSide.LONG:
            # Calculate profit from highest
            profit_pct = (managed.highest_price - position.entry_price) / position.entry_price * 100
            
            if profit_pct >= self.config["trailing_stop_activation"]:
                # New trailing stop price
                new_sl = managed.highest_price * (1 - managed.trailing_stop_distance / 100)
                
                if new_sl > (position.stop_loss or 0):
                    logger.info(f"📈 Trailing SL update: {position.stop_loss:.2f} → {new_sl:.2f}")
                    await self.executor.set_stop_loss(symbol, new_sl)
                    position.stop_loss = new_sl
        else:
            # SHORT position
            profit_pct = (position.entry_price - managed.lowest_price) / position.entry_price * 100
            
            if profit_pct >= self.config["trailing_stop_activation"]:
                new_sl = managed.lowest_price * (1 + managed.trailing_stop_distance / 100)
                
                if new_sl < (position.stop_loss or float('inf')):
                    logger.info(f"📉 Trailing SL update: {position.stop_loss:.2f} → {new_sl:.2f}")
                    await self.executor.set_stop_loss(symbol, new_sl)
                    position.stop_loss = new_sl
    
    async def close_position(self, symbol: str, reason: str = "") -> Optional[TradeResult]:
        """Zamknij pojedynczą pozycję"""
        if symbol not in self.positions:
            return None
        
        logger.info(f"📤 Closing {symbol}: {reason}")
        
        result = await self.executor.close_position(symbol)
        
        if result.success:
            del self.positions[symbol]
        
        return result
    
    async def close_all_positions(self, reason: str = ""):
        """Zamknij wszystkie pozycje"""
        for symbol in list(self.positions.keys()):
            await self.close_position(symbol, reason)
    
    def _pair_to_symbol(self, pair: str) -> str:
        """Konwertuj Binance pair na Drift symbol"""
        pair = pair.upper()
        if "BTC" in pair:
            return "BTC-PERP"
        elif "ETH" in pair:
            return "ETH-PERP"
        elif "SOL" in pair:
            return "SOL-PERP"
        return pair
    
    def get_status(self) -> Dict[str, Any]:
        """Pobierz status managera"""
        return {
            "running": self.running,
            "positions_count": len(self.positions),
            "positions": [
                {
                    "symbol": mp.position.symbol,
                    "side": mp.position.side.value,
                    "size": mp.position.size,
                    "entry": mp.position.entry_price,
                    "sl": mp.position.stop_loss,
                    "tp": mp.position.take_profit,
                    "opened_at": mp.opened_at.isoformat(),
                }
                for mp in self.positions.values()
            ]
        }
