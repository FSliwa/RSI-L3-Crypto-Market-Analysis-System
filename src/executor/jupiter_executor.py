"""
Jupiter Perps Executor
======================
Wykonuje transakcje perpetual na Jupiter Perps (Solana).

Jupiter Perps to największa platforma perps na Solanie:
- BTC, ETH, SOL perpetuals
- Do 100x leverage
- Oracle-based pricing (Pyth)
- Niskie opłaty

Dokumentacja: https://station.jup.ag/guides/perpetual-exchange
"""

import os
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
import aiohttp
import base58

from .base_executor import (
    BaseExecutor, Position, Order, TradeResult,
    OrderSide, OrderType, PositionStatus
)
from .wallet import SolanaWallet

logger = logging.getLogger(__name__)

# Jupiter Perps API
JUPITER_PERPS_API = "https://perps-api.jup.ag"

# Market MINT addresses (Jupiter Perps)
# These are the actual token mint addresses for each market
MARKET_MINTS = {
    "SOL": "So11111111111111111111111111111111111111112",
    "ETH": "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",  # Wormhole ETH
    "BTC": "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh",  # Wormhole BTC
}

JUPITER_MARKETS = {
    "BTC-PERP": {
        "symbol": "BTC",
        "pool": "BTC-USD",
        "mint": "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh",
        "min_leverage": 1.1,
        "max_leverage": 100,
        "maintenance_margin": 0.01,  # 1%
        "max_position_usd": 2_000_000,
    },
    "ETH-PERP": {
        "symbol": "ETH", 
        "pool": "ETH-USD",
        "mint": "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",
        "min_leverage": 1.1,
        "max_leverage": 100,
        "maintenance_margin": 0.01,  # 1%
        "max_position_usd": 1_000_000,
    },
    "SOL-PERP": {
        "symbol": "SOL",
        "pool": "SOL-USD",
        "mint": "So11111111111111111111111111111111111111112",
        "min_leverage": 1.1,
        "max_leverage": 100,
        "maintenance_margin": 0.01,  # 1%
        "max_position_usd": 500_000,
    },
}

# Map from Binance symbols
SYMBOL_MAP = {
    "BTCUSDT": "BTC-PERP",
    "ETHUSDT": "ETH-PERP",
    "SOLUSDT": "SOL-PERP",
}


