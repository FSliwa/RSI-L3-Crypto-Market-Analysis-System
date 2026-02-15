"""
═══════════════════════════════════════════════════════════════════════════
CRYPTO POST FILTER v2.0 - ASE BOT
═══════════════════════════════════════════════════════════════════════════

Zaawansowany filtr postów/artykułów kryptowalutowych z:
- Wielopoziomową kategoryzacją (premium → discard)
- Context-awareness dla ważnych wydarzeń (FOMC, halving, etc.)
- Rozszerzonymi listami słów kluczowych
- Tiered source verification
- AI slop detection
- Data/metrics bonus

Autor: ASE BOT Team
Wersja: 2.0
Data: 2026-01-24
"""

import re
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field
from enum import Enum
import unicodedata

logger = logging.getLogger("CryptoPostFilter")


# ═══════════════════════════════════════════════════════════════════════════
# DATA CLASSES & ENUMS
# ═══════════════════════════════════════════════════════════════════════════

class PostCategory(Enum):
    """Kategorie postów po filtracji"""
    PREMIUM = "premium"
    VALUABLE = "valuable"
    NEUTRAL = "neutral"
    LOW_VALUE = "low_value"
    DISCARD = "discard"


class PostAction(Enum):
    """Akcje do podjęcia dla danej kategorii"""
    IMMEDIATE_ANALYSIS = "immediate_analysis"
    QUEUE_FOR_REVIEW = "queue_for_review"
    MONITOR = "monitor"
    ARCHIVE = "archive"
    DELETE = "delete"


@dataclass
class CryptoEvent:
    """Wydarzenie krypto/makro"""
    date: datetime
    event_type: str
    name: str
    impact: str = "high"  # low, medium, high


@dataclass
class CryptoPost:
    """Post/artykuł kryptowalutowy"""
    content: str
    date_posted: datetime
    source: str
    title: Optional[str] = None
    author: Optional[str] = None
    url: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class FilterResult:
    """Wynik filtracji posta"""
    category: PostCategory
    action: PostAction
    priority: int
    overall_score: float
    freshness_score: float
    quality_score: float
    reason: str
    breakdown: Dict[str, float] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'category': self.category.value,
            'action': self.action.value,
            'priority': self.priority,
            'overall_score': round(self.overall_score, 2),
            'freshness_score': round(self.freshness_score, 2),
            'quality_score': round(self.quality_score, 2),
            'reason': self.reason,
            'breakdown': {k: round(v, 2) for k, v in self.breakdown.items()}
        }


# ═══════════════════════════════════════════════════════════════════════════
# KEYWORD LISTS
# ═══════════════════════════════════════════════════════════════════════════

# HYPE KEYWORDS (kara -1.0 za każde)
HYPE_KEYWORDS = [
    # Gen-Z slang
    "ngl", "lmao", "frfr", "ong", "no cap", "deadass", "bet", 
    "periodt", "sus", "cap", "cooked", "glazing", "ratioed", 
    "cope", "copium", "seethe", "mald", "istg", "iykyk",
    
    # Crypto degen slang
    "gm", "gn", "wagmi", "ngmi", "lfg", "moon", "mooning", 
    "to the moon", "degen", "degening", "send it", "wen", 
    "jeets", "diamond hands", "paper hands", "rekt", "bags", 
    "ape in", "aping", "ser", "fren", "anon",
    
    # Scam/hype indicators
    "pump and dump", "rug pull", "shill", "fomo", "100x gem", 
    "1000x", "moonshot", "next big thing", "don't miss out", 
    "guaranteed returns", "earn money fast", "presale", 
    "meme coin", "ai slop", "scam alert", "fake coin", 
    "lp locked", "bull run incoming", "tge", "airdrop hunter",
    "free money", "passive income", "get rich quick",
    "lambo", "wen moon", "few understand", "alpha leak",
    "insider info", "secret gem", "hidden gem"
]

