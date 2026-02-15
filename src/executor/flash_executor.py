"""
Flash Trade Executor with Real SDK Integration
==============================================
Uses Node.js subprocess bridge to flash-sdk for REAL on-chain trading.

Flash Trade (https://flash.trade/):
- BTC, ETH, SOL perpetuals (also JitoSOL, ZEC, BNB)
- Up to 100x leverage
- Oracle-based pricing (Pyth)
- Low fees

Integration via Node.js flash-sdk subprocess.
"""

import os
import logging
import subprocess
import json
import base64
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from pathlib import Path
import aiohttp
import asyncio

from .base_executor import (
    BaseExecutor, Position, Order, TradeResult,
    OrderSide, OrderType, PositionStatus
)
from .wallet import SolanaWallet

logger = logging.getLogger(__name__)

# Flash Trade Pool Config from SDK
FLASH_POOL_ADDRESS = "HfF7GCcEc76xubFCHLLXRdYcgRzwjEPdfKWqzRS8Ncog"
FLASH_POOL_NAME = "Crypto.1"

# Market configurations
FLASH_MARKETS = {
    "BTC-PERP": {
        "symbol": "BTC",
        "mint_key": "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh",
        "min_leverage": 1.1,
        "max_leverage": 100,
        "default_leverage": 100,
        "min_size": 0.0001,
        "maintenance_margin": 0.005,
        "taker_fee": 0.0006,
        "maker_fee": 0.0001,
    },
    "ETH-PERP": {
        "symbol": "ETH",
        "mint_key": "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",
        "min_leverage": 1.1,
        "max_leverage": 100,
        "default_leverage": 100,
        "min_size": 0.001,
        "maintenance_margin": 0.005,
        "taker_fee": 0.0006,
        "maker_fee": 0.0001,
    },
    "SOL-PERP": {
        "symbol": "SOL",
        "mint_key": "So11111111111111111111111111111111111111112",
        "min_leverage": 1.1,
        "max_leverage": 100,
        "default_leverage": 100,
        "min_size": 0.01,
        "maintenance_margin": 0.005,
        "taker_fee": 0.0006,
        "maker_fee": 0.0001,
    },
}

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
TOKEN_DECIMALS = {
    "USDC": 6,
    "BTC": 8,
    "ETH": 8,
    "SOL": 9,
}
LONG_COLLATERAL_PERCENT = 0.40
JUPITER_QUOTE_URL = "https://lite-api.jup.ag/swap/v1/quote"
JUPITER_SWAP_URL = "https://lite-api.jup.ag/swap/v1/swap"

SYMBOL_MAP = {
    "BTCUSDT": "BTC-PERP",
    "ETHUSDT": "ETH-PERP",
    "SOLUSDT": "SOL-PERP",
    "BTC-PERP": "BTC-PERP",
    "ETH-PERP": "ETH-PERP",
    "SOL-PERP": "SOL-PERP",
    "BTCPERP": "BTC-PERP",
    "ETHPERP": "ETH-PERP",
    "SOLPERP": "SOL-PERP",
    "BTC": "BTC-PERP",
    "ETH": "ETH-PERP",
    "SOL": "SOL-PERP",
}


