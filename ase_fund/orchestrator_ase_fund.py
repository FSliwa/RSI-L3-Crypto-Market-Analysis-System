"""
ASE Investment Funds - Private Orchestrator
Duplicate of main Titan V3 orchestrator with:
- Equity tracking at signal time
- Position sizing with leverage
- Saves to trading_signals_ase_investment_funds_v4 table
"""

import logging
import asyncio
from typing import List
from datetime import datetime, timezone

from config import get_settings
from data.market import market
from data.db import db
from data.orderflow_analyzer import get_orderflow_analyzer
from agents.vision_analyst import VisionAnalyst
from memory.vector_store import vector_store
from utils.advanced_metrics import calculate_all_advanced_metrics

from .fund_manager import get_fund_manager, ASEFundManager
from .primexbt_symbols import PRIMEXBT_SYMBOLS
from .additional_data_sources import get_ase_data_fetcher
from .ase_fund_prompts import ASE_FUND_CONTEXT_HEADER
from .ase_fund_council import ASEFundDeepCouncil  # Enhanced Council with ASE Fund prompts

# New ASE Fund exclusive data sources
from .coinglass_client import get_coinglass_client
from .l3_orderflow_client import get_l3_orderflow_client
from .social_sentiment_client import get_social_sentiment_client
from .cryptoquant_client import get_cryptoquant_client
from .glassnode_client import get_glassnode_client
from .blockchain_scanner_client import get_blockchain_scanner
from .institutional_metrics_client import get_institutional_client
from .tradingview_client import get_tradingview_client
from .macro_data_client import get_macro_data_client
from .technical_indicators import get_technical_indicators
from .traditional_markets_client import get_traditional_markets_client
from .commodities_correlation_client import get_commodities_correlation_client
from .forex_correlation_client import get_forex_correlation_client
from .fixed_income_correlation_client import get_fixed_income_correlation_client
from .volatility_sentiment_correlation_client import get_volatility_sentiment_correlation_client
from .historical_learning_client import get_historical_learning_client
from .futures_curve_client import get_futures_curve_client
from .cross_crypto_correlation_client import get_cross_crypto_correlation_client
from .market_microstructure_client import get_market_microstructure_client
from .rolling_correlation_client import get_rolling_correlation_client

logger = logging.getLogger("ASEFundOrchestrator")
settings = get_settings()


