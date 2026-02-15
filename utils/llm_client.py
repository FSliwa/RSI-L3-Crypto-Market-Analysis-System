import logging
import json
from typing import Dict, Any, Optional
import httpx
from config import get_settings

logger = logging.getLogger("TitanLLM")
settings = get_settings()

async def call_llm(
    role: str,
    system_prompt: str,
    user_prompt: str,
    model_provider: str = "claude",
    temperature: float = 0.7
) -> Dict[str, Any]:
    """
    Unified interface for calling different LLM providers.
    """
    try:
        if "claude" in model_provider.lower():
            try:
                return await _call_anthropic(role, system_prompt, user_prompt, temperature)
            except httpx.HTTPStatusError as e:
                if e.response.status_code in [400, 401, 402, 403]:
                    logger.warning(f"⚠️ Claude Failed ({e.response.status_code}). Falling back to Grok...")
                    return await _call_grok(role, system_prompt, user_prompt, temperature)
                raise e
        elif "grok" in model_provider.lower():
            try:
                return await _call_grok(role, system_prompt, user_prompt, temperature)
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429:
                    logger.warning(f"⚠️ Grok Rate Limited (429). Falling back to Claude...")
                    return await _call_anthropic(role, system_prompt, user_prompt, temperature)
                raise e
        elif "gemini" in model_provider.lower():
            return await _call_gemini(role, system_prompt, user_prompt, temperature)
        else:
            raise ValueError(f"Unknown model provider: {model_provider}")
    except Exception as e:
        logger.error(f"❌ LLM Call Failed ({model_provider}): {e}")
        return {"role": role, "content": "AGENT_OFFLINE"}

async def _call_anthropic(role: str, system_prompt: str, user_prompt: str, temperature: float):
    if not settings.ANTHROPIC_API_KEY:
        return {"role": role, "content": "MISSING_API_KEY"}

    async with httpx.AsyncClient() as client:
        response = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": settings.ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json"
            },
            json={
                "model": settings.MODEL_CLAUDE,
                "max_tokens": 8000,  # Increased for 72-agent forensic reports
                "temperature": temperature,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}]
            },
            timeout=120.0  # Increased for longer responses
        )
        response.raise_for_status()
        data = response.json()
        return {"role": role, "content": data['content'][0]['text']}

async def _call_grok(role: str, system_prompt: str, user_prompt: str, temperature: float):
    if not settings.XAI_API_KEY:
        return {"role": role, "content": "MISSING_API_KEY"}

    async with httpx.AsyncClient() as client:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt}
        ]

        payload = {
            "messages": messages,
            "model": settings.MODEL_GROK,
            "stream": False,
            "max_tokens": 50000  # Maximum for Grok 4.1 Fast Reasoning
        }
        
        # Reasoning models do not support temperature
        if "reasoning" not in settings.MODEL_GROK.lower():
            payload["temperature"] = temperature

        response = await client.post(
            "https://api.x.ai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.XAI_API_KEY}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=120.0  # Increased for longer responses
        )
        response.raise_for_status()
        data = response.json()
        return {"role": role, "content": data['choices'][0]['message']['content']}

async def _call_gemini(role: str, system_prompt: str, user_prompt: str, temperature: float):
    if not settings.GOOGLE_API_KEY:
        return {"role": role, "content": "MISSING_API_KEY"}
        
    # Dynamic model selection from settings
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.MODEL_GEMINI}:generateContent?key={settings.GOOGLE_API_KEY}"
    
    async with httpx.AsyncClient() as client:
        response = await client.post(
            url,
            headers={"Content-Type": "application/json"},
            json={
                "contents": [{
                    "parts": [{"text": f"{system_prompt}\n\n{user_prompt}"}]
                }],
                "generationConfig": {
                    "temperature": temperature,
                    "maxOutputTokens": 8000  # Increased for 72-agent forensic reports
                }
            },
            timeout=120.0  # Increased for longer responses
        )
        response.raise_for_status()
        data = response.json()
        return {"role": role, "content": data['candidates'][0]['content']['parts'][0]['text']}
