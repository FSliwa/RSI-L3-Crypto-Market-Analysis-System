"""
TITAN V4 - FAST MODE Orchestrator
==================================

Simplified version that skips slow/broken APIs.
Target: Signal generation in < 60 seconds.

Usage:
    from ase_fund.orchestrator_fast_mode import fast_orchestrator
    await fast_orchestrator.run_signal_pipeline(['BTC', 'ETH'])
"""

import logging
import asyncio
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone

from config import get_settings
from data.market import market
from data.db import db

from .fund_manager import get_fund_manager, ASEFundManager
from .primexbt_symbols import PRIMEXBT_SYMBOLS
from .ase_fund_council import ASEFundDeepCouncil
from .fast_mode_wrapper import safe_fetch, FastModeDataFetcher

# Import ccxt wewnątrz funkcji aby uniknąć konfliktu z innymi modułami

logger = logging.getLogger("FastModeOrchestrator")
settings = get_settings()


class FastModeOrchestrator:
    """
    Fast mode orchestrator that skips slow APIs.
    Uses only essential data sources for quick signals.
    """
    
    def __init__(self):
        self.council = ASEFundDeepCouncil()
        self.fund_manager: ASEFundManager = None
        
    async def initialize(self):
        """Initialize fund manager"""
        self.fund_manager = await get_fund_manager()
        equity = await self.fund_manager.get_equity_snapshot()
        if equity:
            logger.info(f"💰 [FAST] Fund Equity: ${equity.total_equity_usd:,.2f}")
    
    async def _fetch_simple_market_data(self, symbol: str) -> Optional[Dict[str, Any]]:
        """
        Fetch ONLY essential market data directly from Binance.
        No Twitter, no slow APIs - just price, OHLCV, volume.
        """
        try:
            # Import ccxt locally to avoid conflicts with other modules
            import ccxt.async_support as ccxt_async
            
            exchange = ccxt_async.binance({
                'enableRateLimit': True,
                'options': {'defaultType': 'spot'}  # Use spot market, not futures
            })
            pair = f"{symbol}/USDT"
            
            # Fetch ticker + OHLCV in parallel
            async def get_ticker():
                try:
                    return await asyncio.wait_for(
                        exchange.fetch_ticker(pair),
                        timeout=8.0
                    )
                except Exception as e:
                    logger.warning(f"Ticker fetch failed: {e}")
                    return None
                    
            async def get_ohlcv():
                try:
                    return await asyncio.wait_for(
                        exchange.fetch_ohlcv(pair, timeframe='1h', limit=50),
                        timeout=8.0
                    )
                except Exception as e:
                    logger.warning(f"OHLCV fetch failed: {e}")
                    return []
            
            async def get_ohlcv_1m():
                try:
                    return await asyncio.wait_for(
                        exchange.fetch_ohlcv(pair, timeframe='1m', limit=100),
                        timeout=8.0
                    )
                except Exception as e:
                    return []
            
            ticker, ohlcv, ohlcv_1m = await asyncio.gather(
                get_ticker(), get_ohlcv(), get_ohlcv_1m()
            )
            
            await exchange.close()
            
            if not ticker:
                return None
            
            # Calculate simple RSI from OHLCV
            rsi = 50  # Default
            if ohlcv and len(ohlcv) >= 14:
                closes = [c[4] for c in ohlcv[-15:]]
                gains = []
                losses = []
                for i in range(1, len(closes)):
                    diff = closes[i] - closes[i-1]
                    if diff > 0:
                        gains.append(diff)
                        losses.append(0)
                    else:
                        gains.append(0)
                        losses.append(abs(diff))
                if gains and losses:
                    avg_gain = sum(gains) / len(gains)
                    avg_loss = sum(losses) / len(losses)
                    if avg_loss > 0:
                        rs = avg_gain / avg_loss
                        rsi = 100 - (100 / (1 + rs))
            
            # Convert OHLCV to dict format for ATR
            ohlcv_1m_dicts = []
            if ohlcv_1m:
                ohlcv_1m_dicts = [
                    {'open': c[1], 'high': c[2], 'low': c[3], 'close': c[4], 'volume': c[5]}
                    for c in ohlcv_1m
                ]
            
            return {
                'symbol': symbol,
                'price': ticker.get('last', 0),
                'change_24h': ticker.get('percentage', 0),
                'volume_24h': ticker.get('quoteVolume', 0),
                'high_24h': ticker.get('high', 0),
                'low_24h': ticker.get('low', 0),
                'rsi': rsi,
                'rsi_1h': rsi,
                'ohlcv': ohlcv or [],
                'ohlcv_1m': ohlcv_1m_dicts,
                'macd': {},
                'orderbook': {},
                'market_intel': {},
            }
            
        except Exception as e:
            logger.error(f"Simple market data fetch failed: {e}")
            return None
        
    async def run_signal_pipeline(self, symbols: List[str] = None):
        """Run fast signal pipeline for given symbols"""
        if not self.fund_manager:
            await self.initialize()
            
        if symbols is None:
            symbols = ['BTC', 'ETH']  # Default to BTC + ETH only
            
        logger.info(f"⚡ [FAST MODE] Starting analysis for {len(symbols)} symbols")
        
        # Process BTC and ETH in parallel
        tasks = [self._process_symbol_fast(sym) for sym in symbols]
        await asyncio.gather(*tasks, return_exceptions=True)
        
        logger.info(f"✅ [FAST MODE] Analysis complete for {len(symbols)} symbols")
        
    async def _process_symbol_fast(self, symbol: str):
        """
        Fast processing for a single symbol.
        Skips slow APIs and uses timeouts.
        """
        start_time = datetime.now(timezone.utc)
        logger.info(f"⚡ [FAST] Processing {symbol}...")
        
        try:
            # Check cooldown (10 minutes)
            if not await self._check_cooldown(symbol):
                return
                
            # 1. Fetch ESSENTIAL market data only (simple, fast)
            market_data = await self._fetch_simple_market_data(symbol)
            
            if not market_data:
                logger.warning(f"⚠️ [FAST] No market data for {symbol}")
                return
            
            # 2. Build MINIMAL context (skip slow APIs)
            context = await self._build_minimal_context(symbol, market_data)
            
            # 3. Council decision (NO timeout - let it complete)
            logger.info(f"🤖 [FAST] Running Council for {symbol}...")
            try:
                decision = await self.council.run_pipeline(symbol, context)
            except Exception as e:
                logger.warning(f"⚠️ [FAST] Council failed: {e}")
                decision = {"action": "HOLD", "confidence": 0, "reasoning": f"Council error: {e}"}
            
            if not decision:
                decision = {"action": "HOLD", "confidence": 0, "reasoning": "No decision"}
            
            # 4. Calculate position and save
            await self._finalize_signal(symbol, market_data, decision)
            
            elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
            logger.info(f"✅ [FAST] {symbol} complete in {elapsed:.1f}s")
            
        except Exception as e:
            logger.error(f"❌ [FAST] {symbol} failed: {e}")
            import traceback
            traceback.print_exc()
            
    async def _check_cooldown(self, symbol: str) -> bool:
        """Check if symbol is in cooldown period"""
        try:
            result = self.fund_manager.client.table('trading_signals_ase_investment_funds_v4')\
                .select('created_at')\
                .eq('symbol', symbol)\
                .order('created_at', desc=True)\
                .limit(1)\
                .execute()
                
            if result.data:
                from dateutil import parser
                last_time = result.data[0]['created_at']
                if isinstance(last_time, str):
                    last_time = parser.parse(last_time)
                if last_time.tzinfo is None:
                    last_time = last_time.replace(tzinfo=timezone.utc)
                    
                diff_minutes = (datetime.now(timezone.utc) - last_time).total_seconds() / 60
                
                if diff_minutes < 10:
                    logger.info(f"⏭️ [FAST] {symbol} in cooldown ({int(diff_minutes)}m ago)")
                    return False
        except Exception as e:
            logger.debug(f"Cooldown check error: {e}")
            
        return True
        
    async def _build_minimal_context(self, symbol: str, market_data: Dict) -> Dict[str, Any]:
        """
        Build minimal context with only essential data.
        Skips all slow/broken APIs.
        """
        context = {
            # Essential market data
            "symbol": symbol,
            "price": market_data.get("price", 0),
            "change_24h": market_data.get("change_24h", 0),
            "volume_24h": market_data.get("volume_24h", 0),
            "rsi": market_data.get("rsi", 50),
            "rsi_1h": market_data.get("rsi_1h", 50),
            "macd": market_data.get("macd", {}),
            "ohlcv": market_data.get("ohlcv", []),
            
            # Orderbook if available
            "orderbook": market_data.get("orderbook", {}),
            
            # Sentiment (if available from market data)
            "market_intel": market_data.get("market_intel", {}),
            
            # Skipped APIs - provide empty defaults
            "fear_greed": {"value": 50, "classification": "Neutral"},
            "macro_data": {},
            "coinglass_data": {},
            "on_chain": {},
            "l3_orderflow": {},
            "social_sentiment": {},
            
            # Timestamps
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "mode": "FAST_MODE",
        }
        
        # Try to fetch Fear & Greed (fast API)
        try:
            from .additional_data_sources import get_ase_data_fetcher
            ase_fetcher = await get_ase_data_fetcher()
            fg_data = await safe_fetch(
                ase_fetcher.fetch_fear_greed_index(),
                "fear_greed",
                default={"value": 50, "classification": "Neutral"}
            )
            if fg_data:
                context["fear_greed"] = fg_data
        except Exception as e:
            logger.debug(f"Fear & Greed fetch failed: {e}")
        
        # Try to fetch Coinglass (if API key available)
        try:
            from .coinglass_client import get_coinglass_client
            cg_client = get_coinglass_client()
            cg_data = await safe_fetch(
                cg_client.get_full_analysis(symbol.replace("USDT", "")),
                "coinglass",
                default={}
            )
            if cg_data:
                context["coinglass_data"] = cg_data
        except Exception as e:
            logger.debug(f"Coinglass fetch failed: {e}")
            
        return context
        
    async def _finalize_signal(self, symbol: str, market_data: Dict, decision: Dict):
        """Finalize and save the signal"""
        entry_price = market_data.get('price', 0)
        confidence = decision.get('confidence', 0)
        action = decision.get('action', 'HOLD')
        
        logger.info(f"📊 [FAST] {symbol}: {action} ({confidence}% conf)")
        
        # Use ATR Dynamic Stops if available
        custom_tp = 2.0
        custom_sl = 1.5
        
        try:
            from .atr_dynamic_stops import calculate_15min_dynamic_stops
            ohlcv_1m = market_data.get('ohlcv_1m') or market_data.get('ohlcv', [])
            
            if ohlcv_1m and len(ohlcv_1m) >= 20 and entry_price > 0:
                direction = "LONG" if action.upper() == 'BUY' else "SHORT"
                dynamic_stops = calculate_15min_dynamic_stops(
                    entry_price=entry_price,
                    direction=direction,
                    ohlcv=ohlcv_1m,
                    rr_ratio=1.5
                )
                if dynamic_stops:
                    custom_tp = dynamic_stops['tp_distance_pct']
                    custom_sl = dynamic_stops['sl_distance_pct']
                    logger.info(f"📊 [FAST ATR] {symbol}: TP={custom_tp:.2f}%, SL={custom_sl:.2f}%")
        except Exception as e:
            logger.debug(f"ATR calculation failed: {e}")
        
        # Calculate position
        position = None
        if action.upper() in ['BUY', 'SELL']:
            position = await self.fund_manager.calculate_position(
                symbol=symbol,
                action=action,
                entry_price=entry_price,
                confidence=confidence,
                custom_tp_pct=custom_tp,
                custom_sl_pct=custom_sl
            )
            
            if position and position.approved:
                logger.info(f"✅ [FAST] {symbol} {action} APPROVED")
            elif position:
                logger.info(f"⚠️ [FAST] {symbol} {action} REJECTED: {position.rejection_reason}")
        
        # Save signal
        signal_data = {
            "symbol": symbol,
            "action": action,
            "confidence": confidence,
            "reasoning": decision.get('reasoning', 'Fast mode analysis'),
            "duration": "15min"
        }
        
        # Only save if we have a position or it's a HOLD
        if position is not None:
            await self.fund_manager.save_signal(signal_data, position)
            logger.info(f"💾 [FAST] Signal saved for {symbol}")
        else:
            # For HOLD, just log it
            logger.info(f"⏸️ [FAST] {symbol}: HOLD - no signal to save")


# Global instance
fast_orchestrator = FastModeOrchestrator()
