from __future__ import annotations

import hashlib
from typing import Optional, Tuple

from openai import AsyncOpenAI

from .config import Settings
from .persona import PERSONA


class LaleModel:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def moderate(self, text: str):
        return await self.client.moderations.create(
            model="omni-moderation-latest",
            input=text,
        )

    async def reply(
        self,
        *,
        text: str,
        chat_id: int,
        previous_response_id: Optional[str],
    ) -> Tuple[str, str]:
        safety_identifier = hashlib.sha256(str(chat_id).encode("utf-8")).hexdigest()
        request: dict = {
            "model": self.settings.openai_model,
            "instructions": PERSONA,
            "input": text,
            "max_output_tokens": 180,
            "reasoning": {"effort": "none"},
            "text": {"verbosity": "low"},
            "store": True,
            "safety_identifier": safety_identifier,
        }
        if previous_response_id:
            request["previous_response_id"] = previous_response_id

        response = await self.client.responses.create(**request)
        return response.id, response.output_text or ""