class ASEFundOrchestrator:
    """
    Private Orchestrator for ASE Investment Funds.
    Uses same AI Council as Titan V3 but:
    1. Tracks equity at each signal
    2. Calculates position size with leverage
    3. Saves to separate ASE Fund table
    4. Uses PrimeXBT symbols
    """
    
    def __init__(self):
        self.council = ASEFundDeepCouncil()  # Enhanced Council with ASE Fund prompts
        self.vision = VisionAnalyst()
        self.fund_manager: ASEFundManager = None
        
    async def initialize(self):
        """Initialize fund manager and fetch equity from database"""
        self.fund_manager = await get_fund_manager()
        
        # Fetch current equity from database
        equity = await self.fund_manager.get_equity_snapshot()
        if equity:
            logger.info(f"💰 Fund Equity: ${equity.total_equity_usd:,.2f} (Available: ${equity.available_balance_usd:,.2f})")
        else:
            logger.warning("⚠️ No equity data. Update via: POST /update-equity?equity_usd=XXXXX")

    async def run_signal_pipeline(self, symbols: List[str] = None):
        """
        Runs the full AI Signal Generation Pipeline for ASE Fund.
        If symbols is None, uses all PrimeXBT symbols based on fund settings.
        """
        if not self.fund_manager:
            await self.initialize()
        
        # Get symbols from settings or use provided list
        if symbols is None:
            symbols = self.fund_manager.get_symbols_to_analyze()
            
        # Limit to top assets for efficiency (configurable)
        max_symbols = 10  # Analyze top 10 per cycle
        symbols = symbols[:max_symbols]
        
        logger.info(f"🎼 [ASE FUND] Orchestrating Signal Generation for {len(symbols)} symbols")
        logger.info(f"💰 Current Equity: ${self.fund_manager.current_equity.total_equity_usd:,.2f}" if self.fund_manager.current_equity else "⚠️ No equity data")
        leverage_mode = "MAX per symbol" if self.fund_manager.settings.use_max_leverage else "1x (disabled)"
        logger.info(f"📊 Settings: {leverage_mode}, {self.fund_manager.settings.default_tp_pct}% TP, {self.fund_manager.settings.default_sl_pct}% SL")
        
        # TITAN V4: BTC + ETH równoległe, pozostałe sekwencyjnie
        # Priorytet: BTC i ETH w dwóch równoległych procesach
        btc_eth_symbols = [s for s in symbols if s in ['BTCUSDT', 'ETHUSDT']]
        other_symbols = [s for s in symbols if s not in ['BTCUSDT', 'ETHUSDT']]
        
        # Phase 1: BTC + ETH równolegle (2 procesy)
        if btc_eth_symbols:
            logger.info(f"⚡ [PHASE 1] BTC + ETH równolegle: {btc_eth_symbols}")
            # Semaphore(2) = max 2 równoległe (BTC i ETH)
            sem_parallel = asyncio.Semaphore(2)
            
            async def bound_process_parallel(sym):
                async with sem_parallel:
                    try:
                        await self._process_single_symbol(sym)
                    except Exception as e:
                        logger.error(f"❌ [ASE FUND] Pipeline failed for {sym}: {e}")
            
            await asyncio.gather(*[bound_process_parallel(sym) for sym in btc_eth_symbols])
        
        # Phase 2: Pozostałe symbole sekwencyjnie (rate limit protection)
        if other_symbols:
            logger.info(f"🔄 [PHASE 2] Pozostałe symbole sekwencyjnie: {len(other_symbols)} symboli")
            sem_sequential = asyncio.Semaphore(1)
            
            async def bound_process_sequential(sym):
                async with sem_sequential:
                    try:
                        await self._process_single_symbol(sym)
                    except Exception as e:
                        logger.error(f"❌ [ASE FUND] Pipeline failed for {sym}: {e}")
            
            await asyncio.gather(*[bound_process_sequential(sym) for sym in other_symbols])
        
        logger.info(f"✅ [ASE FUND] Signal generation complete for {len(symbols)} symbols")
        logger.info(f"⚡ [PERFORMANCE] BTC + ETH: równolegle (2 procesy)")
        logger.info(f"🔄 [PERFORMANCE] Pozostałe {len(other_symbols)} symboli: sekwencyjnie")
        logger.info(f"🛡️ [RATE LIMIT] Coinglass + Polygon: Max 2 równoległe, min 1 sec per symbol")

    async def _process_single_symbol(self, symbol: str):
        """Process a single symbol for ASE Fund signals"""
        logger.info(f"👉 [TITAN V4] Processing {symbol}...")
        
        # 0. Deduplication Check (10 minute cooldown for 15-min trading)
        # TITAN V4: Reduced cooldown from 2h to 10min for faster signals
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
                    
                now = datetime.now(timezone.utc)
                diff_minutes = (now - last_time).total_seconds() / 60
                
                # TITAN V4: 10-minute cooldown (was 120 min in V3)
                if diff_minutes < 10:
                    logger.info(f"⏭️ [TITAN V4] Skipping {symbol}: Analyzed {int(diff_minutes)} min ago (cooldown: 10min)")
                    return
        except Exception as e:
            logger.debug(f"Dedup check error: {e}")
        
        # 1. Fetch Market Data (same as main orchestrator)
        market_data = await market.fetch_market_snapshot(symbol)
        if not market_data:
            logger.warning(f"⚠️ [ASE FUND] Skipping {symbol}: No market data.")
            return
        
        intel_data = market_data.get('market_intel', {})
        
        # 2. AI Vision Analysis
        if settings.LITE_MODE:
            vision_report = "Vision Disabled (Lite Mode)"
        else:
            vision_report = await self.vision.analyze_chart(symbol, market_data['ohlcv'])
        
        # 3. Historical Context (RAG)
        rsi_val = market_data.get('rsi') or 50.0
        change_val = market_data.get('change_24h') or 0.0
        query = f"Market condition: RSI {rsi_val:.1f}, Change {change_val:.1f}%"
        
        if settings.LITE_MODE:
            historical_context = "Memory Disabled (Lite Mode)"
        else:
            historical_context = await vector_store.search_context(query, collection="trade_lessons")
        
        # 4. News & Social
        tweets = market_data.get('social_sentiment', [])
        news_summary = f"SENTIMENT: {intel_data.get('sentiment', {}).get('label', 'NEUTRAL')} ({intel_data.get('sentiment', {}).get('score', 0)}%)\n" + \
                      "\n".join(intel_data.get('items', [])[:3]) + "\n\nTWITTER:\n" + "\n".join(tweets)

        # 5. On-Chain & Futures Data
        on_chain_data = await market.scrape_on_chain_data(symbol)
        futures_data = await market.fetch_futures_data(symbol, market_data['price'])
        btc_correlation = await market.fetch_btc_correlation(symbol)
        macro_events = await market.scrape_macro_events()
        
        multi_tf_analysis = await market.fetch_multi_timeframe_klines(symbol)
        dune_dex_data, dune_whale_data, dune_smart_money = await asyncio.gather(
            market.fetch_dune_data(symbol),
            market.fetch_whale_data(symbol),
            market.fetch_smart_money_data(symbol)
        )
        
        # 5.5. L3 Orderflow Microstructure Analysis
        orderflow_analysis = {}
        try:
            orderflow_analyzer = await get_orderflow_analyzer(tardis_api_key=settings.TARDIS_API_KEY if hasattr(settings, 'TARDIS_API_KEY') else None)
            orderflow_analysis = await orderflow_analyzer.analyze_symbol(symbol, current_price=market_data.get('price'))
            
            alert = orderflow_analysis.get('alert', {})
            if alert.get('crash_warning'):
                logger.warning(f"🔴 [ASE FUND] CRASH WARNING {symbol}: {alert.get('crash_confidence', 0):.0f}%")
            elif alert.get('pump_warning'):
                logger.info(f"🟢 [ASE FUND] PUMP SIGNAL {symbol}: {alert.get('pump_confidence', 0):.0f}%")
        except Exception as e:
            logger.warning(f"⚠️ Orderflow analysis failed: {e}")
        
        # 6. Historical Performance Stats
        hist_stats = await db.fetch_token_performance_stats(symbol)
        
        # 7. NeuroFlow V3 Insights
        neuroflow_data = await db.fetch_neuroflow_reasoning(symbol)
        
        # 7.5. Advanced Metrics
        advanced_metrics = {}
        try:
            historical_prices = []
            asset_returns = []
            btc_returns = []
            
            if '4h' in multi_tf_analysis and multi_tf_analysis['4h'].get('ohlcv'):
                ohlcv_4h = multi_tf_analysis['4h']['ohlcv']
                if ohlcv_4h and len(ohlcv_4h) > 0:
                    historical_prices = [candle.get('close', 0) for candle in ohlcv_4h if candle.get('close')]
                    for i in range(1, len(historical_prices)):
                        if historical_prices[i-1] > 0:
                            ret = (historical_prices[i] - historical_prices[i-1]) / historical_prices[i-1]
                            asset_returns.append(ret)
            
            if btc_correlation and btc_correlation.get('btc_returns'):
                btc_returns = btc_correlation.get('btc_returns', [])
            
            if len(historical_prices) >= 10:
                current_price = market_data.get('price', 0)
                technical_signal = 0.0
                if market_data.get('rsi_1h', 50) > 70:
                    technical_signal = -0.5
                elif market_data.get('rsi_1h', 50) < 30:
                    technical_signal = 0.5
                
                sentiment_signal = 0.0
                onchain_signal = 0.0
                momentum_signal = market_data.get('change_24h', 0) / 10.0
                
                advanced_metrics = await calculate_all_advanced_metrics(
                    current_price=current_price,
                    historical_prices=historical_prices,
                    asset_returns=asset_returns if len(asset_returns) >= 10 else [],
                    btc_returns=btc_returns if len(btc_returns) >= 10 else [],
                    trades=None,
                    technical_signal=technical_signal,
                    sentiment_signal=sentiment_signal,
                    onchain_signal=onchain_signal,
                    momentum_signal=momentum_signal
                )
        except Exception as e:
            logger.warning(f"⚠️ Advanced metrics failed: {e}")
        
        # 7.6. ASE FUND EXCLUSIVE: Fear & Greed, FRED Macro, DeFiLlama TVL
        ase_fund_data = {}
        ase_fund_summary = ""
        try:
            ase_data_fetcher = await get_ase_data_fetcher(
                fred_api_key=settings.FRED_API_KEY if hasattr(settings, 'FRED_API_KEY') else None
            )
            ase_fund_data = await ase_data_fetcher.fetch_all_additional_data(symbol)
            ase_fund_summary = ase_data_fetcher.generate_summary(ase_fund_data)
            
            # Log key signals
            fg = ase_fund_data.get('fear_greed', {})
            macro = ase_fund_data.get('macro', {})
            tvl = ase_fund_data.get('tvl', {})
            
            logger.info(f"😱 [ASE FUND] Fear&Greed: {fg.get('value', 50)} ({fg.get('classification', 'Neutral')}) | Signal: {fg.get('divergence_signal', 'N/A')}")
            logger.info(f"🌍 [ASE FUND] Macro: {macro.get('regime', 'NEUTRAL')} | DXY: {macro.get('dxy', 0):.1f} | VIX: {macro.get('vix', 0):.1f}")
            if tvl.get('tvl_usd', 0) > 0:
                logger.info(f"💰 [ASE FUND] TVL: ${tvl.get('tvl_usd', 0):,.0f} | 24h: {tvl.get('change_24h', 0):+.1f}% | Health: {tvl.get('health_signal', 'N/A')}")
        except Exception as e:
            logger.warning(f"⚠️ ASE Fund data fetch failed: {e}")
        
        # 7.7. ASE FUND EXCLUSIVE: Coinglass Full Derivatives Analysis
        coinglass_data = {}
        try:
            coinglass_client = get_coinglass_client()
            coinglass_data = await coinglass_client.get_full_analysis(symbol.replace("USDT", ""))
            
            # Log liquidation alert
            liq_alert = coinglass_data.get('liquidation_alert')
            if liq_alert:
                logger.warning(f"🔥 [ASE FUND] LIQUIDATION ALERT {symbol}: {liq_alert.get('type')} - {liq_alert.get('message')}")
            
            # Log Long/Short Ratio
            ls_ratio = coinglass_data.get('long_short_ratio', {})
            logger.info(f"📊 [ASE FUND] L/S Ratio: {ls_ratio.get('long_ratio', 50):.1f}% Long / {ls_ratio.get('short_ratio', 50):.1f}% Short")
            
            # Log OI-Weighted Funding (NEW)
            oi_funding = coinglass_data.get('oi_weighted_funding', {})
            if oi_funding:
                logger.info(f"💰 [ASE FUND] OI-Weighted Funding: {oi_funding.get('oi_weighted_rate_pct', 0):.4f}% | Signal: {oi_funding.get('funding_signal', 'N/A')}")
                logger.info(f"   {oi_funding.get('interpretation', '')}")
            
            # Log Basis (NEW)
            basis = coinglass_data.get('basis', {})
            if basis.get('basis_pct') is not None:
                logger.info(f"📈 [ASE FUND] Basis: {basis.get('basis_pct', 0):.4f}% | {basis.get('sentiment', 'neutral').upper()}")
                if basis.get('arbitrage_opportunity'):
                    logger.warning(f"   💰 ARBITRAGE: {basis.get('direction', 'none')}")
            
            # Log Derivatives Summary (NEW)
            deriv_summary = coinglass_data.get('derivatives_summary', '')
            if deriv_summary:
                logger.debug(f"📊 Derivatives Summary:\n{deriv_summary}")
                
        except Exception as e:
            logger.warning(f"⚠️ Coinglass data fetch failed: {e}")
        
        # 7.8. ASE FUND EXCLUSIVE: Advanced L3 Orderflow Analysis (2x WEIGHT)
        l3_orderflow_data = {}
        l3_orderflow_signal = None
        advanced_orderflow = {}
        coinglass_orderflow = {}
        polygon_orderflow = {}
        try:
            # Initialize L3 client with Coinglass API key
            l3_client = get_l3_orderflow_client(
                coinglass_api_key=settings.COINGLASS_API_KEY if hasattr(settings, 'COINGLASS_API_KEY') else None,
                polygon_api_key=settings.POLYGON_API_KEY if hasattr(settings, 'POLYGON_API_KEY') else None
            )
            binance_symbol = symbol if "USDT" in symbol else f"{symbol}USDT"
            
            # Fetch Coinglass institutional orderflow data (2x weight)
            coinglass_orderflow = await l3_client.fetch_coinglass_orderflow(binance_symbol)
            if coinglass_orderflow and not coinglass_orderflow.get('error'):
                logger.info(f"🔥 [ASE FUND] Coinglass L3 (2x WEIGHT): {coinglass_orderflow.get('combined_signal', {}).get('direction', 'N/A')}")
            
            # Fetch Polygon.io taker buy/sell and long/short estimate (2x weight)
            # This supplements Coinglass data which requires paid tier for taker data
            polygon_orderflow = await l3_client.fetch_polygon_orderflow(binance_symbol)
            if polygon_orderflow and not polygon_orderflow.get('error'):
                taker = polygon_orderflow.get('taker_buy_sell', {})
                ls = polygon_orderflow.get('long_short_estimate', {})
                if taker:
                    logger.info(f"📊 [ASE FUND] Polygon Taker (2x WEIGHT): {taker.get('signal', 'N/A')} | Delta: {taker.get('delta', 0):+.4f}")
                if ls:
                    logger.info(f"📈 [ASE FUND] Polygon L/S (2x WEIGHT): Long {ls.get('long_ratio_pct', 50):.1f}% | Short {ls.get('short_ratio_pct', 50):.1f}%")
            
            # Basic multi-timeframe analysis (2x weight)
            l3_orderflow_data = l3_client.get_multi_timeframe_analysis(binance_symbol)
            
            if l3_orderflow_data.get('signal'):
                l3_orderflow_signal = l3_orderflow_data['signal']
                weighted_conf = l3_orderflow_signal.get('confidence_weighted', l3_orderflow_signal.get('confidence', 0))
                logger.info(f"📈 [ASE FUND] L3 Orderflow (2x WEIGHT): {l3_orderflow_signal.get('type')} ({weighted_conf:.0f}% weighted)")
            
            # Log recent alerts
            for alert in l3_orderflow_data.get('alerts', [])[:3]:
                logger.warning(f"🚨 [ASE FUND] Orderflow Alert (2x): {alert.get('type')} - {alert.get('message')}")
            
            # Advanced Orderflow Analysis (NEW): Footprint, Volume Delta, POC, Absorption (2x weight)
            advanced_orderflow = l3_client.get_advanced_orderflow_analysis(binance_symbol)
            
            # Log Volume Delta with 2x weight
            vol_delta = advanced_orderflow.get('volume_delta', {})
            if vol_delta:
                logger.info(f"📊 [ASE FUND] Volume Delta (2x): {vol_delta.get('delta_trend', 'N/A')} | {vol_delta.get('trend_signal', 'N/A')}")
                if vol_delta.get('divergence'):
                    logger.warning(f"   ⚠️ DIVERGENCE (2x WEIGHT): {vol_delta.get('divergence')}")
            
            # Log POC Analysis
            poc = advanced_orderflow.get('poc_analysis', {})
            if poc:
                logger.info(f"🎯 [ASE FUND] POC: ${poc.get('poc', 0):,.2f} | {poc.get('price_vs_poc', 'N/A')} | Shift: {poc.get('poc_shift', 'N/A')}")
            
            # Log Absorption
            absorption = advanced_orderflow.get('absorption', {})
            if absorption:
                logger.info(f"🧲 [ASE FUND] Absorption: {absorption.get('overall_signal', 'N/A')} | Bid: {absorption.get('bid_absorption_count', 0)} | Ask: {absorption.get('ask_absorption_count', 0)}")
            
            # Log Combined Signal
            combined = advanced_orderflow.get('combined_signal', {})
            if combined:
                logger.info(f"🔮 [ASE FUND] Advanced Orderflow Signal: {combined.get('direction', 'N/A')} ({combined.get('strength', 0)*100:.0f}%)")
            
            # Log Summary
            summary = advanced_orderflow.get('summary', '')
            if summary:
                logger.debug(f"📊 Advanced Orderflow Summary:\n{summary}")
                
        except Exception as e:
            logger.debug(f"L3 Orderflow not available: {e}")
        
        # 7.9. ASE FUND EXCLUSIVE: TradingView News & Ideas
        tradingview_data = {}
        try:
            tv_client = get_tradingview_client()
            tradingview_data = await tv_client.get_full_analysis(symbol)
            
            tv_signal = tradingview_data.get('combined_signal', {})
            logger.info(f"📺 [ASE FUND] TradingView: {tv_signal.get('signal', 'N/A')} (Score: {tv_signal.get('score', 0):.2f})")
            
            # Log important news
            news_items = tradingview_data.get('news', {}).get('latest', [])
            for news in news_items[:2]:
                logger.info(f"📰 [ASE FUND] News: {news.get('title', '')[:60]}... [{news.get('sentiment', 'neutral')}]")
        except Exception as e:
            logger.warning(f"⚠️ TradingView data fetch failed: {e}")
        
        
        # 7.9.5 ASE FUND EXCLUSIVE: Full Social Sentiment (Twitter + Reddit + Tavily)
        social_sentiment_data = {}
        try:
            from config import get_settings as get_config_settings
            config_settings = get_config_settings()
            social_client = await get_social_sentiment_client(tavily_api_key=config_settings.TAVILY_API_KEY)
            social_sentiment_data = await social_client.get_full_analysis(symbol)
            
            twitter_count = social_sentiment_data.get("twitter", {}).get("mention_count", 0)
            reddit_count = social_sentiment_data.get("reddit", {}).get("mention_count", 0)
            tavily_count = social_sentiment_data.get("tavily", {}).get("article_count", 0)
            overall = social_sentiment_data.get("overall_sentiment", "neutral")
            
            logger.info(f"📱 [ASE FUND] Social Sentiment: {overall.upper()} (Twitter: {twitter_count}, Reddit: {reddit_count}, Tavily: {tavily_count})")
        except Exception as e:
            logger.warning(f"⚠️ Social Sentiment fetch failed: {e}")
        

        # 7.9.6 ASE FUND EXCLUSIVE: CryptoQuant On-Chain Data
        cryptoquant_data = {}
        try:
            logger.info("⛓️ [PHASE 7.9.6] CRYPTOQUANT ON-CHAIN DATA...")
            cq_client = await get_cryptoquant_client()
            cryptoquant_data = await cq_client.get_full_analysis(symbol.replace('USDT', '').replace('USD', ''))
            
            netflow = cryptoquant_data.get('exchange_netflow', {}).get('value', 0)
            mvrv = cryptoquant_data.get('mvrv_ratio', {}).get('value', 0)
            logger.info(f"⛓️ [ASE FUND] CryptoQuant: Netflow {netflow:.2f}, MVRV {mvrv:.2f}")
        except Exception as e:
            logger.warning(f"⚠️ CryptoQuant data fetch failed: {e}")
        
        # 7.9.7 ASE FUND EXCLUSIVE: Glassnode Cycle Metrics
        glassnode_data = {}
        try:
            logger.info("🔮 [PHASE 7.9.7] GLASSNODE CYCLE METRICS...")
            gn_client = await get_glassnode_client()
            glassnode_data = await gn_client.get_full_analysis(symbol.replace('USDT', '').replace('USD', '').lower())
            
            sopr = glassnode_data.get('sopr', {}).get('value', 0)
            nupl = glassnode_data.get('nupl', {}).get('value', 0)
            logger.info(f"🔮 [ASE FUND] Glassnode: SOPR {sopr:.3f}, NUPL {nupl:.3f}")
        except Exception as e:
            logger.warning(f"⚠️ Glassnode data fetch failed: {e}")
        
        # 7.9.8 ASE FUND EXCLUSIVE: Blockchain Whale Tracking
        blockchain_whale_data = {}
        try:
            logger.info("🐋 [PHASE 7.9.8] BLOCKCHAIN WHALE TRACKING...")
            from config import get_settings as get_config_settings
            config = get_config_settings()
            bc_client = await get_blockchain_scanner(
                etherscan_api_key=config.ETHERSCAN_API_KEY,
                bscscan_api_key=config.BSCSCAN_API_KEY
            )
            blockchain_whale_data = await bc_client.get_full_analysis('eth')
            
            whale_tx = blockchain_whale_data.get('recent_whale_transactions', [])
            logger.info(f"🐋 [ASE FUND] Blockchain: {len(whale_tx)} whale transactions")
        except Exception as e:
            logger.warning(f"⚠️ Blockchain whale tracking failed: {e}")
        
        # 7.9.9 ASE FUND EXCLUSIVE: Institutional Metrics (12 CRITICAL INDICATORS)
        institutional_data = {}
        try:
            logger.info("🏦 [PHASE 7.9.9] INSTITUTIONAL METRICS (BANK-GRADE)...")
            from config import get_settings as get_config_settings
            config = get_config_settings()
            inst_client = await get_institutional_client(
                tardis_key=config.TARDIS_API_KEY if hasattr(config, 'TARDIS_API_KEY') else "",
                polygon_key=config.POLYGON_API_KEY
            )
            institutional_data = await inst_client.get_full_analysis(symbol.replace('USDT', '').replace('USD', ''))
            
            mvrv_z = institutional_data.get('mvrv_zscore', {}).get('value', 0)
            nvt = institutional_data.get('nvt_signal', {}).get('value', 0)
            logger.info(f"🏦 [ASE FUND] Institutional: MVRV Z-Score {mvrv_z:.2f}, NVT {nvt:.2f}")
        except Exception as e:
            logger.warning(f"⚠️ Institutional metrics fetch failed: {e}")
        
