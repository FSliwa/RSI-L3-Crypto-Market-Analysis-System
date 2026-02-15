"""
ASE Fund Data Storage Module
Saves all collected data to Supabase for analysis and backtesting

This module provides a unified interface for saving data snapshots
from all sources (Twitter, Reddit, TradingView, Coinglass, etc.)
"""

import logging
import json
import time
import asyncio
from typing import Dict, Any, Optional, List
from datetime import datetime
from uuid import UUID
import os

logger = logging.getLogger("ASEFundDataStorage")


class DataStorageClient:
    """
    Unified data storage client for ASE Fund V4.
    Saves all external data to ase_fund_data_snapshots_v4 table.
    """
    
    TABLE_NAME = "ase_fund_data_snapshots_v4"
    
    # Data source constants
    SOURCE_TWITTER = "twitter"
    SOURCE_REDDIT = "reddit"
    SOURCE_TAVILY = "tavily"
    SOURCE_TRADINGVIEW_IDEAS = "tradingview_ideas"
    SOURCE_TRADINGVIEW_NEWS = "tradingview_news"
    SOURCE_TRADINGVIEW_TA = "tradingview_ta"
    SOURCE_COINGLASS = "coinglass"
    SOURCE_MACRO = "macro"
    SOURCE_CRYPTOQUANT = "cryptoquant"
    SOURCE_GLASSNODE = "glassnode"
    SOURCE_BLOCKCHAIN_ETH = "blockchain_eth"
    SOURCE_BLOCKCHAIN_BSC = "blockchain_bsc"
    SOURCE_ORDERFLOW_L2 = "orderflow_l2"
    SOURCE_ORDERFLOW_L3 = "orderflow_l3"
    SOURCE_TECHNICAL = "technical"
    
    # Data type constants
    TYPE_SENTIMENT = "sentiment"
    TYPE_ORDERFLOW = "orderflow"
    TYPE_DERIVATIVES = "derivatives"
    TYPE_MACRO = "macro"
    TYPE_ONCHAIN = "onchain"
    TYPE_TECHNICAL = "technical"
    TYPE_NEWS = "news"
    TYPE_IDEAS = "ideas"
    TYPE_WHALE = "whale"
    
    def __init__(self):
        self._client = None
        self._initialized = False
        self._current_cycle_id: Optional[str] = None
        
    async def initialize(self):
        """Initialize Supabase connection"""
        if self._initialized:
            return
            
        try:
            from supabase import create_client
            
            # Try to get from config first, then fall back to env vars
            try:
                from config import get_settings
                settings = get_settings()
                supabase_url = settings.SUPABASE_URL
                supabase_key = settings.SUPABASE_SERVICE_ROLE_KEY
            except Exception:
                supabase_url = os.getenv("SUPABASE_URL", "")
                supabase_key = os.getenv("SUPABASE_SERVICE_KEY", "")
            
            if not supabase_url or not supabase_key:
                logger.warning("⚠️ Supabase credentials not found. Data storage disabled.")
                return
            
            self._client = create_client(supabase_url, supabase_key)
            self._initialized = True
            logger.info("✅ DataStorageClient initialized")
            
        except Exception as e:
            logger.error(f"❌ Failed to initialize DataStorageClient: {e}")
    
    def set_analysis_cycle_id(self, cycle_id: str):
        """Set the current analysis cycle ID for linking related snapshots"""
        self._current_cycle_id = cycle_id
        logger.debug(f"📊 Analysis cycle ID set: {cycle_id}")
    
    def _serialize_data(self, data: Any) -> Any:
        """Serialize data for JSON storage"""
        if isinstance(data, datetime):
            return data.isoformat()
        elif isinstance(data, UUID):
            return str(data)
        elif isinstance(data, dict):
            return {k: self._serialize_data(v) for k, v in data.items()}
        elif isinstance(data, list):
            return [self._serialize_data(item) for item in data]
        elif hasattr(data, '__dict__'):
            return self._serialize_data(data.__dict__)
        return data
    
    async def save_snapshot(
        self,
        symbol: str,
        data_source: str,
        data_type: str,
        raw_data: Dict[str, Any],
        processed_data: Optional[Dict[str, Any]] = None,
        summary: Optional[str] = None,
        sentiment_score: Optional[float] = None,
        signal: Optional[str] = None,
        confidence: Optional[float] = None,
        data_points_count: Optional[int] = None,
        collection_duration_ms: Optional[int] = None,
        error_message: Optional[str] = None
    ) -> Optional[str]:
        """
        Save a data snapshot to Supabase.
        
        Args:
            symbol: Trading symbol (e.g., 'BTC', 'ETH')
            data_source: Source of data (e.g., 'twitter', 'coinglass')
            data_type: Type of data (e.g., 'sentiment', 'orderflow')
            raw_data: Complete raw response from source
            processed_data: Optional processed/analyzed data
            summary: Optional human-readable summary
            sentiment_score: Optional sentiment score (-1.0 to 1.0)
            signal: Optional signal ('BULLISH', 'BEARISH', 'NEUTRAL')
            confidence: Optional confidence score (0-100)
            data_points_count: Optional number of data points collected
            collection_duration_ms: Optional collection duration in ms
            error_message: Optional error message if collection failed
            
        Returns:
            UUID of saved snapshot, or None if save failed
        """
        if not self._initialized or not self._client:
            logger.debug(f"⏭️ Data storage not initialized, skipping save for {symbol}/{data_source}")
            return None
        
        start_time = time.time()
        
        try:
            # Serialize data for JSONB storage
            serialized_raw = self._serialize_data(raw_data)
            serialized_processed = self._serialize_data(processed_data) if processed_data else None
            
            # Build record
            record = {
                "symbol": symbol.upper().replace("USDT", "").replace("USD", ""),
                "data_source": data_source,
                "data_type": data_type,
                "raw_data": serialized_raw,
                "processed_data": serialized_processed,
                "summary": summary,
                "sentiment_score": sentiment_score,
                "signal": signal,
                "confidence": confidence,
                "data_points_count": data_points_count,
                "collection_duration_ms": collection_duration_ms or int((time.time() - start_time) * 1000),
                "error_message": error_message,
                "analysis_cycle_id": self._current_cycle_id
            }
            
            # Remove None values
            record = {k: v for k, v in record.items() if v is not None}
            
            # Insert into Supabase
            result = self._client.table(self.TABLE_NAME).insert(record).execute()
            
            if result.data:
                snapshot_id = result.data[0].get("id")
                logger.debug(f"💾 Saved {data_source}/{data_type} for {symbol} (ID: {snapshot_id[:8]}...)")
                return snapshot_id
            
            return None
            
        except Exception as e:
            logger.error(f"❌ Failed to save snapshot {symbol}/{data_source}: {e}")
            return None
    
    async def save_twitter_data(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save Twitter sentiment data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_TWITTER,
            data_type=self.TYPE_SENTIMENT,
            raw_data=data,
            processed_data={
                "mention_count": data.get("mention_count", 0),
                "bullish_posts": data.get("bullish_posts", 0),
                "bearish_posts": data.get("bearish_posts", 0),
                "bullish_ratio": data.get("bullish_ratio", 50)
            },
            summary=f"Twitter: {data.get('sentiment', 'neutral')} ({data.get('mention_count', 0)} tweets)",
            sentiment_score=data.get("sentiment_score"),
            signal=data.get("sentiment", "neutral").upper(),
            confidence=data.get("bullish_ratio"),
            data_points_count=data.get("mention_count", 0),
            collection_duration_ms=duration_ms
        )
    
    async def save_reddit_data(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save Reddit sentiment data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_REDDIT,
            data_type=self.TYPE_SENTIMENT,
            raw_data=data,
            processed_data={
                "post_count": data.get("post_count", 0),
                "total_upvotes": data.get("total_upvotes", 0),
                "total_comments": data.get("total_comments", 0),
                "engagement_level": data.get("engagement_level", "LOW")
            },
            summary=f"Reddit: {data.get('sentiment', 'neutral')} ({data.get('post_count', 0)} posts)",
            sentiment_score=data.get("sentiment_score"),
            signal=data.get("sentiment", "neutral").upper(),
            data_points_count=data.get("post_count", 0),
            collection_duration_ms=duration_ms
        )
    
    async def save_tavily_data(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save Tavily news data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_TAVILY,
            data_type=self.TYPE_NEWS,
            raw_data=data,
            processed_data={
                "article_count": data.get("article_count", 0),
                "bullish_articles": data.get("bullish_articles", 0),
                "bearish_articles": data.get("bearish_articles", 0)
            },
            summary=f"Tavily: {data.get('sentiment', 'neutral')} ({data.get('article_count', 0)} articles)",
            sentiment_score=None,  # Tavily doesn't provide numeric score
            signal=data.get("sentiment", "neutral").upper(),
            data_points_count=data.get("article_count", 0),
            collection_duration_ms=duration_ms
        )
    
    async def save_tradingview_ideas(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save TradingView ideas data"""
        ideas = data.get("ideas", {})
        summary_data = ideas.get("summary", {})
        
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_TRADINGVIEW_IDEAS,
            data_type=self.TYPE_IDEAS,
            raw_data=data,
            processed_data={
                "long_ideas": summary_data.get("long_ideas", 0),
                "short_ideas": summary_data.get("short_ideas", 0),
                "sentiment_ratio": summary_data.get("sentiment_ratio", 0.5)
            },
            summary=f"TV Ideas: {ideas.get('sentiment', 'neutral')} ({summary_data.get('total_ideas_scanned', 0)} ideas)",
            signal=ideas.get("sentiment", "neutral").upper(),
            data_points_count=summary_data.get("total_ideas_scanned", 0),
            collection_duration_ms=duration_ms
        )
    
    async def save_tradingview_news(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save TradingView news data"""
        news = data.get("news", {})
        
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_TRADINGVIEW_NEWS,
            data_type=self.TYPE_NEWS,
            raw_data=news,
            processed_data={
                "total_count": news.get("total_count", 0),
                "bullish_count": news.get("bullish_count", 0),
                "bearish_count": news.get("bearish_count", 0)
            },
            summary=f"TV News: {news.get('sentiment', 'neutral')} ({news.get('total_count', 0)} articles)",
            signal=news.get("sentiment", "neutral").upper(),
            data_points_count=news.get("total_count", 0),
            collection_duration_ms=duration_ms
        )
    
    async def save_tradingview_ta(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save TradingView technical analysis data"""
        ta = data.get("technical_analysis", {})
        
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_TRADINGVIEW_TA,
            data_type=self.TYPE_TECHNICAL,
            raw_data=ta,
            processed_data={
                "recommendation": ta.get("recommendation"),
                "recommendation_score": ta.get("recommendation_score"),
                "ma_signal": ta.get("moving_averages_signal"),
                "oscillators_signal": ta.get("oscillators_signal")
            },
            summary=f"TV TA: {ta.get('recommendation', 'NEUTRAL')}",
            sentiment_score=ta.get("recommendation_score"),
            signal=ta.get("recommendation", "NEUTRAL"),
            collection_duration_ms=duration_ms
        )
    
    async def save_coinglass_data(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save Coinglass derivatives data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_COINGLASS,
            data_type=self.TYPE_DERIVATIVES,
            raw_data=data,
            processed_data={
                "long_ratio": data.get("long_short_ratio", {}).get("long_ratio"),
                "short_ratio": data.get("long_short_ratio", {}).get("short_ratio"),
                "open_interest": data.get("open_interest", {}).get("value"),
                "funding_rate": data.get("funding_rate", {}).get("rate")
            },
            summary=data.get("summary", f"Coinglass: {data.get('signal', 'NEUTRAL')}"),
            signal=data.get("signal", "NEUTRAL"),
            collection_duration_ms=duration_ms
        )
    
    async def save_macro_data(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save macro economic data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_MACRO,
            data_type=self.TYPE_MACRO,
            raw_data=data,
            processed_data={
                "fear_greed_index": data.get("fear_greed", {}).get("value"),
                "fear_greed_label": data.get("fear_greed", {}).get("label"),
                "dxy": data.get("dxy", {}).get("value"),
                "vix": data.get("vix", {}).get("value"),
                "regime": data.get("regime")
            },
            summary=data.get("summary", f"Macro: {data.get('regime', 'NEUTRAL')}"),
            signal=data.get("regime", "NEUTRAL"),
            collection_duration_ms=duration_ms
        )
    
    async def save_cryptoquant_data(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save CryptoQuant on-chain data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_CRYPTOQUANT,
            data_type=self.TYPE_ONCHAIN,
            raw_data=data,
            processed_data={
                "netflow": data.get("exchange_netflow", {}).get("value"),
                "netflow_signal": data.get("exchange_netflow", {}).get("signal"),
                "mvrv": data.get("mvrv", {}).get("ratio"),
                "stablecoin_ratio": data.get("stablecoin_ratio", {}).get("ratio")
            },
            summary=data.get("summary", f"CryptoQuant: {data.get('combined_signal', 'NEUTRAL')}"),
            signal=data.get("combined_signal", "NEUTRAL"),
            collection_duration_ms=duration_ms
        )
    
    async def save_glassnode_data(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save Glassnode on-chain data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_GLASSNODE,
            data_type=self.TYPE_ONCHAIN,
            raw_data=data,
            processed_data={
                "sopr": data.get("sopr", {}).get("value"),
                "nupl": data.get("nupl", {}).get("value"),
                "lth_sth_ratio": data.get("lth_sth_ratio", {}).get("ratio"),
                "cycle_phase": data.get("cycle_phase")
            },
            summary=data.get("summary", f"Glassnode: {data.get('cycle_signal', 'NEUTRAL')}"),
            signal=data.get("cycle_signal", "NEUTRAL"),
            collection_duration_ms=duration_ms
        )
    
    async def save_blockchain_data(self, symbol: str, chain: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save blockchain scanner data (Etherscan/BscScan)"""
        source = self.SOURCE_BLOCKCHAIN_ETH if chain.lower() == "eth" else self.SOURCE_BLOCKCHAIN_BSC
        
        return await self.save_snapshot(
            symbol=symbol,
            data_source=source,
            data_type=self.TYPE_WHALE,
            raw_data=data,
            processed_data={
                "whale_activity": data.get("whale_activity", {}),
                "gas_fees": data.get("gas_fees", {})
            },
            summary=data.get("summary", f"Blockchain: {data.get('combined_signal', 'NEUTRAL')}"),
            signal=data.get("combined_signal", "NEUTRAL"),
            collection_duration_ms=duration_ms
        )
    
    async def save_orderflow_l2(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save L2 orderbook data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_ORDERFLOW_L2,
            data_type=self.TYPE_ORDERFLOW,
            raw_data=data,
            processed_data={
                "bid_depth": data.get("bid_depth"),
                "ask_depth": data.get("ask_depth"),
                "imbalance": data.get("imbalance"),
                "spread": data.get("spread")
            },
            summary=f"L2 Orderflow: Imbalance {data.get('imbalance', 0):.2f}",
            collection_duration_ms=duration_ms
        )
    
    async def save_orderflow_l3(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save L3 orderbook data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_ORDERFLOW_L3,
            data_type=self.TYPE_ORDERFLOW,
            raw_data=data,
            processed_data={
                "cvd": data.get("cvd"),
                "delta": data.get("delta"),
                "footprint": data.get("footprint_summary", {}),
                "absorption": data.get("absorption_detected", False)
            },
            summary=f"L3 Orderflow: CVD {data.get('cvd', 0):.2f}",
            signal=data.get("signal", "NEUTRAL"),
            collection_duration_ms=duration_ms
        )
    
    async def save_technical_indicators(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save technical indicators data"""
        return await self.save_snapshot(
            symbol=symbol,
            data_source=self.SOURCE_TECHNICAL,
            data_type=self.TYPE_TECHNICAL,
            raw_data=data,
            processed_data={
                "ichimoku_signal": data.get("ichimoku", {}).get("signal"),
                "bollinger_position": data.get("bollinger", {}).get("position"),
                "supertrend": data.get("supertrend", {}).get("direction"),
                "market_structure": data.get("market_structure", {}).get("trend")
            },
            summary=f"Technical: {data.get('overall_signal', 'NEUTRAL')}",
            signal=data.get("overall_signal", "NEUTRAL"),
            collection_duration_ms=duration_ms
        )
    
    async def save_social_combined(self, symbol: str, data: Dict[str, Any], duration_ms: int = 0) -> Optional[str]:
        """Save combined social sentiment data (Twitter + Reddit + Tavily)"""
        combined = data.get("combined", {})
        
        return await self.save_snapshot(
            symbol=symbol,
            data_source="social_combined",
            data_type=self.TYPE_SENTIMENT,
            raw_data=data,
            processed_data={
                "total_mentions": combined.get("total_mentions", 0),
                "total_engagement": combined.get("total_engagement", 0),
                "volume_level": combined.get("volume_level"),
                "divergence_type": data.get("divergence", {}).get("divergence_type")
            },
            summary=data.get("summary", f"Social: {combined.get('sentiment', 'neutral')}"),
            sentiment_score=combined.get("score"),
            signal=data.get("signal", "NEUTRAL"),
            data_points_count=combined.get("total_mentions", 0),
            collection_duration_ms=duration_ms
        )
    
    async def close(self):
        """Close any connections"""
        self._initialized = False
        self._client = None
        logger.info("DataStorageClient closed")


# Singleton instance
_data_storage_client: Optional[DataStorageClient] = None


async def get_data_storage_client() -> DataStorageClient:
    """Get or create data storage client instance"""
    global _data_storage_client
    if _data_storage_client is None:
        _data_storage_client = DataStorageClient()
        await _data_storage_client.initialize()
    return _data_storage_client

