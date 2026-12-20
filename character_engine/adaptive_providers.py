"""Explicit, budget-gated adapters for injected OpenAI-compatible clients."""
from dataclasses import dataclass
import json

@dataclass(frozen=True)
class ProviderConfig:
    model: str
    max_tokens: int = 256

class CompatibleProvider:
    def __init__(self, client, config: ProviderConfig, reserve_budget):
        if not config.model or not 1 <= config.max_tokens <= 1024:
            raise ValueError("Invalid provider configuration")
        self.client, self.config, self.reserve_budget = client, config, reserve_budget

    def __call__(self, system: str, context: str, message: str) -> str:
        payload = json.dumps({"retrieved_data": context, "user_message": message}, ensure_ascii=False)
        if not self.reserve_budget(self.config.model, system, payload, self.config.max_tokens):
            raise PermissionError("Provider budget not authorized")
        response = self.client.chat.completions.create(
            model=self.config.model,
            messages=[{"role":"system","content":system},{"role":"user","content":payload}],
            max_tokens=self.config.max_tokens)
        result = response.choices[0].message.content
        if not isinstance(result,str) or not result.strip():
            raise ValueError("Empty provider response")
        return result
