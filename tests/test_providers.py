"""Тестове за слоя на доставчиците — без нито една мрежова заявка.

Проверява се механиката около модела: кеш, ограничител на скоростта,
четене на .env, обработка на счупен отговор. Самото качество на
разпознаването се мери отделно, върху синтетични чертежи.
"""

import json
import os
import time
from pathlib import Path

import pytest

from core.rawplan import RawPlan
from providers.base import Cache, PlanVisionProvider, ProviderError, RateLimiter, build_prompt, get_provider

MINIMAL_PLAN = {
    "measurements": [{"start_px": {"x": 0, "y": 0}, "end_px": {"x": 100, "y": 0},
                      "stated_mm": 5000, "label": "5000"}],
    "walls": [{"id": "W1", "start_px": {"x": 0, "y": 0}, "end_px": {"x": 100, "y": 0},
               "exterior": True}],
    "openings": [], "rooms": [], "notes": "",
}


class FakeProvider(PlanVisionProvider):
    """Доставчик, който връща предварително зададен текст и брои заявките."""

    name = "fake"

    def __init__(self, response: str, **kwargs):
        super().__init__(**kwargs)
        self.response = response
        self.calls = 0

    @property
    def default_model(self) -> str:
        return "fake-1"

    def _call(self, images, prompt):
        self.calls += 1
        return self.response


def make_png(path: Path, size=(820, 780), colour=(255, 255, 255)) -> Path:
    """Истинско изображение — доставчикът чете размера му, за да обърне
    нормализираните координати."""
    from PIL import Image

    Image.new("RGB", size, colour).save(path)
    return path


@pytest.fixture
def image(tmp_path) -> Path:
    return make_png(tmp_path / "plan.png")


def test_валиден_отговор_се_превръща_в_план(image, tmp_path, monkeypatch):
    monkeypatch.setenv("ARCHISTUDIO_CACHE", str(tmp_path / "cache"))
    provider = FakeProvider(json.dumps(MINIMAL_PLAN), use_cache=False)
    plan = provider.read_plan([image])
    assert isinstance(plan, RawPlan)
    assert plan.walls[0].id == "W1"
    assert plan.walls[0].start_px.as_tuple() == (0.0, 0.0)
    # 100 в нормализираното поле при ширина 820 px → 82 px
    assert plan.walls[0].end_px.as_tuple() == pytest.approx((82.0, 0.0))


def test_кешът_спестява_втора_заявка(image, tmp_path):
    provider = FakeProvider(json.dumps(MINIMAL_PLAN))
    provider.cache = Cache(tmp_path / "cache")

    provider.read_plan([image])
    provider.read_plan([image])
    assert provider.calls == 1, "вторият прочит трябва да дойде от кеша"


def test_различно_изображение_не_удря_кеша(image, tmp_path):
    other = make_png(tmp_path / "друг.png", colour=(240, 240, 240))

    provider = FakeProvider(json.dumps(MINIMAL_PLAN))
    provider.cache = Cache(tmp_path / "cache")
    provider.read_plan([image])
    provider.read_plan([other])
    assert provider.calls == 2


def test_счупен_json_дава_ясна_грешка(image):
    provider = FakeProvider("{това не е json", use_cache=False)
    with pytest.raises(ProviderError, match="не е валиден JSON"):
        provider.read_plan([image])


def test_отговор_без_стени_се_отхвърля(image):
    """Отговор, който не пасва на схемата, е грешка на доставчика — с
    ясно съобщение, не суров traceback от pydantic."""
    provider = FakeProvider(json.dumps({"walls": "не е списък"}), use_cache=False)
    with pytest.raises(ProviderError, match="не отговаря на схемата") as грешка:
        provider.read_plan([image])
    assert грешка.value.kind == "response"


def test_без_изображение_не_се_вика_моделът():
    provider = FakeProvider("{}", use_cache=False)
    with pytest.raises(ProviderError, match="няма подадено изображение"):
        provider.read_plan([])
    assert provider.calls == 0


def test_ограничителят_на_скоростта_забавя():
    limiter = RateLimiter(per_minute=600)  # 0.1 s между заявките
    start = time.monotonic()
    limiter.wait()
    limiter.wait()
    assert time.monotonic() - start >= 0.09


