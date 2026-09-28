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
import importlib
import json
import os
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import ValidationError

from core.rawplan import Px, RawPlan

ROOT = Path(__file__).resolve().parent.parent
# Спрямо проекта, не спрямо текущата папка: пуснат от друго място,
# `read.py` не намираше нито ключа, нито вече платените отговори.
CACHE_DIR = Path(os.environ.get("ARCHISTUDIO_CACHE", ROOT / ".cache"))

# Всички доставчици на едно място: име → (модул, клас). Нов доставчик е
# един ред тук и един файл в providers/, останалото не се пипа.
PROVIDERS = {
    "google": ("providers.google", "GoogleProvider"),
    "openai": ("providers.openai", "OpenAIProvider"),
}


class ProviderError(RuntimeError):
    """Проблем при говорене с доставчика.

    ``kind`` казва какъв е, защото от него зависи какво да се прави:

    * ``config``    — липсва ключ, непознат или нереализиран доставчик;
    * ``input``     — изображението не става (формат, липсващ файл);
    * ``auth``      — ключът е невалиден или без права;
    * ``quota``     — свършил кредит или дневна квота; не минава от само себе си;
    * ``model``     — няма такъв модел;
    * ``temporary`` — претоварване, лимит в минута, мрежа; опитва се наново;
    * ``response``  — отговорът не е JSON или не пасва на схемата;
    * ``other``     — всичко останало.
    """

    def __init__(self, message: str, kind: str = "other"):
        super().__init__(message)
        self.kind = kind

    @property
    def temporary(self) -> bool:
        return self.kind == "temporary"


# Какво да направи човекът, според вида грешка — `read.py` го печата.
СЪВЕТ = {
    "config": "Провери .env и името на доставчика (--provider).",
    "input": "Подай чертежа като PNG, JPEG или WebP.",
    "auth": "Ключът не е приет. Вземи нов от https://aistudio.google.com/apikey и го сложи в .env.",
    "quota": "Кредитът или квотата в AI Studio са изчерпани: https://aistudio.google.com — "
             "или подай вече готов plan.json на build.py.",
    "model": "Моделът не е достъпен за този ключ. Друг се задава с --model или ARCHISTUDIO_MODEL.",
    "temporary": "Услугата е временно недостъпна. Опитай пак след малко.",
    "response": "Моделът върна неизползваем отговор. Опитай пак с --no-cache или с --hint.",
}


def mime_of(data: bytes) -> str:
    """Видът на изображението по първите му байтове, не по разширението.

    Всичко се пращаше като PNG — снимка от телефона (JPEG) заминаваше с
    грешен етикет."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ProviderError("чертежът трябва да е изображение — PNG, JPEG или WebP "
                        "(PDF първо се записва като PNG)", kind="input")


def load_dotenv(path: Path = ROOT / ".env") -> None:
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

    # паузите преди повторен опит при временна грешка, в секунди
    retry_delays: tuple[float, ...] = (2.0, 8.0)

    def __init__(self, model: str | None = None, use_cache: bool = True, per_minute: int = 10):
        self.model = model or self.default_model
        self.cache = Cache() if use_cache else None
        self.limiter = RateLimiter(per_minute)

    def check(self) -> str:
        """Проверява ключа и модела с една малка заявка."""
        raise ProviderError(f"доставчикът {self.name} няма проверка", kind="config")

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

        missing = [str(p) for p in image_paths if not p.exists()]
        if missing:
            raise ProviderError(f"няма такива файлове: {', '.join(missing)}", kind="input")
        images = [p.read_bytes() for p in image_paths]
        for data in images:
            mime_of(data)              # непознатият формат спира още тук
        prompt = build_prompt(hint)
        cache_key = Cache.key(self.name, self.model, prompt, *images)

        # Кешът пази отговора, както е дошъл (нормализиран), и двата пътя
        # минават през едно и също превръщане — иначе прочетеното от кеша
        # оставаше в полето 0–1000 и същият чертеж даваше друг мащаб.
        data = self.cache.get(cache_key) if self.cache is not None else None
        if data is None:
            text = self._call_with_retry(images, prompt)
            try:
                data = json.loads(text)
            except json.JSONDecodeError as error:
                raise ProviderError(f"отговорът не е валиден JSON: {error}",
                                    kind="response") from error
            plan = _validate(data)
            if self.cache is not None:
                self.cache.put(cache_key, data)
        else:
            plan = _validate(data)
        return denormalize(plan, image_size(image_paths[0]))

    def _call_with_retry(self, images: list[bytes], prompt: str) -> str:
        """Заявката, с повторни опити само при временна грешка."""
        паузи = list(self.retry_delays)
        while True:
            self.limiter.wait()
            try:
                return self._call(images, prompt)
            except ProviderError as error:
                if not error.temporary or not паузи:
                    raise
                time.sleep(паузи.pop(0))


def _validate(data) -> RawPlan:
    try:
        return RawPlan.model_validate(data)
    except ValidationError as error:
        първа = error.errors()[0]
        къде = ".".join(str(x) for x in първа["loc"])
        raise ProviderError(f"отговорът не отговаря на схемата ({къде}: {първа['msg']}; "
                            f"общо {error.error_count()} грешки)", kind="response") from error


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
    """Фабрика по име от `PROVIDERS`."""
    load_dotenv()
    if name not in PROVIDERS:
        raise ProviderError(f"непознат доставчик {name!r}; познати са: {', '.join(PROVIDERS)}",
                            kind="config")
    module, cls = PROVIDERS[name]
    return getattr(importlib.import_module(module), cls)(**kwargs)