class JupiterPerpsExecutor(BaseExecutor):
    """
    Executor dla Jupiter Perps.
    
    SYSTEM MARGIN I LIKWIDACJI:
    ===========================
    
    Jupiter Perps używa ISOLATED MARGIN:
    - Każda pozycja ma osobny margin (collateral)
    - Likwidacja jednej pozycji NIE wpływa na inne
    
    MARGIN CALCULATION:
    - Initial Margin = Position Size / Leverage
    - Maintenance Margin = Position Size * 1% (0.01)
    
    LIQUIDATION PRICE:
    - LONG: Liq Price = Entry * (1 - 1/Leverage + Maintenance)
    - SHORT: Liq Price = Entry * (1 + 1/Leverage - Maintenance)
    
    Przykład LONG BTC @ $100,000 z 10x leverage:
    - Initial Margin = $10,000 / 10 = $1,000 USDC
    - Maintenance = $10,000 * 1% = $100
    - Liq Price = 100,000 * (1 - 0.1 + 0.01) = $91,000
    - Czyli przy spadku 9% następuje likwidacja
    
    Przykład SHORT ETH @ $3,000 z 5x leverage:
    - Initial Margin = $3,000 / 5 = $600 USDC
    - Maintenance = $3,000 * 1% = $30
    - Liq Price = 3,000 * (1 + 0.2 - 0.01) = $3,570
    - Czyli przy wzroście 19% następuje likwidacja
    
    FEES:
    - Open/Close: 0.06% (6 bps)
    - Hourly Borrow: ~0.01% (zależy od utilization)
    
    Wymaga:
    - PRIVATE_KEY w .env (z Phantom)
    - RPC_URL w .env (Helius)
    - Deposit USDC na Jupiter Perps (https://jup.ag/perps)
    """
    
    # =========================================================================
    # KONFIGURACJA DŹWIGNI
    # =========================================================================
    DEFAULT_LEVERAGE = 100  # 100x - maksymalna dźwignia Jupiter Perps
    
    # Przy 100x leverage:
    # - LONG: likwidacja przy ~-0.99% (Entry * 0.9901)
    # - SHORT: likwidacja przy ~+1.01% (Entry * 1.0101)
    # - WYMAGA BARDZO PRECYZYJNYCH SL! (<0.5%)
    
    def __init__(self, wallet: SolanaWallet, leverage: int = None):
        """
        Args:
            wallet: SolanaWallet z kluczem z Phantom
            leverage: Dźwignia (domyślnie 3x)
        """
        super().__init__(wallet)
        self.leverage = leverage or self.DEFAULT_LEVERAGE
        self.session: Optional[aiohttp.ClientSession] = None
        self.positions_cache: Dict[str, Position] = {}
        
        logger.info(f"📊 Jupiter Perps Executor initialized (Leverage: {self.leverage}x)")
        self._log_margin_info()
    
    def _log_margin_info(self):
        """Log informacje o margin dla ustawionej dźwigni"""
        lev = self.leverage
        maint = 0.01  # 1%
        
        # LONG liquidation distance
        long_liq_pct = (1 - 1/lev + maint) * 100 - 100
        # SHORT liquidation distance  
        short_liq_pct = (1 + 1/lev - maint) * 100 - 100
        
        logger.info(f"   💰 Margin Info for {lev}x leverage:")
        logger.info(f"      LONG:  Liquidation at {long_liq_pct:.1f}% drop")
        logger.info(f"      SHORT: Liquidation at +{short_liq_pct:.1f}% rise")
        logger.info(f"      Maintenance Margin: 1%")
        logger.info(f"      ⚠️ UWAGA: Przy 20x SL musi być < 4%!")
        
    async def connect(self) -> bool:
        """Połącz się z Jupiter Perps API"""
        try:
            # Connect wallet first
            if not self.wallet.client:
                await self.wallet.connect()
            
            # Create HTTP session
            self.session = aiohttp.ClientSession()
            
            # Test API connection - use market-stats endpoint
            # Markets supported: BTC, ETH, SOL (via mint addresses)
            btc_mint = "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh"
            async with self.session.get(
                f"{JUPITER_PERPS_API}/v1/market-stats",
                params={"mint": btc_mint}
            ) as resp:
                if resp.status == 200:
                    stats = await resp.json()
                    btc_price = float(stats.get("price", 0))
                    logger.info(f"✅ Connected to Jupiter Perps (BTC: ${btc_price:,.2f})")
                    self.connected = True
                else:
                    logger.error(f"❌ Jupiter Perps API error: {resp.status}")
                    return False
            
            # Log account info
            info = await self.get_account_info()
            logger.info(f"   💵 Collateral: ${info.get('collateral', 0):.2f} USDC")
            logger.info(f"   📊 Open Positions: {info.get('positions_count', 0)}")
            
            return True
            
        except Exception as e:
            logger.error(f"❌ Failed to connect to Jupiter Perps: {e}")
            return False
    
    async def disconnect(self):
        """Rozłącz się"""
        try:
            if self.session:
                await self.session.close()
            await self.wallet.disconnect()
            self.connected = False
            logger.info("🔌 Disconnected from Jupiter Perps")
        except Exception as e:
            logger.error(f"Error disconnecting: {e}")
    
    async def get_account_info(self) -> Dict[str, Any]:
        """Pobierz informacje o koncie"""
        try:
            if not self.session:
                await self.connect()
            
            # Get positions and calculate collateral
            positions = await self.get_positions()
            
            total_collateral = 0
            total_unrealized_pnl = 0
            
            for pos in positions:
                total_collateral += pos.margin
                total_unrealized_pnl += pos.unrealized_pnl
            
            # Also get USDC balance from wallet
            usdc_balance = await self.wallet.get_usdc_balance()
            
            return {
                "collateral": usdc_balance,
                "used_margin": total_collateral,
                "unrealized_pnl": total_unrealized_pnl,
                "equity": usdc_balance + total_unrealized_pnl,
                "positions_count": len(positions),
            }
            
        except Exception as e:
            logger.error(f"❌ Failed to get account info: {e}")
            return {"collateral": 0, "equity": 0, "positions_count": 0}
    
    async def get_positions(self) -> List[Position]:
        """Pobierz otwarte pozycje"""
        positions = []
        
        try:
            if not self.session:
                await self.connect()
            
            # Jupiter Perps positions endpoint
            wallet_address = self.wallet.address
            
            async with self.session.get(
                f"{JUPITER_PERPS_API}/v1/positions",
                params={"walletAddress": wallet_address}
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    
                    for pos_data in data.get("dataList", []):
                        side = OrderSide.LONG if pos_data.get("side") == "long" else OrderSide.SHORT
                        
                        position = Position(
                            id=pos_data.get("id", ""),
                            symbol=pos_data.get("market", ""),
                            side=side,
                            size=float(pos_data.get("size", 0)),
                            entry_price=float(pos_data.get("entryPrice", 0)),
                            leverage=int(pos_data.get("leverage", self.leverage)),
                            margin=float(pos_data.get("collateral", 0)),
                            unrealized_pnl=float(pos_data.get("unrealizedPnl", 0)),
                            liquidation_price=float(pos_data.get("liquidationPrice", 0)),
                            status=PositionStatus.OPEN,
                        )
                        positions.append(position)
                        self.positions_cache[position.symbol] = position
            
            return positions
            
        except Exception as e:
            logger.error(f"❌ Failed to get positions: {e}")
            return []
    
    async def get_position(self, symbol: str) -> Optional[Position]:
        """Pobierz pozycję dla danego symbolu"""
        symbol = self._normalize_symbol(symbol)
        
        # Refresh positions
        await self.get_positions()
        
        return self.positions_cache.get(symbol)
    
    async def open_position(
        self,
        symbol: str,
        side: OrderSide,
        size: float,
        leverage: int = None,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None
    ) -> TradeResult:
        """
        Otwórz pozycję perpetual na Jupiter Perps.
        
        Args:
            symbol: np. "BTC-PERP" lub "BTCUSDT"
            side: OrderSide.LONG lub OrderSide.SHORT
            size: Wielkość w jednostkach base asset (np. 0.01 BTC)
            leverage: Dźwignia (domyślnie self.leverage = 3x)
            stop_loss: Cena SL (opcjonalne)
            take_profit: Cena TP (opcjonalne)
        """
        try:
            if not self.connected:
                await self.connect()
            
            symbol = self._normalize_symbol(symbol)
            market_info = JUPITER_MARKETS.get(symbol)
            
            if not market_info:
                return TradeResult(success=False, error=f"Unknown market: {symbol}")
            
            use_leverage = leverage or self.leverage
            
            # Validate leverage
            if use_leverage > market_info["max_leverage"]:
                use_leverage = market_info["max_leverage"]
                logger.warning(f"⚠️ Leverage capped to {use_leverage}x (max for {symbol})")
            
            # Get current price
            current_price = await self.get_market_price(symbol)
            
            if current_price <= 0:
                return TradeResult(success=False, error="Failed to get market price")
            
            # Calculate margin required
            position_value_usd = size * current_price
            margin_required = position_value_usd / use_leverage
            
            # Calculate liquidation price
            liq_price = self.calculate_liquidation_price(
                entry_price=current_price,
                side=side,
                leverage=use_leverage,
                maintenance_margin=market_info["maintenance_margin"]
            )
            
            logger.info(f"📤 Opening {side.value.upper()} {size} {symbol}")
            logger.info(f"   💰 Margin: ${margin_required:.2f} | Leverage: {use_leverage}x")
            logger.info(f"   ⚠️ Liquidation Price: ${liq_price:.2f}")
            
            # Build and sign transaction
            # Jupiter Perps uses their SDK for transactions
            
            from solders.transaction import Transaction
            from solders.message import Message
            from solders.instruction import Instruction
            from solders.pubkey import Pubkey
            
            # Get transaction from Jupiter API
            order_params = {
                "wallet": self.wallet.address,
                "market": market_info["pool"],
                "side": side.value,
                "size": str(size),
                "leverage": str(use_leverage),
                "collateral": str(margin_required),
            }
            
            if stop_loss:
                order_params["stopLoss"] = str(stop_loss)
            if take_profit:
                order_params["takeProfit"] = str(take_profit)
            
            # Jupiter Perps uses /positions/increase for opening positions
            async with self.session.post(
                f"{JUPITER_PERPS_API}/v1/positions/increase",
                json=order_params
            ) as resp:
                if resp.status != 200:
                    error_text = await resp.text()
                    return TradeResult(success=False, error=f"API error: {error_text}")
                
                tx_data = await resp.json()
            
            # Sign and send transaction
            serialized_tx = base58.b58decode(tx_data["transaction"])
            
            # Sign with wallet
            signed_tx = self.wallet.keypair.sign_message(serialized_tx)
            
            # Send transaction
            tx_sig = await self.wallet.client.send_raw_transaction(
                bytes(signed_tx),
                opts={"skip_preflight": False}
            )
            
            # Wait for confirmation
            await self.wallet.client.confirm_transaction(tx_sig.value)
            
            logger.info(f"✅ Position opened @ ${current_price:.2f}")
            logger.info(f"   🔗 TX: {str(tx_sig.value)[:16]}...")
            
            # Cache position
            position = Position(
                id=str(tx_sig.value),
                symbol=symbol,
                side=side,
                size=size,
                entry_price=current_price,
                leverage=use_leverage,
                margin=margin_required,
                liquidation_price=liq_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                opened_at=datetime.now(timezone.utc),
            )
            self.positions_cache[symbol] = position
            
            return TradeResult(
                success=True,
                tx_signature=str(tx_sig.value),
                position_id=str(tx_sig.value),
                fill_price=current_price,
                fill_size=size,
                fees=position_value_usd * 0.0006,  # 0.06% fee
            )
            
        except Exception as e:
            logger.error(f"❌ Failed to open position: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def close_position(
        self,
        symbol: str,
        size: Optional[float] = None
    ) -> TradeResult:
        """Zamknij pozycję"""
        try:
            if not self.connected:
                await self.connect()
            
            symbol = self._normalize_symbol(symbol)
            position = await self.get_position(symbol)
            
            if not position:
                return TradeResult(success=False, error="No position to close")
            
            close_size = size if size else position.size
            current_price = await self.get_market_price(symbol)
            
            logger.info(f"📤 Closing {close_size} {symbol}")
            
            # Build close order using /positions/decrease
            close_params = {
                "wallet": self.wallet.address,
                "market": JUPITER_MARKETS[symbol]["pool"],
                "size": str(close_size),
                "positionId": position.id,
            }
            
            async with self.session.post(
                f"{JUPITER_PERPS_API}/v1/positions/decrease",
                json=close_params
            ) as resp:
                if resp.status != 200:
                    error_text = await resp.text()
                    return TradeResult(success=False, error=f"API error: {error_text}")
                
                tx_data = await resp.json()
            
            # Sign and send
            serialized_tx = base58.b58decode(tx_data["transaction"])
            signed_tx = self.wallet.keypair.sign_message(serialized_tx)
            
            tx_sig = await self.wallet.client.send_raw_transaction(bytes(signed_tx))
            await self.wallet.client.confirm_transaction(tx_sig.value)
            
            # Calculate PnL
            if position.side == OrderSide.LONG:
                pnl = (current_price - position.entry_price) * close_size
            else:
                pnl = (position.entry_price - current_price) * close_size
            
            logger.info(f"✅ Position closed @ ${current_price:.2f}")
            logger.info(f"   💵 PnL: ${pnl:.2f} ({pnl/position.margin*100:.1f}%)")
            
            # Remove from cache if fully closed
            if close_size >= position.size:
                self.positions_cache.pop(symbol, None)
            
            return TradeResult(
                success=True,
                tx_signature=str(tx_sig.value),
                fill_price=current_price,
                fill_size=close_size,
            )
            
        except Exception as e:
            logger.error(f"❌ Failed to close position: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def set_stop_loss(self, symbol: str, price: float) -> TradeResult:
        """Ustaw stop loss"""
        try:
            symbol = self._normalize_symbol(symbol)
            position = await self.get_position(symbol)
            
            if not position:
                return TradeResult(success=False, error="No position for SL")
            
            logger.info(f"⚙️ Setting SL for {symbol} @ ${price:.2f}")
            
            # Jupiter Perps SL/TP through /tpsl endpoint
            sl_params = {
                "walletAddress": self.wallet.address,
                "positionPubkey": position.id,
                "stopLossPrice": str(price),
            }
            
            async with self.session.post(
                f"{JUPITER_PERPS_API}/v1/tpsl",
                json=sl_params
            ) as resp:
                if resp.status == 200:
                    logger.info(f"✅ Stop Loss set @ ${price:.2f}")
                    position.stop_loss = price
                    return TradeResult(success=True)
                else:
                    error = await resp.text()
                    return TradeResult(success=False, error=error)
                    
        except Exception as e:
            logger.error(f"❌ Failed to set SL: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def set_take_profit(self, symbol: str, price: float) -> TradeResult:
        """Ustaw take profit"""
        try:
            symbol = self._normalize_symbol(symbol)
            position = await self.get_position(symbol)
            
            if not position:
                return TradeResult(success=False, error="No position for TP")
            
            logger.info(f"⚙️ Setting TP for {symbol} @ ${price:.2f}")
            
            # Jupiter Perps TP through /tpsl endpoint
            tp_params = {
                "walletAddress": self.wallet.address,
                "positionPubkey": position.id,
                "takeProfitPrice": str(price),
            }
            
            async with self.session.post(
                f"{JUPITER_PERPS_API}/v1/tpsl",
                json=tp_params
            ) as resp:
                if resp.status == 200:
                    logger.info(f"✅ Take Profit set @ ${price:.2f}")
                    position.take_profit = price
                    return TradeResult(success=True)
                else:
                    error = await resp.text()
                    return TradeResult(success=False, error=error)
                    
        except Exception as e:
            logger.error(f"❌ Failed to set TP: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def get_market_price(self, symbol: str) -> float:
        """Pobierz aktualną cenę z Jupiter Perps (Pyth oracle)"""
        try:
            symbol = self._normalize_symbol(symbol)
            market_info = JUPITER_MARKETS.get(symbol)
            
            if not market_info:
                logger.error(f"Unknown market: {symbol}")
                return 0.0
            
            mint = market_info.get("mint")
            
            async with self.session.get(
                f"{JUPITER_PERPS_API}/v1/market-stats",
                params={"mint": mint}
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return float(data.get("price", 0))
            
            return 0.0
            
        except Exception as e:
            logger.error(f"❌ Failed to get price: {e}")
            return 0.0
    
    async def get_funding_rate(self, symbol: str) -> float:
        """Pobierz funding rate (Jupiter Perps nie ma dedykowanego endpointu - zwraca 0)"""
        # Jupiter Perps funding rates are included in position data
        # For now return 0, actual funding is calculated on-chain
        return 0.0
    
    def calculate_liquidation_price(
        self,
        entry_price: float,
        side: OrderSide,
        leverage: int,
        maintenance_margin: float = 0.01
    ) -> float:
        """
        Oblicz cenę likwidacji dla Jupiter Perps.
        
        Formula:
        LONG:  Liq = Entry * (1 - 1/Leverage + MaintenanceMargin)
        SHORT: Liq = Entry * (1 + 1/Leverage - MaintenanceMargin)
        
        Przykłady przy 3x leverage:
        - LONG BTC @ $100,000: Liq = $100,000 * (1 - 0.333 + 0.01) = $67,700
        - SHORT BTC @ $100,000: Liq = $100,000 * (1 + 0.333 - 0.01) = $132,300
        """
        if side == OrderSide.LONG:
            liq_price = entry_price * (1 - (1 / leverage) + maintenance_margin)
        else:
            liq_price = entry_price * (1 + (1 / leverage) - maintenance_margin)
        
        return liq_price
    
    # ==========================================================================
    # Helper methods
    # ==========================================================================
    
    def _normalize_symbol(self, symbol: str) -> str:
        """Konwertuj symbol do formatu Jupiter"""
        symbol = symbol.upper()
        if symbol in SYMBOL_MAP:
            return SYMBOL_MAP[symbol]
        if symbol.endswith("-PERP"):
            return symbol
        return f"{symbol.replace('USDT', '').replace('USD', '')}-PERP"


# =============================================================================
# MARGIN & LEVERAGE REFERENCE
# =============================================================================
"""
JUPITER PERPS - MARGIN & LEVERAGE GUIDE
========================================

1. LEVERAGE OPTIONS:
   - Minimum: 1.1x
   - Maximum: 100x (BTC/ETH), 50x (altcoins)
   - Bot default: 3x (bezpieczne)

2. MARGIN TYPES:
   - ISOLATED MARGIN (Jupiter używa tego)
   - Każda pozycja ma osobny collateral
   - Likwidacja jednej NIE wpływa na inne

3. LIQUIDATION FORMULA:
   
   LONG:  Liq_Price = Entry × (1 - 1/Leverage + 0.01)
   SHORT: Liq_Price = Entry × (1 + 1/Leverage - 0.01)
   
   Przykłady dla różnych dźwigni (LONG):
   ┌──────────┬─────────────────────────────┐
   │ Leverage │ Likwidacja przy spadku o:   │
   ├──────────┼─────────────────────────────┤
   │ 2x       │ -49% (bardzo bezpieczne)    │
   │ 3x       │ -32% (bezpieczne)           │
   │ 5x       │ -19% (umiarkowane)          │
   │ 10x      │ -9%  (ryzykowne)            │
   │ 20x      │ -4%  (bardzo ryzykowne)     │
   │ 50x      │ -1%  (ekstremalne)          │
   │ 100x     │ -0%  (natychmiastowa lik.)  │
   └──────────┴─────────────────────────────┘

4. RECOMMENDED SETTINGS FOR BOT:
   - Leverage: 3x (domyślne)
   - SL: 1.5x ATR (~2-5% od entry)
   - TP: 3.0x ATR (~4-10% od entry)
   - Risk per trade: 1% konta
   
   Przy 3x leverage i 1% risk:
   - Maksymalna strata = 1% × 3 = 3% equity
   - Likwidacja możliwa dopiero przy -32%
   - SL (1.5x ATR) zawsze wywoła się przed likwidacją

5. FEES:
   - Open/Close: 0.06% (6 bps)
   - Hourly Borrow: ~0.01% (depends on utilization)
   - Funding: Variable (like traditional perps)
"""