def test_повреден_кеш_файл_се_подминава(tmp_path):
    cache = Cache(tmp_path)
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "abc.json").write_text("{счупено", encoding="utf-8")
    assert cache.get("abc") is None


def test_env_файлът_не_изтрива_вече_зададени_променливи(tmp_path, monkeypatch):
    from providers.base import load_dotenv

    env = tmp_path / ".env"
    env.write_text('GEMINI_API_KEY="от_файла"\n# коментар\nARCHISTUDIO_MODEL=модел\n', encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", "от_средата")
    monkeypatch.delenv("ARCHISTUDIO_MODEL", raising=False)

    load_dotenv(env)
    assert os.environ["GEMINI_API_KEY"] == "от_средата"
    assert os.environ["ARCHISTUDIO_MODEL"] == "модел"


def test_нормализираните_координати_стават_истински_пиксели():
    """Ключова корекция: полето 0–1000 е квадратно, а картинките — не."""
    from providers.base import denormalize
    from core.rawplan import Px, RawPlan, RawWall

    plan = RawPlan(walls=[RawWall(id="W1", start_px=Px(x=0, y=0), end_px=Px(x=1000, y=1000))])
    fixed = denormalize(plan, (820, 780))
    assert fixed.walls[0].end_px.as_tuple() == (820.0, 780.0)
    assert fixed.walls[0].start_px.as_tuple() == (0.0, 0.0)


def test_подсказката_се_добавя_към_промпта():
    assert "мазе" in build_prompt("планът е на мазе")
    assert build_prompt("  ") == build_prompt("")


def test_непознат_доставчик_дава_ясна_грешка():
    with pytest.raises(ProviderError, match="непознат доставчик"):
        get_provider("несъществуващ")


def test_липсващият_ключ_обяснява_какво_да_се_направи(monkeypatch):
    from providers.google import api_key

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="aistudio.google.com"):
        api_key()


# --- възпроизводимост и устойчивост -------------------------------------------

def test_от_кеша_излиза_същият_план(image, tmp_path):
    """Вторият прочит идва от кеша — и трябва да е СЪЩИЯТ план.

    Кешът пазеше нормализираните координати (0–1000), а към пиксели се
    превръщаше само прясно полученият отговор. Същият чертеж даваше
    различен мащаб при второ пускане."""
    provider = FakeProvider(json.dumps(MINIMAL_PLAN))
    provider.cache = Cache(tmp_path / "cache")
    пръв = provider.read_plan([image])
    втори = provider.read_plan([image])
    assert provider.calls == 1
    assert втори.model_dump() == пръв.model_dump()


def test_видът_на_изображението_се_познава_по_съдържанието(tmp_path):
    from PIL import Image

    from providers.base import mime_of

    png = make_png(tmp_path / "a.png").read_bytes()
    Image.new("RGB", (10, 10)).save(tmp_path / "b.jpg")
    Image.new("RGB", (10, 10)).save(tmp_path / "c.webp")
    assert mime_of(png) == "image/png"
    assert mime_of((tmp_path / "b.jpg").read_bytes()) == "image/jpeg"
    assert mime_of((tmp_path / "c.webp").read_bytes()) == "image/webp"
    with pytest.raises(ProviderError, match="PNG, JPEG или WebP"):
        mime_of(b"%PDF-1.7 ...")


def test_непознат_формат_спира_преди_заявката(tmp_path):
    pdf = tmp_path / "план.pdf"
    pdf.write_bytes(b"%PDF-1.7 ...")
    provider = FakeProvider(json.dumps(MINIMAL_PLAN), use_cache=False)
    with pytest.raises(ProviderError):
        provider.read_plan([pdf])
    assert provider.calls == 0


class FlakyProvider(FakeProvider):
    """Първите `fails` заявки отказват с дадения вид грешка."""

    def __init__(self, response, fails, kind, **kwargs):
        super().__init__(response, **kwargs)
        self.fails, self.kind = fails, kind

    def _call(self, images, prompt):
        self.calls += 1
        if self.calls <= self.fails:
            raise ProviderError("временно", kind=self.kind)
        return self.response


