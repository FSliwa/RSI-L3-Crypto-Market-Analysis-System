"""
PHANTOM RSI L3 Trading Bot
==========================
Kompletny system tradingowy:
1. Generuje sygnały z RSI + L3 Orderbook (Binance data)
2. Wykonuje transakcje na Drift Protocol (Solana perps)
3. Używa secret key z Phantom Wallet

Usage:
    # Ustaw zmienne w .env:
    # PHANTOM_SECRET_KEY=twój_klucz_z_phantom
    # SOLANA_RPC_URL=https://twój-rpc-url
    # SUPABASE_URL=...
    # SUPABASE_SERVICE_ROLE_KEY=...
    
    python main.py
    
    # Lub tylko sygnały (bez tradingu):
    python main.py --signals-only
"""

import asyncio
import argparse
import logging
import signal
import sys
from datetime import datetime, timezone

# Signal generator
from bot import ImprovedRSIL3Bot
from config import ImprovedSettings

# Executor - import only if needed
# from executor import SolanaWallet, JupiterPerpsExecutor, PositionManager

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('phantom_rsi_l3.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class PhantomRSIL3TradingBot:
    """
    Główny bot łączący:
    - RSI L3 Signal Generator (dane z Binance)
    - Jupiter Perps Executor (transakcje na Solana)
    - Position Manager (zarządzanie pozycjami)
    """
    
    # Domyślna dźwignia: 100x (maksymalna)
    DEFAULT_LEVERAGE = 100
    
    def __init__(self, execute_trades: bool = True, leverage: int = None):
        """
        Args:
            execute_trades: True = wykonuj transakcje, False = tylko sygnały
            leverage: Dźwignia (domyślnie 3x)
        """
        self.execute_trades = execute_trades
        self.leverage = leverage or self.DEFAULT_LEVERAGE
        self.settings = ImprovedSettings()
        
        # Import executor only if needed
        if execute_trades:
            from executor import SolanaWallet, JupiterPerpsExecutor, PositionManager
            self.SolanaWallet = SolanaWallet
            self.JupiterPerpsExecutor = JupiterPerpsExecutor
            self.PositionManager = PositionManager
        
        # Components
        self.signal_bot = None
        self.wallet = None
        self.executor = None
        self.position_manager = None
        
        # Running flag
        self.running = False
        
        logger.info("=" * 80)
        logger.info("🚀 PHANTOM RSI L3 Trading Bot (Jupiter Perps)")
        logger.info("=" * 80)
        logger.info(f"   Mode: {'LIVE TRADING' if execute_trades else 'SIGNALS ONLY'}")
        logger.info(f"   Leverage: {self.leverage}x")
        logger.info("=" * 80)
    
    async def start(self):
        """Uruchom bota"""
        try:
            # 1. Initialize signal generator
            logger.info("📊 Initializing RSI L3 Signal Generator...")
            self.signal_bot = ImprovedRSIL3Bot(pairs=self.settings.TRADING_PAIRS)
            
            # 2. Initialize executor (if trading enabled)
            if self.execute_trades:
                logger.info("💰 Initializing Jupiter Perps Executor...")
                
                self.wallet = self.SolanaWallet()
                self.executor = self.JupiterPerpsExecutor(self.wallet, leverage=self.leverage)
                
                # Position manager config
                pm_config = {
                    "risk_per_trade": self.settings.RISK_PER_TRADE,
                    "max_positions": 2,
                    "max_position_size_usd": 1000,
                    "use_atr_sl_tp": True,
                    "sl_atr_multiplier": self.settings.SL_MULTIPLIER_BASE,
                    "tp_atr_multiplier": self.settings.TP_MULTIPLIER_BASE,
                    "trailing_stop_enabled": False,
                    "max_hold_time_minutes": self.settings.MAX_HOLD_TIME_MINUTES,
                    "leverage": self.leverage,
                }
                
                self.position_manager = self.PositionManager(self.executor, pm_config)
                await self.position_manager.start()
                
                # Log balances
                sol_balance = await self.wallet.get_sol_balance()
                usdc_balance = await self.wallet.get_usdc_balance()
                logger.info(f"   💵 SOL: {sol_balance:.4f} | USDC: {usdc_balance:.2f}")
            
            # 3. Hook signal callback
            self.signal_bot.on_signal = self._on_signal
            
            # 4. Start signal bot
            self.running = True
            logger.info("✅ Bot started! Waiting for signals...")
            
            await self.signal_bot.start()
            
        except Exception as e:
            logger.error(f"❌ Failed to start: {e}")
            await self.stop()
            raise
    
    async def _on_signal(self, signal: dict):
        """
        Callback wywoływany gdy RSI L3 wygeneruje sygnał.
        
        Args:
            signal: Dict z danymi sygnału (pair, signal_type, entry_price, sl, tp, atr, etc.)
        """
        try:
            logger.info(f"📨 New signal: {signal.get('signal_type')} {signal.get('pair')}")
            
            if not self.execute_trades:
                logger.info("   ⏸️ Signals-only mode - not executing")
                return
            
            if not self.position_manager:
                logger.warning("   ⚠️ Position manager not initialized")
                return
            
            # Process signal through position manager
            result = await self.position_manager.process_signal(signal)
            
            if result and result.success:
                logger.info(f"   ✅ Trade executed: {result}")
            elif result:
                logger.warning(f"   ⚠️ Trade failed: {result.error}")
            else:
                logger.info("   ℹ️ Signal skipped (conditions not met)")
                
        except Exception as e:
            logger.error(f"❌ Error processing signal: {e}")
    
    async def stop(self):
        """Zatrzymaj bota"""
        logger.info("🛑 Stopping bot...")
        self.running = False
        
        # Stop components in reverse order
        if self.position_manager:
            await self.position_manager.stop()
        
        if self.signal_bot:
            await self.signal_bot.stop()
        
        logger.info("✅ Bot stopped")
    
    def get_status(self) -> dict:
        """Pobierz status bota"""
        status = {
            "running": self.running,
            "mode": "live" if self.execute_trades else "signals_only",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        
        if self.position_manager:
            status["positions"] = self.position_manager.get_status()
        
        return status


async def main():
    """Entry point"""
    # Parse arguments
    parser = argparse.ArgumentParser(description="Phantom RSI L3 Trading Bot (Jupiter Perps)")
    parser.add_argument(
        "--signals-only", 
        action="store_true",
        help="Only generate signals, don't execute trades"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true", 
        help="Alias for --signals-only"
    )
    parser.add_argument(
        "--leverage",
        type=int,
        default=100,
        help="Leverage for trading (default: 100x)"
    )
    args = parser.parse_args()
    
    execute_trades = not (args.signals_only or args.dry_run)
    
    # Create bot
    bot = PhantomRSIL3TradingBot(execute_trades=execute_trades, leverage=args.leverage)
    
    # Handle shutdown
    def shutdown_handler(sig, frame):
        logger.info(f"Received signal {sig}")
        asyncio.create_task(bot.stop())
        sys.exit(0)
    
    signal.signal(signal.SIGINT, shutdown_handler)
    signal.signal(signal.SIGTERM, shutdown_handler)
    
    # Run
    try:
        await bot.start()
    except KeyboardInterrupt:
        await bot.stop()
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        await bot.stop()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
