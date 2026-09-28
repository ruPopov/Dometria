"""OpenAI — резервният доставчик.

Още не е реализиран. Мястото му е запазено нарочно: абстракцията в
``providers/base.py`` е проектирана за двама доставчици и когато този бъде
добавен, останалата част от програмата не се променя.

Планирано: ``gpt-5.6-luna`` през Responses API със structured outputs —
същата схема ``RawPlan``, същият промпт. Разликата е само в извикването.
"""

from __future__ import annotations

import os

from providers.base import PlanVisionProvider, ProviderError


class OpenAIProvider(PlanVisionProvider):
    name = "openai"

    @property
    def default_model(self) -> str:
        return os.environ.get("ARCHISTUDIO_OPENAI_MODEL", "gpt-5.6-luna")

    def _call(self, images: list[bytes], prompt: str) -> str:
        raise ProviderError(
            "доставчикът OpenAI още не е реализиран — ползвай --provider google.",
            kind="config",
        )

    def check(self) -> str:
        raise ProviderError("доставчикът OpenAI още не е реализиран", kind="config")
