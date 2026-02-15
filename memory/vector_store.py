import logging
from typing import List, Dict, Any
from qdrant_client import QdrantClient
from qdrant_client.http import models
import httpx
from config import get_settings

logger = logging.getLogger("TitanMemory")
settings = get_settings()

class VectorStore:
    def __init__(self):
        self.client = None
        self.embedding_url = settings.EMBEDDING_URL
        self.enabled = False
        self._try_connect()

    def _try_connect(self):
        """
        Attempts to connect to Qdrant. Gracefully disables if unavailable.
        """
        # Skip in LITE_MODE (no Docker/Qdrant on Raspberry Pi)
        if getattr(settings, "LITE_MODE", False):
            logger.info("📦 Qdrant disabled (LITE_MODE)")
            self.enabled = False
            self.client = None
            return
            
        # Skip if no QDRANT_URL configured
        if not getattr(settings, "QDRANT_URL", None):
            logger.info("📦 Qdrant disabled (no QDRANT_URL)")
            self.enabled = False
            self.client = None
            return
            
        try:
            self.client = QdrantClient(url=settings.QDRANT_URL, timeout=5.0)
            self._ensure_collections()
            self.enabled = True
            logger.info("✅ Qdrant connected successfully")
        except Exception as e:
            logger.warning(f"⚠️ Qdrant unavailable, running in stateless mode: {e}")
            self.enabled = False
            self.client = None

    def _ensure_collections(self):
        """
        Creates necessary collections in Qdrant if they don't exist.
        """
        if not self.client:
            return
        try:
            collections = ["market_context", "trade_lessons", "news_archive"]
            existing = [c.name for c in self.client.get_collections().collections]
            
            for col in collections:
                if col not in existing:
                    self.client.create_collection(
                        collection_name=col,
                        vectors_config=models.VectorParams(size=1024, distance=models.Distance.COSINE) # BGE-M3 size
                    )
                    logger.info(f"✅ Created Qdrant collection: {col}")
        except Exception as e:
            logger.error(f"❌ Failed to initialize Qdrant: {e}")
            self.enabled = False

    async def embed_text(self, text: str) -> List[float]:
        """
        Generates embeddings using the local TEI container (GPU).
        """
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.embedding_url}/embed",
                json={"inputs": text},
                timeout=10.0
            )
            response.raise_for_status()
            return response.json()[0]

    async def search_context(self, query: str, collection: str = "trade_lessons", limit: int = 5) -> str:
        """
        Searches for similar historical context.
        """
        if not self.enabled or not self.client:
            return "Memory disabled (Qdrant unavailable)."
        try:
            vector = await self.embed_text(query)
            results = self.client.search(
                collection_name=collection,
                query_vector=vector,
                limit=limit
            )
            
            if not results:
                return "No relevant historical context found."
                
            context_str = "\n".join([f"- {r.payload['content']} (Similarity: {r.score:.2f})" for r in results])
            return context_str
        except Exception as e:
            logger.error(f"❌ Vector Search Failed: {e}")
            return "Vector DB Error."

    async def save_lesson(self, content: str, metadata: Dict[str, Any]):
        """
        Saves a 'Lesson' to the vector DB.
        """
        if not self.enabled or not self.client:
            logger.debug("Skipping lesson save - Qdrant unavailable")
            return
        try:
            vector = await self.embed_text(content)
            self.client.upsert(
                collection_name="trade_lessons",
                points=[
                    models.PointStruct(
                        id=None, # Auto-generate UUID
                        vector=vector,
                        payload={"content": content, **metadata}
                    )
                ]
            )
            logger.info("✅ Saved Lesson to Qdrant")
        except Exception as e:
            logger.error(f"❌ Failed to save lesson: {e}")

# Global instance
vector_store = VectorStore()