# VALUE KEYWORDS (bonus +1.2 za każde)
VALUE_KEYWORDS = [
    # Fundamentals
    "analysis", "chart", "update", "on-chain", "thread", 
    "data", "report", "metrics", "research", "study",
    
    # Technical Analysis
    "ta", "fa", "technical analysis", "fundamental analysis",
    "support", "resistance", "fibonacci", "rsi", "macd",
    "moving average", "trend line", "breakout", "breakdown",
    "price action", "volume profile", "order flow",
    "ichimoku", "bollinger", "stochastic", "divergence",
    
    # On-chain metrics
    "tvl", "fdv", "market cap", "dyor", "nvt", "mvrv", "nupl",
    "whale", "accumulation", "distribution", "funding rate",
    "open interest", "liquidation", "exchange flow",
    "stablecoin flow", "miner flow", "holder distribution",
    "realized price", "unrealized profit", "sopr",
    
    # DeFi specific
    "apy", "apr", "yield", "protocol", "governance", "proposal",
    "liquidity", "impermanent loss", "vault", "strategy",
    "tvl change", "revenue", "fees generated", "token burn",
    
    # Quality indicators
    "according to data", "based on analysis", "historically",
    "correlation", "comparison", "year-over-year", "qoq",
    "risk-adjusted", "sharpe ratio", "volatility index",
    "statistical", "probability", "backtested"
]

# EVERGREEN KEYWORDS (content zachowujący wartość)
EVERGREEN_KEYWORDS = [
    "fundamental analysis", "tokenomics", "whitepaper", "roadmap",
    "protocol design", "security audit", "team background", 
    "competitive analysis", "market structure", "macro thesis",
    "long-term outlook", "investment thesis", "deep dive",
    "comprehensive guide", "complete analysis", "detailed breakdown"
]

# OFFICIAL ANNOUNCEMENT PATTERNS
OFFICIAL_PATTERNS = [
    "official announcement", "breaking:", "just announced",
    "confirmed:", "partnership with", "listing on",
    "officially launched", "now live", "mainnet launch",
    "network upgrade", "hard fork", "token migration"
]

# MAJOR EVENTS (wydarzenia wpływające na freshness bonus)
MAJOR_EVENTS = [
    "fomc", "cpi", "nfp", "halving", "merge", "upgrade",
    "token_unlock", "earnings", "fed_speech", "etf_decision",
    "rate_decision", "ppi", "gdp", "employment", "jackson_hole"
]

# TIMEFRAME KEYWORDS
TIMEFRAME_KEYWORDS = [
    "24h", "7d", "30d", "ytd", "year-to-date", "weekly", "daily",
    "monthly", "quarterly", "since", "from", "to date",
    "last week", "last month", "past year", "all-time"
]

# DATA SOURCE INDICATORS
DATA_SOURCE_INDICATORS = [
    "according to", "source:", "data from", "chart shows",
    "graph indicates", "table below", "as shown in",
    "per", "via", "reported by", "data courtesy of"
]


# ═══════════════════════════════════════════════════════════════════════════
# SOURCE TIERS
# ═══════════════════════════════════════════════════════════════════════════

# TIER 1: On-chain/Data providers (najwyższa wiarygodność) - Score: 10
TIER1_SOURCES = [
    "glassnode", "dune.com", "dune.xyz", "defillama", "messari",
    "nansen", "arkham", "santiment", "intotheblock",
    "cryptoquant", "coinglass", "lookonchain", "debank",
    "tokenterminal", "artemis.xyz", "l2beat"
]

# TIER 2: Renomowane media krypto - Score: 8
TIER2_SOURCES = [
    "coindesk", "theblock", "cointelegraph", "decrypt",
    "bitcoinmagazine", "blockworks", "dlnews", "unchained",
    "bankless", "defiant", "rekt.news"
]

# TIER 3: Zweryfikowani analitycy (Twitter/X) - Score: 7
TIER3_ANALYSTS = [
    "wclementeiii", "wolonoMic", "cryptokaleo", "inversebrah",
    "pentosh1", "cryptocobain", "light_crypto", "crediblecrypto",
    "trader_xo", "hsaka_", "gamelocker", "dlowesttrades",
    "nebraskangooner", "cryptohayes", "raikirisama"
]

