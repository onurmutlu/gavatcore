"""Grok (xAI) API Client using OpenAI-compatible async interface."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, cast
from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

from openai import AsyncOpenAI
import structlog

logger = structlog.get_logger("gavatcore.grok_client")

DEFAULT_XAI_BASE_URL = "https://api.x.ai/v1"
DEFAULT_GROK_MODEL = "grok-4.7"


class GrokClient:
    """Async client for xAI's Grok API via standard OpenAI-compatible endpoints."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        self.api_key = (
            api_key
            if api_key is not None
            else (
                os.getenv("GROK_API_KEY", "")
                or os.getenv("XAI_API_KEY", "")
                or ""
            )
        ).strip()
        self.base_url = (
            base_url
            if base_url is not None
            else (
                os.getenv("GROK_BASE_URL", "")
                or os.getenv("XAI_BASE_URL", "")
                or DEFAULT_XAI_BASE_URL
            )
        ).strip()
        self.model = (
            model
            if model is not None
            else (
                os.getenv("GROK_MODEL", "")
                or os.getenv("XAI_MODEL", "")
                or DEFAULT_GROK_MODEL
            )
        ).strip()
        self.timeout = timeout
        self.max_retries = max_retries

        self._client: Optional[AsyncOpenAI] = None
        if self.api_key:
            self._client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout,
                max_retries=self.max_retries,
            )

    @property
    def is_configured(self) -> bool:
        """Return whether Grok API key is configured."""
        return bool(self.api_key)

    async def generate_chat_reply(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float = 0.7,
        max_tokens: int = 250,
        model: Optional[str] = None,
    ) -> Optional[str]:
        """Send chat messages to Grok and return the assistant response text."""
        if not self.is_configured:
            logger.debug("Grok API key not configured; skipping request")
            return None

        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout,
                max_retries=self.max_retries,
            )

        target_model = model or self.model
        try:
            raw_response = await self._client.chat.completions.create(
                model=target_model,
                messages=cast(Any, messages),
                temperature=temperature,
                max_tokens=max_tokens,
                stream=False,
            )
            response: Any = raw_response
            if hasattr(response, "choices") and response.choices and len(response.choices) > 0:
                choice = response.choices[0]
                content = (choice.message.content or "").strip()
                if content:
                    return content
            return None
        except Exception as error:
            logger.warning(
                "Grok chat completion failed",
                model=target_model,
                error=str(error),
            )
            return None

    async def generate_reply(
        self,
        *,
        system_prompt: str,
        user_text: Optional[str] = None,
        user_message: Optional[str] = None,
        context_messages: Optional[List[Dict[str, str]]] = None,
        temperature: float = 0.7,
        max_tokens: int = 250,
        model: Optional[str] = None,
    ) -> Optional[str]:
        """Generate a single turn or multi-turn reply given a system prompt and user input."""
        prompt = user_text if user_text is not None else (user_message or "")
        messages: List[Dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if context_messages:
            messages.extend(context_messages)
        messages.append({"role": "user", "content": prompt})

        return await self.generate_chat_reply(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            model=model,
        )

    async def generate_response(
        self,
        prompt: str,
        system_prompt: str = "",
        *,
        temperature: float = 0.7,
        max_tokens: int = 250,
        model: Optional[str] = None,
    ) -> Optional[str]:
        """Generate a response given a user prompt and optional system prompt."""
        return await self.generate_reply(
            system_prompt=system_prompt,
            user_text=prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            model=model,
        )
