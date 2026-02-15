"""
ASE Fund Additional Data Sources
FREE APIs: Fear & Greed Index, FRED Macro Data, DeFiLlama TVL
Only used by ASE Fund system (not commercial Titan V3)
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass
import httpx

logger = logging.getLogger("ASEFundDataSources")


# ============================================================================
# FEAR & GREED INDEX (Alternative.me - FREE, no API key needed)
# ============================================================================

@dataclass
class FearGreedData:
    """Fear & Greed Index data"""
    value: int  # 0-100
    classification: str  # "Extreme Fear", "Fear", "Neutral", "Greed", "Extreme Greed"
    timestamp: datetime
    value_yesterday: int = 0
    value_week_ago: int = 0
    value_month_ago: int = 0
    
    @property
    def divergence_signal(self) -> str:
        """Detect sentiment divergence"""
        if self.value < 25:
            return "EXTREME_FEAR_CONTRARIAN_BUY"
        elif self.value < 40:
            return "FEAR_POSSIBLE_BOTTOM"
        elif self.value > 75:
            return "EXTREME_GREED_CONTRARIAN_SELL"
        elif self.value > 60:
            return "GREED_POSSIBLE_TOP"
        return "NEUTRAL"


class FearGreedClient:
    """
    Fear & Greed Index from Alternative.me
    FREE - No API key required
    https://alternative.me/crypto/fear-and-greed-index/
    """
    
    BASE_URL = "https://api.alternative.me/fng/"
    
    def __init__(self):
        self.client = httpx.AsyncClient(timeout=30.0)
    
    async def get_current(self) -> Optional[FearGreedData]:
        """Get current Fear & Greed Index with historical comparison"""
        try:
            # Fetch last 30 days for comparison
            response = await self.client.get(f"{self.BASE_URL}?limit=30")
            
            if response.status_code == 200:
                data = response.json()
                
                if data.get('data'):
                    entries = data['data']
                    current = entries[0]
                    
                    return FearGreedData(
                        value=int(current.get('value', 50)),
                        classification=current.get('value_classification', 'Neutral'),
                        timestamp=datetime.fromtimestamp(int(current.get('timestamp', 0)), tz=timezone.utc),
                        value_yesterday=int(entries[1]['value']) if len(entries) > 1 else 0,
                        value_week_ago=int(entries[7]['value']) if len(entries) > 7 else 0,
                        value_month_ago=int(entries[29]['value']) if len(entries) > 29 else 0
                    )
            
            logger.warning(f"Fear & Greed API error: {response.status_code}")
            return None
            
        except Exception as e:
            logger.error(f"❌ Fear & Greed fetch failed: {e}")
            return None
    
    async def close(self):
        await self.client.aclose()


# ============================================================================
# FRED MACRO DATA (Federal Reserve Economic Data - FREE with API key)
# ============================================================================

@dataclass
class MacroData:
    """Macro economic data from FRED"""
    dxy: float = 0.0  # US Dollar Index
    us10y: float = 0.0  # 10-Year Treasury Yield
    spx: float = 0.0  # S&P 500 (approximation)
    gold: float = 0.0  # Gold price
    vix: float = 0.0  # Volatility Index
    timestamp: datetime = None
    
    # Correlation signals
    btc_dxy_correlation: str = ""  # "NEGATIVE" (inverse), "POSITIVE", "NEUTRAL"
    btc_spx_correlation: str = ""
    btc_gold_correlation: str = ""
    macro_regime: str = ""  # "RISK_ON", "RISK_OFF", "NEUTRAL"


class FREDClient:
    """
    Federal Reserve Economic Data API
    FREE - Requires API key from https://fred.stlouisfed.org/docs/api/api_key.html
    """
    
    BASE_URL = "https://api.stlouisfed.org/fred/series/observations"
    
    # FRED Series IDs
    SERIES = {
        "DXY": "DTWEXBGS",  # Trade Weighted U.S. Dollar Index
        "US10Y": "DGS10",   # 10-Year Treasury Constant Maturity Rate
        "VIX": "VIXCLS",    # CBOE Volatility Index
        "GOLD": "GOLDAMGBD228NLBM",  # Gold Fixing Price
        "SP500": "SP500"    # S&P 500
    }
    
    def __init__(self, api_key: str = None):
        self.api_key = api_key or ""
        self.client = httpx.AsyncClient(timeout=30.0)
    
    async def get_macro_data(self) -> Optional[MacroData]:
        """Get current macro economic indicators"""
        if not self.api_key:
            logger.warning("⚠️ FRED API key not set, using fallback data")
            return await self._get_fallback_data_async()
        
        try:
            macro = MacroData(timestamp=datetime.now(timezone.utc))
            
            # Fetch each series
            for name, series_id in self.SERIES.items():
                value = await self._fetch_series(series_id)
                if value is not None:
                    if name == "DXY":
                        macro.dxy = value
                    elif name == "US10Y":
                        macro.us10y = value
                    elif name == "VIX":
                        macro.vix = value
                    elif name == "GOLD":
                        macro.gold = value
                    elif name == "SP500":
                        macro.spx = value
            
            # Determine macro regime
            macro.macro_regime = self._determine_regime(macro)
            macro.btc_dxy_correlation = "NEGATIVE"  # BTC typically inverse to DXY
            macro.btc_spx_correlation = "POSITIVE"  # BTC correlates with risk assets
            macro.btc_gold_correlation = "POSITIVE"  # BTC as digital gold
            
            return macro
            
        except Exception as e:
            logger.error(f"❌ FRED fetch failed: {e}")
            return await self._get_fallback_data_async()
    
    async def _fetch_series(self, series_id: str) -> Optional[float]:
        """Fetch a single FRED series"""
        try:
            params = {
                "series_id": series_id,
                "api_key": self.api_key,
                "file_type": "json",
                "limit": 1,
                "sort_order": "desc"
            }
            
            response = await self.client.get(self.BASE_URL, params=params)
            
            if response.status_code == 200:
                data = response.json()
                observations = data.get('observations', [])
                if observations:
                    value = observations[0].get('value', '.')
                    if value != '.':
                        return float(value)
            return None
            
        except Exception as e:
            logger.debug(f"FRED series {series_id} fetch failed: {e}")
            return None
    
    def _determine_regime(self, macro: MacroData) -> str:
        """Determine if we're in risk-on or risk-off environment"""
        risk_off_signals = 0
        
        # High VIX = risk-off
        if macro.vix > 25:
            risk_off_signals += 1
        
        # Rising yields = risk-off for growth assets
        if macro.us10y > 4.5:
            risk_off_signals += 1
        
        # Strong dollar = risk-off
        if macro.dxy > 105:
            risk_off_signals += 1
        
        if risk_off_signals >= 2:
            return "RISK_OFF"
        elif risk_off_signals == 0:
            return "RISK_ON"
        return "NEUTRAL"
    
    async def _get_fallback_data_async(self) -> MacroData:
        """Get live data from FREE sources (Binance + FRED CSV)"""
        dxy_value = 104.0
        vix_value = 15.0
        
        try:
            # DXY from Binance EURUSDT (inverse)
            response = await self.client.get(
                "https://api.binance.com/api/v3/klines",
                params={"symbol": "EURUSDT", "interval": "1d", "limit": 2}
            )
            if response.status_code == 200:
                data = response.json()
                if data and len(data) >= 1:
                    eur_usd = float(data[-1][4])
                    dxy_value = round(120 / eur_usd, 2) if eur_usd > 0 else 104.0
                    logger.info(f"DXY (Binance fallback): {dxy_value}")
        except Exception as e:
            logger.warning(f"Binance DXY fallback error: {e}")
        
        try:
            # VIX from FRED CSV (FREE, no API key!)
            response = await self.client.get(
                "https://fred.stlouisfed.org/graph/fredgraph.csv",
                params={"id": "VIXCLS"}
            )
            if response.status_code == 200:
                lines = response.text.strip().split("\n")
                if len(lines) > 1:
                    parts = lines[-1].split(",")
                    if len(parts) >= 2 and parts[1] != ".": 
                        try:
                            vix_value = float(parts[1])
                            logger.info(f"VIX (FRED fallback): {vix_value}")
                        except ValueError:
                            pass
        except Exception as e:
            logger.warning(f"FRED VIX fallback error: {e}")
        
        # Determine regime based on VIX
        regime = "RISK_ON" if vix_value < 20 else "RISK_OFF" if vix_value > 25 else "NEUTRAL"
        
        return MacroData(
            dxy=dxy_value,
            us10y=4.2,  # Fallback
            spx=5000.0,  # Fallback
            gold=2000.0,  # Fallback
            vix=vix_value,
            timestamp=datetime.now(timezone.utc),
            btc_dxy_correlation="NEGATIVE",
            btc_spx_correlation="POSITIVE",
            btc_gold_correlation="POSITIVE",
            macro_regime=regime
        )
    
    def _get_fallback_data(self) -> MacroData:
        """Sync fallback (static values) - used only when async fails"""
        return MacroData(
            dxy=104.0,
            us10y=4.2,
            spx=5000.0,
            gold=2000.0,
            vix=15.0,
            timestamp=datetime.now(timezone.utc),
            btc_dxy_correlation="NEGATIVE",
            btc_spx_correlation="POSITIVE",
            btc_gold_correlation="POSITIVE",
            macro_regime="NEUTRAL"
        )
    
    async def close(self):
        await self.client.aclose()