# 7.10. ASE FUND EXCLUSIVE: Enhanced Macro Data (Fear&Greed, DXY, SPX, VIX, Yields)
        enhanced_macro_data = {}
        try:
            macro_client = get_macro_data_client()
            enhanced_macro_data = await macro_client.get_full_macro_analysis()
            
            macro_signal = enhanced_macro_data.get('analysis', {}).get('signal', 'NEUTRAL')
            macro_confidence = enhanced_macro_data.get('analysis', {}).get('confidence', 50)
            logger.info(f"🌐 [ASE FUND] Macro Analysis: {macro_signal} ({macro_confidence:.0f}% conf)")
        except Exception as e:
            logger.warning(f"⚠️ Enhanced macro data fetch failed: {e}")
        
        # 7.11. ASE FUND EXCLUSIVE: Advanced Technical Indicators
        # Ichimoku, VWAP, Bollinger Bands, ATR, Supertrend, Volume Profile, Pivot Points, Market Structure
        technical_indicators_data = {}
        try:
            ta_calculator = get_technical_indicators()
            ohlcv = market_data.get('ohlcv', [])
            
            if ohlcv and len(ohlcv) >= 50:
                technical_indicators_data = await ta_calculator.calculate_all(ohlcv, symbol)
                
                indicators = technical_indicators_data.get('indicators', {})
                
                # Log Ichimoku
                ichimoku = indicators.get('ichimoku', {})
                if ichimoku:
                    logger.info(f"☁️ [ASE FUND] Ichimoku: {ichimoku.get('trend', 'N/A').upper()} | Price {ichimoku.get('price_vs_cloud', 'N/A')} cloud | TK: {ichimoku.get('tk_cross', 'none')}")
                
                # Log Bollinger Bands
                bb = indicators.get('bollinger', {})
                if bb:
                    squeeze = "🔴 SQUEEZE!" if bb.get('squeeze') else ""
                    logger.info(f"📏 [ASE FUND] Bollinger: %B={bb.get('percent_b', 0):.2f} | Z-Score={bb.get('z_score', 0):.1f} {squeeze}")
                
                # Log Supertrend
                st = indicators.get('supertrend', {})
                if st:
                    logger.info(f"📈 [ASE FUND] Supertrend: {st.get('trend', 'N/A').upper()} @ ${st.get('value', 0):,.2f}")
                
                # Log VWAP
                vwap = indicators.get('vwap', {})
                if vwap:
                    logger.info(f"💰 [ASE FUND] VWAP: ${vwap.get('vwap', 0):,.2f} | Price {vwap.get('price_vs_vwap', 'N/A')} ({vwap.get('distance_pct', 0):+.2f}%)")
                
                # Log ATR
                atr = indicators.get('atr', {})
                if atr:
                    logger.info(f"📊 [ASE FUND] ATR: ${atr.get('atr', 0):,.4f} ({atr.get('atr_pct', 0):.2f}%) | Volatility: {atr.get('volatility', 'normal').upper()}")
                
                # Log Volume Profile
                vp = indicators.get('volume_profile', {})
                if vp:
                    logger.info(f"📊 [ASE FUND] Volume Profile: POC=${vp.get('poc', 0):,.2f} | VAH=${vp.get('vah', 0):,.2f} | VAL=${vp.get('val', 0):,.2f}")
                
                # Log Market Structure
                ms = indicators.get('market_structure', {})
                if ms:
                    bos = "🔥 BOS!" if ms.get('structure_break') else ""
                    logger.info(f"📐 [ASE FUND] Structure: {ms.get('trend', 'N/A').upper()} | HH:{ms.get('higher_highs', 0)} HL:{ms.get('higher_lows', 0)} {bos}")
                
                # Log Summary
                ta_summary = technical_indicators_data.get('summary', '')
                if ta_summary:
                    logger.debug(f"📊 Technical Indicators Summary:\n{ta_summary}")
                    
        except Exception as e:
            logger.warning(f"⚠️ Technical indicators calculation failed: {e}")
        
        # 7.1 NEW: Futures Curve Analysis (term structure)
        futures_curve_data = {}
        try:
            logger.info("📈 [PHASE 7.1] FUTURES CURVE ANALYSIS...")
            curve_client = await get_futures_curve_client()
            
            # Get full curve analysis
            futures_curve_data = await curve_client.get_full_curve_analysis(symbol.replace("/USDT", ""))
            
            curve_type = futures_curve_data.get("term_structure", {}).get("term_structure", "UNKNOWN")
            basis_pct = futures_curve_data.get("term_structure", {}).get("basis", {}).get("percentage", 0)
            
            logger.info(f"✅ Futures Curve: {curve_type}, Basis: {basis_pct:.2f}%")
            
            await curve_client.close()
            
        except Exception as e:
            logger.warning(f"⚠️ Futures curve fetch failed: {e}")
            futures_curve_data = {"error": str(e)}
        
        # 7.2 NEW: Cross-Crypto Correlation Matrix
        cross_crypto_corr = {}
        try:
            logger.info("🔗 [PHASE 7.2] CROSS-CRYPTO CORRELATIONS...")
            
            # Get symbol prices (last 30 days from 1d TF)
            symbol_prices = []
            if market_data and "ohlcv" in market_data:
                symbol_prices = [c[4] for c in market_data["ohlcv"][-30:]]
            
            if symbol_prices:
                corr_client = await get_cross_crypto_correlation_client(market)
                cross_crypto_corr = await corr_client.get_cross_crypto_correlations(
                    symbol.replace("/USDT", ""),
                    symbol_prices
                )
                
                div_score = cross_crypto_corr.get("portfolio_analysis", {}).get("diversification_score", 0)
                recommendation = cross_crypto_corr.get("portfolio_analysis", {}).get("recommendation", "UNKNOWN")
                
                logger.info(f"✅ Cross-Crypto: Div score {div_score:.2f}, {recommendation}")
            else:
                cross_crypto_corr = {"error": "Insufficient price data"}
            
        except Exception as e:
            logger.warning(f"⚠️ Cross-crypto correlation fetch failed: {e}")
            cross_crypto_corr = {"error": str(e)}
        
        # 7.2.5 NEW: Rolling Correlation & Regime Shifts (1h, 4h, 1d windows)
        rolling_correlation_data = {}
        try:
            logger.info("📊 [PHASE 7.2.5] ROLLING CORRELATIONS & REGIME SHIFTS (1h/4h/1d)...")
            
            rolling_corr_client = await get_rolling_correlation_client(market)
            
            # Collect multi-timeframe prices
            prices_1m = []
            prices_5m = []
            prices_15m = []
            prices_1h = []
            
            # Get 1m data (60+ candles for 1h window)
            try:
                ohlcv_1m = await market.fetch_ohlcv(symbol, timeframe="1m", limit=65)
                if ohlcv_1m:
                    prices_1m = [c[4] for c in ohlcv_1m]
            except Exception:
                pass
            
            # Get 5m data (48+ candles for 4h window)
            try:
                ohlcv_5m = await market.fetch_ohlcv(symbol, timeframe="5m", limit=55)
                if ohlcv_5m:
                    prices_5m = [c[4] for c in ohlcv_5m]
            except Exception:
                pass
            
            # Get 15m data (96+ candles for 1d window)
            try:
                ohlcv_15m = await market.fetch_ohlcv(symbol, timeframe="15m", limit=100)
                if ohlcv_15m:
                    prices_15m = [c[4] for c in ohlcv_15m]
            except Exception:
                pass
            
            # Get 1h data (168+ candles for 7d window)
            try:
                ohlcv_1h = await market.fetch_ohlcv(symbol, timeframe="1h", limit=175)
                if ohlcv_1h:
                    prices_1h = [c[4] for c in ohlcv_1h]
            except Exception:
                pass
            
            # Calculate rolling correlations
            if prices_1m or prices_15m:
                rolling_correlation_data = await rolling_corr_client.calculate_rolling_correlations(
                    symbol=symbol.replace("/USDT", "").replace("USDT", ""),
                    current_prices_1m=prices_1m,
                    current_prices_5m=prices_5m,
                    current_prices_15m=prices_15m,
                    current_prices_1h=prices_1h
                )
                
                summary = rolling_correlation_data.get("summary", {})
                btc_corr_1h = summary.get("btc_correlation_1h", 0)
                regime = summary.get("overall_regime", "STABLE")
                shifts = summary.get("critical_regime_shifts", 0)
                
                logger.info(f"✅ Rolling Correlations: BTC(1h)={btc_corr_1h:.2f}, Regime={regime}, Shifts={shifts}")
                
                # Log regime shift alerts
                for shift in rolling_correlation_data.get("regime_shifts", []):
                    logger.warning(f"⚠️ REGIME SHIFT: {shift.get('reference')} → {shift.get('regime')} (corr={shift.get('correlation', 0):.2f})")
                
                # Get intraday velocity for 15-min scalping
                if prices_1m:
                    velocity_data = await rolling_corr_client.get_intraday_correlation_velocity(
                        symbol=symbol.replace("/USDT", "").replace("USDT", ""),
                        current_prices_1m=prices_1m
                    )
                    rolling_correlation_data["intraday_velocity"] = velocity_data
                    
                    velocity_signal = velocity_data.get("signal", "UNKNOWN")
                    logger.info(f"📈 Intraday Velocity: {velocity_signal}")
            else:
                rolling_correlation_data = {"error": "Insufficient multi-timeframe data"}
                logger.warning("⚠️ Rolling correlations: No price data available")
            
        except Exception as e:
            logger.warning(f"⚠️ Rolling correlation fetch failed: {e}")
            rolling_correlation_data = {"error": str(e)}
        
        # 7.3 NEW: Market Microstructure Analysis
        microstructure_data = {}
        try:
            logger.info("🔬 [PHASE 7.3] MARKET MICROSTRUCTURE...")
            micro_client = await get_market_microstructure_client()
            
            # Get current orderbook for microstructure analysis
            current_orderbook = await market.get_orderbook(symbol)
            
            if current_orderbook:
                microstructure_data = await micro_client.get_full_microstructure_analysis(
                    symbol,
                    current_orderbook
                )
                
                exec_score = microstructure_data.get("execution_quality", {}).get("score", 0)
                quality = microstructure_data.get("execution_quality", {}).get("assessment", "UNKNOWN")
                
                logger.info(f"✅ Microstructure: Exec quality {exec_score}/100, {quality}")
            else:
                microstructure_data = {"error": "No orderbook available"}
            
        except Exception as e:
            logger.warning(f"⚠️ Microstructure analysis failed: {e}")
            microstructure_data = {"error": str(e)}
        
        # 7.4 NEW: Historical Learning (ML Training on 25K signals)
        historical_learning = {}
        try:
            logger.info("🧠 [PHASE 7.4] HISTORICAL LEARNING (25K+ signals)...")
            learning_client = await get_historical_learning_client()
            
            # Get learning analysis for current symbol
            historical_learning = await learning_client.get_full_learning_analysis(symbol)
            
            signals_count = historical_learning.get('signals_analyzed', 0)
            avg_conf = historical_learning.get('win_rate_stats', {}).get('avg_confidence', 0)
            
            logger.info(f"✅ Historical Learning: {signals_count:,} signals analyzed, Avg conf: {avg_conf:.1f}%")
            
        except Exception as e:
            logger.warning(f"⚠️ Historical learning fetch failed: {e}")
            historical_learning = {"error": str(e)}
        
        # 7.5 NEW: Traditional Markets Data (NYSE Top 100 + Gold + Silver)
        traditional_markets_data = {}
        try:
            logger.info("🏦 [PHASE 7.5] TRADITIONAL MARKETS (NYSE + Gold + Silver)...")
            trad_client = get_traditional_markets_client(api_key=settings.POLYGON_API_KEY)
            
            # Get crypto prices for correlation (from market_data)
            crypto_prices = []
            if market_data and "ohlcv" in market_data:
                crypto_prices = [c[4] for c in market_data["ohlcv"][-90:]]
            
            # Fetch full traditional markets analysis
            traditional_markets_data = await trad_client.get_full_traditional_markets_analysis(
                crypto_prices=crypto_prices if crypto_prices else None
            )
            
            nyse_regime = traditional_markets_data.get("market_regime", {}).get("nyse", "UNKNOWN")
            safe_haven = traditional_markets_data.get("market_regime", {}).get("safe_haven", "UNKNOWN")
            data_points = traditional_markets_data.get("data_statistics", {}).get("total_data_points", 0)
            
            logger.info(f"✅ Traditional Markets: NYSE={nyse_regime}, SafeHaven={safe_haven}, DataPoints={data_points:,}")
            
            await trad_client.close()
            
        except Exception as e:
            logger.warning(f"⚠️ Traditional markets fetch failed: {e}")
            traditional_markets_data = {"error": str(e)}
        #     traditional_markets_data = {"error": str(e)}
        
        
        # 7.6 ASE FUND EXCLUSIVE: Extended Correlations (PRIORITY 1-3)
        commodities_correlations = {}
        forex_correlations = {}
        fixed_income_correlations = {}
        volatility_sentiment_correlations = {}
        
        try:
            # Get crypto prices for correlation calculation (from market_data)
            ohlcv = market_data.get('ohlcv', [])
            crypto_prices = [c[4] for c in ohlcv[-90:]] if ohlcv else []  # c[4] = close price
            
            if len(crypto_prices) >= 30:  # Need minimum data for correlation
                logger.info("🌍 [PHASE 7.6] EXTENDED CORRELATIONS (75 pairs)...")
                
                # 7.6.1 Commodities Correlations (10 pairs)
                try:
                    logger.info("   ⛏️ [7.6.1] Commodities correlations (precious metals, energy, agricultural)...")
                    comm_client = get_commodities_correlation_client(polygon_api_key=settings.POLYGON_API_KEY)
                    commodities_correlations = await comm_client.get_commodities_correlations(crypto_prices)
                    comm_pairs = commodities_correlations.get('summary', {}).get('pairs_calculated', 0)
                    comm_regime = commodities_correlations.get('regime', 'UNKNOWN')
                    logger.info(f"   ✅ Commodities: {comm_pairs} pairs, regime: {comm_regime}")
                except Exception as e:
                    logger.warning(f"   ⚠️ Commodities correlations failed: {e}")
                
                # 7.6.2 Forex Correlations (8 pairs)
                try:
                    logger.info("   💱 [7.6.2] Forex correlations (DXY, EUR, GBP, JPY, AUD, NZD, CHF, CAD)...")
                    forex_client = get_forex_correlation_client()  # Uses demo mode - Alpha Vantage key optional
                    forex_correlations = await forex_client.get_forex_correlations(crypto_prices)
                    forex_pairs = forex_correlations.get('summary', {}).get('pairs_calculated', 0)
                    dxy_impact = forex_correlations.get('dxy_analysis', {}).get('impact', 'UNKNOWN')
                    logger.info(f"   ✅ Forex: {forex_pairs} pairs, DXY impact: {dxy_impact}")
                except Exception as e:
                    logger.warning(f"   ⚠️ Forex correlations failed: {e}")
                
                # 7.6.3 Fixed Income Correlations (7 pairs)
                try:
                    logger.info("   🏛️ [7.6.3] Fixed income correlations (Treasuries 2Y-30Y, TLT, HYG, LQD)...")
                    fi_client = get_fixed_income_correlation_client(polygon_api_key=settings.POLYGON_API_KEY)
                    fixed_income_correlations = await fi_client.get_fixed_income_correlations(crypto_prices)
                    fi_pairs = fixed_income_correlations.get('summary', {}).get('pairs_calculated', 0)
                    yield_curve = fixed_income_correlations.get('yield_curve_analysis', {}).get('curve_shape', 'UNKNOWN')
                    logger.info(f"   ✅ Fixed Income: {fi_pairs} pairs, yield curve: {yield_curve}")
                except Exception as e:
                    logger.warning(f"   ⚠️ Fixed income correlations failed: {e}")
                
                # 7.6.4 Volatility & Sentiment Correlations (5 pairs)
                try:
                    logger.info("   😱 [7.6.4] Volatility & sentiment (VIX, VVIX, MOVE, Fear&Greed)...")
                    vol_client = get_volatility_sentiment_correlation_client(polygon_api_key=settings.POLYGON_API_KEY)
                    volatility_sentiment_correlations = await vol_client.get_volatility_sentiment_correlations(crypto_prices)
                    vol_pairs = volatility_sentiment_correlations.get('summary', {}).get('pairs_calculated', 0)
                    risk_regime = volatility_sentiment_correlations.get('risk_regime_analysis', {}).get('market_regime', 'UNKNOWN')
                    logger.info(f"   ✅ Volatility/Sentiment: {vol_pairs} pairs, risk regime: {risk_regime}")
                except Exception as e:
                    logger.warning(f"   ⚠️ Volatility/sentiment correlations failed: {e}")
                
                # Calculate total correlation pairs
                total_corr_pairs = (
                    commodities_correlations.get('summary', {}).get('pairs_calculated', 0) +
                    forex_correlations.get('summary', {}).get('pairs_calculated', 0) +
                    fixed_income_correlations.get('summary', {}).get('pairs_calculated', 0) +
                    volatility_sentiment_correlations.get('summary', {}).get('pairs_calculated', 0) +
                    15 + 35  # crypto (15) + NYSE (35) from existing correlations
                )
                logger.info(f"🔗 TOTAL CORRELATION PAIRS CALCULATED: {total_corr_pairs}")
            else:
                logger.warning("⚠️ Not enough crypto price data for extended correlations (need 30+ days)")
        except Exception as e:
            logger.error(f"❌ Extended correlations phase failed: {e}")
        
        # 8. Assemble Full Context (with ASE Fund specific data)
        full_context = {
            "symbol": symbol,
            "market_data": market_data,
            "futures_data": futures_data,
            "on_chain_data": on_chain_data,
            "whale_data": dune_whale_data,
            "smart_money_data": dune_smart_money,
            "news_analysis": news_summary,
            "tweets": tweets,
            "vision_analysis": vision_report,
            "historical_context": historical_context,
            "historical_stats": hist_stats,
            "neuroflow_insights": neuroflow_data,
            "advanced_metrics": advanced_metrics,
            "btc_correlation": btc_correlation,
            "macro_events": macro_events,
            "multi_timeframe": multi_tf_analysis,
            "dune_dex_data": dune_dex_data,
            "dune_whale_data": dune_whale_data,
            "dune_smart_money": dune_smart_money,
            "orderflow_analysis": orderflow_analysis,
            "orderflow_summary": orderflow_analysis.get("summary", ""),
            "orderflow_alert": orderflow_analysis.get("alert", {}),
            "orderflow_patterns": orderflow_analysis.get("patterns", {}),
            # ASE FUND SPECIFIC: Use settings from fund
            "user_settings": {
                "takeProfit": self.fund_manager.settings.default_tp_pct,
                "stopLoss": self.fund_manager.settings.default_sl_pct,
                "leverage": "MAX_PER_SYMBOL",  # System auto-selects max leverage
                "max_position_pct": self.fund_manager.settings.max_position_size_pct
            },
            # ASE FUND: Current equity info for context
            "fund_equity": {
                "total_usd": self.fund_manager.current_equity.total_equity_usd if self.fund_manager.current_equity else 0,
                "available_usd": self.fund_manager.current_equity.available_balance_usd if self.fund_manager.current_equity else 0,
                "daily_pnl_pct": self.fund_manager.current_equity.daily_pnl_pct if self.fund_manager.current_equity else 0,
                "drawdown_pct": self.fund_manager.current_equity.drawdown_from_peak_pct if self.fund_manager.current_equity else 0
            },
            # ASE FUND EXCLUSIVE DATA: Fear & Greed, FRED Macro, DeFiLlama TVL
            "ase_fund_data": ase_fund_data,
            "ase_fund_summary": ase_fund_summary,
            "ase_fund_context_header": ASE_FUND_CONTEXT_HEADER,
            # NEW ASE FUND EXCLUSIVE: Coinglass Liquidation Heatmaps
            "coinglass_liquidations": coinglass_data,
            "liquidation_alert": coinglass_data.get('liquidation_alert'),
            "long_short_ratio": coinglass_data.get('long_short_ratio', {}),
            # NEW ASE FUND EXCLUSIVE: L3 Orderflow (Binance/Kraken WebSocket)
            "l3_orderflow": l3_orderflow_data,
            "l3_orderflow_signal": l3_orderflow_signal,
            # NEW ASE FUND EXCLUSIVE: TradingView News & Ideas
            "tradingview_analysis": tradingview_data,
            # ASE FUND EXCLUSIVE: Full Social Sentiment Data
            "social_sentiment_data": social_sentiment_data,
            "twitter_sentiment": social_sentiment_data.get("twitter", {}),
            "reddit_sentiment": social_sentiment_data.get("reddit", {}),
            "tavily_news": social_sentiment_data.get("tavily", {}),
            # ASE FUND EXCLUSIVE: Advanced On-Chain Data
            "cryptoquant_data": cryptoquant_data,
            "glassnode_data": glassnode_data,
            "blockchain_whale_data": blockchain_whale_data,
            "institutional_metrics": institutional_data,
            "tradingview_news": tradingview_data.get('news', {}),
            "tradingview_ideas_sentiment": tradingview_data.get('ideas', {}),
            "tradingview_ta": tradingview_data.get('technical_analysis', {}),
            # NEW ASE FUND EXCLUSIVE: Enhanced Macro (DXY, SPX, VIX, Yields, Gold)
            "enhanced_macro": enhanced_macro_data,
            "macro_signal": enhanced_macro_data.get('analysis', {}).get('signal', 'NEUTRAL'),
            
            # NEW ASE FUND EXCLUSIVE: Advanced Coinglass Derivatives Data
            "coinglass_funding": coinglass_data.get('funding_rate', {}),
            "coinglass_funding_history": coinglass_data.get('funding_history', {}),
            "coinglass_basis": coinglass_data.get('basis', {}),
            "coinglass_oi_weighted": coinglass_data.get('oi_weighted_funding', {}),
            "derivatives_summary": coinglass_data.get('derivatives_summary', ''),
            
            # NEW ASE FUND EXCLUSIVE: Advanced L3 Orderflow (2x WEIGHT for all L3 metrics)
            "advanced_orderflow": advanced_orderflow,
            "l3_weight_multiplier": 2.0,  # All L3 orderflow metrics have 2x weight in analysis
            "orderflow_footprint": advanced_orderflow.get('footprint', {}),
            "orderflow_volume_delta": advanced_orderflow.get('volume_delta', {}),
            "orderflow_poc": advanced_orderflow.get('poc_analysis', {}),
            "orderflow_absorption": advanced_orderflow.get('absorption', {}),
            "orderflow_combined_signal": advanced_orderflow.get('combined_signal', {}),
            "orderflow_combined_signal_weighted": advanced_orderflow.get('combined_signal', {}).get('strength_weighted', 0),
            "advanced_orderflow_summary": advanced_orderflow.get('summary', ''),
            
            # NEW: Coinglass L3 Orderflow Data (2x WEIGHT)
            "coinglass_orderflow": coinglass_orderflow,
            "coinglass_taker_buy_sell": coinglass_orderflow.get('taker_buy_sell', {}),
            "coinglass_whale_trades": coinglass_orderflow.get('whale_trades', {}),
            "coinglass_oi_depth": coinglass_orderflow.get('orderbook_depth', {}),
            "coinglass_l3_signal": coinglass_orderflow.get('combined_signal', {}),
            "coinglass_l3_weight": coinglass_orderflow.get('weight_multiplier', 2.0),
            
            # NEW: Polygon.io L3 Orderflow Data (2x WEIGHT) - Taker Buy/Sell + L/S Ratio
            "polygon_orderflow": polygon_orderflow,
            "polygon_taker_buy_sell": polygon_orderflow.get('taker_buy_sell', {}),
            "polygon_long_short_estimate": polygon_orderflow.get('long_short_estimate', {}),
            "polygon_volume_profile": polygon_orderflow.get('volume_profile', {}),
            "polygon_current_snapshot": polygon_orderflow.get('current_snapshot', {}),
            "polygon_l3_signal": polygon_orderflow.get('combined_signal', {}),
            "polygon_l3_weight": polygon_orderflow.get('weight_multiplier', 2.0),
            
            # NEW ASE FUND EXCLUSIVE: Technical Indicators
            "technical_indicators": technical_indicators_data,
            "ichimoku": technical_indicators_data.get('indicators', {}).get('ichimoku', {}),
            "bollinger_bands": technical_indicators_data.get('indicators', {}).get('bollinger', {}),
            "vwap": technical_indicators_data.get('indicators', {}).get('vwap', {}),
            "atr": technical_indicators_data.get('indicators', {}).get('atr', {}),
            "supertrend": technical_indicators_data.get('indicators', {}).get('supertrend', {}),
            "volume_profile": technical_indicators_data.get('indicators', {}).get('volume_profile', {}),
            "pivot_points": technical_indicators_data.get('indicators', {}).get('pivot_points', {}),
            "market_structure": technical_indicators_data.get('indicators', {}).get('market_structure', {}),
            "technical_summary": technical_indicators_data.get('summary', ''),
            
            # NEW ASE FUND EXCLUSIVE: Traditional Markets (NYSE + Gold + Silver)
            "traditional_markets": traditional_markets_data,
            "nyse_top_100": traditional_markets_data.get("nyse_top_100", {}),
            "precious_metals": traditional_markets_data.get("precious_metals", {}),
            "trad_correlations": traditional_markets_data.get("correlations", {}),
            "trad_market_regime": traditional_markets_data.get("market_regime", {}),
            "trad_trading_signals": traditional_markets_data.get("trading_signals", {}),
            
            # NEW ASE FUND EXCLUSIVE: Extended Correlations (75 total pairs)
            "commodities_correlations": commodities_correlations,
            "commodities_regime": commodities_correlations.get("regime", ""),
            "gold_correlation": commodities_correlations.get("precious_metals", {}).get("Gold", {}),
            "oil_correlation": commodities_correlations.get("energy", {}).get("WTI_Crude", {}),
            
            "forex_correlations": forex_correlations,
            "dxy_analysis": forex_correlations.get("dxy_analysis", {}),
            "dxy_correlation": forex_correlations.get("major_pairs", {}).get("US_Dollar_Index", {}).get("correlation", 0),
            
            "fixed_income_correlations": fixed_income_correlations,
            "yield_curve_analysis": fixed_income_correlations.get("yield_curve_analysis", {}),
            "tlt_correlation": fixed_income_correlations.get("bond_etfs", {}).get("Long_Term_Treasury_ETF", {}),
            "hyg_correlation": fixed_income_correlations.get("bond_etfs", {}).get("High_Yield_Corporate_Bond_ETF", {}),
            
            "volatility_sentiment_correlations": volatility_sentiment_correlations,
            "vix_correlation": volatility_sentiment_correlations.get("volatility_indices", {}).get("CBOE_Volatility_Index", {}),
            "fear_greed_correlation": volatility_sentiment_correlations.get("sentiment_indicators", {}).get("Fear_Greed_Index", {}),
            "risk_regime_analysis": volatility_sentiment_correlations.get("risk_regime_analysis", {}),
            
            # NEW ASE FUND EXCLUSIVE: Historical Learning (ML Training)
            "historical_learning": historical_learning,
            "ml_win_rate_stats": historical_learning.get("win_rate_stats", {}),
            "ml_by_symbol": historical_learning.get("by_symbol", {}),
            "ml_best_conditions": historical_learning.get("best_conditions", {}),
            "ml_recent_performance": historical_learning.get("recent_performance", {}),
            "ml_insights": historical_learning.get("learning_insights", {}),
            
            # NEW: Futures Curve Analysis
            "futures_curve": futures_curve_data,
            "term_structure": futures_curve_data.get("term_structure", {}),
            "basis_analysis": futures_curve_data.get("analysis", {}),
            
            # NEW: Cross-Crypto Correlation Matrix
            "cross_crypto_correlations": cross_crypto_corr,
            "crypto_correlations": cross_crypto_corr.get("correlations", {}),
            "portfolio_diversification": cross_crypto_corr.get("portfolio_analysis", {}),
            
            # NEW: Market Microstructure
            "market_microstructure": microstructure_data,
            "spread_dynamics": microstructure_data.get("spread_dynamics", {}),
            "mm_patterns": microstructure_data.get("market_maker_patterns", {}),
            "execution_quality": microstructure_data.get("execution_quality", {}),
            
            # NEW: Rolling Correlations & Regime Shifts (1h, 4h, 1d windows)
            "rolling_correlations": rolling_correlation_data,
            "btc_correlation_1h": rolling_correlation_data.get("summary", {}).get("btc_correlation_1h", 0),
            "eth_correlation_1h": rolling_correlation_data.get("summary", {}).get("eth_correlation_1h", 0),
            "correlation_regime": rolling_correlation_data.get("summary", {}).get("overall_regime", "STABLE"),
            "correlation_regime_shifts": rolling_correlation_data.get("regime_shifts", []),
            "correlation_trading_signals": rolling_correlation_data.get("trading_signals", []),
            "intraday_correlation_velocity": rolling_correlation_data.get("intraday_velocity", {}),
            "correlation_independence_score": rolling_correlation_data.get("summary", {}).get("independence_score", 0)
        }

        # 9. Convene the Council (same AI as main Titan V3)
        decision = await self.council.run_pipeline(symbol, full_context)
        
        # 10. Calculate Position Size with Leverage
        entry_price = market_data.get('price', 0)
        confidence = decision.get('confidence', 0)
        action = decision.get('action', 'HOLD')
        
        # NEW: ATR-Based Dynamic Stops for ~15 minute trades
        # Uses price velocity to calculate optimal SL/TP distances
        from .atr_dynamic_stops import calculate_15min_dynamic_stops
        
        ohlcv_1m = market_data.get('ohlcv_1m') or market_data.get('ohlcv', [])
        
        dynamic_stops = None
        if ohlcv_1m and len(ohlcv_1m) >= 20 and entry_price > 0:
            direction = "LONG" if action.upper() == 'BUY' else "SHORT"
            dynamic_stops = calculate_15min_dynamic_stops(
                entry_price=entry_price,
                direction=direction,
                ohlcv=ohlcv_1m,
                rr_ratio=1.5  # 1.5:1 Risk/Reward
            )
            
            if dynamic_stops:
                custom_tp = dynamic_stops['tp_distance_pct']
                custom_sl = dynamic_stops['sl_distance_pct']
                logger.warning(f"📊 [ATR DYNAMIC] {symbol}: TP={custom_tp:.2f}%, SL={custom_sl:.2f}% | "
                           f"ATR={dynamic_stops['atr_pct']:.2f}% ({dynamic_stops['volatility_class']}) | "
                           f"Expected: ~{dynamic_stops['expected_duration_minutes']:.0f} min")
            else:
                # Fallback to defaults
                custom_tp = 2.0
                custom_sl = 1.5
                logger.warning(f"📊 [ATR DYNAMIC] {symbol}: Fallback to defaults TP={custom_tp}%, SL={custom_sl}%")
        else:
            # No OHLCV data - use defaults
            custom_tp = 2.0
            custom_sl = 1.5
            logger.warning(f"📊 [ATR DYNAMIC] {symbol}: No OHLCV, using defaults TP={custom_tp}%, SL={custom_sl}%")
        
        # Opcjonalnie: Walidacja wartości z Chairman (jeśli chcemy je użyć jako override)
        execution_data = decision.get('execution', {})
        if execution_data.get('takeProfit') and entry_price > 0:
            tp_raw = execution_data['takeProfit']
            
            # Parse TP: może być float, string z liczbą, lub string "X / Y / Z"
            try:
                if isinstance(tp_raw, str):
                    # Jeśli string zawiera "/" (np. "88.92 / 89.25 / 90.00"), weź pierwszą wartość
                    if '/' in tp_raw:
                        tp_price = float(tp_raw.split('/')[0].strip())
                    else:
                        tp_price = float(tp_raw.strip())
                else:
                    tp_price = float(tp_raw)
                
                if action.upper() == 'BUY':
                    chairman_tp = ((tp_price - entry_price) / entry_price) * 100
                else:
                    chairman_tp = ((entry_price - tp_price) / entry_price) * 100
                
                # Użyj wartości z Chairman TYLKO jeśli jest sensowna (0.5% - 10%)
                if 0.5 <= abs(chairman_tp) <= 10.0:
                    custom_tp = abs(chairman_tp)
                    logger.info(f"✅ Using Chairman TP: {custom_tp:.2f}% (from {tp_raw})")
                else:
                    logger.warning(f"⚠️ Chairman TP {chairman_tp:.2f}% out of range, using default {custom_tp}%")
            except (ValueError, TypeError, AttributeError) as e:
                logger.warning(f"⚠️ Failed to parse Chairman TP '{tp_raw}': {e}, using default {custom_tp}%")
                
        if execution_data.get('stopLoss') and entry_price > 0:
            sl_raw = execution_data['stopLoss']
            
            # Parse SL: może być float lub string
            try:
                if isinstance(sl_raw, str):
                    sl_price = float(sl_raw.strip())
                else:
                    sl_price = float(sl_raw)
                
                if action.upper() == 'BUY':
                    chairman_sl = ((entry_price - sl_price) / entry_price) * 100
                else:
                    chairman_sl = ((sl_price - entry_price) / entry_price) * 100
                
                # Użyj wartości z Chairman TYLKO jeśli jest sensowna (0.5% - 10%)
                if 0.5 <= abs(chairman_sl) <= 10.0:
                    custom_sl = abs(chairman_sl)
                    logger.info(f"✅ Using Chairman SL: {custom_sl:.2f}% (from {sl_raw})")
                else:
                    logger.warning(f"⚠️ Chairman SL {chairman_sl:.2f}% out of range, using default {custom_sl}%")
            except (ValueError, TypeError) as e:
                logger.warning(f"⚠️ Failed to parse Chairman SL '{sl_raw}': {e}, using default {custom_sl}%")
        
        # Calculate position
        position = self.fund_manager.calculate_position(
            symbol=symbol,
            action=action,
            entry_price=entry_price,
            confidence=confidence,
            custom_tp_pct=custom_tp,  # Zawsze używamy custom_tp (default 2%)
            custom_sl_pct=custom_sl   # Zawsze używamy custom_sl (default 1.5%)
        )
        
        # 11. Log Decision
        if action in ['BUY', 'SELL']:
            if position.is_valid:
                logger.info(f"✅ [ASE FUND] {symbol} {action} @ ${entry_price:.4f}")
                logger.info(f"   💰 Position: {position.position_size_tokens:.4f} tokens (${position.margin_required_usd:.2f} margin @ {position.leverage}x)")
                logger.info(f"   📊 Exposure: ${position.effective_exposure_usd:.2f} | Risk: ${position.max_loss_usd:.2f} ({position.position_risk_pct:.1f}% equity)")
                logger.info(f"   🎯 TP: ${position.take_profit_price:.4f} (+{position.take_profit_pct}%) | SL: ${position.stop_loss_price:.4f} (-{position.stop_loss_pct}%)")
                logger.info(f"   📈 R:R {position.risk_reward_ratio}:1 | Kelly: {position.kelly_criterion:.2%}")
            else:
                logger.warning(f"⚠️ [ASE FUND] {symbol} {action} REJECTED: {position.rejection_reason}")
        else:
            logger.info(f"⏸️ [ASE FUND] {symbol} HOLD (Conf: {confidence}%)")
        
        # 12. Save Signal to ASE Fund Table
        # TITAN V4: Hardcoded 15-minute trade duration
        signal_data = {
            "symbol": symbol,
            "action": action,
            "confidence": confidence,
            "reasoning": decision.get('reasoning', f"Status: {decision.get('note', 'No details')}"),
            "duration": "15min"  # HARDCODED: TITAN V4 expects 15-minute trades
        }
        
        await self.fund_manager.save_signal(signal_data, position)


# Global instance
ase_fund_orchestrator = ASEFundOrchestrator()

