"""
PrimeXBT API Client for ASE Investment Funds
Fetches account equity, positions, and balance data automatically
"""

import hmac
import hashlib
import time
import logging
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from datetime import datetime

import httpx

logger = logging.getLogger("PrimeXBTClient")


@dataclass
class PrimeXBTBalance:
    """Account balance from PrimeXBT"""
    total_equity: float
    available_balance: float
    margin_used: float
    unrealized_pnl: float
    currency: str = "USD"


@dataclass
class PrimeXBTPosition:
    """Open position from PrimeXBT"""
    symbol: str
    side: str  # 'long' or 'short'
    size: float
    entry_price: float
    current_price: float
    unrealized_pnl: float
    leverage: float
    margin: float
    liquidation_price: float


class PrimeXBTClient:
    """
    PrimeXBT API Client for fetching account data
    
    API Documentation: https://developers.primexbt.com/
    
    Authentication:
    - API Key + Secret
    - HMAC-SHA256 signature
    - Timestamp in milliseconds
    """
    
    # PrimeXBT API Endpoints
    BASE_URL = "https://api.primexbt.com"
    
    # Alternative endpoints (if main fails)
    ENDPOINTS = [
        "https://api.primexbt.com",
        "https://api-trade.primexbt.com",
    ]
    
    def __init__(self, api_key: str = None, api_secret: str = None):
        """
        Initialize PrimeXBT client
        
        Args:
            api_key: PrimeXBT API key
            api_secret: PrimeXBT API secret
        """
        self.api_key = api_key
        self.api_secret = api_secret
        self._http_client: Optional[httpx.AsyncClient] = None
        
        if not api_key or not api_secret:
            logger.warning("⚠️ PrimeXBT API credentials not provided. Using demo mode.")
    
    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client"""
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(timeout=30.0)
        return self._http_client
    
    def _generate_signature(self, timestamp: int, method: str, path: str, body: str = "") -> str:
        """
        Generate HMAC-SHA256 signature for request authentication
        
        Args:
            timestamp: Unix timestamp in milliseconds
            method: HTTP method (GET, POST, etc.)
            path: API endpoint path
            body: Request body (for POST requests)
        
        Returns:
            HMAC-SHA256 signature as hex string
        """
        if not self.api_secret:
            return ""
            
        message = f"{timestamp}{method.upper()}{path}{body}"
        signature = hmac.new(
            self.api_secret.encode('utf-8'),
            message.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()
        
        return signature
    
    def _get_headers(self, method: str, path: str, body: str = "") -> Dict[str, str]:
        """Generate authenticated headers for API request"""
        timestamp = int(time.time() * 1000)
        signature = self._generate_signature(timestamp, method, path, body)
        
        return {
            "Content-Type": "application/json",
            "X-Api-Key": self.api_key or "",
            "X-Timestamp": str(timestamp),
            "X-Signature": signature
        }
    
    async def get_account_balance(self) -> Optional[PrimeXBTBalance]:
        """
        Fetch current account balance from PrimeXBT
        
        Returns:
            PrimeXBTBalance object with equity, available balance, margin, and PnL
        """
        if not self.api_key or not self.api_secret:
            logger.warning("⚠️ PrimeXBT credentials missing. Cannot fetch real balance.")
            return None
        
        path = "/api/v1/account/balance"
        
        try:
            client = await self._get_client()
            headers = self._get_headers("GET", path)
            
            response = await client.get(
                f"{self.BASE_URL}{path}",
                headers=headers
            )
            
            if response.status_code == 200:
                data = response.json()
                
                # Parse PrimeXBT response
                # Note: Actual response structure may vary - adjust based on API docs
                balance_data = data.get('data', data)
                
                balance = PrimeXBTBalance(
                    total_equity=float(balance_data.get('equity', 0)),
                    available_balance=float(balance_data.get('availableBalance', 0)),
                    margin_used=float(balance_data.get('marginUsed', 0)),
                    unrealized_pnl=float(balance_data.get('unrealizedPnl', 0)),
                    currency=balance_data.get('currency', 'USD')
                )
                
                logger.info(f"💰 PrimeXBT Balance: ${balance.total_equity:.2f} "
                           f"(Available: ${balance.available_balance:.2f})")
                
                return balance
            else:
                logger.error(f"❌ PrimeXBT API Error: {response.status_code} - {response.text}")
                return None
                
        except httpx.TimeoutException:
            logger.error("❌ PrimeXBT API timeout")
            return None
        except Exception as e:
            logger.error(f"❌ PrimeXBT API error: {e}")
            return None
    
    async def get_open_positions(self) -> List[PrimeXBTPosition]:
        """
        Fetch all open positions from PrimeXBT
        
        Returns:
            List of PrimeXBTPosition objects
        """
        if not self.api_key or not self.api_secret:
            return []
        
        path = "/api/v1/positions"
        
        try:
            client = await self._get_client()
            headers = self._get_headers("GET", path)
            
            response = await client.get(
                f"{self.BASE_URL}{path}",
                headers=headers
            )
            
            if response.status_code == 200:
                data = response.json()
                positions_data = data.get('data', [])
                
                positions = []
                for pos in positions_data:
                    positions.append(PrimeXBTPosition(
                        symbol=pos.get('symbol', ''),
                        side=pos.get('side', 'long'),
                        size=float(pos.get('size', 0)),
                        entry_price=float(pos.get('entryPrice', 0)),
                        current_price=float(pos.get('currentPrice', 0)),
                        unrealized_pnl=float(pos.get('unrealizedPnl', 0)),
                        leverage=float(pos.get('leverage', 1)),
                        margin=float(pos.get('margin', 0)),
                        liquidation_price=float(pos.get('liquidationPrice', 0))
                    ))
                
                logger.info(f"📊 PrimeXBT Positions: {len(positions)} open")
                return positions
            else:
                logger.error(f"❌ PrimeXBT Positions Error: {response.status_code}")
                return []
                
        except Exception as e:
            logger.error(f"❌ Failed to fetch positions: {e}")
            return []
    
    async def close(self):
        """Close HTTP client"""
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()


# Singleton instance
_primexbt_client: Optional[PrimeXBTClient] = None


def get_primexbt_client(api_key: str = None, api_secret: str = None) -> PrimeXBTClient:
    """Get or create PrimeXBT client singleton"""
    global _primexbt_client
    
    if _primexbt_client is None:
        from config import get_settings
        settings = get_settings()
        
        # Get credentials from environment/settings
        key = api_key or getattr(settings, 'PRIMEXBT_API_KEY', None)
        secret = api_secret or getattr(settings, 'PRIMEXBT_API_SECRET', None)
        
        _primexbt_client = PrimeXBTClient(api_key=key, api_secret=secret)
    
    return _primexbt_client