# ============================================================================
# DEFILLAMA TVL DATA (FREE - No API key needed)
# ============================================================================

@dataclass
class TVLData:
    """Protocol TVL data from DeFiLlama"""
    protocol: str
    tvl_usd: float
    tvl_change_24h: float  # percentage
    tvl_change_7d: float
    chain: str = ""
    category: str = ""
    
    @property
    def health_signal(self) -> str:
        """Assess protocol health based on TVL changes"""
        if self.tvl_change_24h < -10 or self.tvl_change_7d < -20:
            return "TVL_DUMP_RUG_RISK"
        elif self.tvl_change_24h < -5:
            return "TVL_DECLINING"
        elif self.tvl_change_24h > 10:
            return "TVL_PUMPING"
        elif self.tvl_change_7d > 20:
            return "TVL_STRONG_GROWTH"
        return "TVL_STABLE"


class DeFiLlamaClient:
    """
    DeFiLlama API for TVL tracking
    FREE - No API key required
    https://defillama.com/docs/api
    """
    
    BASE_URL = "https://api.llama.fi"
    
    # Map token symbols to DeFiLlama protocol slugs
    TOKEN_TO_PROTOCOL = {
        "ETH": "ethereum",
        "AAVE": "aave",
        "UNI": "uniswap",
        "LINK": "chainlink",
        "MKR": "makerdao",
        "COMP": "compound",
        "CRV": "curve-dex",
        "SNX": "synthetix",
        "SUSHI": "sushi",
        "YFI": "yearn-finance",
        "LDO": "lido",
        "RPL": "rocket-pool",
        "GMX": "gmx",
        "DYDX": "dydx",
        "INJ": "injective",
        "OP": "optimism",
        "ARB": "arbitrum",
        "MATIC": "polygon",
        "AVAX": "avalanche",
        "SOL": "solana",
        "FTM": "fantom",
        "NEAR": "near",
        "ATOM": "cosmos",
    }
    
    def __init__(self):
        self.client = httpx.AsyncClient(timeout=30.0)
        self._tvl_cache: Dict[str, TVLData] = {}
        self._cache_time: datetime = None
    
    async def get_protocol_tvl(self, symbol: str) -> Optional[TVLData]:
        """Get TVL data for a protocol by token symbol"""
        try:
            # Map symbol to protocol
            protocol_slug = self.TOKEN_TO_PROTOCOL.get(symbol.upper())
            
            if not protocol_slug:
                # Try to fetch as chain TVL instead
                return await self._get_chain_tvl(symbol)
            
            response = await self.client.get(f"{self.BASE_URL}/protocol/{protocol_slug}")
            
            if response.status_code == 200:
                data = response.json()
                
                tvl = data.get('tvl', [])
                current_tvl = tvl[-1] if tvl else {'totalLiquidityUSD': 0}
                previous_tvl = tvl[-2] if len(tvl) > 1 else current_tvl
                week_ago_tvl = tvl[-8] if len(tvl) > 7 else current_tvl
                
                current = current_tvl.get('totalLiquidityUSD', 0)
                prev = previous_tvl.get('totalLiquidityUSD', current)
                week = week_ago_tvl.get('totalLiquidityUSD', current)
                
                change_24h = ((current - prev) / prev * 100) if prev > 0 else 0
                change_7d = ((current - week) / week * 100) if week > 0 else 0
                
                return TVLData(
                    protocol=data.get('name', symbol),
                    tvl_usd=current,
                    tvl_change_24h=round(change_24h, 2),
                    tvl_change_7d=round(change_7d, 2),
                    chain=data.get('chain', 'Multi-chain'),
                    category=data.get('category', 'DeFi')
                )
            
            return None
            
        except Exception as e:
            logger.debug(f"DeFiLlama TVL fetch failed for {symbol}: {e}")
            return None
    
    async def _get_chain_tvl(self, symbol: str) -> Optional[TVLData]:
        """Get chain-level TVL for L1s"""
        try:
            response = await self.client.get(f"{self.BASE_URL}/v2/chains")
            
            if response.status_code == 200:
                chains = response.json()
                
                # Find matching chain
                symbol_upper = symbol.upper()
                for chain in chains:
                    chain_name = chain.get('name', '').upper()
                    gecko_id = chain.get('gecko_id', '').upper()
                    
                    if symbol_upper in [chain_name, gecko_id]:
                        return TVLData(
                            protocol=chain.get('name', symbol),
                            tvl_usd=chain.get('tvl', 0),
                            tvl_change_24h=chain.get('change_1d', 0) or 0,
                            tvl_change_7d=chain.get('change_7d', 0) or 0,
                            chain=chain.get('name', symbol),
                            category='L1/L2'
                        )
            
            return None
            
        except Exception as e:
            logger.debug(f"DeFiLlama chain TVL fetch failed: {e}")
            return None
    
    async def get_total_defi_tvl(self) -> float:
        """Get total DeFi TVL across all chains"""
        try:
            response = await self.client.get(f"{self.BASE_URL}/tvl/all")
            if response.status_code == 200:
                return response.json()
            return 0
        except:
            return 0
    
    async def close(self):
        await self.client.aclose()