def test_временната_грешка_се_опитва_наново(image):
    provider = FlakyProvider(json.dumps(MINIMAL_PLAN), fails=2, kind="temporary", use_cache=False,
                             per_minute=60000)
    provider.retry_delays = (0.0, 0.0)
    plan = provider.read_plan([image])
    assert provider.calls == 3 and plan.walls


def test_временната_грешка_не_се_опитва_безкрай(image):
    provider = FlakyProvider(json.dumps(MINIMAL_PLAN), fails=9, kind="temporary", use_cache=False,
                             per_minute=60000)
    provider.retry_delays = (0.0, 0.0)
    with pytest.raises(ProviderError):
        provider.read_plan([image])
    assert provider.calls == 3


def test_свършеният_кредит_не_се_опитва_наново(image):
    """402 няма да мине от само себе си — повторната заявка е загуба."""
    provider = FlakyProvider(json.dumps(MINIMAL_PLAN), fails=1, kind="quota", use_cache=False)
    provider.retry_delays = (0.0, 0.0)
    with pytest.raises(ProviderError) as грешка:
        provider.read_plan([image])
    assert provider.calls == 1
    assert грешка.value.kind == "quota"


class _ГрешкаОтGoogle(Exception):
    """Същите полета като google.genai.errors.APIError, без мрежа."""

    def __init__(self, code, status, message):
        super().__init__(f"{code} {status}. {message}")
        self.code, self.status, self.message = code, status, message


@pytest.mark.parametrize("код, статус, съобщение, вид", [
    (402, "RESOURCE_EXHAUSTED", "Your prepayment credits are depleted.", "quota"),
    (429, "RESOURCE_EXHAUSTED", "Quota exceeded for requests per minute.", "temporary"),
    (400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.", "auth"),
    (403, "PERMISSION_DENIED", "Permission denied.", "auth"),
    (404, "NOT_FOUND", "models/gemini-x is not found.", "model"),
    (503, "UNAVAILABLE", "The model is overloaded.", "temporary"),
    (400, "INVALID_ARGUMENT", "Unsupported MIME type.", "other"),
])
def test_грешките_на_gemini_се_разпознават(код, статус, съобщение, вид):
    from providers.google import classify

    грешка = classify(_ГрешкаОтGoogle(код, статус, съобщение))
    assert isinstance(грешка, ProviderError)
    assert грешка.kind == вид


def test_без_връзка_е_временна_грешка():
    from providers.google import classify

    assert classify(ConnectionError("мрежата я няма")).kind == "temporary"
    assert classify(TimeoutError()).kind == "temporary"


def test_съобщението_не_издава_ключа(monkeypatch):
    from providers.google import classify

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaТАЙНА123")
    грешка = classify(_ГрешкаОтGoogle(400, "INVALID_ARGUMENT", "API key AIzaТАЙНА123 not valid"))
    assert "AIzaТАЙНА123" not in str(грешка)


def test_доставчиците_се_изброяват_от_едно_място():
    from providers.base import PROVIDERS

    assert {"google", "openai"} <= set(PROVIDERS)


def test_openai_казва_ясно_че_не_е_готов(image):
    from providers.openai import OpenAIProvider

    provider = OpenAIProvider(use_cache=False)
    with pytest.raises(ProviderError, match="не е реализиран") as грешка:
        provider.read_plan([image])
    assert грешка.value.kind == "config"
    with pytest.raises(ProviderError):
        provider.check()



def test_заявката_има_краен_срок(monkeypatch):
    """Увиснала връзка не бива да чака вечно — клиентът получава срок."""
    from google import genai

    import providers.google as g

    получено = {}

    class Клиент:
        def __init__(self, **kwargs):
            получено.update(kwargs)

    monkeypatch.setenv("GEMINI_API_KEY", "ключ-за-теста")
    monkeypatch.setattr(genai, "Client", Клиент)
    g.GoogleProvider(use_cache=False)._client()
    assert получено["http_options"].timeout == int(g.TIMEOUT_S * 1000)
    assert 10 <= g.TIMEOUT_S <= 300


def test_изтеклият_срок_е_временна_грешка():
    import httpx

    from providers.google import classify

    assert classify(httpx.ReadTimeout("изтече")).kind == "temporary"
