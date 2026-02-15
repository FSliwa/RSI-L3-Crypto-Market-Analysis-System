import logging
import asyncio
import httpx
from tavily import TavilyClient
from src.config.legacy_config import get_settings
from agents.council import DeepCouncil
from orchestrator import orchestrator

logger = logging.getLogger("TitanEars")
settings = get_settings()

class AudioMonitor:
    def __init__(self):
        self.whisper_url = settings.WHISPER_URL
        self.tavily = TavilyClient(api_key=settings.TAVILY_API_KEY) if settings.TAVILY_API_KEY else None
        self.keywords = ["rate hike", "war", "invasion", "sec lawsuit", "binance insolvent", "nuclear"]
        self.council = DeepCouncil() # To trigger emergency meetings

    async def start_daemon(self):
        """
        Starts the continuous monitoring loop (Audio + Web).
        """
        logger.info("👂 Titan Ears & Scout Daemon Started...")
        while True:
            try:
                # 1. Web Scout (Every 5 mins)
                await self._scout_web()
                
                # 2. Audio Monitor (Simulated Stream Check)
                # In production, this would consume a real audio stream buffer
                # await self._check_audio_stream()
                
                await asyncio.sleep(300) # 5 minutes
            except Exception as e:
                logger.error(f"❌ Monitor Daemon Error: {e}")
                await asyncio.sleep(60)

    async def _scout_web(self):
        """
        Uses Tavily to check for breaking financial news.
        """
        if not self.tavily:
            return

        logger.info("🦅 Scouting the web for Black Swans...")
        try:
            response = self.tavily.search(
                query="breaking financial news crypto crash war sec regulation today",
                search_depth="advanced",
                max_results=3
            )
            
            for result in response['results']:
                content = result['content'].lower()
                for keyword in self.keywords:
                    if keyword in content:
                        logger.warning(f"🚨 KEYWORD DETECTED IN NEWS: {keyword.upper()}")
                        await self._trigger_emergency(f"NEWS ALERT: {result['title']} - {result['content']}")
                        return # Trigger once per cycle
        except Exception as e:
            logger.error(f"❌ Web Scout Failed: {e}")

    async def _trigger_emergency(self, alert_text: str):
        """
        Wakes up the Council for an emergency session.
        """
        logger.warning("🚨 CONVENING EMERGENCY COUNCIL 🚨")
        # Trigger pipeline for major assets
        await orchestrator.run_signal_pipeline(["BTC", "ETH"])
