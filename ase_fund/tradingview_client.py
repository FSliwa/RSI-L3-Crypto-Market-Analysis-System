"""
TradingView Client for ASE Investment Funds (ENHANCED)
Maximum data collection for news and trading ideas

Features:
- 50 trading ideas from analysts
- 30 news articles
- Full technical analysis
- Multi-symbol support

All data is automatically saved to Supabase (ase_fund_data_snapshots_v4 table)
"""

import logging
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from datetime import datetime
import re
import asyncio

import httpx

logger = logging.getLogger("TradingViewClient")

# Import data storage (lazy to avoid circular imports)
_data_storage = None

async def _get_data_storage():
    """Lazy import and get data storage client"""
    global _data_storage
    if _data_storage is None:
        try:
            from .data_storage import get_data_storage_client
            _data_storage = await get_data_storage_client()
        except Exception as e:
            logger.warning(f"⚠️ Could not initialize data storage: {e}")
    return _data_storage


@dataclass
class TradingViewIdea:
    """Trading idea from TradingView"""
    id: str
    title: str
    symbol: str
    direction: str  # 'long', 'short', 'neutral'
    author: str
    author_reputation: float
    likes: int
    published_at: datetime
    description: str
    timeframe: str
    labels: List[str]


@dataclass
class TradingViewNews:
    """News article from TradingView"""
    id: str
    title: str
    source: str
    published_at: datetime
    symbols: List[str]
    sentiment: str  # 'bullish', 'bearish', 'neutral'
    url: str