# TIER 4: Oficjalne konta projektów - Score: 6
TIER4_OFFICIAL = [
    "ethereum", "solana", "binance", "coinbase",
    "uniswap", "aave", "makerdao", "lido_fi",
    "chainlink", "arbitrum", "optimism", "polygon"
]

# BLACKLIST: Znane źródła dezinformacji/scam - Score: 0
BLACKLIST_SOURCES = [
    "pumpsignal", "cryptosignal", "moonshot_alert",
    "100xgem", "presale_alert", "airdrop_hunter",
    "paid_signal", "vip_signal", "guaranteed_profit"
]


# ═══════════════════════════════════════════════════════════════════════════
# MAIN FILTER CLASS
# ═══════════════════════════════════════════════════════════════════════════

class CryptoPostFilter:
    """
    Zaawansowany filtr postów/artykułów kryptowalutowych.
    
    Używa wielopoziomowej analizy:
    1. Freshness Score (świeżość + context-awareness)
    2. Quality Score (źródło, długość, sentyment, keywords, dane)
    3. Kategoryzacja (premium → discard)
    """
    
    def __init__(
        self,
        freshness_weight: float = 0.5,
        quality_weight: float = 0.5,
        premium_threshold: float = 9.0,
        valuable_threshold: float = 7.0,
        neutral_threshold: float = 5.0,
        low_value_threshold: float = 3.0
    ):
        self.freshness_weight = freshness_weight
        self.quality_weight = quality_weight
        self.premium_threshold = premium_threshold
        self.valuable_threshold = valuable_threshold
        self.neutral_threshold = neutral_threshold
        self.low_value_threshold = low_value_threshold
        
        # Pre-compile regex patterns
        self._emoji_pattern = re.compile(
            "["
            "\U0001F600-\U0001F64F"  # emoticons
            "\U0001F300-\U0001F5FF"  # symbols & pictographs
            "\U0001F680-\U0001F6FF"  # transport & map symbols
            "\U0001F1E0-\U0001F1FF"  # flags
            "\U00002702-\U000027B0"
            "\U000024C2-\U0001F251"
            "]+", 
            flags=re.UNICODE
        )
        self._url_pattern = re.compile(r'https?://\S+')
        self._hashtag_pattern = re.compile(r'#\w+')
        self._percentage_pattern = re.compile(r'\d+\.?\d*%')
        self._dollar_pattern = re.compile(r'\$[\d,]+\.?\d*[KMBkmb]?')
        self._large_number_pattern = re.compile(r'\d{1,3}(,\d{3})+')
        self._excessive_punct_patterns = ["!!!", "???", "$$$", "🚀🚀🚀", "💰💰💰", "📈📈📈"]
        
        logger.info("🔍 CryptoPostFilter v2.0 initialized")
    
    # ───────────────────────────────────────────────────────────────────────
    # MAIN FILTER FUNCTION
    # ───────────────────────────────────────────────────────────────────────
    
    def filter_post(
        self, 
        post: CryptoPost, 
        event_calendar: Optional[List[CryptoEvent]] = None
    ) -> FilterResult:
        """
        Główna funkcja filtrująca post.
        
        Args:
            post: Obiekt CryptoPost z contentem, datą i źródłem
            event_calendar: Opcjonalna lista ważnych wydarzeń
            
        Returns:
            FilterResult z kategoryzacją i szczegółami
        """
        # Krok 1: Ocena świeżości
        freshness_score, freshness_breakdown = self._calculate_freshness(
            post.date_posted, post.content, event_calendar
        )
        
        # Krok 2: Ocena jakości
        quality_score, quality_breakdown = self._calculate_quality(
            post.content, post.source
        )
        
        # Krok 3: Łączny wynik
        overall_score = (
            freshness_score * self.freshness_weight + 
            quality_score * self.quality_weight
        )
        
        # Krok 4: Kategoryzacja
        result = self._classify_post(
            overall_score, 
            freshness_score, 
            quality_score,
            {**freshness_breakdown, **quality_breakdown}
        )
        
        logger.debug(
            f"Post filtered: {post.source[:30]}... | "
            f"Score: {overall_score:.2f} | Category: {result.category.value}"
        )
        
        return result
    
    def filter_posts_batch(
        self, 
        posts: List[CryptoPost], 
        event_calendar: Optional[List[CryptoEvent]] = None
    ) -> List[Tuple[CryptoPost, FilterResult]]:
        """
        Filtruje wiele postów naraz.
        
        Returns:
            Lista tuple (post, wynik) posortowana po priorytecie
        """
        results = []
        for post in posts:
            result = self.filter_post(post, event_calendar)
            results.append((post, result))
        
        # Sortuj po priorytecie (1 = najwyższy)
        results.sort(key=lambda x: (x[1].priority, -x[1].overall_score))
        
        return results
    
    def get_valuable_posts(
        self, 
        posts: List[CryptoPost], 
        event_calendar: Optional[List[CryptoEvent]] = None,
        min_category: PostCategory = PostCategory.VALUABLE
    ) -> List[Tuple[CryptoPost, FilterResult]]:
        """
        Zwraca tylko wartościowe posty (valuable lub lepsze).
        """
        all_results = self.filter_posts_batch(posts, event_calendar)
        
        category_priority = {
            PostCategory.PREMIUM: 1,
            PostCategory.VALUABLE: 2,
            PostCategory.NEUTRAL: 3,
            PostCategory.LOW_VALUE: 4,
            PostCategory.DISCARD: 5
        }
        
        min_priority = category_priority[min_category]
        
        return [
            (post, result) for post, result in all_results
            if category_priority[result.category] <= min_priority
        ]
    
    # ───────────────────────────────────────────────────────────────────────
    # FRESHNESS CALCULATION
    # ───────────────────────────────────────────────────────────────────────
    
    def _calculate_freshness(
        self, 
        date_posted: datetime, 
        content: str,
        event_calendar: Optional[List[CryptoEvent]]
    ) -> Tuple[float, Dict[str, float]]:
        """Oblicza score świeżości z bonusami kontekstowymi."""
        
        now = datetime.now(timezone.utc)
        
        # Upewnij się, że date_posted ma timezone
        if date_posted.tzinfo is None:
            date_posted = date_posted.replace(tzinfo=timezone.utc)
        
        delta_hours = (now - date_posted).total_seconds() / 3600
        
        # Bazowy score
        base_score = self._calculate_base_freshness(delta_hours)
        
        # Event bonus
        event_bonus = self._calculate_event_bonus(date_posted, event_calendar)
        
        # Evergreen bonus
        evergreen_bonus = self._calculate_evergreen_bonus(content)
        
        # Końcowy score (max 10)
        final_score = min(10.0, base_score + event_bonus + evergreen_bonus)
        
        breakdown = {
            'freshness_base': base_score,
            'freshness_event_bonus': event_bonus,
            'freshness_evergreen_bonus': evergreen_bonus
        }
        
        return final_score, breakdown
    
    def _calculate_base_freshness(self, delta_hours: float) -> float:
        """Bazowy score świeżości na podstawie czasu."""
        if delta_hours < 1:
            return 10.0  # 🔥 Live/breaking news
        elif delta_hours < 6:
            return 9.0   # ✅ Bardzo świeże
        elif delta_hours < 24:
            return 8.0   # ✅ Dzisiejsze
        elif delta_hours < 48:
            return 6.0   # ⚠️ Wczorajsze
        elif delta_hours < 168:  # Tydzień
            return 4.0   # ⚠️ Stare
        else:
            return 2.0   # ❌ Nieaktualne dla krypto
    
    def _calculate_event_bonus(
        self, 
        date_posted: datetime,
        event_calendar: Optional[List[CryptoEvent]]
    ) -> float:
        """Bonus za bliskość ważnego wydarzenia."""
        if not event_calendar:
            return 0.0
        
        for event in event_calendar:
            event_date = event.date
            if event_date.tzinfo is None:
                event_date = event_date.replace(tzinfo=timezone.utc)
            
            hours_to_event = abs((event_date - date_posted).total_seconds() / 3600)
            
            if event.event_type.lower() in MAJOR_EVENTS:
                # Bezpośrednio przed/po wydarzeniu (12h)
                if hours_to_event < 12:
                    return 3.0
                # Przed ważnym wydarzeniem (72h)
                elif hours_to_event < 72:
                    return 2.0
        
        return 0.0
    
    def _calculate_evergreen_bonus(self, content: str) -> float:
        """Bonus dla fundamentalnych analiz (zachowują wartość dłużej)."""
        content_lower = content.lower()
        word_count = self._count_words(content)
        
        evergreen_count = sum(
            1 for kw in EVERGREEN_KEYWORDS 
            if kw in content_lower
        )
        
        # Długi analityczny content z evergreen keywords
        if evergreen_count >= 3 and word_count > 500:
            return 2.0
        elif evergreen_count >= 1 and word_count > 300:
            return 1.0
        
        return 0.0
    
    # ───────────────────────────────────────────────────────────────────────
    # QUALITY CALCULATION
    # ───────────────────────────────────────────────────────────────────────
    
    def _calculate_quality(
        self, 
        content: str, 
        source: str
    ) -> Tuple[float, Dict[str, float]]:
        """Oblicza score jakości."""
        
        # 1. Source score (20%)
        source_score = self._calculate_source_score(source)
        
        # 2. Length score (15%)
        length_score = self._calculate_length_score(content)
        
        # 3. Sentiment score (15%)
        sentiment_score = self._calculate_sentiment_score(content)
        
        # 4. Keyword score (25%)
        keyword_score = self._calculate_keyword_score(content)
        
        # 5. Extra score (10%)
        extra_score = self._calculate_extra_score(content)
        
        # 6. Data bonus (15%)
        data_bonus = self._calculate_data_bonus(content)
        
        # Średnia ważona
        quality = (
            source_score * 0.20 +
            length_score * 0.15 +
            sentiment_score * 0.15 +
            keyword_score * 0.25 +
            extra_score * 0.10 +
            data_bonus * 0.15
        )
        
        breakdown = {
            'quality_source': source_score,
            'quality_length': length_score,
            'quality_sentiment': sentiment_score,
            'quality_keywords': keyword_score,
            'quality_extra': extra_score,
            'quality_data': data_bonus
        }
        
        return quality, breakdown
    
    def _calculate_source_score(self, source: str) -> float:
        """Tiered source scoring."""
        source_lower = source.lower()
        
        # Sprawdź blacklistę najpierw
        for blocked in BLACKLIST_SOURCES:
            if blocked in source_lower:
                return 0.0
        
        # Tier 1: On-chain/Data providers
        for s in TIER1_SOURCES:
            if s in source_lower:
                return 10.0
        
        # Tier 2: Renomowane media
        for s in TIER2_SOURCES:
            if s in source_lower:
                return 8.0
        
        # Tier 3: Zweryfikowani analitycy
        for s in TIER3_ANALYSTS:
            if s in source_lower:
                return 7.0
        
        # Tier 4: Oficjalne konta
        for s in TIER4_OFFICIAL:
            if s in source_lower:
                return 6.0
        
        # Domyślnie niska wiarygodność
        return 3.0
    
    def _calculate_length_score(self, content: str) -> float:
        """Score długości z detekcją oficjalnych komunikatów i AI slop."""
        word_count = self._count_words(content)
        content_lower = content.lower()
        
        # Sprawdź oficjalne komunikaty
        is_official = any(
            pattern in content_lower 
            for pattern in OFFICIAL_PATTERNS
        )
        
        if is_official and word_count >= 20:
            return 8.0
        
        # Sprawdź AI slop (długi ale powtarzalny)
        if word_count > 500:
            repetition_ratio = self._calculate_repetition_ratio(content)
            if repetition_ratio > 0.3:
                return 4.0
        
        # Standardowa ocena
        if word_count > 500:
            return 9.0
        elif word_count > 300:
            return 8.0
        elif word_count > 150:
            return 6.0
        elif word_count > 75:
            return 4.0
        elif word_count > 30:
            return 2.0
        else:
            return 1.0
    
    def _calculate_repetition_ratio(self, content: str) -> float:
        """Sprawdza powtarzalność słów (AI slop detection)."""
        words = content.lower().split()
        if not words:
            return 0.0
        
        unique_words = set(words)
        return 1 - (len(unique_words) / len(words))
    
    def _calculate_sentiment_score(self, content: str) -> float:
        """
        Prosty sentiment analysis bez zewnętrznych bibliotek.
        Neutralny = obiektywny = dobrze.
        """
        content_lower = content.lower()
        
        # Pozytywne słowa (hype)
        positive_words = [
            "amazing", "incredible", "moon", "bullish", "pump", "gem",
            "winner", "best", "huge", "massive", "explode", "rocket"
        ]
        
        # Negatywne słowa (FUD)
        negative_words = [
            "crash", "dump", "scam", "bearish", "dead", "worthless",
            "avoid", "warning", "collapse", "fraud", "ponzi", "rug"
        ]
        
        pos_count = sum(1 for w in positive_words if w in content_lower)
        neg_count = sum(1 for w in negative_words if w in content_lower)
        
        word_count = self._count_words(content)
        if word_count == 0:
            return 5.0
        
        # Normalizuj do zakresu -1 do 1
        sentiment = (pos_count - neg_count) / max(word_count * 0.1, 1)
        sentiment = max(-1, min(1, sentiment))
        
        # Neutralny = dobrze
        abs_sentiment = abs(sentiment)
        if abs_sentiment < 0.3:
            return 10.0
        elif abs_sentiment < 0.5:
            return 7.0
        elif abs_sentiment < 0.7:
            return 4.0
        else:
            return 1.0
    
    def _calculate_keyword_score(self, content: str) -> float:
        """Score słów kluczowych (hype vs value)."""
        content_lower = content.lower()
        
        # Zlicz hype keywords
        hype_count = sum(
            1 for kw in HYPE_KEYWORDS 
            if kw in content_lower
        )
        
        # Zlicz value keywords
        value_count = sum(
            1 for kw in VALUE_KEYWORDS 
            if kw in content_lower
        )
        
        # Zbalansowane wagi
        keyword_score = 10.0 - (hype_count * 1.0) + (value_count * 1.2)
        
        # Clamp do zakresu 0-10
        return max(0.0, min(10.0, keyword_score))
    
    def _calculate_extra_score(self, content: str) -> float:
        """Dodatkowe heurystyki: emoji, caps, links, hashtags."""
        word_count = self._count_words(content)
        
        emoji_count = len(self._emoji_pattern.findall(content))
        caps_count = sum(1 for c in content if c.isupper())
        total_chars = len(content) or 1
        caps_ratio = caps_count / total_chars
        
        link_count = len(self._url_pattern.findall(content))
        hashtag_count = len(self._hashtag_pattern.findall(content))
        
        # Excessive punctuation
        excessive_punct = sum(
            content.count(p) for p in self._excessive_punct_patterns
        )
        
        extra_penalty = 0
        
        # Emoji spam
        if emoji_count > 10:
            extra_penalty += 3
        elif emoji_count > 5:
            extra_penalty += 2
        
        # Caps lock abuse
        if caps_ratio > 0.5:
            extra_penalty += 3
        elif caps_ratio > 0.3:
            extra_penalty += 2
        
        # Link spam
        if link_count > 5:
            extra_penalty += 3
        elif link_count > 3 and word_count < 100:
            extra_penalty += 2
        
        # Hashtag spam
        if hashtag_count > 10:
            extra_penalty += 3
        elif hashtag_count > 5:
            extra_penalty += 1
        
        # Excessive punctuation
        if excessive_punct > 5:
            extra_penalty += 2
        
        return max(0.0, 10.0 - extra_penalty)
    
    def _calculate_data_bonus(self, content: str) -> float:
        """Bonus za posty z konkretnymi danymi/liczbami."""
        content_lower = content.lower()
        data_score = 0.0
        
        # Sprawdź obecność liczb/procentów
        if self._percentage_pattern.search(content):
            data_score += 2.0
        
        if self._dollar_pattern.search(content):
            data_score += 2.0
        
        if self._large_number_pattern.search(content):
            data_score += 1.0
        
        # Timeframe keywords
        if any(tf in content_lower for tf in TIMEFRAME_KEYWORDS):
            data_score += 1.0
        
        # Data source indicators
        if any(ds in content_lower for ds in DATA_SOURCE_INDICATORS):
            data_score += 2.0
        
        return min(10.0, data_score)
    
    # ───────────────────────────────────────────────────────────────────────
    # CLASSIFICATION
    # ───────────────────────────────────────────────────────────────────────
    
    def _classify_post(
        self, 
        overall_score: float,
        freshness_score: float,
        quality_score: float,
        breakdown: Dict[str, float]
    ) -> FilterResult:
        """Kategoryzuje post na podstawie score."""
        
        if overall_score >= self.premium_threshold:
            return FilterResult(
                category=PostCategory.PREMIUM,
                action=PostAction.IMMEDIATE_ANALYSIS,
                priority=1,
                overall_score=overall_score,
                freshness_score=freshness_score,
                quality_score=quality_score,
                reason="🔥 Wysokiej jakości, świeży content - natychmiastowa analiza",
                breakdown=breakdown
            )
        elif overall_score >= self.valuable_threshold:
            return FilterResult(
                category=PostCategory.VALUABLE,
                action=PostAction.QUEUE_FOR_REVIEW,
                priority=2,
                overall_score=overall_score,
                freshness_score=freshness_score,
                quality_score=quality_score,
                reason="✅ Wartościowy post - dodaj do kolejki przeglądu",
                breakdown=breakdown
            )
        elif overall_score >= self.neutral_threshold:
            return FilterResult(
                category=PostCategory.NEUTRAL,
                action=PostAction.MONITOR,
                priority=3,
                overall_score=overall_score,
                freshness_score=freshness_score,
                quality_score=quality_score,
                reason="⚪ Neutralny - monitoruj w tle",
                breakdown=breakdown
            )
        elif overall_score >= self.low_value_threshold:
            return FilterResult(
                category=PostCategory.LOW_VALUE,
                action=PostAction.ARCHIVE,
                priority=4,
                overall_score=overall_score,
                freshness_score=freshness_score,
                quality_score=quality_score,
                reason="⚠️ Niska wartość - archiwizuj dla statystyk",
                breakdown=breakdown
            )
        else:
            return FilterResult(
                category=PostCategory.DISCARD,
                action=PostAction.DELETE,
                priority=5,
                overall_score=overall_score,
                freshness_score=freshness_score,
                quality_score=quality_score,
                reason="❌ Spam/hype - odrzuć",
                breakdown=breakdown
            )
    
    # ───────────────────────────────────────────────────────────────────────
    # HELPER FUNCTIONS
    # ───────────────────────────────────────────────────────────────────────
    
    def _count_words(self, content: str) -> int:
        """Zlicza słowa w tekście."""
        return len(content.split())


