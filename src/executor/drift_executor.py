"""
Drift Protocol Executor
=======================
Wykonuje transakcje perpetual na Drift Protocol (Solana).

Drift to najpopularniejsza platforma perps na Solanie:
- BTC-PERP, ETH-PERP, SOL-PERP i więcej
- Do 10x leverage
- Cross-margin i isolated margin
- Niskie opłaty (0.1% taker, 0% maker)

Dokumentacja: https://docs.drift.trade/
SDK: https://github.com/drift-labs/driftpy
"""

import os
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from .base_executor import (
    BaseExecutor, Position, Order, TradeResult,
    OrderSide, OrderType, PositionStatus
)
from .wallet import SolanaWallet

logger = logging.getLogger(__name__)

# Drift market indices
DRIFT_MARKETS = {
    "BTC-PERP": 0,
    "ETH-PERP": 1,
    "SOL-PERP": 2,
}

# Map from Binance symbols
SYMBOL_MAP = {
    "BTCUSDT": "BTC-PERP",
    "ETHUSDT": "ETH-PERP",
    "SOLUSDT": "SOL-PERP",
}


class DriftExecutor(BaseExecutor):
    """
    Executor dla Drift Protocol.
    
    Wymaga:
    - PHANTOM_SECRET_KEY w .env
    - SOLANA_RPC_URL w .env (zalecane: Helius lub QuickNode)
    - Deposit USDC na Drift (https://app.drift.trade)
    
    Usage:
        wallet = SolanaWallet()
        executor = DriftExecutor(wallet)
        await executor.connect()
        
        # Open long BTC position
        result = await executor.open_position(
            symbol="BTC-PERP",
            side=OrderSide.LONG,
            size=0.01,  # 0.01 BTC
            leverage=5,
            stop_loss=95000,
            take_profit=105000
        )
    """
    
    def __init__(self, wallet: SolanaWallet):
        super().__init__(wallet)
        self.drift_client = None
        self.user_account = None
        
    async def connect(self) -> bool:
        """Połącz się z Drift Protocol"""
        try:
            # Import driftpy
            from driftpy.drift_client import DriftClient
            from driftpy.accounts import get_perp_market_account
            from driftpy.constants.config import configs
            from anchorpy import Wallet
            
            # Connect wallet first
            if not self.wallet.client:
                await self.wallet.connect()
            
            # Create Drift client
            config = configs["mainnet"]
            
            # Create anchorpy wallet from keypair
            anchor_wallet = Wallet(self.wallet.keypair)
            
            self.drift_client = DriftClient(
                self.wallet.client,
                anchor_wallet,
                env="mainnet",
            )
            
            # Subscribe to account updates
            await self.drift_client.subscribe()
            
            # Get user account
            self.user_account = self.drift_client.get_user()
            
            self.connected = True
            logger.info("✅ Connected to Drift Protocol")
            
            # Log account info
            info = await self.get_account_info()
            logger.info(f"   💰 Equity: ${info['equity']:.2f} USDC")
            logger.info(f"   📊 Free Collateral: ${info['free_collateral']:.2f} USDC")
            
            return True
            
        except ImportError:
            logger.error("❌ driftpy not installed! Run: pip install driftpy")
            return False
        except Exception as e:
            logger.error(f"❌ Failed to connect to Drift: {e}")
            return False
    
    async def disconnect(self):
        """Rozłącz się z Drift"""
        try:
            if self.drift_client:
                await self.drift_client.unsubscribe()
            await self.wallet.disconnect()
            self.connected = False
            logger.info("🔌 Disconnected from Drift")
        except Exception as e:
            logger.error(f"Error disconnecting: {e}")
    
    async def get_account_info(self) -> Dict[str, Any]:
        """Pobierz informacje o koncie Drift"""
        try:
            if not self.connected:
                await self.connect()
            
            user = self.drift_client.get_user()
            
            # Get USDC balance (collateral)
            total_collateral = user.get_total_collateral() / 1e6  # USDC has 6 decimals
            free_collateral = user.get_free_collateral() / 1e6
            unrealized_pnl = user.get_unrealized_pnl(True) / 1e6
            
            return {
                "equity": total_collateral + unrealized_pnl,
                "total_collateral": total_collateral,
                "free_collateral": free_collateral,
                "unrealized_pnl": unrealized_pnl,
                "margin_ratio": user.get_margin_ratio() if hasattr(user, 'get_margin_ratio') else 0,
            }
            
        except Exception as e:
            logger.error(f"❌ Failed to get account info: {e}")
            return {"equity": 0, "free_collateral": 0, "unrealized_pnl": 0}
    
    async def get_positions(self) -> List[Position]:
        """Pobierz wszystkie otwarte pozycje"""
        positions = []
        
        try:
            if not self.connected:
                await self.connect()
            
            user = self.drift_client.get_user()
            perp_positions = user.get_perp_positions()
            
            for perp_pos in perp_positions:
                if perp_pos.base_asset_amount == 0:
                    continue  # Skip empty positions
                
                # Determine side
                is_long = perp_pos.base_asset_amount > 0
                side = OrderSide.LONG if is_long else OrderSide.SHORT
                
                # Get market name
                market_index = perp_pos.market_index
                symbol = self._market_index_to_symbol(market_index)
                
                # Calculate values
                size = abs(perp_pos.base_asset_amount) / 1e9  # Base precision
                entry_price = abs(perp_pos.quote_entry_amount / perp_pos.base_asset_amount) if perp_pos.base_asset_amount != 0 else 0
                
                # Get current price for PnL
                current_price = await self.get_market_price(symbol)
                
                if is_long:
                    unrealized_pnl = (current_price - entry_price) * size
                else:
                    unrealized_pnl = (entry_price - current_price) * size
                
                positions.append(Position(
                    id=f"drift-{market_index}-{perp_pos.base_asset_amount}",
                    symbol=symbol,
                    side=side,
                    size=size,
                    entry_price=entry_price,
                    leverage=1,  # Cross margin - effective leverage varies
                    margin=0,
                    unrealized_pnl=unrealized_pnl,
                    status=PositionStatus.OPEN,
                ))
            
            return positions
            
        except Exception as e:
            logger.error(f"❌ Failed to get positions: {e}")
            return []
    
    async def get_position(self, symbol: str) -> Optional[Position]:
        """Pobierz pozycję dla danego symbolu"""
        symbol = self._normalize_symbol(symbol)
        positions = await self.get_positions()
        
        for pos in positions:
            if pos.symbol == symbol:
                return pos
        
        return None
    
    async def open_position(
        self,
        symbol: str,
        side: OrderSide,
        size: float,
        leverage: int = 1,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None
    ) -> TradeResult:
        """
        Otwórz pozycję perpetual na Drift.
        
        Args:
            symbol: np. "BTC-PERP" lub "BTCUSDT"
            side: OrderSide.LONG lub OrderSide.SHORT
            size: Wielkość w jednostkach base asset (np. 0.01 BTC)
            leverage: Nieużywane w cross-margin (Drift automatycznie)
            stop_loss: Cena SL (opcjonalne)
            take_profit: Cena TP (opcjonalne)
        """
        try:
            if not self.connected:
                await self.connect()
            
            from driftpy.types import PositionDirection, OrderType as DriftOrderType
            from driftpy.constants.numeric_constants import BASE_PRECISION
            
            symbol = self._normalize_symbol(symbol)
            market_index = self._symbol_to_market_index(symbol)
            
            # Direction
            direction = PositionDirection.Long() if side == OrderSide.LONG else PositionDirection.Short()
            
            # Size in base precision (1e9)
            base_amount = int(size * BASE_PRECISION)
            
            logger.info(f"📤 Opening {side.value.upper()} {size} {symbol}")
            
            # Place market order
            tx_sig = await self.drift_client.place_perp_market_order(
                market_index=market_index,
                direction=direction,
                base_asset_amount=base_amount,
            )
            
            # Wait for confirmation
            await self.wallet.client.confirm_transaction(tx_sig)
            
            # Get fill price
            fill_price = await self.get_market_price(symbol)
            
            logger.info(f"✅ Position opened @ {fill_price:.2f}")
            
            # Set SL/TP if provided
            if stop_loss:
                await self.set_stop_loss(symbol, stop_loss)
            if take_profit:
                await self.set_take_profit(symbol, take_profit)
            
            return TradeResult(
                success=True,
                tx_signature=str(tx_sig),
                fill_price=fill_price,
                fill_size=size,
                fees=size * fill_price * 0.001,  # 0.1% taker fee estimate
            )
            
        except Exception as e:
            logger.error(f"❌ Failed to open position: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def close_position(
        self,
        symbol: str,
        size: Optional[float] = None
    ) -> TradeResult:
        """Zamknij pozycję (całą lub częściowo)"""
        try:
            if not self.connected:
                await self.connect()
            
            from driftpy.types import PositionDirection
            from driftpy.constants.numeric_constants import BASE_PRECISION
            
            symbol = self._normalize_symbol(symbol)
            market_index = self._symbol_to_market_index(symbol)
            
            # Get current position
            position = await self.get_position(symbol)
            if not position:
                return TradeResult(success=False, error="No position to close")
            
            # Determine close size
            close_size = size if size else position.size
            base_amount = int(close_size * BASE_PRECISION)
            
            # Close direction is opposite
            if position.side == OrderSide.LONG:
                direction = PositionDirection.Short()
            else:
                direction = PositionDirection.Long()
            
            logger.info(f"📤 Closing {close_size} {symbol} (was {position.side.value})")
            
            # Place reduce-only market order
            tx_sig = await self.drift_client.place_perp_market_order(
                market_index=market_index,
                direction=direction,
                base_asset_amount=base_amount,
                reduce_only=True,
            )
            
            await self.wallet.client.confirm_transaction(tx_sig)
            
            fill_price = await self.get_market_price(symbol)
            
            # Calculate PnL
            if position.side == OrderSide.LONG:
                pnl = (fill_price - position.entry_price) * close_size
            else:
                pnl = (position.entry_price - fill_price) * close_size
            
            logger.info(f"✅ Position closed @ {fill_price:.2f} | PnL: ${pnl:.2f}")
            
            return TradeResult(
                success=True,
                tx_signature=str(tx_sig),
                fill_price=fill_price,
                fill_size=close_size,
            )
            
        except Exception as e:
            logger.error(f"❌ Failed to close position: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def set_stop_loss(self, symbol: str, price: float) -> TradeResult:
        """Ustaw trigger order jako stop loss"""
        try:
            if not self.connected:
                await self.connect()
            
            from driftpy.types import PositionDirection, OrderType as DriftOrderType, OrderTriggerCondition
            from driftpy.constants.numeric_constants import PRICE_PRECISION
            
            symbol = self._normalize_symbol(symbol)
            market_index = self._symbol_to_market_index(symbol)
            
            position = await self.get_position(symbol)
            if not position:
                return TradeResult(success=False, error="No position for SL")
            
            # SL direction is opposite to position
            direction = PositionDirection.Short() if position.side == OrderSide.LONG else PositionDirection.Long()
            
            # Trigger condition
            trigger_condition = OrderTriggerCondition.Below() if position.side == OrderSide.LONG else OrderTriggerCondition.Above()
            
            trigger_price = int(price * PRICE_PRECISION)
            
            tx_sig = await self.drift_client.place_perp_order(
                market_index=market_index,
                direction=direction,
                order_type=DriftOrderType.TriggerMarket(),
                trigger_price=trigger_price,
                trigger_condition=trigger_condition,
                base_asset_amount=int(position.size * 1e9),
                reduce_only=True,
            )
            
            logger.info(f"✅ Stop Loss set @ {price:.2f}")
            
            return TradeResult(success=True, tx_signature=str(tx_sig))
            
        except Exception as e:
            logger.error(f"❌ Failed to set SL: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def set_take_profit(self, symbol: str, price: float) -> TradeResult:
        """Ustaw trigger order jako take profit"""
        try:
            if not self.connected:
                await self.connect()
            
            from driftpy.types import PositionDirection, OrderType as DriftOrderType, OrderTriggerCondition
            from driftpy.constants.numeric_constants import PRICE_PRECISION
            
            symbol = self._normalize_symbol(symbol)
            market_index = self._symbol_to_market_index(symbol)
            
            position = await self.get_position(symbol)
            if not position:
                return TradeResult(success=False, error="No position for TP")
            
            # TP direction is opposite to position
            direction = PositionDirection.Short() if position.side == OrderSide.LONG else PositionDirection.Long()
            
            # Trigger condition - TP triggers when price reaches target
            trigger_condition = OrderTriggerCondition.Above() if position.side == OrderSide.LONG else OrderTriggerCondition.Below()
            
            trigger_price = int(price * PRICE_PRECISION)
            
            tx_sig = await self.drift_client.place_perp_order(
                market_index=market_index,
                direction=direction,
                order_type=DriftOrderType.TriggerMarket(),
                trigger_price=trigger_price,
                trigger_condition=trigger_condition,
                base_asset_amount=int(position.size * 1e9),
                reduce_only=True,
            )
            
            logger.info(f"✅ Take Profit set @ {price:.2f}")
            
            return TradeResult(success=True, tx_signature=str(tx_sig))
            
        except Exception as e:
            logger.error(f"❌ Failed to set TP: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def get_market_price(self, symbol: str) -> float:
        """Pobierz aktualną cenę oracle"""
        try:
            symbol = self._normalize_symbol(symbol)
            market_index = self._symbol_to_market_index(symbol)
            
            oracle_price = self.drift_client.get_oracle_price_data(market_index)
            return oracle_price.price / 1e6  # Price precision
            
        except Exception as e:
            logger.error(f"❌ Failed to get price: {e}")
            return 0.0
    
    async def get_funding_rate(self, symbol: str) -> float:
        """Pobierz funding rate"""
        try:
            symbol = self._normalize_symbol(symbol)
            market_index = self._symbol_to_market_index(symbol)
            
            perp_market = self.drift_client.get_perp_market_account(market_index)
            
            # Funding rate in percent per hour
            funding_rate = perp_market.amm.last_funding_rate / 1e9 * 100
            return funding_rate
            
        except Exception as e:
            logger.error(f"❌ Failed to get funding rate: {e}")
            return 0.0
    
    # ==========================================================================
    # Helper methods
    # ==========================================================================
    
    def _normalize_symbol(self, symbol: str) -> str:
        """Konwertuj symbol do formatu Drift"""
        symbol = symbol.upper()
        if symbol in SYMBOL_MAP:
            return SYMBOL_MAP[symbol]
        if symbol.endswith("-PERP"):
            return symbol
        return f"{symbol.replace('USDT', '').replace('USD', '')}-PERP"
    
    def _symbol_to_market_index(self, symbol: str) -> int:
        """Konwertuj symbol na market index"""
        symbol = self._normalize_symbol(symbol)
        if symbol in DRIFT_MARKETS:
            return DRIFT_MARKETS[symbol]
        raise ValueError(f"Unknown market: {symbol}")
    
    def _market_index_to_symbol(self, market_index: int) -> str:
        """Konwertuj market index na symbol"""
        for symbol, idx in DRIFT_MARKETS.items():
            if idx == market_index:
                return symbol
        return f"UNKNOWN-{market_index}"
