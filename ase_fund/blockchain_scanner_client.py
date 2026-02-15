from config import get_settings
"""
Blockchain Scanner Client for ASE Fund
Fetches data from Etherscan and BscScan: Whale transactions, Gas fees, Token transfers
"""

import httpx
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta

logger = logging.getLogger("BlockchainScannerClient")


class BlockchainScannerClient:
    """
    Multi-chain blockchain scanner client.
    Supports Etherscan (ETH) and BscScan (BSC).
    
    FREE API keys available:
    - Etherscan: https://etherscan.io/apis
    - BscScan: https://bscscan.com/apis
    """
    
    SCANNERS = {
        "eth": {
            "url": "https://api.etherscan.io/api",
            "name": "Etherscan",
            "native": "ETH",
            "explorer": "https://etherscan.io"
        },
        "bsc": {
            "url": "https://api.bscscan.com/api",
            "name": "BscScan",
            "native": "BNB",
            "explorer": "https://bscscan.com"
        }
    }
    
    # Known whale addresses (examples - can be extended)
    KNOWN_WHALES = {
        "0x28c6c06298d514db089934071355e5743bf21d60": "Binance Hot Wallet",
        "0x21a31ee1afc51d94c2efccaa2092ad1028285549": "Binance Hot Wallet 2",
        "0xdfd5293d8e347dfe59e90efd55b2956a1343963d": "Binance Hot Wallet 3",
        "0x56eddb7aa87536c09ccc2793473599fd21a8b17f": "Binance Cold Wallet",
        "0x974caa59e49682cda0ad2bbe82983419a2ecc400": "Kraken",
        "0x2910543af39aba0cd09dbb2d50200b3e800a63d2": "Kraken Hot Wallet",
        "0x267be1c1d684f78cb4f6a176c4911b741e4ffdc0": "Kraken Cold Wallet",
        "0x1db92e2eebc8e0c075a02bea49a2935bcd2dfcf4": "Coinbase",
        "0xa090e606e30bd747d4e6245a1517ebe430f0057e": "Coinbase Prime",
    }
    
    def __init__(self, etherscan_api_key: str = "", bscscan_api_key: str = ""):
        self.api_keys = {
            "eth": etherscan_api_key,
            "bsc": bscscan_api_key
        }
        self.http_client = httpx.AsyncClient(timeout=30.0)
        self.demo_mode = not etherscan_api_key and not bscscan_api_key
        
        if self.demo_mode:
            logger.warning("⚠️ Blockchain scanner API keys not provided. Using demo data.")
    
    async def _request(self, chain: str, params: Dict) -> Dict:
        """Make request to blockchain scanner API"""
        if chain not in self.SCANNERS:
            raise ValueError(f"Unsupported chain: {chain}")
        
        scanner = self.SCANNERS[chain]
        api_key = self.api_keys.get(chain, "")
        
        if not api_key:
            return self._get_demo_data(params.get("action", ""))
        
        params["apikey"] = api_key
        
        try:
            response = await self.http_client.get(scanner["url"], params=params)
            response.raise_for_status()
            data = response.json()
            
            if data.get("status") == "0" and "rate limit" in data.get("message", "").lower():
                logger.warning(f"⚠️ {scanner['name']} rate limit hit")
                return self._get_demo_data(params.get("action", ""))
            
            return data
        except Exception as e:
            logger.error(f"❌ {scanner['name']} API error: {e}")
            return self._get_demo_data(params.get("action", ""))
    
    def _get_demo_data(self, action: str) -> Dict:
        """Return demo data when API is unavailable"""
        if action == "txlist":
            return {
                "status": "demo",
                "result": [
                    {
                        "hash": "0x" + "a" * 64,
                        "from": "0x28c6c06298d514db089934071355e5743bf21d60",
                        "to": "0x" + "b" * 40,
                        "value": str(500 * 10**18),  # 500 ETH
                        "timeStamp": str(int(datetime.utcnow().timestamp()) - 3600)
                    }
                ]
            }
        elif action == "gasoracle":
            return {
                "status": "demo",
                "result": {
                    "SafeGasPrice": "25",
                    "ProposeGasPrice": "30",
                    "FastGasPrice": "35",
                    "suggestBaseFee": "24.5"
                }
            }
        return {"status": "demo", "result": []}
    
    async def get_whale_transactions(
        self, 
        chain: str = "eth", 
        min_value_native: float = 100,
        hours: int = 24
    ) -> Dict[str, Any]:
        """
        Get large transactions from known whale addresses.
        
        Args:
            chain: 'eth' or 'bsc'
            min_value_native: Minimum value in native currency (ETH/BNB)
            hours: Lookback period in hours
        """
        scanner = self.SCANNERS.get(chain, self.SCANNERS["eth"])
        min_value_wei = int(min_value_native * 10**18)
        
        whale_txs = []
        inflows = 0
        outflows = 0
        
        # Check transactions from known whale addresses
        for address, name in list(self.KNOWN_WHALES.items())[:5]:  # Limit to avoid rate limits
            try:
                params = {
                    "module": "account",
                    "action": "txlist",
                    "address": address,
                    "startblock": 0,
                    "endblock": 99999999,
                    "page": 1,
                    "offset": 20,
                    "sort": "desc"
                }
                
                data = await self._request(chain, params)
                txs = data.get("result", [])
                
                if isinstance(txs, list):
                    for tx in txs:
                        try:
                            value = int(tx.get("value", 0))
                            timestamp = int(tx.get("timeStamp", 0))
                            tx_time = datetime.fromtimestamp(timestamp)
                            
                            # Check if within time window and above minimum value
                            if (datetime.utcnow() - tx_time) < timedelta(hours=hours):
                                if value >= min_value_wei:
                                    value_native = value / 10**18
                                    
                                    is_inflow = tx.get("to", "").lower() == address.lower()
                                    is_outflow = tx.get("from", "").lower() == address.lower()
                                    
                                    if is_inflow:
                                        inflows += value_native
                                    elif is_outflow:
                                        outflows += value_native
                                    
                                    whale_txs.append({
                                        "wallet_name": name,
                                        "address": address[:10] + "...",
                                        "type": "INFLOW" if is_inflow else "OUTFLOW",
                                        "value": round(value_native, 2),
                                        "value_formatted": f"{value_native:,.2f} {scanner['native']}",
                                        "timestamp": tx_time.isoformat(),
                                        "tx_hash": tx.get("hash", "")[:16] + "..."
                                    })
                        except (ValueError, TypeError):
                            continue
                
            except Exception as e:
                logger.warning(f"Error fetching txs for {name}: {e}")
                continue
        
        # Determine signal
        net_flow = inflows - outflows
        if net_flow > min_value_native * 2:
            signal = "EXCHANGE_INFLOW"
            interpretation = f"Net {net_flow:,.0f} {scanner['native']} flowing to exchanges = Potential sell pressure"
        elif net_flow < -min_value_native * 2:
            signal = "EXCHANGE_OUTFLOW"
            interpretation = f"Net {abs(net_flow):,.0f} {scanner['native']} leaving exchanges = Accumulation"
        else:
            signal = "BALANCED"
            interpretation = "Balanced whale activity"
        
        return {
            "chain": chain.upper(),
            "native_currency": scanner["native"],
            "period_hours": hours,
            "min_value": min_value_native,
            "transactions": whale_txs[:20],  # Limit to 20 most recent
            "transaction_count": len(whale_txs),
            "total_inflow": round(inflows, 2),
            "total_outflow": round(outflows, 2),
            "net_flow": round(net_flow, 2),
            "signal": signal,
            "interpretation": interpretation,
            "timestamp": datetime.utcnow().isoformat()
        }
    
    async def get_gas_fees(self, chain: str = "eth") -> Dict[str, Any]:
        """
        Get current gas fees.
        
        High gas = High network activity = Usually bullish (demand)
        Low gas = Low activity = Usually bearish (no interest)
        """
        params = {
            "module": "gastracker",
            "action": "gasoracle"
        }
        
        try:
            data = await self._request(chain, params)
            result = data.get("result", {})
            
            if isinstance(result, dict):
                safe = float(result.get("SafeGasPrice", 25))
                standard = float(result.get("ProposeGasPrice", 30))
                fast = float(result.get("FastGasPrice", 35))
                base_fee = float(result.get("suggestBaseFee", 24))
            else:
                safe, standard, fast, base_fee = 25, 30, 35, 24
            
            # Determine activity level
            if fast > 100:
                activity = "EXTREME_HIGH"
                interpretation = "Network congestion - Very high demand/activity"
            elif fast > 50:
                activity = "HIGH"
                interpretation = "Elevated activity - Strong market interest"
            elif fast > 25:
                activity = "NORMAL"
                interpretation = "Normal network activity"
            elif fast > 10:
                activity = "LOW"
                interpretation = "Low activity - Reduced market interest"
            else:
                activity = "VERY_LOW"
                interpretation = "Very low activity - Market apathy"
            
            return {
                "chain": chain.upper(),
                "gas_safe_gwei": safe,
                "gas_standard_gwei": standard,
                "gas_fast_gwei": fast,
                "base_fee_gwei": base_fee,
                "activity_level": activity,
                "interpretation": interpretation,
                "high_activity": fast > 40,
                "timestamp": datetime.utcnow().isoformat()
            }
            
        except Exception as e:
            logger.error(f"❌ Gas fees error: {e}")
            return {
                "chain": chain.upper(),
                "gas_fast_gwei": None,
                "activity_level": "UNKNOWN",
                "error": str(e)
            }
    
    async def get_token_top_holders(
        self, 
        token_address: str, 
        chain: str = "eth"
    ) -> Dict[str, Any]:
        """Get top token holders (requires paid API for most tokens)"""
        # This endpoint requires higher tier API access
        # For now, return placeholder
        return {
            "chain": chain.upper(),
            "token": token_address[:10] + "...",
            "note": "Top holders data requires premium API tier",
            "timestamp": datetime.utcnow().isoformat()
        }
    
    async def get_full_analysis(self, chain: str = "eth") -> Dict[str, Any]:
        """Get complete blockchain scanner analysis"""
        import asyncio
        
        # Fetch whale transactions and gas in parallel
        whale_data, gas_data = await asyncio.gather(
            self.get_whale_transactions(chain, min_value_native=100, hours=24),
            self.get_gas_fees(chain),
            return_exceptions=True
        )
        
        # Handle exceptions
        if isinstance(whale_data, Exception):
            whale_data = {"signal": "UNKNOWN", "error": str(whale_data)}
        if isinstance(gas_data, Exception):
            gas_data = {"activity_level": "UNKNOWN", "error": str(gas_data)}
        
        # Determine combined signal
        bullish = 0
        bearish = 0
        
        if whale_data.get("signal") == "EXCHANGE_OUTFLOW":
            bullish += 1
        elif whale_data.get("signal") == "EXCHANGE_INFLOW":
            bearish += 1
        
        if gas_data.get("high_activity"):
            bullish += 1  # High activity usually means interest
        elif gas_data.get("activity_level") in ["LOW", "VERY_LOW"]:
            bearish += 1
        
        if bullish > bearish:
            combined_signal = "BULLISH"
        elif bearish > bullish:
            combined_signal = "BEARISH"
        else:
            combined_signal = "NEUTRAL"
        
        scanner = self.SCANNERS.get(chain, self.SCANNERS["eth"])
        
        summary = f"""🔗 Blockchain Scanner Analysis ({scanner['name']}):
• Whale Activity: {whale_data.get('signal', 'N/A')} ({whale_data.get('transaction_count', 0)} large txs)
• Net Flow: {whale_data.get('net_flow', 0):+,.0f} {scanner['native']}
• Gas Fees: {gas_data.get('gas_fast_gwei', 'N/A')} Gwei ({gas_data.get('activity_level', 'N/A')})
• Combined Signal: {combined_signal}"""
        
        return {
            "chain": chain.upper(),
            "scanner": scanner["name"],
            "whale_activity": whale_data,
            "gas_fees": gas_data,
            "combined_signal": combined_signal,
            "bullish_factors": bullish,
            "bearish_factors": bearish,
            "summary": summary,
            "timestamp": datetime.utcnow().isoformat()
        }
    
    async def close(self):
        """Close HTTP client"""
        await self.http_client.aclose()


# Singleton instance
_blockchain_scanner: Optional[BlockchainScannerClient] = None


async def get_blockchain_scanner(
    etherscan_api_key: str = "", 
    bscscan_api_key: str = ""
) -> BlockchainScannerClient:
    """Get or create blockchain scanner client instance"""
    global _blockchain_scanner
    if _blockchain_scanner is None:
        _blockchain_scanner = BlockchainScannerClient(etherscan_api_key, bscscan_api_key)
    return _blockchain_scanner

