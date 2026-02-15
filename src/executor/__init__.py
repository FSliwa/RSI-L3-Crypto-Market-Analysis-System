"""
Executor Module - Trade Execution for Solana Perpetuals
========================================================
Obsługuje wykonywanie transakcji na platformach derywatywowych:
- Jupiter Perps (główna)
- Drift Protocol (alternatywa)

Używa secret key z Phantom Wallet do podpisywania transakcji.
"""

from .wallet import SolanaWallet
from .base_executor import BaseExecutor, OrderSide, OrderType, Position, TradeResult
from .jupiter_executor import JupiterPerpsExecutor
from .drift_executor import DriftExecutor
from .position_manager import PositionManager

__all__ = [
    'SolanaWallet',
    'BaseExecutor',
    'OrderSide',
    'OrderType', 
    'Position',
    'TradeResult',
    'JupiterPerpsExecutor',
    'DriftExecutor',
    'PositionManager'
]