# ═══════════════════════════════════════════════════════════════════════════
# CONVENIENCE FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════

# Global instance
_filter_instance: Optional[CryptoPostFilter] = None


def get_crypto_filter() -> CryptoPostFilter:
    """Singleton accessor dla CryptoPostFilter."""
    global _filter_instance
    if _filter_instance is None:
        _filter_instance = CryptoPostFilter()
    return _filter_instance


def filter_crypto_post(
    content: str,
    date_posted: datetime,
    source: str,
    event_calendar: Optional[List[CryptoEvent]] = None
) -> FilterResult:
    """
    Convenience function do filtrowania pojedynczego posta.
    
    Args:
        content: Treść posta/artykułu
        date_posted: Data publikacji
        source: Źródło (URL, nazwa konta, etc.)
        event_calendar: Opcjonalna lista wydarzeń
        
    Returns:
        FilterResult z kategoryzacją
    """
    post = CryptoPost(
        content=content,
        date_posted=date_posted,
        source=source
    )
    
    return get_crypto_filter().filter_post(post, event_calendar)


def filter_article(
    title: str,
    content: str,
    date_posted: datetime,
    source: str,
    url: Optional[str] = None
) -> FilterResult:
    """
    Filtruje artykuł (z tytułem).
    """
    # Połącz tytuł z contentem dla lepszej analizy
    full_content = f"{title}\n\n{content}"
    
    post = CryptoPost(
        content=full_content,
        date_posted=date_posted,
        source=source,
        title=title,
        url=url
    )
    
    return get_crypto_filter().filter_post(post)


