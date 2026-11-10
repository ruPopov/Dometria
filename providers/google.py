"""Google Gemini — доставчикът по подразбиране.

Избран е заради безплатния слой: Flash моделите се ползват без карта, с
лимит около 1500 заявки на ден, което е далеч над нуждите на настолно
приложение с един потребител. Ключът се взима от ``GEMINI_API_KEY``
(или ``GOOGLE_API_KEY``), обикновено през файла ``.env``.
"""

from __future__ import annotations

import os

from core.rawplan import RawPlan
from providers.base import PlanVisionProvider, ProviderError, mime_of

ENV_KEYS = ("GEMINI_API_KEY", "GOOGLE_API_KEY")

# Краен срок на една заявка. Без него увиснала връзка чакаше вечно: на
# 25.09.2026 едно разчитане стоя 5 минути без отговор, а следващото мина
# за 21 секунди. След срока грешката е временна и заявката се повтаря.
TIMEOUT_S = float(os.environ.get("ARCHISTUDIO_TIMEOUT_S", "90"))


def _без_ключа(текст: str) -> str:
    """Ключът не бива да излиза в съобщение, лог или снимка на екрана."""
    for name in ENV_KEYS:
        if (value := os.environ.get(name)) and len(value) > 8:
            текст = текст.replace(value, "***")
    return текст


def classify(error: Exception) -> ProviderError:
    """Грешката от Google → `ProviderError` с вид, по който се решава.

    Досега всичко беше „Gemini отказа заявката": свършил кредит, грешен
    ключ и претоварен сървър изглеждаха еднакво, а само последното
    минава, ако се опиташ пак."""
    code = getattr(error, "code", None)
    status = str(getattr(error, "status", "") or "")
    message = _без_ключа(str(getattr(error, "message", "") or error))
    текст = _без_ключа(str(error))
    ниско = message.lower()
    if isinstance(code, int):
        if code == 402 or "prepayment" in ниско or "credits are depleted" in ниско:
            вид = "quota"
        elif code == 429:
            # лимит в минута минава; дневната квота — не, но и тя изглежда така
            вид = "quota" if "per day" in ниско or "daily" in ниско else "temporary"
        elif code in (401, 403) or "api key" in ниско:
            вид = "auth"
        elif code == 404:
            вид = "model"
        elif code >= 500:
            вид = "temporary"
        else:
            вид = "other"
        return ProviderError(f"Gemini: {code} {status}. {message}".strip(), kind=вид)
    if isinstance(error, (ConnectionError, TimeoutError, OSError)) or \
            type(error).__module__.startswith("httpx"):
        return ProviderError(f"няма връзка с Gemini: {текст or type(error).__name__}",
                             kind="temporary")
    return ProviderError(f"Gemini отказа заявката: {текст}", kind="other")


def api_key() -> str:
    for name in ENV_KEYS:
        if value := os.environ.get(name):
            return value
    raise ProviderError(
        "липсва ключ за Gemini. Създай файл .env в папката на проекта със съдържание:\n"
        "    GEMINI_API_KEY=твоят_ключ\n"
        "Ключ се взима безплатно от https://aistudio.google.com/apikey",
        kind="config",
    )


class GoogleProvider(PlanVisionProvider):
    name = "google"

    def __init__(self, *args, api_key: str | None = None, thinking: str | None = None, **kwargs):
        """`api_key` — друг ключ от този в .env (платеният за платените планове);
        `thinking` — колко да „мисли“ моделът преди отговора: low, medium, high
        (Gemini 3); None — по подразбиране на модела."""
        super().__init__(*args, **kwargs)
        self._key = api_key
        self._thinking = thinking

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
        from google.genai import types

        return genai.Client(api_key=self._key or api_key(),
                            http_options=types.HttpOptions(timeout=int(TIMEOUT_S * 1000)))

    def ask(self, parts: list[bytes | str], schema, temperature: float = 0.0) -> str:
        """Общ въпрос към Gemini със зададена схема на отговора.

        `parts` се редуват свободно: текст и изображения в реда, в който
        трябва да ги види моделът. Ползва се и за четене на чертеж, и за
        разпознаване на предната страна, и за разполагането на мебелите.
        """
        from google.genai import types

        client = self._client()  # извън try: липсващият ключ има собствено съобщение
        contents = [
            types.Part.from_bytes(data=part, mime_type=mime_of(part))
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
                    **({"thinking_config": types.ThinkingConfig(thinking_level=self._thinking)}
                       if self._thinking else {}),
                    # без инструменти — иначе SDK-то печата предупреждение
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                ),
            )
        except Exception as error:  # SDK-то вдига различни типове според причината
            raise classify(error) from error

        if not response.text:
            raise ProviderError(
                "Gemini върна празен отговор — възможно е моделът да е отказал "
                "изображението или да е надвишен дневният лимит",
                kind="response",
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
                config=types.GenerateContentConfig(
                    max_output_tokens=2000,
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                ),
            )
        except Exception as error:
            raise classify(error) from error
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