# ============================================================================
# COMBINED ASE FUND DATA FETCHER
# ============================================================================

class ASEFundDataFetcher:
    """
    Combined data fetcher for all ASE Fund exclusive data sources
    """
    
    def __init__(self, fred_api_key: str = None):
        self.fear_greed = FearGreedClient()
        self.fred = FREDClient(api_key=fred_api_key)
        self.defillama = DeFiLlamaClient()
    
    async def fetch_all_additional_data(self, symbol: str) -> Dict[str, Any]:
        """
        Fetch all additional data for ASE Fund analysis
        Returns combined context for agents
        """
        import asyncio
        
        # Fetch all data in parallel
        fear_greed_task = self.fear_greed.get_current()
        macro_task = self.fred.get_macro_data()
        tvl_task = self.defillama.get_protocol_tvl(symbol)
        
        fear_greed_data, macro_data, tvl_data = await asyncio.gather(
            fear_greed_task, macro_task, tvl_task,
            return_exceptions=True
        )
        
        # Handle exceptions
        if isinstance(fear_greed_data, Exception):
            logger.warning(f"Fear&Greed fetch failed: {fear_greed_data}")
            fear_greed_data = None
        if isinstance(macro_data, Exception):
            logger.warning(f"FRED fetch failed: {macro_data}")
            macro_data = None
        if isinstance(tvl_data, Exception):
            logger.warning(f"DeFiLlama fetch failed: {tvl_data}")
            tvl_data = None
        
        return {
            "fear_greed": {
                "value": fear_greed_data.value if fear_greed_data else 50,
                "classification": fear_greed_data.classification if fear_greed_data else "Neutral",
                "divergence_signal": fear_greed_data.divergence_signal if fear_greed_data else "NEUTRAL",
                "yesterday": fear_greed_data.value_yesterday if fear_greed_data else 50,
                "week_ago": fear_greed_data.value_week_ago if fear_greed_data else 50,
            } if fear_greed_data else {"value": 50, "classification": "Neutral", "divergence_signal": "NEUTRAL"},
            
            "macro": {
                "dxy": macro_data.dxy if macro_data else 104.0,
                "us10y": macro_data.us10y if macro_data else 4.2,
                "vix": macro_data.vix if macro_data else 15.0,
                "spx": macro_data.spx if macro_data else 5000.0,
                "gold": macro_data.gold if macro_data else 2000.0,
                "regime": macro_data.macro_regime if macro_data else "NEUTRAL",
                "btc_dxy_correlation": macro_data.btc_dxy_correlation if macro_data else "NEGATIVE",
            } if macro_data else {"dxy": 104.0, "us10y": 4.2, "vix": 15.0, "regime": "NEUTRAL"},
            
            "tvl": {
                "protocol": tvl_data.protocol if tvl_data else symbol,
                "tvl_usd": tvl_data.tvl_usd if tvl_data else 0,
                "change_24h": tvl_data.tvl_change_24h if tvl_data else 0,
                "change_7d": tvl_data.tvl_change_7d if tvl_data else 0,
                "health_signal": tvl_data.health_signal if tvl_data else "N/A",
            } if tvl_data else {"protocol": symbol, "tvl_usd": 0, "health_signal": "N/A"}
        }
    
    def generate_summary(self, data: Dict[str, Any]) -> str:
        """Generate human-readable summary for agents"""
        lines = ["=== ASE FUND ADDITIONAL DATA ==="]
        
        # Fear & Greed
        fg = data.get('fear_greed', {})
        lines.append(f"\n😱 FEAR & GREED INDEX: {fg.get('value', 50)} ({fg.get('classification', 'Neutral')})")
        lines.append(f"   Signal: {fg.get('divergence_signal', 'NEUTRAL')}")
        lines.append(f"   Yesterday: {fg.get('yesterday', 50)} | Week ago: {fg.get('week_ago', 50)}")
        
        # Macro
        macro = data.get('macro', {})
        lines.append(f"\n🌍 MACRO ENVIRONMENT: {macro.get('regime', 'NEUTRAL')}")
        lines.append(f"   DXY: {macro.get('dxy', 0):.1f} | US10Y: {macro.get('us10y', 0):.2f}% | VIX: {macro.get('vix', 0):.1f}")
        lines.append(f"   BTC-DXY Correlation: {macro.get('btc_dxy_correlation', 'NEGATIVE')}")
        
        # TVL
        tvl = data.get('tvl', {})
        if tvl.get('tvl_usd', 0) > 0:
            lines.append(f"\n💰 TVL ({tvl.get('protocol', 'N/A')}): ${tvl.get('tvl_usd', 0):,.0f}")
            lines.append(f"   24h: {tvl.get('change_24h', 0):+.1f}% | 7d: {tvl.get('change_7d', 0):+.1f}%")
            lines.append(f"   Health: {tvl.get('health_signal', 'N/A')}")
        
        return "\n".join(lines)
    
    async def close(self):
        await self.fear_greed.close()
        await self.fred.close()
        await self.defillama.close()


# Singleton
_ase_data_fetcher: ASEFundDataFetcher = None

async def get_ase_data_fetcher(fred_api_key: str = None) -> ASEFundDataFetcher:
    global _ase_data_fetcher
    if _ase_data_fetcher is None:
        _ase_data_fetcher = ASEFundDataFetcher(fred_api_key=fred_api_key)
    return _ase_data_fetcher

