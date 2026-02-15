import logging
import base64
import io
import mplfinance as mpf
import pandas as pd
import httpx
from src.config.legacy_config import get_settings

logger = logging.getLogger("TitanVision")
settings = get_settings()

class VisionAnalyst:
    def __init__(self):
        self.vision_url = settings.VISION_URL

    async def analyze_chart(self, symbol: str, ohlcv_data: list) -> str:
        """
        Generates a chart image from OHLCV data and sends it to LLaVA for analysis.
        """
        # Skip in LITE_MODE (no Docker/Vision on Raspberry Pi)
        if getattr(settings, "LITE_MODE", False):
            logger.debug("📦 Vision disabled (LITE_MODE)")
            return "[VISION REPORT]: Vision disabled (LITE_MODE)"
            
        # Skip if no VISION_URL configured
        if not getattr(settings, "VISION_URL", None):
            logger.debug("📦 Vision disabled (no VISION_URL)")
            return "[VISION REPORT]: Vision disabled (no VISION_URL)"
            
        try:
            # 1. Generate Chart Image
            image_base64 = self._generate_chart_image(ohlcv_data)
            
            # 2. Call LLaVA
            analysis = await self._call_llava(image_base64, f"Analyze this trading chart for {symbol}. Identify key patterns, support/resistance levels, and trend direction.")
            
            return f"[VISION REPORT]: {analysis}"
        except Exception as e:
            logger.error(f"❌ Vision Analysis Failed: {e}")
            return "[VISION REPORT]: Vision module offline or error."

    def _generate_chart_image(self, ohlcv: list) -> str:
        # Convert to DataFrame
        df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
        df.set_index('timestamp', inplace=True)
        
        # Create buffer
        buf = io.BytesIO()
        
        # Plot
        mpf.plot(df, type='candle', style='charles', volume=True, savefig=buf)
        
        # Encode
        buf.seek(0)
        return base64.b64encode(buf.read()).decode('utf-8')

    async def _call_llava(self, image_b64: str, prompt: str) -> str:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{self.vision_url}/chat/completions",
                json={
                    "model": "llava-hf/llava-v1.6-mistral-7b-hf",
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_b64}"}}
                            ]
                        }
                    ],
                    "max_tokens": 500
                },
                timeout=120.0
            )
            response.raise_for_status()
            data = response.json()
            return data['choices'][0]['message']['content']
