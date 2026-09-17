"""Google Gemini — доставчикът по подразбиране.

Избран е заради безплатния слой: Flash моделите се ползват без карта, с
лимит около 1500 заявки на ден, което е далеч над нуждите на настолно
приложение с един потребител. Ключът се взима от ``GEMINI_API_KEY``
(или ``GOOGLE_API_KEY``), обикновено през файла ``.env``.
"""

from __future__ import annotations

import os

from core.rawplan import RawPlan
from providers.base import PlanVisionProvider, ProviderError

ENV_KEYS = ("GEMINI_API_KEY", "GOOGLE_API_KEY")


def api_key() -> str:
    for name in ENV_KEYS:
        if value := os.environ.get(name):
            return value
    raise ProviderError(
        "липсва ключ за Gemini. Създай файл .env в папката на проекта със съдържание:\n"
        "    GEMINI_API_KEY=твоят_ключ\n"
        "Ключ се взима безплатно от https://aistudio.google.com/apikey"
    )


class GoogleProvider(PlanVisionProvider):
    name = "google"

    @property
    def default_model(self) -> str:
        """Фиксирана версия, не псевдоним.

        ``gemini-flash-latest`` е удобен, но се мени под краката ти —
        резултатите от защитата трябва да се възпроизвеждат. Списъкът с
        достъпните модели се вади с ``available_models()``.
        """
        return os.environ.get("ARCHISTUDIO_MODEL", "gemini-3.5-flash")

    def _client(self):
        from google import genai

        return genai.Client(api_key=api_key())

    def ask(self, parts: list[bytes | str], schema, temperature: float = 0.0) -> str:
        """Общ въпрос към Gemini със зададена схема на отговора.

        `parts` се редуват свободно: текст и изображения в реда, в който
        трябва да ги види моделът. Ползва се и за четене на чертеж, и за
        разпознаване на предната страна, и за разполагането на мебелите.
        """
        from google.genai import types

        client = self._client()  # извън try: липсващият ключ има собствено съобщение
        contents = [
            types.Part.from_bytes(data=part, mime_type="image/png")
            if isinstance(part, bytes) else part
            for part in parts
        ]
        try:
            response = client.models.generate_content(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=schema,
                    temperature=temperature,
                ),
            )
        except Exception as error:  # SDK-то вдига различни типове според причината
            raise ProviderError(f"Gemini отказа заявката: {error}") from error

        if not response.text:
            raise ProviderError(
                "Gemini върна празен отговор — възможно е моделът да е отказал "
                "изображението или да е надвишен дневният лимит"
            )
        return response.text

    def _call(self, images: list[bytes], prompt: str) -> str:
        # разчитането на чертеж не е творческа задача — температура 0
        return self.ask([*images, prompt], RawPlan, temperature=0.0)

    def check(self) -> str:
        """Проверява дали ключът и моделът работят. Връща кратко съобщение."""
        from google.genai import types

        client = self._client()
        try:
            response = client.models.generate_content(
                model=self.model,
                contents="Отговори само с думата: готово",
                config=types.GenerateContentConfig(max_output_tokens=2000),
            )
        except Exception as error:
            raise ProviderError(f"неуспешна проверка на {self.model}: {error}") from error
        return f"{self.model}: {(response.text or '').strip() or 'празен отговор'}"


def available_models() -> list[str]:
    """Кои модели вижда този ключ — полезно, ако името на модела се промени."""
    from google import genai

    client = genai.Client(api_key=api_key())
    return sorted(
        model.name.removeprefix("models/")
        for model in client.models.list()
        if "generateContent" in (getattr(model, "supported_actions", None) or ["generateContent"])
    )
