"""Общ интерфейс към доставчиците на изкуствен интелект.

Приложението не говори директно с Google или OpenAI, а с този интерфейс.
Печалбата е тройна:

* безплатният Gemini е по подразбиране, но смяната е с един флаг;
* ако единият доставчик е недостъпен в деня на защитата, другият работи;
* върху едни и същи входове двата се сравняват обективно — това е
  отделна глава в документацията.

Тук са и двете неща, които всеки доставчик ползва: **кеш** (за да не се
плаща и чака два пъти за един и същ чертеж) и **ограничител на скоростта**
(безплатните слоеве връщат 429 при повече от няколко заявки в минута).
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path

from core.rawplan import Px, RawPlan

CACHE_DIR = Path(os.environ.get("ARCHISTUDIO_CACHE", ".cache"))


class ProviderError(RuntimeError):
    """Проблем при говорене с доставчика — липсващ ключ, отказ, нечетим отговор."""


def load_dotenv(path: Path = Path(".env")) -> None:
    """Чете ``KEY=value`` от .env, без външна зависимост.

    Вече зададените променливи на средата имат предимство — така
    ``GEMINI_API_KEY=... python build.py`` побеждава файла.
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


class RateLimiter:
    """Token bucket: не повече от ``per_minute`` заявки в минута."""

    def __init__(self, per_minute: int = 10):
        self.interval = 60.0 / per_minute
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def wait(self) -> None:
        with self._lock:
            delay = self._next_allowed - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._next_allowed = time.monotonic() + self.interval


class Cache:
    """Дисков кеш: хеш на входа → JSON отговор."""

    def __init__(self, directory: Path = CACHE_DIR):
        self.directory = directory

    @staticmethod
    def key(*parts: str | bytes) -> str:
        digest = hashlib.sha256()
        for part in parts:
            digest.update(part.encode("utf-8") if isinstance(part, str) else part)
            digest.update(b"\x00")
        return digest.hexdigest()[:32]

    def get(self, key: str) -> dict | None:
        path = self.directory / f"{key}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None  # повреден запис — просто го подминаваме

    def put(self, key: str, value: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / f"{key}.json").write_text(
            json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
        )


class PlanVisionProvider(ABC):
    """Доставчик, който умее да чете чертеж на планировка."""

    name: str = "base"

    def __init__(self, model: str | None = None, use_cache: bool = True, per_minute: int = 10):
        self.model = model or self.default_model
        self.cache = Cache() if use_cache else None
        self.limiter = RateLimiter(per_minute)

    @property
    @abstractmethod
    def default_model(self) -> str: ...

    @abstractmethod
    def _call(self, images: list[bytes], prompt: str) -> str:
        """Праща изображенията и връща суровия JSON текст."""

    def read_plan(self, image_paths: list[Path], hint: str = "") -> RawPlan:
        """Разчита чертежа. **Първото** изображение трябва да е планировката —
        по неговия размер се преобразуват координатите."""
        if not image_paths:
            raise ProviderError("няма подадено изображение на чертеж")

        images = [p.read_bytes() for p in image_paths]
        prompt = build_prompt(hint)
        cache_key = Cache.key(self.name, self.model, prompt, *images)

        if self.cache is not None and (cached := self.cache.get(cache_key)) is not None:
            return RawPlan.model_validate(cached)

        self.limiter.wait()
        text = self._call(images, prompt)

        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            raise ProviderError(f"отговорът не е валиден JSON: {error}") from error

        plan = RawPlan.model_validate(data)
        if self.cache is not None:
            self.cache.put(cache_key, data)
        return denormalize(plan, image_size(image_paths[0]))


NORMALIZED_SPAN = 1000.0


def image_size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as image:
        return image.size


def denormalize(plan: RawPlan, size: tuple[int, int]) -> RawPlan:
    """Нормализирани координати 0–1000 → истински пиксели на изображението.

    Моделите връщат координати в квадратно поле 0–1000 независимо от
    пропорцията на картинката. Ако това не се обърне, правоъгълна
    картинка получава **анизотропен** мащаб: хоризонталните размери
    излизат с един коефициент, вертикалните — с друг, и никой единен
    мащаб не пасва. На демо-чертежа (820×780) грешката беше ±2.5 %.
    """
    width, height = size
    kx, ky = width / NORMALIZED_SPAN, height / NORMALIZED_SPAN

    def fix(point: Px) -> Px:
        return Px(x=point.x * kx, y=point.y * ky)

    copy = plan.model_copy(deep=True)
    for measurement in copy.measurements:
        measurement.start_px, measurement.end_px = fix(measurement.start_px), fix(measurement.end_px)
    for wall in copy.walls:
        wall.start_px, wall.end_px = fix(wall.start_px), fix(wall.end_px)
    for opening in copy.openings:
        opening.start_px, opening.end_px = fix(opening.start_px), fix(opening.end_px)
    for room in copy.rooms:
        room.marker_px = fix(room.marker_px)
    return copy


PROMPT = """Ти разчиташ архитектурен чертеж на планировка на жилище.

Върни СТРИКТНО структуриран отговор по подадената схема.

КООРДИНАТНА СИСТЕМА: всички точки се дават в нормализирано поле
0–1000 по двете оси, независимо от пропорцията на изображението:
x = 0 е левият ръб, x = 1000 е десният; y = 0 е горният ръб, y = 1000
е долният. Стойностите в милиметри и квадратни метри са числата, които
ЧЕТЕШ като текст върху чертежа.

Работи по този ред:

1. РАЗМЕРНИ ВЕРИГИ. Намери всички размерни линии с изписани числа
   (например 3200, 1450). За всяка дай двата ѝ края в пиксели и числото.
   Това е най-важната част — по тях се определя мащабът. Ако числото е
   в сантиметри или метри, преобразувай го в милиметри.

2. СТЕНИ. Дай всяка стена като ОСЕВА ЛИНИЯ — отсечка по средата на
   дебелината, не по ръба. Стените трябва да се допират в краищата си,
   за да се затварят помещенията. Външните (по контура на жилището)
   отбележи с exterior=true.

3. ОТВОРИ. Врати, прозорци и свободни проходи. За всеки посочи в коя
   стена е и ДВАТА МУ КРАЯ върху стената — по тях се измерва ширината.
   Полето width_mm попълвай само ако ширината е ИЗПИСАНА като число.

4. ПОМЕЩЕНИЯ. За всяко дай името както е изписано и точка ВЪТРЕ в него,
   далеч от стените. Ако е изписана площ, дай я.

Важно: НЕ измисляй числа. Ако нещо не се чете, остави полето празно и го
опиши в notes. Липсващата стойност е по-добра от сгрешената."""


def build_prompt(hint: str = "") -> str:
    return f"{PROMPT}\n\nДопълнително от потребителя: {hint}" if hint.strip() else PROMPT


def get_provider(name: str = "google", **kwargs) -> PlanVisionProvider:
    """Фабрика по име: ``google`` или ``openai``."""
    load_dotenv()
    if name == "google":
        from providers.google import GoogleProvider

        return GoogleProvider(**kwargs)
    if name == "openai":
        from providers.openai import OpenAIProvider

        return OpenAIProvider(**kwargs)
    raise ProviderError(f"непознат доставчик {name!r}; познати са: google, openai")
