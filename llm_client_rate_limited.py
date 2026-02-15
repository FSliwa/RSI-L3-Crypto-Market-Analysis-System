import logging
import json
import asyncio
from typing import Dict, Any, Optional
import httpx
from config import get_settings

logger = logging.getLogger("TitanLLM")
settings = get_settings()

# Rate limiting - max 1 request per 2 seconds
_last_call_time = 0
_rate_limit_lock = asyncio.Lock()
MIN_DELAY_SECONDS = 2.0  # Minimum delay between API calls

async def call_llm(
    role: str,
    system_prompt: str,
    user_prompt: str,
    model_provider: str = "grok",
    temperature: float = 0.7
) -> Dict[str, Any]:
    """
    Unified interface for calling Grok LLM.
    Uses only Grok 4.1 Fast Reasoning - with rate limiting.
    """
    try:
        return await _call_grok_with_retry(role, system_prompt, user_prompt, temperature)
    except Exception as e:
        logger.error(f"Grok LLM Call Failed: {e}")
        return {"role": role, "content": "AGENT_OFFLINE"}

async def _call_grok_with_retry(role: str, system_prompt: str, user_prompt: str, temperature: float, max_retries: int = 3):
    """Call Grok with exponential backoff retry on 429 errors."""
    global _last_call_time
    
    for attempt in range(max_retries):
        # Rate limiting - ensure minimum delay between calls
        async with _rate_limit_lock:
            import time
            current_time = time.time()
            time_since_last = current_time - _last_call_time
            if time_since_last < MIN_DELAY_SECONDS:
                wait_time = MIN_DELAY_SECONDS - time_since_last
                logger.debug(f"Rate limiting: waiting {wait_time:.2f}s")
                await asyncio.sleep(wait_time)
            _last_call_time = time.time()
        
        try:
            result = await _call_grok(role, system_prompt, user_prompt, temperature)
            return result
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 429:
                # Exponential backoff: 5s, 10s, 20s
                wait_time = 5 * (2 ** attempt)
                logger.warning(f"Rate limit hit (429). Retry {attempt+1}/{max_retries} after {wait_time}s")
                await asyncio.sleep(wait_time)
            else:
                raise
    
    logger.error(f"Max retries ({max_retries}) exceeded for Grok API")
    return {"role": role, "content": "AGENT_OFFLINE"}

async def _call_grok(role: str, system_prompt: str, user_prompt: str, temperature: float):
    if not settings.XAI_API_KEY:
        logger.error("XAI_API_KEY is missing")
        return {"role": role, "content": "MISSING_API_KEY"}
    
    async with httpx.AsyncClient(timeout=60.0) as client:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        payload = {
            "messages": messages,
            "model": settings.MODEL_GROK or "grok-4-1-fast-reasoning",
            "temperature": temperature,
            "max_tokens": 300000
        }

        headers = {
            "Authorization": f"Bearer {settings.XAI_API_KEY}",
            "Content-Type": "application/json"
        }

        response = await client.post(
            "https://api.x.ai/v1/chat/completions",
            json=payload,
            headers=headers
        )
        response.raise_for_status()
        
        result = response.json()
        usage = result.get("usage", {})
        logger.info(f"Grok tokens: {usage.get('total_tokens', 0)} total")
        
        return {
            "role": role,
            "content": result["choices"][0]["message"]["content"]
        }

async def _call_anthropic(role: str, system_prompt: str, user_prompt: str, temperature: float):
    """Claude disabled - use Grok instead."""
    logger.warning("Claude disabled - using Grok instead")
    return await _call_grok_with_retry(role, system_prompt, user_prompt, temperature)

async def _call_gemini(role: str, system_prompt: str, user_prompt: str, temperature: float):
    """Gemini disabled - use Grok instead."""
    logger.warning("Gemini disabled - using Grok instead")
    return await _call_grok_with_retry(role, system_prompt, user_prompt, temperature)
