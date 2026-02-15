"""
News Correlation Analyzer - Advanced News Pattern & Trend Analysis
Analyzes correlations between news sources, trending topics, and historical sentiment patterns
"""

import asyncio
import logging
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timedelta
from collections import Counter, defaultdict
import re
import hashlib

logger = logging.getLogger("NewsCorrelationAnalyzer")


class NewsCorrelationAnalyzer:
    """
    Analyzes news correlations, trending topics, and historical sentiment patterns.
    
    Features:
    1. Topic clustering (similar headlines detection)
    2. Echo rate detection (repeated vs fresh news)
    3. Sentiment trend analysis (7d, 30d)
    4. Historical pattern matching
    5. News freshness scoring
    """
    
    def __init__(self, supabase_client=None):
        self.supabase = supabase_client
        self.cache = {}
        self.cache_time = {}
        self.CACHE_DURATION_MINUTES = 15
        logger.info("📰 NewsCorrelationAnalyzer initialized")
    
    def _extract_keywords(self, text: str) -> List[str]:
        """Extract keywords from headline/text"""
        if not text:
            return []
        
        # Convert to lowercase
        text = text.lower()
        
        # Remove special chars, keep alphanumeric and spaces
        text = re.sub(r'[^a-z0-9\s]', ' ', text)
        
        # Split into words
        words = text.split()
        
        # Filter stopwords
        stopwords = {
            'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
            'of', 'with', 'by', 'from', 'up', 'down', 'is', 'are', 'was', 'were',
            'been', 'be', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would',
            'could', 'should', 'may', 'might', 'must', 'can', 'this', 'that', 'these',
            'those', 'as', 'it', 'its', 'all', 'about', 'after', 'before', 'out'
        }
        
        keywords = [w for w in words if len(w) > 2 and w not in stopwords]
        
        return keywords
    
    def _calculate_similarity(self, text1: str, text2: str) -> float:
        """Calculate Jaccard similarity between two texts"""
        if not text1 or not text2:
            return 0.0
        
        keywords1 = set(self._extract_keywords(text1))
        keywords2 = set(self._extract_keywords(text2))
        
        if not keywords1 or not keywords2:
            return 0.0
        
        intersection = len(keywords1.intersection(keywords2))
        union = len(keywords1.union(keywords2))
        
        return intersection / union if union > 0 else 0.0
    
    def _cluster_headlines(self, headlines: List[str], threshold: float = 0.5) -> Dict[str, Any]:
        """
        Cluster similar headlines together.
        Returns unique stories and echo rate.
        """
        if not headlines:
            return {
                "unique_stories": 0,
                "echo_rate": 0.0,
                "clusters": []
            }
        
        # Create clusters
        clusters = []
        processed = set()
        
        for i, headline1 in enumerate(headlines):
            if i in processed:
                continue
            
            cluster = {
                "representative": headline1,
                "similar": [headline1],
                "count": 1
            }
            
            # Find similar headlines
            for j, headline2 in enumerate(headlines):
                if i == j or j in processed:
                    continue
                
                similarity = self._calculate_similarity(headline1, headline2)
                
                if similarity >= threshold:
                    cluster["similar"].append(headline2)
                    cluster["count"] += 1
                    processed.add(j)
            
            processed.add(i)
            clusters.append(cluster)
        
        # Sort clusters by size
        clusters.sort(key=lambda x: x["count"], reverse=True)
        
        # Calculate echo rate
        unique_stories = len(clusters)
        total_headlines = len(headlines)
        echo_rate = 1 - (unique_stories / total_headlines) if total_headlines > 0 else 0
        
        return {
            "unique_stories": unique_stories,
            "echo_rate": round(echo_rate, 3),
            "clusters": clusters[:10],  # Top 10 clusters
            "total_headlines": total_headlines
        }
    
    def _extract_topics(self, headlines: List[str], min_mentions: int = 3) -> List[Dict[str, Any]]:
        """Extract trending topics from headlines"""
        if not headlines:
            return []
        
        # Extract all keywords
        all_keywords = []
        for headline in headlines:
            all_keywords.extend(self._extract_keywords(headline))
        
        # Count keyword frequency
        keyword_counts = Counter(all_keywords)
        
        # Filter by min_mentions and known crypto topics
        crypto_topics = {
            # Core terms
            'bitcoin', 'btc', 'ethereum', 'eth', 'crypto', 'cryptocurrency',
            'altcoin', 'defi', 'nft', 'blockchain', 'web3', 'dao',
            
            # Market terms
            'price', 'market', 'trading', 'bull', 'bear', 'pump', 'dump',
            'breakout', 'rally', 'crash', 'surge', 'dip', 'ath', 'all-time',
            
            # Fundamental
            'etf', 'sec', 'regulation', 'adoption', 'institutional', 'whale',
            'mining', 'halving', 'upgrade', 'fork', 'mainnet', 'testnet',
            
            # DeFi
            'staking', 'yield', 'liquidity', 'pool', 'swap', 'dex', 'airdrop',
            'token', 'coin', 'launch', 'listing', 'exchange',
            
            # Sentiment
            'bullish', 'bearish', 'fomo', 'fud', 'hodl', 'moon', 'crash',
            'scam', 'rug', 'ponzi', 'safe', 'trust', 'risk',
            
            # Technical
            'support', 'resistance', 'breakout', 'breakdown', 'trend', 'indicator',
            'volume', 'momentum', 'oversold', 'overbought',
            
            # Macro
            'fed', 'interest', 'rate', 'inflation', 'dollar', 'gold',
            'stocks', 'correlation', 'risk-on', 'risk-off'
        }
        
        topics = []
        for keyword, count in keyword_counts.most_common(30):
            if count >= min_mentions and (keyword in crypto_topics or count >= min_mentions * 2):
                topics.append({
                    "topic": keyword,
                    "mentions": count,
                    "relevance": count / len(headlines)
                })
        
        return topics[:15]  # Top 15 topics
    
    def _analyze_sentiment_by_topic(
        self, 
        headlines: List[str], 
        sentiments: List[float],
        topics: List[Dict]
    ) -> List[Dict[str, Any]]:
        """Analyze sentiment for each trending topic"""
        topic_sentiment = []
        
        for topic_info in topics:
            topic = topic_info["topic"]
            topic_sentiments = []
            
            for i, headline in enumerate(headlines):
                if topic in headline.lower():
                    topic_sentiments.append(sentiments[i] if i < len(sentiments) else 0)
            
            if topic_sentiments:
                avg_sentiment = sum(topic_sentiments) / len(topic_sentiments)
                
                # Determine sentiment classification
                if avg_sentiment > 0.3:
                    sentiment = "bullish"
                    impact = "POSITIVE"
                elif avg_sentiment < -0.3:
                    sentiment = "bearish"
                    impact = "NEGATIVE"
                else:
                    sentiment = "neutral"
                    impact = "NEUTRAL"
                
                topic_sentiment.append({
                    "topic": topic,
                    "mentions": topic_info["mentions"],
                    "sentiment_score": round(avg_sentiment, 3),
                    "sentiment": sentiment,
                    "impact": impact,
                    "relevance": topic_info["relevance"]
                })
        
        # Sort by mentions
        topic_sentiment.sort(key=lambda x: x["mentions"], reverse=True)
        
        return topic_sentiment
    
    async def _fetch_historical_snapshots(
        self, 
        symbol: str, 
        data_source: str,
        days: int = 30
    ) -> List[Dict[str, Any]]:
        """Fetch historical data snapshots from Supabase"""
        if not self.supabase:
            logger.warning("⚠️ Supabase client not available")
            return []
        
        try:
            cutoff = datetime.utcnow() - timedelta(days=days)
            
            response = self.supabase.table('ase_fund_data_snapshots_v4')\
                .select('*')\
                .eq('symbol', symbol.upper().replace('USDT', '').replace('USD', ''))\
                .eq('data_source', data_source)\
                .gte('created_at', cutoff.isoformat())\
                .order('created_at', desc=False)\
                .execute()
            
            if response.data:
                logger.info(f"✅ Fetched {len(response.data)} historical snapshots ({days}d)")
                return response.data
            else:
                return []
                
        except Exception as e:
            logger.error(f"❌ Error fetching historical snapshots: {e}")
            return []
    
    def _calculate_sentiment_trend(
        self, 
        historical_data: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Calculate sentiment trend over time"""
        if not historical_data:
            return {
                "trend_7d": "UNKNOWN",
                "trend_30d": "UNKNOWN",
                "current_vs_7d_avg": 0,
                "current_vs_30d_avg": 0,
                "velocity": "UNKNOWN"
            }
        
        now = datetime.utcnow()
        
        # Separate data by time periods
        last_7d = []
        last_30d = []
        last_1d = []
        
        for item in historical_data:
            try:
                created_at = datetime.fromisoformat(item['created_at'].replace('Z', '+00:00'))
                days_ago = (now - created_at).days
                
                sentiment_score = item.get('sentiment_score', 0)
                
                if days_ago <= 1:
                    last_1d.append(sentiment_score)
                if days_ago <= 7:
                    last_7d.append(sentiment_score)
                if days_ago <= 30:
                    last_30d.append(sentiment_score)
            except:
                continue
        
        # Calculate averages
        avg_7d = sum(last_7d) / len(last_7d) if last_7d else 0
        avg_30d = sum(last_30d) / len(last_30d) if last_30d else 0
        current = sum(last_1d) / len(last_1d) if last_1d else 0
        
        # Determine trends
        if len(last_7d) >= 2:
            mid_7d = len(last_7d) // 2
            first_half_7d = sum(last_7d[:mid_7d]) / mid_7d if mid_7d > 0 else 0
            second_half_7d = sum(last_7d[mid_7d:]) / (len(last_7d) - mid_7d) if len(last_7d) > mid_7d else 0
            
            if second_half_7d > first_half_7d + 0.1:
                trend_7d = "RISING"
            elif second_half_7d < first_half_7d - 0.1:
                trend_7d = "FALLING"
            else:
                trend_7d = "STABLE"
        else:
            trend_7d = "INSUFFICIENT_DATA"
        
        if len(last_30d) >= 2:
            mid_30d = len(last_30d) // 2
            first_half_30d = sum(last_30d[:mid_30d]) / mid_30d if mid_30d > 0 else 0
            second_half_30d = sum(last_30d[mid_30d:]) / (len(last_30d) - mid_30d) if len(last_30d) > mid_30d else 0
            
            if second_half_30d > first_half_30d + 0.1:
                trend_30d = "RISING"
            elif second_half_30d < first_half_30d - 0.1:
                trend_30d = "FALLING"
            else:
                trend_30d = "STABLE"
        else:
            trend_30d = "INSUFFICIENT_DATA"
        
        # Calculate velocity (acceleration of change)
        velocity = "STABLE"
        if trend_7d == "RISING" and trend_30d == "STABLE":
            velocity = "ACCELERATING_UP"
        elif trend_7d == "FALLING" and trend_30d == "STABLE":
            velocity = "ACCELERATING_DOWN"
        elif trend_7d == "RISING" and trend_30d == "RISING":
            velocity = "SUSTAINED_RISE"
        elif trend_7d == "FALLING" and trend_30d == "FALLING":
            velocity = "SUSTAINED_FALL"
        
        return {
            "trend_7d": trend_7d,
            "trend_30d": trend_30d,
            "current_vs_7d_avg": round(current - avg_7d, 3),
            "current_vs_30d_avg": round(current - avg_30d, 3),
            "avg_sentiment_7d": round(avg_7d, 3),
            "avg_sentiment_30d": round(avg_30d, 3),
            "current_sentiment": round(current, 3),
            "velocity": velocity,
            "data_points_7d": len(last_7d),
            "data_points_30d": len(last_30d)
        }
    
    def _match_historical_pattern(
        self,
        current_sentiment: float,
        current_topics: List[str],
        historical_data: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Match current situation with historical patterns"""
        if not historical_data or len(historical_data) < 10:
            return None
        
        # Find similar historical periods
        matches = []
        
        for i in range(len(historical_data) - 7):
            window = historical_data[i:i+7]
            
            # Calculate average sentiment in window
            sentiments = [item.get('sentiment_score', 0) for item in window]
            avg_sentiment = sum(sentiments) / len(sentiments) if sentiments else 0
            
            # Check if similar to current
            if abs(avg_sentiment - current_sentiment) < 0.15:
                # This period is similar
                try:
                    start_date = datetime.fromisoformat(window[0]['created_at'].replace('Z', '+00:00'))
                    
                    matches.append({
                        "period": start_date.strftime("%b %Y"),
                        "sentiment": avg_sentiment,
                        "similarity": 1 - abs(avg_sentiment - current_sentiment)
                    })
                except:
                    continue
        
        if not matches:
            return None
        
        # Return best match
        best_match = max(matches, key=lambda x: x["similarity"])
        
        return {
            "similar_period": best_match["period"],
            "sentiment_match": round(best_match["sentiment"], 3),
            "confidence": round(best_match["similarity"], 2),
            "interpretation": f"Current sentiment similar to {best_match['period']}"
        }
    
    def _calculate_freshness_score(
        self,
        headlines: List[str],
        timestamps: List[datetime],
        echo_rate: float
    ) -> float:
        """
        Calculate news freshness score (0-1).
        Higher = more fresh/breaking news
        Lower = old/recycled news
        """
        if not headlines or not timestamps:
            return 0.5
        
        now = datetime.utcnow()
        
        # Calculate age of headlines
        ages_hours = []
        for ts in timestamps:
            try:
                if isinstance(ts, str):
                    ts = datetime.fromisoformat(ts.replace('Z', '+00:00'))
                age = (now - ts).total_seconds() / 3600
                ages_hours.append(age)
            except:
                continue
        
        if not ages_hours:
            return 0.5
        
        avg_age_hours = sum(ages_hours) / len(ages_hours)
        
        # Freshness factors:
        # 1. Age factor (0-1): < 1h = 1.0, 24h = 0.5, >72h = 0.1
        if avg_age_hours < 1:
            age_factor = 1.0
        elif avg_age_hours < 6:
            age_factor = 0.9
        elif avg_age_hours < 24:
            age_factor = 0.6
        elif avg_age_hours < 72:
            age_factor = 0.3
        else:
            age_factor = 0.1
        
        # 2. Echo factor (0-1): Low echo = fresh, high echo = recycled
        echo_factor = 1 - echo_rate
        
        # Combined freshness score
        freshness = (age_factor * 0.6) + (echo_factor * 0.4)
        
        return round(freshness, 3)
    
    async def analyze_news_correlation(
        self,
        symbol: str,
        current_headlines: List[str],
        current_sentiments: List[float],
        current_timestamps: List[datetime] = None
    ) -> Dict[str, Any]:
        """
        Complete news correlation analysis.
        
        Returns:
        - Trending topics
        - News clustering (echo rate)
        - Sentiment trends (7d, 30d)
        - Historical pattern matching
        - Freshness score
        """
        logger.info(f"🔍 Analyzing news correlation for {symbol}...")
        
        # Check cache
        cache_key = f"news_corr_{symbol}"
        if cache_key in self.cache:
            cache_time = self.cache_time.get(cache_key)
            if cache_time and (datetime.utcnow() - cache_time).total_seconds() < self.CACHE_DURATION_MINUTES * 60:
                logger.info("✅ Using cached news correlation")
                return self.cache[cache_key]
        
        if not current_headlines:
            return {"error": "No headlines provided"}
        
        # 1. CLUSTER HEADLINES (detect echo chamber)
        clustering = self._cluster_headlines(current_headlines)
        
        # 2. EXTRACT TRENDING TOPICS
        topics = self._extract_topics(current_headlines)
        
        # 3. ANALYZE SENTIMENT BY TOPIC
        topic_sentiments = self._analyze_sentiment_by_topic(
            current_headlines,
            current_sentiments,
            topics
        )
        
        # 4. FETCH HISTORICAL DATA
        historical_twitter = await self._fetch_historical_snapshots(symbol, 'twitter', days=30)
        historical_reddit = await self._fetch_historical_snapshots(symbol, 'reddit', days=30)
        historical_combined = historical_twitter + historical_reddit
        
        # 5. CALCULATE SENTIMENT TREND
        sentiment_trend = self._calculate_sentiment_trend(historical_combined)
        
        # 6. MATCH HISTORICAL PATTERN
        current_avg_sentiment = sum(current_sentiments) / len(current_sentiments) if current_sentiments else 0
        current_topic_keywords = [t["topic"] for t in topics[:5]]
        
        historical_match = self._match_historical_pattern(
            current_avg_sentiment,
            current_topic_keywords,
            historical_combined
        )
        
        # 7. CALCULATE FRESHNESS SCORE
        freshness_score = self._calculate_freshness_score(
            current_headlines,
            current_timestamps or [datetime.utcnow()] * len(current_headlines),
            clustering["echo_rate"]
        )
        
        # 8. GENERATE CORRELATION SIGNALS
        correlation_signals = {
            "news_confluence": "HIGH" if clustering["echo_rate"] > 0.6 else "MODERATE" if clustering["echo_rate"] > 0.4 else "LOW",
            "echo_chamber_warning": clustering["echo_rate"] > 0.7,
            "fresh_news_alert": freshness_score > 0.7,
            "trending_momentum": "STRONG" if len(topic_sentiments) > 10 else "MODERATE" if len(topic_sentiments) > 5 else "WEAK",
            "sentiment_acceleration": sentiment_trend.get("velocity", "UNKNOWN"),
            "contrarian_opportunity": False  # Set based on extremes
        }
        
        # Check for contrarian opportunities
        if sentiment_trend.get("current_vs_7d_avg", 0) > 0.3:
            correlation_signals["contrarian_opportunity"] = True
            correlation_signals["contrarian_type"] = "EXTREME_BULLISH"
        elif sentiment_trend.get("current_vs_7d_avg", 0) < -0.3:
            correlation_signals["contrarian_opportunity"] = True
            correlation_signals["contrarian_type"] = "EXTREME_BEARISH"
        
        result = {
            "symbol": symbol,
            "timestamp": datetime.utcnow().isoformat(),
            
            "trending_topics": topic_sentiments[:10],
            
            "news_clustering": {
                "unique_stories": clustering["unique_stories"],
                "echo_rate": clustering["echo_rate"],
                "total_headlines": clustering["total_headlines"],
                "interpretation": self._interpret_echo_rate(clustering["echo_rate"])
            },
            
            "sentiment_trend": sentiment_trend,
            
            "historical_pattern_match": historical_match,
            
            "freshness_score": freshness_score,
            "freshness_interpretation": self._interpret_freshness(freshness_score),
            
            "correlation_signals": correlation_signals,
            
            "summary": self._generate_correlation_summary(
                clustering["echo_rate"],
                freshness_score,
                sentiment_trend,
                topic_sentiments,
                correlation_signals
            )
        }
        
        # Cache result
        self.cache[cache_key] = result
        self.cache_time[cache_key] = datetime.utcnow()
        
        logger.info(f"✅ News correlation analysis complete")
        
        return result
    
    def _interpret_echo_rate(self, echo_rate: float) -> str:
        """Interpret echo rate"""
        if echo_rate > 0.8:
            return "EXTREME echo chamber - News heavily repeated, likely already priced in"
        elif echo_rate > 0.6:
            return "HIGH echo rate - Most news is repeated across sources"
        elif echo_rate > 0.4:
            return "MODERATE echo rate - Mix of unique and repeated news"
        elif echo_rate > 0.2:
            return "LOW echo rate - Mostly unique stories, fresh information"
        else:
            return "VERY LOW echo rate - Highly diverse news, many unique stories"
    
    def _interpret_freshness(self, freshness: float) -> str:
        """Interpret freshness score"""
        if freshness > 0.8:
            return "BREAKING NEWS - Very recent, high market impact potential"
        elif freshness > 0.6:
            return "FRESH NEWS - Recent developments, moderate impact"
        elif freshness > 0.4:
            return "CURRENT NEWS - Mix of recent and older stories"
        elif freshness > 0.2:
            return "AGING NEWS - Mostly older stories, lower impact"
        else:
            return "OLD NEWS - Recycled/stale information, minimal impact"
    
    def _generate_correlation_summary(
        self,
        echo_rate: float,
        freshness: float,
        sentiment_trend: Dict,
        topic_sentiments: List[Dict],
        signals: Dict
    ) -> str:
        """Generate human-readable summary"""
        lines = []
        
        # Echo rate interpretation
        if echo_rate > 0.7:
            lines.append(f"⚠️ High echo chamber ({echo_rate:.0%}) - news likely priced in")
        elif echo_rate < 0.3:
            lines.append(f"✅ Fresh news flow ({echo_rate:.0%} echo) - high information value")
        
        # Freshness interpretation
        if freshness > 0.7:
            lines.append(f"🔥 Breaking news detected (freshness: {freshness:.0%})")
        elif freshness < 0.3:
            lines.append(f"📰 Mostly old news (freshness: {freshness:.0%})")
        
        # Sentiment trend
        trend_7d = sentiment_trend.get("trend_7d", "UNKNOWN")
        if trend_7d in ["RISING", "FALLING"]:
            lines.append(f"📈 Sentiment {trend_7d.lower()} over 7d")
        
        # Top topics
        if topic_sentiments:
            top_topic = topic_sentiments[0]
            lines.append(f"🔥 Trending: '{top_topic['topic']}' ({top_topic['mentions']} mentions, {top_topic['sentiment']})")
        
        # Signals
        if signals.get("contrarian_opportunity"):
            lines.append(f"⚠️ CONTRARIAN: {signals.get('contrarian_type', 'UNKNOWN')}")
        
        return " | ".join(lines) if lines else "Standard news flow"


# Factory function
async def get_news_correlation_analyzer(supabase_client=None):
    """Get or create news correlation analyzer"""
    if not supabase_client:
        try:
            from supabase import create_client
            from config import get_settings
            settings = get_settings()
            supabase_client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)
        except Exception as e:
            logger.warning(f"⚠️ Could not initialize Supabase: {e}")
    
    return NewsCorrelationAnalyzer(supabase_client)