# ═══════════════════════════════════════════════════════════════════════════
# EXAMPLE USAGE
# ═══════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    # Konfiguracja logowania
    logging.basicConfig(level=logging.INFO)
    
    # Przykładowe posty
    test_posts = [
        # Post premium (dane, analiza)
        CryptoPost(
            content="""
            📊 BTC On-Chain Analysis Thread
            
            According to Glassnode data, the MVRV ratio has dropped to 1.2, 
            historically signaling accumulation zones. TVL across major DeFi 
            protocols increased by 15% in the past 7d.
            
            Key metrics:
            - Funding rate: -0.01% (slightly bearish)
            - Open interest: $12.5B (+8% 24h)
            - Exchange outflows: 45,000 BTC this week
            
            Based on analysis of past cycles, this setup has preceded 
            significant upward moves 73% of the time.
            
            DYOR. This is not financial advice.
            """,
            date_posted=datetime.now(timezone.utc) - timedelta(hours=2),
            source="twitter.com/WClementeIII"
        ),
        
        # Post hype (spam)
        CryptoPost(
            content="""
            🚀🚀🚀 WAGMI FRENS!!! 
            
            This 100x gem is about to MOON!!! 
            Don't miss out on the next big thing!!! 
            
            LFG!!! Diamond hands only!!! 
            Guaranteed returns!!! 🔥🔥🔥
            
            #crypto #moonshot #gem #100x
            """,
            date_posted=datetime.now(timezone.utc) - timedelta(hours=1),
            source="twitter.com/cryptobro123"
        ),
        
        # Post neutralny
        CryptoPost(
            content="""
            Bitcoin is trading at $45,000 today. 
            The market seems uncertain about direction.
            Volume is average.
            """,
            date_posted=datetime.now(timezone.utc) - timedelta(hours=12),
            source="some_news_site.com"
        )
    ]
    
    # Event calendar
    events = [
        CryptoEvent(
            date=datetime.now(timezone.utc) + timedelta(days=2),
            event_type="FOMC",
            name="Fed Rate Decision"
        )
    ]
    
    # Filtruj posty
    print("=" * 70)
    print("🔍 CRYPTO POST FILTER v2.0 - TEST")
    print("=" * 70)
    
    crypto_filter = CryptoPostFilter()
    
    for i, post in enumerate(test_posts, 1):
        result = crypto_filter.filter_post(post, events)
        
        print(f"\n📝 Post #{i}")
        print(f"   Source: {post.source}")
        print(f"   Category: {result.category.value.upper()}")
        print(f"   Action: {result.action.value}")
        print(f"   Priority: {result.priority}")
        print(f"   Overall Score: {result.overall_score:.2f}")
        print(f"   Freshness: {result.freshness_score:.2f}")
        print(f"   Quality: {result.quality_score:.2f}")
        print(f"   Reason: {result.reason}")
        print(f"   Breakdown: {result.breakdown}")
    
    print("\n" + "=" * 70)
    print("✅ Test completed!")