class TradingViewClient:
    """
    TradingView Client for news and ideas - MAXIMUM DATA COLLECTION
    
    Limits:
    - Ideas: 50 (up from 20)
    - News: 30 (up from 10) + CryptoCompare fallback (50 FREE!)
    - Technical Analysis: Full indicator set
    
    Fallback sources:
    - CryptoCompare News API (FREE, 50 articles, no API key needed!)
    """
    
    # Public endpoints
    IDEAS_URL = "https://www.tradingview.com/ideas/search/"
    NEWS_RSS_URL = "https://www.tradingview.com/feed/"
    SYMBOL_DATA_URL = "https://scanner.tradingview.com/crypto/scan"
    NEWS_API_URL = "https://news-headlines.tradingview.com/v2/view/headlines/symbol"
    
    # CryptoCompare FREE API (no key needed!)
    CRYPTOCOMPARE_NEWS_URL = "https://min-api.cryptocompare.com/data/v2/news/"
    
    # Maximum limits
    MAX_IDEAS = 50
    MAX_NEWS = 500  # Increased: 30 TradingView + 50 CryptoCompare fallback
    
    def __init__(self):
        self._http_client: Optional[httpx.AsyncClient] = None
        logger.info(f"📈 TradingView Client initialized (Ideas: {self.MAX_IDEAS}, News: {self.MAX_NEWS})")
        
    async def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=30.0,
                headers={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
                    "Accept": "application/json, text/plain, */*"
                }
            )
        return self._http_client
    
    async def get_crypto_ideas(self, symbol: str = None, limit: int = None) -> List[Dict[str, Any]]:
        """
        Fetch top trading ideas for crypto (MAX 50)
        
        Args:
            symbol: Optional specific symbol (e.g., 'BTCUSD')
            limit: Number of ideas to fetch (default: 50)
        """
        limit = limit or self.MAX_IDEAS
        
        try:
            client = await self._get_client()
            
            # Use TradingView's public ideas API
            params = {
                "label": "cryptocurrency",
                "sort": "popular",
                "count": limit
            }
            
            if symbol:
                params["symbol"] = symbol.upper().replace("USDT", "USD")
            
            # Fetch ideas page and parse
            response = await client.get(
                "https://www.tradingview.com/ideas/cryptocurrency/",
                params=params
            )
            
            if response.status_code == 200:
                ideas = self._parse_ideas_html(response.text, limit)
                logger.info(f"📈 TradingView Ideas: {len(ideas)} parsed")
                return ideas
                
            return []
            
        except Exception as e:
            logger.error(f"❌ TradingView ideas error: {e}")
            return []
    
    def _parse_ideas_html(self, html: str, limit: int) -> List[Dict[str, Any]]:
        """Parse ideas from TradingView HTML with enhanced extraction"""
        ideas = []
        
        # Extract idea titles
        title_pattern = r'data-name="([^"]+)"[^>]*>.*?class="[^"]*title[^"]*"[^>]*>([^<]+)<'
        titles = re.findall(r'"idea_title"[^>]*>([^<]+)<', html)[:limit]
        
        # Also look for direction indicators
        long_pattern = r'class="[^"]*long[^"]*"'
        short_pattern = r'class="[^"]*short[^"]*"'
        
        long_matches = re.findall(long_pattern, html, re.IGNORECASE)
        short_matches = re.findall(short_pattern, html, re.IGNORECASE)
        
        long_count = len(long_matches)
        short_count = len(short_matches)
        
        # Extract author names
        author_pattern = r'class="[^"]*author[^"]*"[^>]*>([^<]+)<'
        authors = re.findall(author_pattern, html)[:limit]
        
        # Extract like counts
        like_pattern = r'class="[^"]*likes[^"]*"[^>]*>(\d+)'
        likes = re.findall(like_pattern, html)[:limit]
        
        # Create individual ideas (as many as we can parse)
        for i, title in enumerate(titles[:limit]):
            ideas.append({
                "type": "idea",
                "index": i + 1,
                "title": title.strip(),
                "author": authors[i] if i < len(authors) else "Unknown",
                "likes": int(likes[i]) if i < len(likes) else 0,
                "direction": "unknown"
            })
        
        # Add summary at the end
        total = long_count + short_count
        ideas.append({
            "type": "sentiment_summary",
            "long_ideas": long_count,
            "short_ideas": short_count,
            "sentiment_ratio": long_count / total if total > 0 else 0.5,
            "bias": "bullish" if long_count > short_count * 1.2 else (
                "bearish" if short_count > long_count * 1.2 else "neutral"
            ),
            "total_ideas_scanned": total,
            "ideas_parsed": len(titles),
            "sample_titles": titles[:10]
        })
        
        return ideas
    
    async def get_crypto_news(self, symbol: str = None, limit: int = None) -> List[Dict[str, Any]]:
        """
        Fetch latest crypto news from TradingView (MAX 30)
        
        Args:
            symbol: Optional specific symbol
            limit: Number of news items (default: 30)
        """
        limit = limit or self.MAX_NEWS
        
        try:
            client = await self._get_client()
            
            symbol_param = symbol.upper().replace("USDT", "USD") if symbol else "BTCUSD"
            
            params = {
                "client": "web",
                "lang": "en",
                "symbol": f"BINANCE:{symbol_param}",
                "count": limit
            }
            
            response = await client.get(self.NEWS_API_URL, params=params)
            
            if response.status_code == 200:
                data = response.json()
                
                news_items = []
                for item in data.get("items", [])[:limit]:
                    title = item.get("title", "")
                    sentiment = self._analyze_title_sentiment(title)
                    
                    news_items.append({
                        "id": item.get("id"),
                        "title": title,
                        "source": item.get("source", {}).get("title", "Unknown"),
                        "published_at": item.get("published"),
                        "url": item.get("storyPath", ""),
                        "sentiment": sentiment,
                        "related_symbols": item.get("relatedSymbols", []),
                        "urgency": item.get("urgency", "normal")
                    })
                
                logger.info(f"📰 TradingView News: {len(news_items)} articles")
                return news_items
                
            return []
            
        except Exception as e:
            logger.error(f"❌ TradingView news error: {e}")
            return []
    
    async def get_cryptocompare_news(self, symbol: str = None, limit: int = 50) -> List[Dict[str, Any]]:
        """
        Fetch crypto news from CryptoCompare (FREE, no API key needed!)
        
        This is a reliable fallback when TradingView scraping fails.
        Returns up to 50 news articles per call.
        
        Args:
            symbol: Optional symbol filter (BTC, ETH, etc.)
            limit: Number of articles (default: 50)
        """
        try:
            client = await self._get_client()
            
            # Build category filter based on symbol
            categories = "BTC,ETH,Blockchain,Trading,Market"
            if symbol:
                symbol_upper = symbol.upper().replace("USDT", "").replace("USD", "")
                if symbol_upper not in ["BTC", "ETH"]:
                    categories = f"{symbol_upper},{categories}"
            
            params = {
                "lang": "EN",
                "categories": categories,
                "extraParams": "ASEFundTitan"
            }
            
            response = await client.get(self.CRYPTOCOMPARE_NEWS_URL, params=params)
            
            if response.status_code == 200:
                data = response.json()
                articles = data.get("Data", [])[:limit]
                
                news_items = []
                for article in articles:
                    title = article.get("title", "")
                    sentiment = self._analyze_title_sentiment(title)
                    
                    news_items.append({
                        "id": str(article.get("id", "")),
                        "title": title,
                        "source": article.get("source", "CryptoCompare"),
                        "published_at": article.get("published_on", 0),
                        "url": article.get("url", ""),
                        "sentiment": sentiment,
                        "body": article.get("body", "")[:500],  # First 500 chars
                        "categories": article.get("categories", ""),
                        "tags": article.get("tags", "").split("|") if article.get("tags") else [],
                        "source_info": {
                            "name": article.get("source_info", {}).get("name", ""),
                            "lang": article.get("source_info", {}).get("lang", "EN")
                        },
                        "upvotes": article.get("upvotes", 0),
                        "downvotes": article.get("downvotes", 0),
                        "data_source": "cryptocompare"
                    })
                
                logger.info(f"📰 CryptoCompare News: {len(news_items)} articles (FREE fallback)")
                return news_items
            else:
                logger.warning(f"⚠️ CryptoCompare API returned {response.status_code}")
                return []
                
        except Exception as e:
            logger.error(f"❌ CryptoCompare news error: {e}")
            return []
    
    async def get_combined_news(self, symbol: str = None, limit: int = None) -> Dict[str, Any]:
        """
        Get news from BOTH TradingView AND CryptoCompare for maximum coverage.
        
        Strategy:
        1. Try TradingView first
        2. If TradingView returns 0, use CryptoCompare as fallback
        3. Combine results and deduplicate
        
        Returns up to 80 unique news articles!
        """
        limit = limit or self.MAX_NEWS
        
        # Fetch from both sources in parallel
        tv_task = self.get_crypto_news(symbol, limit=30)
        cc_task = self.get_cryptocompare_news(symbol, limit=50)
        
        tv_news, cc_news = await asyncio.gather(tv_task, cc_task, return_exceptions=True)
        
        # Handle exceptions
        if isinstance(tv_news, Exception):
            tv_news = []
        if isinstance(cc_news, Exception):
            cc_news = []
        
        # Combine and deduplicate by title similarity
        all_news = []
        seen_titles = set()
        
        # Add TradingView news first (if any)
        for item in (tv_news or []):
            title_key = item.get("title", "").lower()[:50]
            if title_key not in seen_titles:
                item["data_source"] = "tradingview"
                all_news.append(item)
                seen_titles.add(title_key)
        
        # Add CryptoCompare news
        for item in (cc_news or []):
            title_key = item.get("title", "").lower()[:50]
            if title_key not in seen_titles:
                all_news.append(item)
                seen_titles.add(title_key)
        
        # Analyze combined sentiment
        sentiments = [n.get("sentiment") for n in all_news if n.get("sentiment")]
        bullish = sentiments.count("bullish")
        bearish = sentiments.count("bearish")
        neutral = sentiments.count("neutral")
        
        combined_sentiment = "neutral"
        if bullish > bearish * 1.5:
            combined_sentiment = "bullish"
        elif bearish > bullish * 1.5:
            combined_sentiment = "bearish"
        
        result = {
            "symbol": symbol or "CRYPTO",
            "total_articles": len(all_news),
            "tradingview_count": len(tv_news) if tv_news else 0,
            "cryptocompare_count": len(cc_news) if cc_news else 0,
            "articles": all_news[:limit],
            "sentiment": {
                "bullish": bullish,
                "bearish": bearish,
                "neutral": neutral,
                "combined": combined_sentiment,
                "score": (bullish - bearish) / max(len(sentiments), 1)
            },
            "sources_used": []
        }
        
        if tv_news:
            result["sources_used"].append("tradingview")
        if cc_news:
            result["sources_used"].append("cryptocompare")
        
        logger.info(f"📰 Combined News: {len(all_news)} articles (TV: {len(tv_news or [])}, CC: {len(cc_news or [])})")
        
        return result
    
    async def get_multi_symbol_news(self, symbols: List[str] = None) -> Dict[str, Any]:
        """
        Fetch news for multiple symbols in parallel
        
        Args:
            symbols: List of symbols (default: BTC, ETH, SOL, etc.)
        """
        if symbols is None:
            symbols = ["BTC", "ETH", "SOL", "XRP", "BNB"]
        
        try:
            # Fetch news for all symbols in parallel
            tasks = [self.get_crypto_news(sym, limit=10) for sym in symbols]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            all_news = {}
            for i, sym in enumerate(symbols):
                if isinstance(results[i], list):
                    all_news[sym] = results[i]
                else:
                    all_news[sym] = []
            
            return {
                "symbols": symbols,
                "news_by_symbol": all_news,
                "total_articles": sum(len(n) for n in all_news.values())
            }
            
        except Exception as e:
            logger.error(f"❌ Multi-symbol news error: {e}")
            return {}
    
    def _analyze_title_sentiment(self, title: str) -> str:
        """Enhanced sentiment analysis of news title"""
        title_lower = title.lower()
        
        bullish_words = [
            "surge", "soar", "rally", "bull", "breakout", "gains", "rises", 
            "jumps", "spikes", "all-time high", "ath", "pump", "moon",
            "adoption", "approved", "bullish", "positive", "record",
            "milestone", "breakthrough", "partnership", "integration",
            "upgrade", "launch", "success", "growth", "expand", "invest"
        ]
        
        bearish_words = [
            "crash", "plunge", "dump", "bear", "falls", "drops", "sinks",
            "slumps", "tumbles", "low", "decline", "sell-off", "bearish",
            "negative", "ban", "hack", "scam", "fraud", "lawsuit",
            "investigation", "warning", "risk", "collapse", "bankrupt",
            "exit", "shutdown", "delay", "fail", "reject", "block"
        ]
        
        bullish_score = sum(1 for word in bullish_words if word in title_lower)
        bearish_score = sum(1 for word in bearish_words if word in title_lower)
        
        if bullish_score > bearish_score:
            return "bullish"
        elif bearish_score > bullish_score:
            return "bearish"
        return "neutral"
    
    async def get_technical_analysis(self, symbol: str) -> Dict[str, Any]:
        """
        Get TradingView's FULL technical analysis summary
        
        Returns buy/sell/neutral signals with all indicators
        """
        try:
            client = await self._get_client()
            
            # Extended indicator set
            payload = {
                "symbols": {
                    "tickers": [f"BINANCE:{symbol.upper()}"],
                    "query": {"types": []}
                },
                "columns": [
                    # Recommendations
                    "Recommend.All",
                    "Recommend.MA",
                    "Recommend.Other",
                    # RSI
                    "RSI",
                    "RSI[1]",
                    # Stochastic
                    "Stoch.K",
                    "Stoch.D",
                    "Stoch.K[1]",
                    "Stoch.D[1]",
                    # CCI
                    "CCI20",
                    "CCI20[1]",
                    # ADX
                    "ADX",
                    "ADX+DI",
                    "ADX-DI",
                    # AO & Momentum
                    "AO",
                    "AO[1]",
                    "Mom",
                    "Mom[1]",
                    # MACD
                    "MACD.macd",
                    "MACD.signal",
                    # Bollinger Bands
                    "BB.lower",
                    "BB.upper",
                    "BB.basis",
                    # Pivots
                    "Pivot.M.Classic.R1",
                    "Pivot.M.Classic.R2",
                    "Pivot.M.Classic.R3",
                    "Pivot.M.Classic.S1",
                    "Pivot.M.Classic.S2",
                    "Pivot.M.Classic.S3",
                    # EMAs
                    "EMA5",
                    "EMA10",
                    "EMA20",
                    "EMA50",
                    "EMA100",
                    "EMA200",
                    # SMAs
                    "SMA5",
                    "SMA10",
                    "SMA20",
                    "SMA50",
                    "SMA100",
                    "SMA200",
                    # VWAP & Volume
                    "VWAP",
                    "volume",
                    "average_volume",
                    # Price
                    "close",
                    "open",
                    "high",
                    "low",
                    "change",
                    "change_abs"
                ]
            }
            
            response = await client.post(
                self.SYMBOL_DATA_URL,
                json=payload
            )
            
            if response.status_code == 200:
                data = response.json()
                
                if data.get("data") and len(data["data"]) > 0:
                    values = data["data"][0].get("d", [])
                    
                    def safe_get(idx):
                        return values[idx] if len(values) > idx else None
                    
                    recommend_all = safe_get(0)
                    recommend_ma = safe_get(1)
                    recommend_other = safe_get(2)
                    
                    def to_signal(val):
                        if val is None:
                            return "NEUTRAL"
                        if val >= 0.5:
                            return "STRONG_BUY"
                        if val >= 0.1:
                            return "BUY"
                        if val <= -0.5:
                            return "STRONG_SELL"
                        if val <= -0.1:
                            return "SELL"
                        return "NEUTRAL"
                    
                    return {
                        "symbol": symbol,
                        "recommendation": to_signal(recommend_all),
                        "recommendation_score": recommend_all,
                        "moving_averages_signal": to_signal(recommend_ma),
                        "oscillators_signal": to_signal(recommend_other),
                        "indicators": {
                            "rsi": safe_get(3),
                            "rsi_prev": safe_get(4),
                            "stoch_k": safe_get(5),
                            "stoch_d": safe_get(6),
                            "cci": safe_get(10),
                            "adx": safe_get(12),
                            "adx_plus": safe_get(13),
                            "adx_minus": safe_get(14),
                            "ao": safe_get(15),
                            "momentum": safe_get(17),
                            "macd": safe_get(19),
                            "macd_signal": safe_get(20)
                        },
                        "bollinger": {
                            "lower": safe_get(21),
                            "upper": safe_get(22),
                            "basis": safe_get(23)
                        },
                        "pivots": {
                            "r1": safe_get(24),
                            "r2": safe_get(25),
                            "r3": safe_get(26),
                            "s1": safe_get(27),
                            "s2": safe_get(28),
                            "s3": safe_get(29)
                        },
                        "moving_averages": {
                            "ema5": safe_get(30),
                            "ema10": safe_get(31),
                            "ema20": safe_get(32),
                            "ema50": safe_get(33),
                            "ema100": safe_get(34),
                            "ema200": safe_get(35),
                            "sma5": safe_get(36),
                            "sma10": safe_get(37),
                            "sma20": safe_get(38),
                            "sma50": safe_get(39),
                            "sma100": safe_get(40),
                            "sma200": safe_get(41)
                        },
                        "volume": {
                            "vwap": safe_get(42),
                            "current": safe_get(43),
                            "average": safe_get(44)
                        },
                        "price": {
                            "close": safe_get(45),
                            "open": safe_get(46),
                            "high": safe_get(47),
                            "low": safe_get(48),
                            "change_pct": safe_get(49),
                            "change_abs": safe_get(50)
                        }
                    }
                    
            return {}
            
        except Exception as e:
            logger.error(f"❌ TradingView TA error: {e}")
            return {}
    
    async def get_full_analysis(self, symbol: str) -> Dict[str, Any]:
        """
        Get complete TradingView analysis for a symbol - MAXIMUM DATA
        
        Includes: Up to 80 news articles (TradingView + CryptoCompare fallback), 
                  50 ideas, full technical analysis
        """
        logger.info(f"📈 TradingView: Full analysis for {symbol}")
        
        # Fetch all data in parallel - now with CryptoCompare fallback for news!
        news_task = self.get_combined_news(symbol, limit=self.MAX_NEWS)  # Uses both TV + CryptoCompare
        ideas_task = self.get_crypto_ideas(symbol, limit=self.MAX_IDEAS)
        ta_task = self.get_technical_analysis(symbol)
        
        combined_news, ideas, ta = await asyncio.gather(
            news_task, ideas_task, ta_task,
            return_exceptions=True
        )
        
        # Handle exceptions
        if isinstance(combined_news, Exception):
            combined_news = {"articles": [], "sentiment": {"bullish": 0, "bearish": 0, "neutral": 0}}
        if isinstance(ideas, Exception):
            ideas = []
        if isinstance(ta, Exception):
            ta = {}
        
        # Extract news from combined result
        news = combined_news.get("articles", []) if isinstance(combined_news, dict) else []
        news_sentiment_data = combined_news.get("sentiment", {}) if isinstance(combined_news, dict) else {}
        
        # Calculate news sentiment from combined data
        bullish_news = news_sentiment_data.get("bullish", sum(1 for n in news if n.get("sentiment") == "bullish"))
        bearish_news = news_sentiment_data.get("bearish", sum(1 for n in news if n.get("sentiment") == "bearish"))
        
        news_sentiment = "bullish" if bullish_news > bearish_news * 1.3 else (
            "bearish" if bearish_news > bullish_news * 1.3 else "neutral"
        )
        
        # Get ideas sentiment (from summary)
        ideas_sentiment = "neutral"
        ideas_summary = {}
        for idea in ideas:
            if idea.get("type") == "sentiment_summary":
                ideas_sentiment = idea.get("bias", "neutral")
                ideas_summary = idea
                break
        
        combined_signal = self._combine_signals(news_sentiment, ideas_sentiment, ta)
        
        logger.info(f"📈 TradingView {symbol}: {len(news)} news, {len(ideas)} ideas, TA: {ta.get('recommendation', 'N/A')}")
        
        result = {
            "symbol": symbol,
            "timestamp": datetime.utcnow().isoformat(),
            "news": {
                "articles": news[:15],  # Top 15 for display
                "total_count": len(news),
                "bullish_count": bullish_news,
                "bearish_count": bearish_news,
                "neutral_count": len(news) - bullish_news - bearish_news,
                "sentiment": news_sentiment,
                "latest": news[:5]
            },
            "ideas": {
                "list": [i for i in ideas if i.get("type") == "idea"][:15],
                "summary": ideas_summary,
                "total_count": len([i for i in ideas if i.get("type") == "idea"]),
                "sentiment": ideas_sentiment
            },
            "technical_analysis": ta,
            "combined_signal": combined_signal,
            "data_stats": {
                "news_fetched": len(news),
                "ideas_fetched": len(ideas),
                "ta_indicators": len(ta.get("indicators", {}))
            }
        }
        
        # Save all TradingView data to Supabase
        try:
            storage = await _get_data_storage()
            if storage:
                await storage.save_tradingview_news(symbol, result)
                await storage.save_tradingview_ideas(symbol, result)
                await storage.save_tradingview_ta(symbol, result)
        except Exception as save_err:
            logger.warning(f"⚠️ Failed to save TradingView data: {save_err}")
        
        return result
    
    def _combine_signals(self, news_sent: str, ideas_sent: str, ta: Dict) -> Dict[str, Any]:
        """Combine all signals into unified recommendation"""
        scores = {"bullish": 1, "neutral": 0, "bearish": -1}
        
        news_score = scores.get(news_sent, 0)
        ideas_score = scores.get(ideas_sent, 0)
        
        ta_score = 0
        if ta.get("recommendation_score") is not None:
            ta_score = ta["recommendation_score"]
        
        # Weighted average (TA has more weight)
        combined = (news_score * 0.2) + (ideas_score * 0.3) + (ta_score * 0.5)
        
        if combined >= 0.4:
            signal = "STRONG_BULLISH"
        elif combined >= 0.2:
            signal = "BULLISH"
        elif combined <= -0.4:
            signal = "STRONG_BEARISH"
        elif combined <= -0.2:
            signal = "BEARISH"
        else:
            signal = "NEUTRAL"
        
        return {
            "signal": signal,
            "score": round(combined, 3),
            "components": {
                "news_sentiment": news_sent,
                "news_weight": 0.2,
                "ideas_sentiment": ideas_sent,
                "ideas_weight": 0.3,
                "ta_recommendation": ta.get("recommendation", "NEUTRAL"),
                "ta_weight": 0.5
            },
            "confidence": min(95, 50 + abs(combined) * 45)
        }
    
    async def close(self):
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()


# Singleton
_tv_client: Optional[TradingViewClient] = None

def get_tradingview_client() -> TradingViewClient:
    global _tv_client
    if _tv_client is None:
        _tv_client = TradingViewClient()
    return _tv_client