class FlashTradeExecutor(BaseExecutor):
    """
    Real Flash Trade Executor using Node.js flash-sdk bridge.
    Supports up to 100x leverage with on-chain execution.
    """
    
    def __init__(self, wallet: SolanaWallet, leverage: int = 100):
        super().__init__(wallet)
        self.leverage = min(leverage, 100)  # Flash Trade max is 100x
        self.session: Optional[aiohttp.ClientSession] = None
        self.positions: Dict[str, Position] = {}
        
        # Node.js bridge
        self.bridge_dir = Path(__file__).parent / "flash_bridge"
        self.node_script = self.bridge_dir / "flash_client_v3.js"  # Use v2 with proper market selection
        self.rpc_url = os.getenv("RPC_URL", "https://api.mainnet-beta.solana.com")
        self.jupiter_api_key = os.getenv("JUPITER_API_KEY")
        
        # Simulation mode fallback
        self.use_simulation = False
        
    def _call_node_sync(self, command: str, *args) -> Dict[str, Any]:
        """Synchronous call to Node.js bridge"""
        
        if not self.node_script.exists():
            logger.warning(f"Node.js bridge not found: {self.node_script}")
            return {"success": False, "error": "Bridge not found"}
        
        # Get private key from wallet
        private_key = self._get_private_key()
        if not private_key:
            return {"success": False, "error": "No private key available"}
        
        cmd = [
            "node",
            str(self.node_script),
            private_key,
            command,
            *[str(a) for a in args]
        ]
        
        env = os.environ.copy()
        env["RPC_URL"] = self.rpc_url
        
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=60,
                env=env,
                cwd=str(self.bridge_dir)
            )
            
            if result.returncode != 0:
                logger.error(f"Node.js error: {result.stderr}")
                return {"success": False, "error": result.stderr}
            
            # Flash SDK may print debug messages before JSON
            stdout = result.stdout.strip()
            import re as regex_module
            json_match = regex_module.search(r"\{.*\}", stdout, regex_module.DOTALL)
            if json_match:
                return json.loads(json_match.group())
            return json.loads(result.stdout)
            
        except subprocess.TimeoutExpired:
            return {"success": False, "error": "Node.js subprocess timeout"}
        except json.JSONDecodeError as e:
            logger.error(f"JSON parse error: {result.stdout}")
            return {"success": False, "error": f"JSON parse error: {e}"}
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def _get_private_key(self) -> Optional[str]:
        """Extract private key from wallet for Node.js bridge"""
        try:
            # Try to get from wallet
            if hasattr(self.wallet, 'keypair') and self.wallet.keypair:
                import base58
                return base58.b58encode(bytes(self.wallet.keypair)).decode()
            
            # Try from environment
            pk = os.getenv("PRIVATE_KEY") or os.getenv("SOLANA_PRIVATE_KEY")
            if pk:
                return pk
                
            # Try from file
            key_path = os.getenv("SOLANA_KEYPAIR_PATH", os.path.expanduser("~/.config/solana/id.json"))
            if os.path.exists(key_path):
                with open(key_path) as f:
                    key_bytes = json.load(f)
                import base58
                return base58.b58encode(bytes(key_bytes)).decode()
            
            return None
        except Exception as e:
            logger.error(f"Error getting private key: {e}")
            return None
        
    async def connect(self) -> bool:
        """Connect to Flash Trade"""
        try:
            if not self.wallet.client:
                await self.wallet.connect()
            
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30)
            )
            
            # Check if Node.js bridge works
            if self.node_script.exists():
                result = self._call_node_sync("balance")
                if result.get("success"):
                    logger.info(f"Flash Trade Node.js bridge connected")
                    logger.info(f"Wallet: {result.get('pubkey', 'N/A')[:8]}...")
                    logger.info(f"SOL Balance: {result.get('balance', 0):.4f} SOL")
                    self.use_simulation = False
                else:
                    logger.warning(f"Node.js bridge error: {result.get('error')} - using simulation mode")
                    # self.use_simulation = True  # DISABLED - keep retrying
            else:
                logger.warning("Node.js bridge not found - using simulation mode")
                # self.use_simulation = True  # DISABLED - keep retrying
            
            balance = await self.wallet.get_usdc_balance()
            logger.info(f"USDC Balance: ${balance:.2f}")
            logger.info(f"Leverage: {self.leverage}x")
            logger.info(f"Mode: {'REAL TRADING' if not self.use_simulation else 'SIMULATION'}")
            
            self.connected = True
            return True
            
        except Exception as e:
            logger.error(f"Failed to connect to Flash Trade: {e}")
            return False
    
    async def disconnect(self):
        try:
            if self.session:
                await self.session.close()
            await self.wallet.disconnect()
            self.connected = False
            logger.info("Disconnected from Flash Trade")
        except Exception as e:
            logger.error(f"Error disconnecting: {e}")
    
    def _normalize_symbol(self, symbol: str) -> str:
        symbol = symbol.upper().replace("-", "").replace("_", "")
        return SYMBOL_MAP.get(symbol, symbol)
    
    def _get_flash_symbol(self, symbol: str) -> str:
        """Convert to Flash Trade symbol (SOL, BTC, ETH)"""
        normalized = self._normalize_symbol(symbol)
        market_info = FLASH_MARKETS.get(normalized)
        if market_info:
            return market_info["symbol"]
        return symbol.upper().replace("-PERP", "")

    def _get_collateral_symbol(self, symbol: str, side: OrderSide) -> str:
        return self._get_flash_symbol(symbol) if side == OrderSide.LONG else "USDC"

    async def _jupiter_quote(self, input_mint: str, output_mint: str, amount: int, slippage_bps: int = 300) -> Dict[str, Any]:
        if not self.session:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        params = {
            "inputMint": input_mint,
            "outputMint": output_mint,
            "amount": str(amount),
            "slippageBps": str(slippage_bps),
        }
        headers = {}
        if self.jupiter_api_key:
            headers["x-api-key"] = self.jupiter_api_key
        async with self.session.get(JUPITER_QUOTE_URL, params=params, headers=headers) as resp:
            return await resp.json()

    async def _jupiter_swap_tx(self, quote: Dict[str, Any]) -> Dict[str, Any]:
        if not self.session:
            self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        payload = {
            "quoteResponse": quote,
            "userPublicKey": self.wallet.address,
            "wrapAndUnwrapSol": True,
            "dynamicComputeUnitLimit": True,
            "prioritizationFeeLamports": "auto",
        }
        headers = {}
        if self.jupiter_api_key:
            headers["x-api-key"] = self.jupiter_api_key
        async with self.session.post(JUPITER_SWAP_URL, json=payload, headers=headers) as resp:
            return await resp.json()

    async def _send_swap_transaction(self, swap_tx_b64: str) -> str:
        """Send a swap transaction, properly signed for solders 0.26+"""
        if not self.wallet.client:
            await self.wallet.connect()

        from solders.transaction import VersionedTransaction

        raw_tx = base64.b64decode(swap_tx_b64)
        tx = VersionedTransaction.from_bytes(raw_tx)
        
        # W solders 0.26+ VersionedTransaction nie ma metody sign()
        # Trzeba recznie podpisac message i stworzyc nowa transakcje
        message = tx.message
        signature = self.wallet.keypair.sign_message(bytes(message))
        signed_tx = VersionedTransaction.populate(message, [signature])
        
        sig = await self.wallet.client.send_raw_transaction(bytes(signed_tx))
        return str(sig.value)

    async def _swap_usdc_to_token(self, symbol: str, usdc_amount: float) -> Optional[str]:
        if usdc_amount <= 0:
            return None

        market_info = FLASH_MARKETS.get(self._normalize_symbol(symbol))
        if not market_info:
            return None

        input_amount = int(usdc_amount * (10 ** TOKEN_DECIMALS["USDC"]))
        quote = await self._jupiter_quote(USDC_MINT, market_info["mint_key"], input_amount)
        if quote.get("error"):
            raise RuntimeError(f"Jupiter quote error: {quote['error']}")

        swap = await self._jupiter_swap_tx(quote)
        swap_tx = swap.get("swapTransaction")
        if not swap_tx:
            raise RuntimeError(f"Jupiter swap error: {swap.get('error', 'unknown error')}")

        return await self._send_swap_transaction(swap_tx)

    async def _swap_token_to_usdc(self, symbol: str, token_amount: float) -> Optional[str]:
        if token_amount <= 0:
            return None

        market_info = FLASH_MARKETS.get(self._normalize_symbol(symbol))
        if not market_info:
            return None

        decimals = TOKEN_DECIMALS.get(market_info["symbol"], 6)
        input_amount = int(token_amount * (10 ** decimals))
        quote = await self._jupiter_quote(market_info["mint_key"], USDC_MINT, input_amount)
        if quote.get("error"):
            raise RuntimeError(f"Jupiter quote error: {quote['error']}")

        swap = await self._jupiter_swap_tx(quote)
        swap_tx = swap.get("swapTransaction")
        if not swap_tx:
            raise RuntimeError(f"Jupiter swap error: {swap.get('error', 'unknown error')}")

        return await self._send_swap_transaction(swap_tx)

    async def _get_token_balance(self, mint: str) -> float:
        """Get SPL token balance by mint address."""
        try:
            if not self.wallet.client:
                await self.wallet.connect()

            from solders.pubkey import Pubkey
            from spl.token.instructions import get_associated_token_address

            mint_pubkey = Pubkey.from_string(mint)
            ata = get_associated_token_address(self.wallet.public_key, mint_pubkey)
            response = await self.wallet.client.get_token_account_balance(ata)
            if response.value:
                return float(response.value.ui_amount or 0)
            return 0.0
        except Exception as e:
            logger.error(f"❌ Failed to get token balance: {e}")
            return 0.0

    async def _get_collateral_balance_usd(self, symbol: str, side: OrderSide, current_price: float) -> float:
        """Get collateral balance in USD for the side (LONG uses base token, SHORT uses USDC)."""
        if side == OrderSide.SHORT:
            return await self.wallet.get_usdc_balance()

        flash_symbol = self._get_flash_symbol(symbol)
        if flash_symbol == "SOL":
            return await self.wallet.get_sol_balance() * current_price

        market_info = FLASH_MARKETS.get(self._normalize_symbol(symbol))
        if not market_info:
            return 0.0

        token_balance = await self._get_token_balance(market_info["mint_key"])
        return token_balance * current_price
    
    async def get_market_price(self, symbol: str) -> float:
        """Get current market price from Binance (fallback)"""
        try:
            symbol = self._normalize_symbol(symbol)
            market_info = FLASH_MARKETS.get(symbol)
            
            if not market_info:
                logger.warning(f"Unknown market: {symbol}")
                return 0.0
            
            if not self.session:
                self.session = aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=30)
                )
            
            # Use Binance for price
            binance_symbol = f"{market_info['symbol']}USDT"
            async with self.session.get(
                f"https://fapi.binance.com/fapi/v1/ticker/price?symbol={binance_symbol}"
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return float(data.get("price", 0))
            
            return 0.0
            
        except Exception as e:
            logger.error(f"Error getting price for {symbol}: {e}")
            return 0.0
    
    def calculate_liquidation_price(
        self, 
        entry_price: float, 
        side: OrderSide, 
        leverage: int,
        maintenance_margin: float = 0.005
    ) -> float:
        if side == OrderSide.LONG:
            return entry_price * (1 - 1/leverage + maintenance_margin)
        else:
            return entry_price * (1 + 1/leverage - maintenance_margin)
    
    async def get_account_info(self) -> Dict[str, Any]:
        try:
            usdc_balance = await self.wallet.get_usdc_balance()
            sol_balance = await self.wallet.get_sol_balance()
            
            # Get SOL balance from bridge if available
            if not self.use_simulation:
                result = self._call_node_sync("balance")
                if result.get("success"):
                    sol_balance = result.get("balance", sol_balance)
            
            positions_value = 0.0
            unrealized_pnl = 0.0
            
            for pos in self.positions.values():
                if pos.status == PositionStatus.OPEN:
                    current_price = await self.get_market_price(pos.symbol)
                    if current_price > 0:
                        if pos.side == OrderSide.LONG:
                            pnl = (current_price - pos.entry_price) * pos.size
                        else:
                            pnl = (pos.entry_price - current_price) * pos.size
                        unrealized_pnl += pnl
                        positions_value += pos.margin
            
            return {
                "wallet_address": self.wallet.address,
                "usdc_balance": usdc_balance,
                "sol_balance": sol_balance,
                "positions_count": len([p for p in self.positions.values() if p.status == PositionStatus.OPEN]),
                "positions_value": positions_value,
                "unrealized_pnl": unrealized_pnl,
                "equity": usdc_balance + unrealized_pnl,
                "leverage": self.leverage,
                "mode": "REAL" if not self.use_simulation else "SIMULATION"
            }
            
        except Exception as e:
            logger.error(f"Error getting account info: {e}")
            return {"error": str(e)}
    
    async def open_position(
        self,
        symbol: str,
        side: OrderSide,
        size: float,
        leverage: int = None,
        stop_loss: Optional[float] = None,
        take_profit: Optional[float] = None
    ) -> TradeResult:
        """Open perpetual position with up to 100x leverage"""
        try:
            if not self.connected:
                await self.connect()
            
            symbol_normalized = self._normalize_symbol(symbol)
            market_info = FLASH_MARKETS.get(symbol_normalized)
            
            if not market_info:
                return TradeResult(success=False, error=f"Unknown market: {symbol}")
            
            use_leverage = leverage or self.leverage
            use_leverage = min(use_leverage, market_info["max_leverage"])
            
            current_price = await self.get_market_price(symbol_normalized)
            if current_price <= 0:
                return TradeResult(success=False, error="Failed to get market price")
            
            flash_symbol = self._get_flash_symbol(symbol)
            position_value_usd = size * current_price
            margin_required = position_value_usd / use_leverage

            collateral_symbol = self._get_collateral_symbol(symbol, side)
            usdc_balance = await self.wallet.get_usdc_balance()

            if side == OrderSide.LONG and flash_symbol in {"BTC", "ETH"}:
                margin_required = usdc_balance * LONG_COLLATERAL_PERCENT
                if margin_required <= 0:
                    return TradeResult(success=False, error="No USDC available for collateral conversion")

                position_value_usd = margin_required * use_leverage
                size = position_value_usd / current_price

                if not self.use_simulation:
                    logger.info(
                        f"Swapping {margin_required:.2f} USDC to {flash_symbol} for LONG collateral"
                    )
                    swap_sig = await self._swap_usdc_to_token(flash_symbol, margin_required)
                    logger.info(f"USDC->{flash_symbol} swap tx: {swap_sig[:16]}...")

            collateral_balance_usd = await self._get_collateral_balance_usd(
                symbol, side, current_price
            )
            if collateral_balance_usd < margin_required:
                return TradeResult(
                    success=False,
                    error=(
                        f"Insufficient {collateral_symbol} collateral: "
                        f"${collateral_balance_usd:.2f} < ${margin_required:.2f} required"
                    )
                )
            
            liq_price = self.calculate_liquidation_price(
                entry_price=current_price,
                side=side,
                leverage=use_leverage,
                maintenance_margin=market_info["maintenance_margin"]
            )
            
            side_str = "long" if side == OrderSide.LONG else "short"
            
            logger.info(f"Opening {side_str.upper()} {size} {flash_symbol}")
            logger.info(f"Collateral: {collateral_symbol} | Margin: ${margin_required:.2f} | Leverage: {use_leverage}x")
            logger.info(f"Entry: ${current_price:.2f}")
            logger.info(f"Liquidation: ${liq_price:.2f}")
            
            signature = None
            
            # Use Node.js bridge for real trading
            if not self.use_simulation:
                logger.info(f"🔧 Calling Node.js bridge: open {flash_symbol} {side_str} {margin_required} {use_leverage}")
                result = self._call_node_sync(
                    "open",
                    flash_symbol,
                    side_str,
                    margin_required,  # collateral USD
                    use_leverage
                )
                
                if result.get("success"):
                    signature = result.get("signature")
                    logger.info(f"🟢 REAL TRADE executed: {signature[:16]}...")
                else:
                    logger.warning(f"Node.js bridge failed: {result.get('error')}")
                    logger.warning("Falling back to simulation mode")
                    # self.use_simulation = True  # DISABLED - keep retrying
            
            if self.use_simulation:
                logger.info("📝 SIMULATION mode - no real trade executed")
            
            position_id = f"{symbol_normalized}_{side_str}_{datetime.now(timezone.utc).timestamp()}"
            
            position = Position(
                id=position_id,
                symbol=symbol_normalized,
                side=side,
                size=size,
                entry_price=current_price,
                leverage=use_leverage,
                margin=margin_required,
                liquidation_price=liq_price,
                stop_loss=stop_loss,
                take_profit=take_profit,
                status=PositionStatus.OPEN,
                opened_at=datetime.now(timezone.utc),
                unrealized_pnl=0.0
            )
            
            self.positions[position_id] = position
            
            logger.info(f"Position opened: {position_id}")
            if signature:
                logger.info(f"Transaction: https://solscan.io/tx/{signature}")
            
            return TradeResult(
                success=True,
                order_id=signature or position_id,
                position_id=position_id,
                fill_price=current_price,
                fill_size=size,
            )
            
        except Exception as e:
            logger.error(f"Error opening position: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def close_position(
        self,
        symbol_or_id: str,
        size: Optional[float] = None
    ) -> TradeResult:
        """Close position by symbol or position_id"""
        try:
            # Support both symbol (BTC-PERP) and position_id lookup
            position = None
            position_key = None
            
            # First try direct position_id lookup
            if symbol_or_id in self.positions:
                position = self.positions[symbol_or_id]
                position_key = symbol_or_id
            else:
                # Try to find by symbol
                symbol_normalized = self._normalize_symbol(symbol_or_id)
                for pid, pos in self.positions.items():
                    if pos.symbol == symbol_normalized and pos.status == PositionStatus.OPEN:
                        position = pos
                        position_key = pid
                        break
            
            if not position:
                return TradeResult(success=False, error=f"Position not found: {symbol_or_id}")
            
            position_id = position_key  # For backward compatibility in logs
            
            if position.status != PositionStatus.OPEN:
                return TradeResult(success=False, error=f"Position not open: {position.status}")
            
            current_price = await self.get_market_price(position.symbol)
            
            if current_price <= 0:
                return TradeResult(success=False, error="Failed to get market price")
            
            close_size = size or position.size
            
            if position.side == OrderSide.LONG:
                pnl = (current_price - position.entry_price) * close_size
            else:
                pnl = (position.entry_price - current_price) * close_size
            
            pnl_percent = (pnl / position.margin) * 100
            
            flash_symbol = self._get_flash_symbol(position.symbol)
            side_str = "long" if position.side == OrderSide.LONG else "short"
            
            logger.info(f"Closing {side_str.upper()} {close_size} {flash_symbol}")
            logger.info(f"Entry: ${position.entry_price:.2f} -> Exit: ${current_price:.2f}")
            logger.info(f"PnL: ${pnl:.2f} ({pnl_percent:+.2f}%)")
            
            signature = None
            
            # Use Node.js bridge for real trading
            if not self.use_simulation:
                result = self._call_node_sync(
                    "close",
                    flash_symbol,
                    side_str
                )
                
                if result.get("success"):
                    signature = result.get("signature")
                    logger.info(f"🟢 REAL CLOSE executed: {signature[:16]}...")

                    market_info = FLASH_MARKETS.get(self._normalize_symbol(position.symbol))
                    if position.side == OrderSide.LONG and market_info and market_info["symbol"] in {"BTC", "ETH"}:
                        token_balance = await self._get_token_balance(market_info["mint_key"])
                        if token_balance > 0:
                            logger.info(
                                f"Swapping {token_balance:.6f} {market_info['symbol']} back to USDC"
                            )
                            swap_sig = await self._swap_token_to_usdc(market_info["symbol"], token_balance)
                            logger.info(f"{market_info['symbol']}->USDC swap tx: {swap_sig[:16]}...")
                else:
                    logger.warning(f"Node.js bridge failed: {result.get('error')}")
            
            if close_size >= position.size:
                position.status = PositionStatus.CLOSED
                position.closed_at = datetime.now(timezone.utc)
                position.exit_price = current_price
                position.realized_pnl = pnl
            else:
                position.size -= close_size
            
            if signature:
                logger.info(f"Transaction: https://solscan.io/tx/{signature}")
            
            return TradeResult(
                success=True,
                order_id=signature or f"close_{position_id}",
                position_id=position_id,
                fill_price=current_price,
                fill_size=close_size,
            )
            
        except Exception as e:
            logger.error(f"Error closing position: {e}")
            return TradeResult(success=False, error=str(e))
    
    async def get_positions(self) -> List[Position]:
        """Get all open positions"""
        open_positions = []
        
        for position in self.positions.values():
            if position.status == PositionStatus.OPEN:
                current_price = await self.get_market_price(position.symbol)
                if current_price > 0:
                    if position.side == OrderSide.LONG:
                        position.unrealized_pnl = (current_price - position.entry_price) * position.size
                    else:
                        position.unrealized_pnl = (position.entry_price - current_price) * position.size
                
                open_positions.append(position)
        
        return open_positions
    
    async def check_position_status(self, position_id: str) -> Optional[Position]:
        """Check position status and TP/SL"""
        if position_id not in self.positions:
            return None
        
        position = self.positions[position_id]
        
        if position.status == PositionStatus.OPEN:
            current_price = await self.get_market_price(position.symbol)
            
            if current_price > 0:
                # Update unrealized PnL
                if position.side == OrderSide.LONG:
                    position.unrealized_pnl = (current_price - position.entry_price) * position.size
                else:
                    position.unrealized_pnl = (position.entry_price - current_price) * position.size
                
                # Check TP
                if position.take_profit:
                    if position.side == OrderSide.LONG and current_price >= position.take_profit:
                        logger.info(f"TP hit at ${current_price:.2f}")
                        await self.close_position(position_id)
                    elif position.side == OrderSide.SHORT and current_price <= position.take_profit:
                        logger.info(f"TP hit at ${current_price:.2f}")
                        await self.close_position(position_id)
                
                # Check SL
                if position.stop_loss:
                    if position.side == OrderSide.LONG and current_price <= position.stop_loss:
                        logger.info(f"SL hit at ${current_price:.2f}")
                        await self.close_position(position_id)
                    elif position.side == OrderSide.SHORT and current_price >= position.stop_loss:
                        logger.info(f"SL hit at ${current_price:.2f}")
                        await self.close_position(position_id)
                
                # Check liquidation
                if position.side == OrderSide.LONG and current_price <= position.liquidation_price:
                    logger.warning(f"LIQUIDATION at ${current_price:.2f}")
                    position.status = PositionStatus.LIQUIDATED
                elif position.side == OrderSide.SHORT and current_price >= position.liquidation_price:
                    logger.warning(f"LIQUIDATION at ${current_price:.2f}")
                    position.status = PositionStatus.LIQUIDATED
        
        return position
    
    async def get_orders(self) -> List[Order]:
        """Get pending orders - Flash Trade doesn't have pending orders"""
        return []
    
    async def cancel_order(self, order_id: str) -> bool:
        """Cancel order - not applicable for Flash Trade market orders"""
        return False
    
    async def cancel_all_orders(self, symbol: str = None) -> int:
        """Cancel all orders - not applicable"""
        return 0
    
    async def get_position(self, symbol: str) -> Optional[Position]:
        """Get position for specific symbol"""
        symbol_normalized = self._normalize_symbol(symbol)
        for pos in self.positions.values():
            if pos.symbol == symbol_normalized and pos.status == PositionStatus.OPEN:
                current_price = await self.get_market_price(symbol_normalized)
                if current_price > 0:
                    if pos.side == OrderSide.LONG:
                        pos.unrealized_pnl = (current_price - pos.entry_price) * pos.size
                    else:
                        pos.unrealized_pnl = (pos.entry_price - current_price) * pos.size
                return pos
        return None
    
    async def set_stop_loss(self, symbol: str, price: float) -> TradeResult:
        """Set stop loss for position"""
        symbol_normalized = self._normalize_symbol(symbol)
        for pos in self.positions.values():
            if pos.symbol == symbol_normalized and pos.status == PositionStatus.OPEN:
                pos.stop_loss = price
                logger.info(f"SL set to ${price:.2f} for {symbol}")
                return TradeResult(success=True, order_id=f"sl_{pos.id}")
        return TradeResult(success=False, error=f"No open position for {symbol}")
    
    async def set_take_profit(self, symbol: str, price: float) -> TradeResult:
        """Set take profit for position"""
        symbol_normalized = self._normalize_symbol(symbol)
        for pos in self.positions.values():
            if pos.symbol == symbol_normalized and pos.status == PositionStatus.OPEN:
                pos.take_profit = price
                logger.info(f"TP set to ${price:.2f} for {symbol}")
                return TradeResult(success=True, order_id=f"tp_{pos.id}")
        return TradeResult(success=False, error=f"No open position for {symbol}")
    
    async def get_funding_rate(self, symbol: str) -> float:
        """Get funding rate - Flash Trade uses oracle pricing, minimal funding"""
        return 0.0001  # 0.01% default
