"""Уеб приложението (`server.py`) отвън — през истински HTTP, без интернет.

Gemini се подменя с доставчик, който връща записан отговор за демо
чертежа (`fixtures/demo-gemini-reply.json` — истинският отговор на Gemini,
в нормализираното поле 0–1000). Така качването минава целия път:
чертеж → план → 3D модел в три стила → оглед.
"""
import http.client
import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest

import server
from providers.base import PlanVisionProvider, ProviderError

FIXTURES = Path(__file__).parent / "fixtures"
ОТГОВОР = (FIXTURES / "demo-gemini-reply.json").read_text(encoding="utf-8")


class ЗаписанGemini(PlanVisionProvider):
    name = "записан"
    default_model = "demo"

    def __init__(self, грешка: ProviderError | None = None, **kwargs):
        super().__init__(use_cache=False, per_minute=6000, **kwargs)
        self.грешка = грешка

    def _call(self, images, prompt):
        if self.грешка:
            raise self.грешка
        return ОТГОВОР


ВЛЯЗЪЛ: dict[str, str] = {}      # бисквитката на пробния профил — качването иска профил


@pytest.fixture(scope="module")
def сървър(tmp_path_factory):
    """Сървър на свободен порт, с демото и обработките във временна папка."""
    from core import auth

    папка = tmp_path_factory.mktemp("web")
    стари = server.DEMO_DIR, server.PLANS_DIR, auth.DB_PATH
    auth.DB_PATH = папка / "accounts.sqlite"
    _, знак = auth.register("proba@primer.bg", "parola-za-proba")
    ВЛЯЗЪЛ["Cookie"] = f"{auth.COOKIE}={знак}"
    auth.set_plan(auth.user_id_for(знак), "max")             # лимитът стига за всички тестове
    server.DEMO_DIR, server.PLANS_DIR = папка / "demo", папка / "plans"
    стари_опити = server.ОПИТИ_GEMINI, server.ОПИТИ_ПЛАТЕН
    server.ОПИТИ_GEMINI = server.ОПИТИ_ПЛАТЕН = [(None, 0)]   # без паузите за претоварен Gemini
    server.осигури_демото()
    данни = server.Данни(брой_тестове=False)
    опашка = server.Опашка()
    httpd = server.http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), server.направи_обработчик(данни, опашка))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()
    server.DEMO_DIR, server.PLANS_DIR, auth.DB_PATH = стари
    server.ОПИТИ_GEMINI, server.ОПИТИ_ПЛАТЕН = стари_опити


def на_български(headers: dict | None) -> dict:
    """Тестовете проверяват българския текст: сайтът е на английски по
    подразбиране, затова заявките идат с бисквитка lang=bg (ако нямат своя)."""
    headers = dict(headers or {})
    бисквитка = headers.get("Cookie", "")
    if "lang=" not in бисквитка:
        headers["Cookie"] = (бисквитка + "; " if бисквитка else "") + "lang=bg"
    return headers


def заявка(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    conn.request(method, path, body=body, headers=на_български(headers))
    отговор = conn.getresponse()
    тяло = отговор.read()
    conn.close()
    return отговор.status, dict(отговор.getheaders()), тяло


def png(size=(820, 780)) -> bytes:
    import io

    from PIL import Image

    буфер = io.BytesIO()
    Image.new("RGB", size, "white").save(буфер, "PNG")
    return буфер.getvalue()


def потвърди(port, ид, body=b"{}"):
    """Като човека в таблото: „Потвърди и строй 3D“ — с бисквитката на собственика."""
    from core import auth

    собственик = server.Работа.прочети(ид).собственик
    бисквитка = {"Cookie": f"{auth.COOKIE}={auth.new_session(собственик)}", "Content-Type": "application/json"}
    return заявка(port, "POST", f"/api/my/plans/{ид}/confirm", body=body, headers=бисквитка)


def изчакай(port, ид, срок=120, потвърждава=True):
    """До края на обработката. Планът спира на „преглед“ (проверката от човека) —
    тук се потвърждава непроменен, освен ако потвърждава=False."""
    край = time.monotonic() + срок
    while time.monotonic() < край:
        _, _, тяло = заявка(port, "GET", f"/api/plans/{ид}")
        работа = json.loads(тяло)
        if работа["stage"] == "преглед":
            if not потвърждава:
                return работа
            код, _, отговор = потвърди(port, ид)
            assert код == 202, отговор
            continue
        if работа["done"]:
            return работа
        time.sleep(0.3)
    raise AssertionError("обработката не приключи навреме")


# --- страници и данни ---------------------------------------------------------

@pytest.mark.parametrize("path, title", [
    ("/", "Dometria — от чертеж до обзаведен 3D апартамент"),
    ("/catalog", "Каталог на мебели и осветление с цени — Dometria"),
    ("/upload", "Започни с план — Dometria"),
    ("/login", "Вход — Dometria"),
    ("/privacy", "Политика за поверителност — Dometria"),
    ("/terms", "Общи условия — Dometria"),
    ("/tochnost", "Точност — Dometria"),
])
def test_страниците_се_отварят(сървър, path, title):
    status, headers, тяло = заявка(сървър, "GET", path, headers=dict(ВЛЯЗЪЛ) if path == "/upload" else None)
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert f"<title>{title}</title>" in тяло.decode("utf-8")


def test_общите_условия_са_свързани():
    """Creem иска публични общи условия, свързани от сайта, и имейл за поддръжка."""
    уеб = Path(server.__file__).parent / "web"
    for страница in ("index.html", "login.html", "checkout.html", "upload.html", "privacy.html"):
        assert "/terms" in (уеб / страница).read_text(encoding="utf-8"), страница
    условия = (уеб / "terms.html").read_text(encoding="utf-8")
    assert "https://www.creem.io/buyer-terms" in условия and "mailto:" in условия
    assert "mailto:" in (уеб / "index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("path, target", [
    ("/viewer", "/demo/viewer.html"),
    ("/materials", "/demo/viewer.html?tab=materials"),
    ("/lighting", "/demo/viewer.html?time=night&tab=light"),
])
def test_кратките_адреси_водят_към_огледа(сървър, path, target):
    status, headers, _ = заявка(сървър, "GET", path)
    assert status == 301 and headers["Location"] == target       # завинаги — и за търсачките


def test_данните_са_от_каталога_и_модела(сървър):
    from core.catalogue import load

    _, _, тяло = заявка(сървър, "GET", "/api/site")
    данни = json.loads(тяло)
    каталог = load()
    потвърдени = [i for i in каталог.items if i.confirmed and i.built]
    assert данни["stats"]["products"] == len(потвърдени)
    assert данни["stats"]["categories"] == len({i.category for i in потвърдени})
    assert set(данни["stats"]["shops"]) == {i.product.shop for i in потвърдени}
    assert {s["id"] for s in данни["styles"]} == {"modern", "nordic", "classic"}
    # цената на всеки вид е точно от каталога
    for ред in данни["prices"]["furniture"]:
        цени = [i.product.price for i in потвърдени if i.category == ред["category"]]
        assert (ред["min"], ред["max"], ред["count"]) == (min(цени), max(цени), len(цени))
    assert данни["prices"]["floors"] and all(f["price_per_m2"] > 0 for f in данни["prices"]["floors"])


def test_сайтът_не_показва_суми_на_демото(сървър):
    """Демо апартаментът е пример, не оферта: нито общата цена на стил, нито
    сумите за площта му стигат до сайта."""
    _, _, тяло = заявка(сървър, "GET", "/api/site")
    данни = json.loads(тяло)
    assert all(set(стил) == {"id", "name"} for стил in данни["styles"])
    текст = json.dumps(данни)
    for ключ in ("total_eur", "total_bgn", "area_m2", "apartment"):
        assert ключ not in текст, ключ
    _, _, страница = заявка(сървър, "GET", "/")
    assert "Обща цена" not in страница.decode("utf-8")
    assert "Колко струва демо" not in страница.decode("utf-8")


def test_героят_е_планът_и_истинският_модел(сървър):
    """Началото е историята от самия модел — живият оглед (обиколка) или
    кадрите от него, с едно главно заглавие; не рисувана картинка."""
    import re

    _, _, тяло = заявка(сървър, "GET", "/")
    страница = тяло.decode("utf-8")
    assert страница.count("<h1") == 1 and 'id="nachalo"' in страница
    assert 'class="tour"' in страница and 'class="tour-frames"' in страница
    assert "<iframe" not in страница.split('class="tour"', 1)[1].split("</section>", 1)[0]   # леко: без жив оглед
    assert страница.count('class="tour-beat"') == 4
    assert "hero-apartment" not in страница and "hero-thumb" not in страница
    # огледът има обиколката, която страницата иска
    _, _, оглед = заявка(сървър, "GET", "/demo/viewer.html")
    assert b"tour=1" in оглед or b"'tour') === '1'" in оглед
    # всяка картинка на страницата я има
    for път in re.findall(r'(?:src|href)="(/assets/[^"]+\.(?:svg|webp|png))"', страница):
        if "{" in път:                    # шаблон за поредица — проверява се отделно
            continue
        status, _, _ = заявка(сървър, "GET", път)
        assert status == 200, път


def test_поредицата_на_началния_екран_е_цяла(сървър):
    """Началото превърта кадрите, заснети от огледа: всеки го има, точките
    на стаите са до тях, а скриптът е при нас — без чужд сървър."""
    import re

    _, _, тяло = заявка(сървър, "GET", "/")
    страница = тяло.decode("utf-8")
    брой = int(re.search(r'data-frames="(\d+)"', страница).group(1))
    шаблон = re.search(r'data-src="(/assets/renders/tour/[^"]+)"', страница).group(1)
    точки = re.search(r'data-pins="([^"]+)"', страница).group(1)
    status, _, данни = заявка(сървър, "GET", точки)
    assert status == 200 and {"name", "x", "y"} <= set(json.loads(данни)[0])
    assert re.search(r'data-version="\w+"', страница)       # нова поредица не идва от кеша
    assert брой >= 60
    for i in (1, брой // 2, брой):
        status, _, данни = заявка(сървър, "GET", шаблон.replace("{n}", f"{i:04d}"))
        assert status == 200 and данни[:4] == b"RIFF", i
    status, _, _ = заявка(сървър, "GET", шаблон.replace("{n}", f"{брой + 1:04d}"))
    assert status == 404                  # точно толкова, колкото казва страницата
    assert заявка(сървър, "GET", "/assets/tour.js")[0] == 200
    секция = re.search(r'<section class="tour".*?</section>', страница, re.S).group(0)
    assert "https://" not in секция


def test_каталогът_е_пълен(сървър):
    _, _, тяло = заявка(сървър, "GET", "/api/catalogue")
    продукти = json.loads(тяло)["products"]
    assert продукти and all(p["price"] and p["url"].startswith("https://") for p in продукти)


def test_огледът_е_от_изходния_код(сървър):
    """Огледът под /demo/ е от viewer/, не старото копие до модела — само
    картата на модулите носи печата на скриптовете."""
    _, _, тяло = заявка(сървър, "GET", "/demo/viewer.html")
    from core import seo

    очаквано = server.с_печат((server.VIEWER / "viewer.html").read_bytes(), server.печат_на_огледа())
    assert тяло == seo.с_глава(очаквано, "/demo/viewer.html", "bg", _основа(сървър))
    status, _, _ = заявка(сървър, "GET", "/demo/model.json")
    assert status == 200


def test_етаг_спестява_повторното_теглене(сървър):
    _, headers, _ = заявка(сървър, "GET", "/assets/site.css")
    status, _, тяло = заявка(сървър, "GET", "/assets/site.css",
                             headers={"If-None-Match": headers["ETag"]})
    assert status == 304 and тяло == b""


# --- сигурност ----------------------------------------------------------------

@pytest.mark.parametrize("path", [
    "/assets/../../server.py", "/assets/..%2f..%2fserver.py", "/demo/../../.env",
    "/.env", "/plans/../../.env", "/plans/zzz/viewer.html", "/data/catalogue.json",
])
def test_извън_папките_нищо_не_се_дава(сървър, path):
    status, _, тяло = заявка(сървър, "GET", path)
    assert status == 404
    assert b"GEMINI" not in тяло


def test_вътрешните_инструменти_не_се_виждат_отвън(tmp_path):
    """С --dev кадрите са за домашната мрежа; през публичния адрес (Apache
    отпред слага X-Forwarded-For) ги няма. Вносът на продукти е в студиото
    (studio.<домейна>, с вход) — старата страница го няма никъде."""
    httpd = server.http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка(), dev=True))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        port = httpd.server_port
        assert заявка(port, "GET", "/add-product")[0] == 404
        assert заявка(port, "GET", "/api/ingest")[0] == 404
        отвън = {"X-Forwarded-For": "203.0.113.5", "X-Forwarded-Proto": "https"}
        assert заявка(port, "GET", "/api/ingest/overview", headers=отвън)[0] == 404
        assert заявка(port, "POST", "/api/dev/render?name=x", body=b"RIFF0000WEBP", headers=отвън)[0] == 404
    finally:
        httpd.shutdown()


def test_кадрите_се_приемат_само_с_dev(сървър):
    status, _, _ = заявка(сървър, "POST", "/api/dev/render?name=x", body=b"RIFF0000WEBP")
    assert status == 404


def test_сървърът_слуша_само_на_този_компютър():
    """По подразбиране — само 127.0.0.1; домашната мрежа е изричен избор
    (`--host 0.0.0.0` на домашния сървър)."""
    import inspect

    assert inspect.signature(server.пусни).parameters["host"].default == "127.0.0.1"
    assert "(host, кандидат)" in inspect.getsource(server.пусни)
    parser_default = server.main.__code__.co_consts
    assert any(c == "127.0.0.1" for c in parser_default)


# --- качване -------------------------------------------------------------------

def test_качването_иска_профил(сървър):
    status, headers, _ = заявка(сървър, "GET", "/upload")
    assert status == 302 and headers["Location"] == "/login?next=/upload"
    status, _, тяло = заявка(сървър, "POST", "/api/plans", body=png(), headers={"Content-Type": "image/png"})
    assert status == 401 and "влезте" in json.loads(тяло)["error"]
    # демото и каталогът са отворени
    for path in ("/", "/catalog", "/api/site"):
        assert заявка(сървър, "GET", path)[0] == 200


def test_влязъл_не_вижда_входа_отново(сървър):
    status, headers, _ = заявка(сървър, "GET", "/login?next=/catalog", headers=ВЛЯЗЪЛ)
    assert status == 302 and headers["Location"] == "/catalog"
    status, headers, _ = заявка(сървър, "GET", "/login?next=//zlo.example", headers=ВЛЯЗЪЛ)
    assert headers["Location"] == "/upload"


def test_не_изображение_се_отказва(сървър):
    status, _, тяло = заявка(сървър, "POST", "/api/plans?name=x", body=b"%PDF-1.7 ...",
                             headers={"Content-Type": "application/pdf", **ВЛЯЗЪЛ})
    assert status == 415
    assert "PNG, JPEG или WebP" in json.loads(тяло)["error"]


def test_празно_тяло_се_отказва(сървър):
    status, _, _ = заявка(сървър, "POST", "/api/plans", body=b"",
                          headers={"Content-Length": "0", **ВЛЯЗЪЛ})
    assert status == 400


def test_лоша_площ_се_отказва(сървър):
    status, _, тяло = заявка(сървър, "POST", "/api/plans?area=3", body=png(), headers=ВЛЯЗЪЛ)
    assert status == 400 and "площта" in json.loads(тяло)["error"]


def test_бюджетът_стига_до_строежа(сървър, monkeypatch):
    """Сумата от стъпката „Бюджет“ стига до обзавеждането; огледът получава и
    вариантите за сравнение, а избраният е и в самия стил."""
    import providers.base
    from core import auth

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini())
    _, знак = auth.register("budzhet@primer.bg", "parola-za-proba")
    аз = {"Cookie": f"{auth.COOKIE}={знак}", "Content-Type": "image/png"}
    status, _, тяло = заявка(сървър, "POST", "/api/plans?budget=50&style=modern", body=png(), headers=аз)
    assert status == 400 and "бюджетът" in json.loads(тяло)["error"]
    status, _, тяло = заявка(сървър, "POST", "/api/plans?budget=4000&style=modern", body=png(), headers=аз)
    assert status == 202
    работа = изчакай(сървър, json.loads(тяло)["id"])
    assert работа["stage"] == "готово", работа
    assert работа["input"]["budget_eur"] == 4000
    модел = json.loads((server.PLANS_DIR / работа["id"] / "model.json").read_text(encoding="utf-8"))
    стил = модел["styles"]["modern"]
    assert стил["budget"]["amount"] == 4000
    избран = next(в for в in стил["budgets"] if в["chosen"])
    assert избран["amount"] == 4000 and len(избран["items"]) == len(стил["items"])
    assert избран["fits"] == (стил["total"]["total_eur"] <= 4000)
    assert all(0 <= i < len(стил["budget_items"]) for в in стил["budgets"] for i in в["items"])


def test_чертеж_става_3d_апартамент(сървър, monkeypatch):
    import providers.base

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini())
    status, _, тяло = заявка(сървър, "POST", "/api/plans?name=" + quote("Демо"), body=png(),
                             headers={"Content-Type": "image/png", **ВЛЯЗЪЛ})
    assert status == 202
    работа = изчакай(сървър, json.loads(тяло)["id"])
    assert работа["stage"] == "готово", работа
    резултат = работа["result"]
    assert sorted(r["name"] for r in резултат["rooms"]) == ["Антре", "Дневна", "Кухня", "Санузел"]
    assert abs(резултат["area_m2"] - 44.34) < 1.0
    assert {s["id"] for s in резултат["styles"]} == {"modern", "nordic", "classic"}
    status, _, _ = заявка(сървър, "GET", резултат["viewer"])
    assert status == 200
    status, _, модел = заявка(сървър, "GET", резултат["viewer"].replace("viewer.html", "model.json"))
    assert status == 200 and json.loads(модел)["name"] == "Демо"


def test_без_кредит_в_gemini_се_казва_какво_да_се_направи(сървър, monkeypatch):
    import providers.base

    грешка = ProviderError("Gemini: 402 RESOURCE_EXHAUSTED. Your prepayment credits are depleted.",
                           kind="quota")
    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini(грешка))
    _, _, тяло = заявка(сървър, "POST", "/api/plans", body=png(),
                        headers={"Content-Type": "image/png", **ВЛЯЗЪЛ})
    работа = изчакай(сървър, json.loads(тяло)["id"])
    assert работа["stage"] == "грешка"
    assert работа["error_kind"] == "quota"
    assert работа["failed_at"] == "разчитане"
    assert "AI Studio" in работа["advice"]


def test_обработката_оцелява_рестарт(сървър, monkeypatch):
    """Състоянието е на диска: след рестарт номерът пак отговаря."""
    import providers.base

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini(
        ProviderError("няма мрежа", kind="temporary")))
    _, _, тяло = заявка(сървър, "POST", "/api/plans", body=png(),
                        headers={"Content-Type": "image/png", **ВЛЯЗЪЛ})
    ид = json.loads(тяло)["id"]
    изчакай(сървър, ид)
    прочетена = server.Работа.прочети(ид)
    assert прочетена is not None and прочетена.етап == "грешка"


def test_непознат_номер(сървър):
    status, _, _ = заявка(сървър, "GET", "/api/plans/000000000000")
    assert status == 404


def test_таблото_показва_само_моите_планове(сървър, monkeypatch):
    import providers.base
    from core import auth

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini(
        ProviderError("няма мрежа", kind="temporary")))
    _, _, тяло = заявка(сървър, "POST", "/api/plans?name=" + quote("Моят"), body=png(),
                        headers={"Content-Type": "image/png", **ВЛЯЗЪЛ})
    ид = json.loads(тяло)["id"]
    изчакай(сървър, ид)
    _, знак = auth.register("drug@primer.bg", "parola-za-proba")
    друг = {"Cookie": f"{auth.COOKIE}={знак}"}

    assert заявка(сървър, "GET", "/api/my/plans")[0] == 401
    моите = json.loads(заявка(сървър, "GET", "/api/my/plans", headers=ВЛЯЗЪЛ)[2])["plans"]
    assert ид in [p["id"] for p in моите] and "собственик" not in json.dumps(моите, ensure_ascii=False)
    assert json.loads(заявка(сървър, "GET", "/api/my/plans", headers=друг)[2])["plans"] == []

    изтрий = f"/api/my/plans/{ид}/delete"
    json_ = {"Content-Type": "application/json"}
    assert заявка(сървър, "POST", изтрий, body=b"{}", headers={**json_, **друг})[0] == 404     # чуждият не може
    assert заявка(сървър, "POST", изтрий, body=b"{}", headers={**json_, **ВЛЯЗЪЛ})[0] == 200
    assert заявка(сървър, "GET", f"/api/plans/{ид}")[0] == 404
    assert not (server.PLANS_DIR / ид).exists()


def test_претоварен_gemini_минава_на_резервния_модел_и_може_наново(сървър, monkeypatch):
    import providers.base

    модели = []

    def доставчик(*a, model=None, **k):
        модели.append(model)
        if model is None:                               # основният модел е претоварен
            return ЗаписанGemini(ProviderError("Gemini: 503 UNAVAILABLE", kind="temporary"))
        return ЗаписанGemini()

    monkeypatch.setattr(providers.base, "get_provider", доставчик)
    monkeypatch.setattr(server, "ОПИТИ_ПЛАТЕН", [(None, 0), ("резервен", 0)])    # пробният профил е на платен план
    _, _, тяло = заявка(сървър, "POST", "/api/plans?name=x", body=png(),
                        headers={"Content-Type": "image/png", **ВЛЯЗЪЛ})
    работа = изчакай(сървър, json.loads(тяло)["id"])
    assert работа["stage"] == "готово" and модели == [None, "резервен"]

    # и двата претоварени → грешка; после „Опитай пак" със същия чертеж
    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini(
        ProviderError("Gemini: 503 UNAVAILABLE", kind="temporary")))
    _, _, тяло = заявка(сървър, "POST", "/api/plans?name=y", body=png(),
                        headers={"Content-Type": "image/png", **ВЛЯЗЪЛ})
    ид = json.loads(тяло)["id"]
    assert изчакай(сървър, ид)["stage"] == "грешка"
    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini())
    json_ = {"Content-Type": "application/json"}
    status, _, _ = заявка(сървър, "POST", f"/api/my/plans/{ид}/retry", body=b"{}", headers={**json_, **ВЛЯЗЪЛ})
    assert status == 202
    assert изчакай(сървър, ид)["stage"] == "готово"
    assert заявка(сървър, "POST", f"/api/my/plans/{ид}/retry", body=b"{}", headers={**json_, **ВЛЯЗЪЛ})[0] == 409


def test_спрян_модел_се_прескача(сървър, monkeypatch):
    """404 „модел вече не е достъпен" — минава на следващия, не се отказва."""
    import providers.base

    модели = []

    def доставчик(*a, model=None, **k):
        модели.append(model)
        if model == "спрян":
            return ЗаписанGemini(ProviderError("Gemini: 404 NOT_FOUND", kind="model"))
        if model is None:
            return ЗаписанGemini(ProviderError("Gemini: 503 UNAVAILABLE", kind="temporary"))
        return ЗаписанGemini()

    monkeypatch.setattr(providers.base, "get_provider", доставчик)
    monkeypatch.setattr(server, "ОПИТИ_ПЛАТЕН", [(None, 0), ("спрян", 0), ("жив", 0), ("спрян", 0)])
    _, _, тяло = заявка(сървър, "POST", "/api/plans?name=z", body=png(),
                        headers={"Content-Type": "image/png", **ВЛЯЗЪЛ})
    assert изчакай(сървър, json.loads(тяло)["id"])["stage"] == "готово"
    assert модели == [None, "спрян", "жив"]


def test_обработката_се_спира(сървър, monkeypatch):
    """„Спри" — веднага „спряно" в таблото; Gemini-отговорът след това не се ползва."""
    import threading as th

    import providers.base

    пусни = th.Event()

    class Бавен(ЗаписанGemini):
        def _call(self, images, prompt):
            пусни.wait(10)
            return super()._call(images, prompt)

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: Бавен())
    _, _, тяло = заявка(сървър, "POST", "/api/plans?name=bavno&ceiling=2800", body=png(),
                        headers={"Content-Type": "image/png", **ВЛЯЗЪЛ})
    ид = json.loads(тяло)["id"]
    for _ in range(50):
        if json.loads(заявка(сървър, "GET", f"/api/plans/{ид}")[2])["stage"] == "разчитане":
            break
        time.sleep(0.1)
    json_ = {"Content-Type": "application/json"}
    status, _, тяло = заявка(сървър, "POST", f"/api/my/plans/{ид}/cancel", body=b"{}", headers={**json_, **ВЛЯЗЪЛ})
    assert status == 200 and json.loads(тяло)["stage"] == "спряно" and json.loads(тяло)["done"]
    пусни.set()
    time.sleep(1.0)
    работа = json.loads(заявка(сървър, "GET", f"/api/plans/{ид}")[2])
    assert работа["stage"] == "спряно" and работа["result"] is None
    assert заявка(сървър, "POST", f"/api/my/plans/{ид}/cancel", body=b"{}", headers={**json_, **ВЛЯЗЪЛ})[0] == 409
    # спряната може наново
    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini())
    assert заявка(сървър, "POST", f"/api/my/plans/{ид}/retry", body=b"{}", headers={**json_, **ВЛЯЗЪЛ})[0] == 202
    assert изчакай(сървър, ид)["stage"] == "готово"


def test_лош_таван_се_отказва(сървър):
    status, _, тяло = заявка(сървър, "POST", "/api/plans?ceiling=900", body=png(), headers={"Content-Type": "image/png", **ВЛЯЗЪЛ})
    assert status == 400 and "тавана" in json.loads(тяло)["error"]


def test_безплатният_план_има_месечен_лимит(сървър, monkeypatch):
    import providers.base
    from core import auth

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini(
        ProviderError("няма мрежа", kind="temporary")))
    _, знак = auth.register("limit@primer.bg", "parola-za-proba")
    аз = {"Cookie": f"{auth.COOKIE}={знак}"}
    лимит = auth.usage(auth.user_id_for(знак))["limit"]
    ids = []
    for _ in range(лимит):
        status, _, тяло = заявка(сървър, "POST", "/api/plans", body=png(), headers={"Content-Type": "image/png", **аз})
        assert status == 202
        ids.append(json.loads(тяло)["id"])
    status, _, тяло = заявка(сървър, "POST", "/api/plans", body=png(), headers={"Content-Type": "image/png", **аз})
    assert status == 402 and "/#ceni" in json.loads(тяло)["error"]
    # „Пусни наново" след грешка не се брои
    assert изчакай(сървър, ids[0])["stage"] == "грешка"
    json_ = {"Content-Type": "application/json"}
    assert заявка(сървър, "POST", f"/api/my/plans/{ids[0]}/retry", body=b"{}", headers={**json_, **аз})[0] == 202
    assert auth.usage(auth.user_id_for(знак))["used"] == лимит
    for ид in ids:
        изчакай(сървър, ид)


def test_плановете_са_публични(сървър):
    status, _, тяло = заявка(сървър, "GET", "/api/pricing")
    цени = json.loads(тяло)
    assert status == 200 and [p["id"] for p in цени["plans"]] == ["free", "pro", "max"]
    assert all(p["limit"] > 0 and p["features"] for p in цени["plans"])
    status, _, страница = заявка(сървър, "GET", "/")
    assert 'id="ceni"' in страница.decode() and "pr-cards" in страница.decode()


def test_безплатният_план_строи_един_стил_с_безплатния_ключ(сървър, monkeypatch):
    import providers.base
    from core import auth

    видени = []

    def доставчик(*a, **k):
        видени.append(k.get("api_key"))
        return ЗаписанGemini()

    monkeypatch.setattr(providers.base, "get_provider", доставчик)
    monkeypatch.setenv("GEMINI_API_KEY_PAID", "платен-ключ-за-проба")
    _, знак = auth.register("edin-stil@primer.bg", "parola-za-proba")
    аз = {"Cookie": f"{auth.COOKIE}={знак}"}
    assert заявка(сървър, "POST", "/api/plans?style=xyz", body=png(), headers={"Content-Type": "image/png", **аз})[0] == 400
    _, _, тяло = заявка(сървър, "POST", "/api/plans?style=nordic", body=png(), headers={"Content-Type": "image/png", **аз})
    работа = изчакай(сървър, json.loads(тяло)["id"])
    assert работа["stage"] == "готово", работа
    assert [s["id"] for s in работа["result"]["styles"]] == ["nordic"]
    assert видени == [None]                                   # безплатният — с ключа от .env
    # платеният план — и трите стила, с платения ключ
    auth.set_plan(auth.user_id_for(знак), "pro")
    _, _, тяло = заявка(сървър, "POST", "/api/plans?style=nordic", body=png(), headers={"Content-Type": "image/png", **аз})
    работа = изчакай(сървър, json.loads(тяло)["id"])
    assert {s["id"] for s in работа["result"]["styles"]} == {"modern", "nordic", "classic"}
    assert видени[-1] == "платен-ключ-за-проба"
    me = json.loads(заявка(сървър, "GET", "/api/auth/me", headers=аз)[2])["user"]
    assert me["plan"] == "pro" and me["used"] == 2


def test_платеният_план_мисли_medium(сървър, monkeypatch):
    """Платените планове — с мислене „medium“; безплатният — без."""
    import providers.base
    from core import auth

    видени = []

    def доставчик(*a, **k):
        видени.append(k.get("thinking"))
        return ЗаписанGemini()

    monkeypatch.setattr(providers.base, "get_provider", доставчик)
    _, знак = auth.register("mislene@primer.bg", "parola-za-proba")
    аз = {"Cookie": f"{auth.COOKIE}={знак}"}
    _, _, тяло = заявка(сървър, "POST", "/api/plans", body=png(), headers={"Content-Type": "image/png", **аз})
    изчакай(сървър, json.loads(тяло)["id"])
    auth.set_plan(auth.user_id_for(знак), "max")
    _, _, тяло = заявка(сървър, "POST", "/api/plans", body=png(), headers={"Content-Type": "image/png", **аз})
    изчакай(сървър, json.loads(тяло)["id"])
    assert видени == [None, "medium"]
    assert server.ПЛАТЕН_МОДЕЛ == "gemini-3.8-flash"



def test_настройките_на_профила(сървър, tmp_path, monkeypatch):
    """Име, предпочитания, снимка, използване, изход отвсякъде, изтриване."""
    import base64
    import io

    from PIL import Image

    from core import auth

    monkeypatch.setattr(auth, "AVATAR_DIR", tmp_path / "avatars")
    _, знак = auth.register("nastroiki@primer.bg", "parola-za-proba", "Ана")
    аз = {"Cookie": f"{auth.COOKIE}={знак}", "Content-Type": "application/json"}
    пост = lambda път, данни_, h=аз: заявка(сървър, "POST", път, json.dumps(данни_).encode(), h)

    код, _, тяло = пост("/api/auth/profile", {"name": "Ана Иванова", "prefs": {"style": "classic"}})
    assert код == 200 and json.loads(тяло)["user"]["prefs"]["style"] == "classic"
    assert пост("/api/auth/profile", {"prefs": {"style": "барок"}})[0] == 400
    assert пост("/api/auth/profile", {"name": "x"}, {"Content-Type": "application/json"})[0] == 401

    буфер = io.BytesIO()
    Image.new("RGB", (500, 300), "teal").save(буфер, "PNG")
    код, _, тяло = пост("/api/auth/avatar", {"image": "data:image/png;base64," + base64.b64encode(буфер.getvalue()).decode()})
    адрес = json.loads(тяло)["user"]["avatar"]
    assert код == 200 and адрес
    код, заглавки, снимка = заявка(сървър, "GET", адрес, headers=аз)
    assert код == 200 and заглавки["Content-Type"] == "image/webp" and снимка[:4] == b"RIFF"
    assert заявка(сървър, "GET", адрес, headers=ВЛЯЗЪЛ)[0] == 404             # чужда — не се вижда
    assert пост("/api/auth/avatar", {"image": "data:image/png;base64,bm90IGFuIGltYWdl"})[0] == 400
    assert json.loads(пост("/api/auth/avatar", {"remove": True})[2])["user"]["avatar"] is None

    me = json.loads(заявка(сървър, "GET", "/api/auth/me", headers=аз)[2])["user"]
    assert me["name"] == "Ана Иванова" and me["resets"] > time.time()
    използване = json.loads(заявка(сървър, "GET", "/api/auth/usage", headers=аз)[2])
    assert използване["plan"] == "free" and използване["history"] == [] and използване["subscription"] is None

    # изход отвсякъде — и тази сесия, и друга
    друг = {"Cookie": f"{auth.COOKIE}={auth.new_session(auth.user_id_for(знак))}", "Content-Type": "application/json"}
    assert пост("/api/auth/logout-all", {}, друг)[0] == 200
    assert json.loads(заявка(сървър, "GET", "/api/auth/me", headers=аз)[2])["user"] is None

    # изтриване — само с имейла за потвърждение; плановете се трият с профила
    _, знак = auth.register("iztrii@primer.bg", "parola-za-proba")
    аз = {"Cookie": f"{auth.COOKIE}={знак}"}
    _, _, тяло = заявка(сървър, "POST", "/api/plans", body=png(), headers={"Content-Type": "image/png", **аз})
    ид = json.loads(тяло)["id"]
    изчакай(сървър, ид)
    аз["Content-Type"] = "application/json"
    assert пост("/api/auth/delete", {"confirm": "drug@primer.bg"}, аз)[0] == 400
    код, заглавки, _ = пост("/api/auth/delete", {"confirm": "IZTRII@primer.bg"}, аз)
    assert код == 200 and "Max-Age=0" in заглавки["Set-Cookie"]
    assert auth.email_status("iztrii@primer.bg")["exists"] is False
    assert not (server.PLANS_DIR / ид).exists()


def test_админът_трие_профил_с_плановете(сървър, monkeypatch):
    """admin.<домейна>: POST /api/users/<id>/delete — профилът и плановете му
    (server.py знае папките), само с имейла за потвърждение."""
    from core import admin, auth

    _, знак = auth.register("za-admina@primer.bg", "parola-za-proba")
    _, _, тяло = заявка(сървър, "POST", "/api/plans", body=png(),
                        headers={"Content-Type": "image/png", "Cookie": f"{auth.COOKIE}={знак}"})
    ид = json.loads(тяло)["id"]
    изчакай(сървър, ид)
    номер = auth.user_id_for(знак)

    monkeypatch.setattr(auth, "_env", lambda name: {"ARCHISTUDIO_PUBLIC_URL": "https://dometria.test"}.get(name, ""))
    admin.set_admin("shef@primer.bg", "dulga-admin-parola")
    панел = {"Host": "admin.dometria.test", "Content-Type": "application/json"}
    код, заглавки, _ = заявка(сървър, "POST", "/api/login",
                              json.dumps({"email": "shef@primer.bg", "password": "dulga-admin-parola"}).encode(), панел)
    assert код == 200
    панел["Cookie"] = заглавки["Set-Cookie"].split(";")[0]
    пост = lambda данни_: заявка(сървър, "POST", f"/api/users/{номер}/delete", json.dumps(данни_).encode(), панел)
    assert пост({"confirm": "drug@primer.bg"})[0] == 400
    assert (server.PLANS_DIR / ид).exists()
    код, _, тяло = пост({"confirm": "za-admina@primer.bg"})
    assert код == 200 and json.loads(тяло) == {"ok": True, "email": "za-admina@primer.bg", "plans": 1}
    assert auth.email_status("za-admina@primer.bg")["exists"] is False and auth.user_for(знак) is None
    assert not (server.PLANS_DIR / ид).exists()
    assert пост({"confirm": "za-admina@primer.bg"})[0] == 404


# --- езикът -------------------------------------------------------------------

def test_сайтът_е_на_английски_по_подразбиране(сървър):
    conn = http.client.HTTPConnection("127.0.0.1", сървър, timeout=30)
    conn.request("GET", "/")
    отговор = conn.getresponse()
    тяло = отговор.read().decode("utf-8")
    # страницата зависи от езика в бисквитката (и от компресията)
    assert отговор.status == 200 and "Cookie" in отговор.getheader("Vary")
    assert '<html lang="en"' in тяло and "<title>Dometria — Floor plan to furnished 3D apartment</title>" in тяло
    assert "Как работи" not in тяло and ">How it works<" in тяло
    # ?lang=bg — на български и запомнено в бисквитка
    conn.request("GET", "/?lang=bg")
    отговор = conn.getresponse()
    тяло = отговор.read().decode("utf-8")
    assert '<html lang="bg"' in тяло and "Как работи" in тяло
    assert "lang=bg" in отговор.getheader("Set-Cookie")
    # грешките от API — също на езика
    conn.request("POST", "/api/auth/profile", body=b"{}", headers={"Content-Type": "application/json"})
    отговор = conn.getresponse()
    assert json.loads(отговор.read())["error"] == "please sign in"
    conn.request("GET", "/i18n/en.json")
    отговор = conn.getresponse()
    речник = json.loads(отговор.read())
    assert речник["Готово"] == "Ready" and отговор.getheader("ETag")
    conn.close()


def test_идентификаторите_в_json_не_се_превеждат(сървър):
    """`stage`, `size_from` — стойности за кода; само текстът се превежда."""
    conn = http.client.HTTPConnection("127.0.0.1", сървър, timeout=60)
    conn.request("POST", "/api/plans", body=png(), headers={"Content-Type": "image/png", "Cookie": ВЛЯЗЪЛ["Cookie"] + "; lang=en"})
    работа = json.loads(conn.getresponse().read())
    conn.close()
    работа = изчакай(сървър, работа["id"])
    conn = http.client.HTTPConnection("127.0.0.1", сървър, timeout=60)
    conn.request("GET", f"/api/plans/{работа['id']}", headers={"Cookie": "lang=en"})
    на_английски = json.loads(conn.getresponse().read())
    conn.request("GET", "/api/catalogue", headers={"Cookie": "lang=en"})
    каталог = json.loads(conn.getresponse().read())
    conn.close()
    # без подставен Gemini генерирането може и да не стане — важното е, че етапът остава идентификатор
    етапи = {"готово": "Ready", "грешка": "Failed"}
    assert на_английски["stage"] in етапи and на_английски["stage_text"] == етапи[на_английски["stage"]]
    assert {p["size_from"] for p in каталог["products"]} <= {"страница", "описание", "име", "оценка", "продукт", "модел", None}
    assert каталог["categories"]["sofa"] == "Sofa"


def test_каталогът_в_огледа_дава_предмет_за_добавяне(сървър):
    """Каталогът в 3D огледа: редът за нов предмет и моделът му (/models/…)."""
    from core.catalogue import load

    item = next(i for i in load().items if i.confirmed and i.built and i.category == "tv")
    код, _, тяло = заявка(сървър, "GET", f"/api/catalogue/entry/{item.id}")
    entry = json.loads(тяло)
    assert код == 200 and entry["item_id"] == item.id and entry["model_url"].startswith("/models/")
    assert entry["mount"] == 0.5 and entry["product"]["price"]
    код, заглавки, модел = заявка(сървър, "GET", entry["model_url"])
    assert код == 200 and модел[:4] == b"glTF"
    assert заявка(сървър, "GET", "/api/catalogue/entry/no-such-item")[0] == 404
    assert заявка(сървър, "GET", "/models/../data/catalogue.json")[0] == 404



def test_страницата_за_плащане_иска_профил_и_пази_плана(сървър):
    код, заглавки, _ = заявка(сървър, "GET", "/checkout?plan=max&cycle=year")
    assert код == 302 and заглавки["Location"] == "/login?next=/checkout%3Fplan%3Dmax%26cycle%3Dyear"
    код, _, тяло = заявка(сървър, "GET", "/checkout?plan=max", headers=dict(ВЛЯЗЪЛ))
    assert код == 200 and "<title>Плащане — Dometria</title>" in тяло.decode("utf-8")
    assert "co-creem" in тяло.decode("utf-8")


def test_формата_за_карта_не_праща_нищо():
    """Полетата на картата в /checkout са само в браузъра: без name, извън <form>,
    а checkout.js не ги вкарва в заявка."""
    import re

    страница = (Path(server.__file__).parent / "web" / "checkout.html").read_text(encoding="utf-8")
    полета = re.findall(r"<(?:input|select)[^>]*id=\"cc-[^>]*>", страница)
    assert len(полета) == 5 and not any(re.search(r"\sname=", поле) for поле in полета)
    assert "<form" not in страница
    скрипт = (Path(server.__file__).parent / "web" / "assets" / "checkout.js").read_text(encoding="utf-8")
    for заявка_ in re.findall(r"post\([^)]*\)", скрипт):
        assert "cc-" not in заявка_ and "digitsOf" not in заявка_


def test_creem_без_ключове_казва_че_не_е_включено(сървър, monkeypatch):
    from core import auth

    monkeypatch.setattr(auth, "_env", lambda name: "")
    _, знак = auth.register("creem@primer.bg", "parola-za-proba")
    аз = {"Cookie": f"{auth.COOKIE}={знак}", "Content-Type": "application/json"}
    статус = json.loads(заявка(сървър, "GET", "/api/billing/status")[2])
    assert статус["configured"] is False and "client_id" not in статус
    код, _, тяло = заявка(сървър, "POST", "/api/billing/checkout", json.dumps({"plan": "pro", "cycle": "month"}).encode(), аз)
    assert код == 503
    assert заявка(сървър, "POST", "/api/billing/confirm", json.dumps({"checkout_id": "ch_1"}).encode(), аз)[0] == 503
    # известие без верен подпис не минава
    assert заявка(сървър, "POST", "/api/billing/webhook", b'{"eventType": "subscription.active"}',
                  {"Content-Type": "application/json", "creem-signature": "0" * 64})[0] == 401


def test_таблото_на_свой_поддомейн(сървър, monkeypatch):
    """ARCHISTUDIO_APP_URL: страниците на таблото са на app.…, тези на сайта — на
    сайта; входът там дава бисквитка за целия домейн, а логото води към сайта."""
    from core import auth

    адреси = {"ARCHISTUDIO_PUBLIC_URL": "https://dometria.app", "ARCHISTUDIO_APP_URL": "https://app.dometria.app"}
    monkeypatch.setattr(auth, "_env", lambda name: адреси.get(name, ""))
    сайт, табло = {"Host": "dometria.app"}, {"Host": "app.dometria.app"}
    for path in ("/upload", "/login?next=/checkout", "/checkout?plan=pro&cycle=year", "/auth/google"):
        status, headers, _ = заявка(сървър, "GET", path, headers=сайт)
        assert status == 302 and headers["Location"] == "https://app.dometria.app" + path
    assert заявка(сървър, "GET", "/", headers=сайт)[0] == 200
    status, headers, _ = заявка(сървър, "GET", "/", headers=табло)
    assert status == 302 and headers["Location"] == "/upload"
    status, headers, _ = заявка(сървър, "GET", "/pricing", headers=табло)
    assert status == 302 and headers["Location"] == "https://dometria.app/pricing"
    assert заявка(сървър, "GET", "/pricing", headers=сайт)[1]["Location"] == "/#ceni"
    # таблото е на поддомейна, а логото му води към началната страница на сайта
    status, _, тяло = заявка(сървър, "GET", "/upload", headers={**табло, **ВЛЯЗЪЛ})
    assert status == 200 and 'href="https://dometria.app/"' in тяло.decode("utf-8")
    assert заявка(сървър, "GET", "/api/site", headers=табло)[0] == 200
    # входът на поддомейна — бисквитката е за целия домейн
    status, headers, _ = заявка(сървър, "POST", "/api/auth/login", headers={**табло, "Content-Type": "application/json"},
                                body=json.dumps({"email": "proba@primer.bg", "password": "parola-za-proba"}))
    assert status == 200 and "; Domain=dometria.app" in headers["Set-Cookie"]
    # езикът — и той за целия домейн; страницата казва домейна на JS-а
    status, headers, тяло = заявка(сървър, "GET", "/?lang=bg", headers=сайт)
    assert status == 200 and "lang=bg" in headers["Set-Cookie"] and "; Domain=dometria.app" in headers["Set-Cookie"]
    assert 'data-cookie-domain="dometria.app"' in тяло.decode("utf-8")
    # по адреса в домашната мрежа — всичко на едно място, бисквитката е само за него
    assert заявка(сървър, "GET", "/upload", headers=ВЛЯЗЪЛ)[0] == 200
    status, headers, тяло = заявка(сървър, "GET", "/?lang=bg")
    assert "Domain" not in headers["Set-Cookie"] and "data-cookie-domain" not in тяло.decode("utf-8")


# --- бързото зареждане на огледа ---------------------------------------------------

def test_пакетите_и_печатът_на_строежа(tmp_path):
    """Мебелите на стила са един файл; всеки модел се изрязва от него байт по
    байт. Печатът е от съдържанието — същият строеж, същият печат."""
    import gzip
    import shutil

    from build import за_зрителя

    (tmp_path / "assets").mkdir()
    for име, байтове in (("a.glb", b"glTF" + b"A" * 21), ("b.glb", b"glTF" + b"B" * 40), ("c.glb", b"glTF" + b"C" * 7)):
        (tmp_path / "assets" / име).write_bytes(байтове)
    (tmp_path / "apartment-shell.glb").write_bytes(b"glTF-shell")
    (tmp_path / "model.json").write_text(json.dumps({"styles": {"modern": {
        "items": [{"model_url": "assets/a.glb", "lod1_url": "assets/c.glb"}, {"model_url": "assets/a.glb"}],
        "decor": [{"model_url": "assets/b.glb"}]}}}), encoding="utf-8")
    първи = за_зрителя(tmp_path)
    meta = json.loads((tmp_path / "model.json").read_text(encoding="utf-8"))
    пакет = (tmp_path / meta["styles"]["modern"]["bundle"]["url"]).read_bytes()
    for адрес, (от, дълж) in meta["styles"]["modern"]["bundle"]["files"].items():
        assert пакет[от:от + дълж] == (tmp_path / адрес).read_bytes()
        assert от % 4 == 0                                    # GLB е подравнен
    assert len(meta["styles"]["modern"]["bundle"]["files"]) == 3   # еднаквите — веднъж
    assert gzip.decompress((tmp_path / "bundles" / "modern.bin.gz").read_bytes()) == пакет
    assert json.loads(gzip.decompress((tmp_path / "model.json.gz").read_bytes()))["build"] == meta["build"]
    # строен наново без промяна — същият печат; браузърът пази старото
    assert за_зрителя(tmp_path)["build"] == първи["build"]


def _основа(port) -> str:
    from core import auth

    return auth.site_url() or f"http://127.0.0.1:{port}"


def test_robots_и_картата_на_сайта(сървър):
    """robots.txt пуска публичното (и CSS/JS, и публичното API), затваря частното
    и сочи картата; в картата — публичните страници на двата езика с hreflang."""
    import xml.etree.ElementTree as ET

    status, заглавки, тяло = заявка(сървър, "GET", "/robots.txt")
    текст = тяло.decode()
    assert status == 200 and заглавки["Content-Type"].startswith("text/plain")
    assert f"Sitemap: {_основа(сървър)}/sitemap.xml" in текст
    for частно in ("/plans/", "/api/my/", "/login", "/upload"):
        assert f"Disallow: {частно}" in текст
    for отворено in ("/assets/", "/api/catalogue", "/api/site", "/demo/", "/catalog"):
        assert not any(отворено.startswith(р.split(": ")[1]) for р in текст.splitlines() if р.startswith("Disallow"))
    status, заглавки, тяло = заявка(сървър, "GET", "/sitemap.xml")
    корен = ET.fromstring(тяло)
    адреси = [u.findtext("{http://www.sitemaps.org/schemas/sitemap/0.9}loc") for u in корен]
    основа = _основа(сървър)
    assert set(адреси) == {основа + п + е for п in ("/", "/catalog", "/demo/viewer.html", "/privacy", "/terms", "/tochnost",
                                                          "/3d-ot-chertezh", "/obzavezhdane", "/za-brokeri")
                           for е in ("", "?lang=bg")}
    assert all(len(u.findall("{http://www.w3.org/1999/xhtml}link")) == 3 for u in корен)


def test_главата_за_търсачките(сървър):
    """Каноничен адрес по езика, hreflang, Open Graph с пълен адрес на
    картинката и валиден JSON-LD с въпросите от страницата; вход — без тях."""
    import re

    основа = _основа(сървър)
    _, _, тяло = заявка(сървър, "GET", "/?utm_source=x", headers={"Cookie": "lang=en"})
    страница = тяло.decode()
    assert страница.count('rel="canonical"') == 1 and f'<link rel="canonical" href="{основа}/">' in страница
    assert f'hreflang="bg" href="{основа}/?lang=bg"' in страница and 'hreflang="x-default"' in страница
    assert f'<meta property="og:image" content="{основа}/assets/og/dometria.jpg">' in страница
    assert страница.count('property="og:title"') == 1 and 'content="en_US"' in страница
    граф = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', страница, re.S).group(1))["@graph"]
    видове = [n["@type"] for n in граф]
    assert "Organization" in видове and "WebSite" in видове and "WebApplication" in видове
    страницата = next(n for n in граф if n["@id"].endswith("#webpage"))
    assert len(страницата["mainEntity"]) == страница.count("<details>")         # въпросите — от страницата
    assert not re.search(r"aggregateRating|\"review", json.dumps(граф))       # без измислени оценки
    _, _, тяло = заявка(сървър, "GET", "/catalog?lang=bg")
    assert f'<link rel="canonical" href="{основа}/catalog?lang=bg">' in тяло.decode()
    _, _, тяло = заявка(сървър, "GET", "/login")
    assert b'rel="canonical"' not in тяло and b"noindex" in тяло


def test_ресурсите_на_страниците_са_с_печат(сървър):
    """CSS и картинките — с печат и пазени завинаги; модулите JS — без печат,
    иначе внесеният './site.js' и този от страницата са два модула."""
    import re

    _, _, тяло = заявка(сървър, "GET", "/")
    страница = тяло.decode()
    css = re.search(r'href="(/assets/site\.css\?v=[0-9a-f]+)"', страница).group(1)
    assert 'src="/assets/site.js"' in страница and "icons.svg?v=" in страница
    _, заглавки, _ = заявка(сървър, "GET", css)
    assert "immutable" in заглавки["Cache-Control"]


def test_един_адрес_на_страница(сървър):
    """Наклонената черта в края и /demo водят завинаги към единия адрес."""
    for път, към in (("/catalog/", "/catalog"), ("/terms/?a=1", "/terms?a=1"), ("/demo", "/demo/viewer.html"),
                     ("/materials", "/demo/viewer.html?tab=materials")):
        status, заглавки, _ = заявка(сървър, "GET", път)
        assert status == 301 and заглавки["Location"].endswith(към), път


def test_огледът_с_печат_се_пази_завинаги(сървър):
    """Скриптовете, three.js и текстурите на огледа се теглят с печат в пътя —
    браузърът не ги пита при второ отваряне; страницата носи печата."""
    conn = http.client.HTTPConnection("127.0.0.1", сървър, timeout=60)
    conn.request("GET", "/demo/viewer.html")
    отговор = conn.getresponse()
    страница = отговор.read().decode()
    печат = server.печат_на_огледа()
    assert f'"three":"./_v/{печат}/lib/three.module.js"' in страница
    assert f'"./":"./_v/{печат}/","./_v/{печат}/":"./_v/{печат}/"' in страница
    assert печат in отговор.getheader("ETag")          # нов скрипт — нова страница
    for път in ("lib/three.module.js", "materials.js", "textures/textures.json"):
        conn.request("GET", f"/demo/_v/{печат}/{път}")
        отговор = conn.getresponse()
        отговор.read()
        assert отговор.status == 200, път
        assert "immutable" in отговор.getheader("Cache-Control"), път
    conn.request("GET", f"/demo/_v/{печат}/../server.py")
    отговор = conn.getresponse()
    отговор.read()
    assert отговор.status == 404                          # само файлове на огледа


def test_моделите_са_свити_и_кеширани(сървър):
    """С печата на строежа (?v=) адресът е неизменен: браузърът го пази; без
    него — пита. Моделите и описанието идват свити, ако браузърът ги приема."""
    conn = http.client.HTTPConnection("127.0.0.1", сървър, timeout=60)
    conn.request("GET", "/demo/apartment-shell.glb?v=1", headers={"Accept-Encoding": "gzip"})
    отговор = conn.getresponse()
    отговор.read()
    assert отговор.status == 200 and отговор.getheader("Content-Encoding") == "gzip"
    assert "immutable" in отговор.getheader("Cache-Control")
    conn.request("GET", "/demo/model.json", headers={"Accept-Encoding": "gzip"})
    отговор = conn.getresponse()
    отговор.read()
    assert отговор.getheader("Content-Encoding") == "gzip" and отговор.getheader("Cache-Control") == "no-cache"
    етикет = отговор.getheader("ETag")
    conn.request("GET", "/demo/model.json", headers={"Accept-Encoding": "gzip", "If-None-Match": етикет})
    отговор = conn.getresponse()
    отговор.read()
    assert отговор.status == 304                          # същото е — нищо не се сваля
    conn.request("GET", "/demo/model.json")              # без gzip — несвито тяло
    отговор = conn.getresponse()
    json.loads(отговор.read())
    assert отговор.getheader("Content-Encoding") is None


# --- проверката на разчетения план от човека (core/review.py) ---------------------------

def _за_проверка(сървър, monkeypatch, имейл):
    import providers.base
    from core import auth

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini())
    _, знак = auth.register(имейл, "parola-za-proba")
    аз = {"Cookie": f"{auth.COOKIE}={знак}"}
    _, _, тяло = заявка(сървър, "POST", "/api/plans?style=modern", body=png(), headers={"Content-Type": "image/png", **аз})
    работа = изчакай(сървър, json.loads(тяло)["id"], потвърждава=False)
    return работа, {**аз, "Content-Type": "application/json"}


def test_разчетеният_план_чака_проверка_и_не_се_строи_сам(сървър, monkeypatch):
    работа, аз = _за_проверка(сървър, monkeypatch, "proverka@primer.bg")
    assert работа["stage"] == "преглед" and not работа["done"]
    папка = server.PLANS_DIR / работа["id"]
    assert not (папка / "model.json").exists()                     # без 3D, докато човекът не потвърди
    assert (папка / "plan-read.json").read_bytes() == (папка / "plan.json").read_bytes()
    код, _, тяло = заявка(сървър, "GET", f"/api/my/plans/{работа['id']}/review", headers=аз)
    assert код == 200
    данни_ = json.loads(тяло)
    assert данни_["editable"] and данни_["image"].endswith("/input.png")
    assert данни_["mm_per_px"] > 0 and len(данни_["origin_px"]) == 2
    assert sorted(с["name"] for с in данни_["check"]["rooms"]) == ["Антре", "Дневна", "Кухня", "Санузел"]
    assert данни_["check"]["ok"] and all(с["polygon"] for с in данни_["check"]["rooms"])
    # чужд профил не вижда и не пипа
    from core import auth

    _, знак = auth.register("chuzhd-proverka@primer.bg", "parola-za-proba")
    чужд = {"Cookie": f"{auth.COOKIE}={знак}", "Content-Type": "application/json"}
    assert заявка(сървър, "GET", f"/api/my/plans/{работа['id']}/review", headers=чужд)[0] == 404
    assert заявка(сървър, "POST", f"/api/my/plans/{работа['id']}/confirm", body=b"{}", headers=чужд)[0] == 404
    # обикновена форма от чужд сайт — не
    assert заявка(сървър, "POST", f"/api/my/plans/{работа['id']}/confirm", body=b"{}",
                  headers={"Cookie": аз["Cookie"], "Content-Type": "text/plain"})[0] == 403


def test_поправката_се_пази_само_при_запис_и_стига_до_3d(сървър, monkeypatch):
    работа, аз = _за_проверка(сървър, monkeypatch, "popravka@primer.bg")
    ид = работа["id"]
    папка = server.PLANS_DIR / ид
    разчетено = (папка / "plan-read.json").read_text(encoding="utf-8")
    план = json.loads(заявка(сървър, "GET", f"/api/my/plans/{ид}/review", headers=аз)[2])["plan"]
    кухня = next(r for r in план["rooms"] if r["name"] == "Кухня")
    кухня["name"], кухня["stated_area_m2"] = "Кухня с трапезария", 15.8
    тяло = json.dumps({"plan": план}).encode()
    # „провери“ не записва нищо
    код, _, отговор = заявка(сървър, "POST", f"/api/my/plans/{ид}/review-check", body=тяло, headers=аз)
    assert код == 200 and json.loads(отговор)["check"]["ok"]
    assert (папка / "plan.json").read_text(encoding="utf-8") == разчетено
    # „запиши“ — записва; разчетеното остава непокътнато
    код, _, отговор = заявка(сървър, "POST", f"/api/my/plans/{ид}/review", body=тяло, headers=аз)
    assert код == 200
    assert "Кухня с трапезария" in (папка / "plan.json").read_text(encoding="utf-8")
    assert (папка / "plan-read.json").read_text(encoding="utf-8") == разчетено
    # стая без стени около точката си — проверката я посочва и потвърждението се отказва
    лош = json.loads(json.dumps(план))
    лош["rooms"].append({"id": "R99", "name": "Извън", "marker": [-50000, -50000]})
    код, _, отговор = заявка(сървър, "POST", f"/api/my/plans/{ид}/confirm", body=json.dumps({"plan": лош}).encode(), headers=аз)
    assert код == 422
    assert any(п.get("id") == "R99" for п in json.loads(отговор)["check"]["problems"])
    # „върни разчетеното“ и пак поправката, после потвърждение → 3D с новото име
    assert json.loads(заявка(сървър, "POST", f"/api/my/plans/{ид}/review-reset", body=b"{}", headers=аз)[2])["edited"] is False
    assert (папка / "plan.json").read_text(encoding="utf-8") == разчетено
    код, _, _ = заявка(сървър, "POST", f"/api/my/plans/{ид}/confirm", body=тяло, headers=аз)
    assert код == 202
    готова = изчакай(сървър, ид)
    assert готова["stage"] == "готово", готова
    assert "Кухня с трапезария" in [r["name"] for r in готова["result"]["rooms"]]
    assert готова["result"]["reviewed"] is True
    # след строежа проверката е само за гледане
    assert json.loads(заявка(сървър, "GET", f"/api/my/plans/{ид}/review", headers=аз)[2])["editable"] is False
    assert заявка(сървър, "POST", f"/api/my/plans/{ид}/review", body=тяло, headers=аз)[0] == 409


def test_лош_план_от_таблото_се_отказва_с_обяснение(сървър, monkeypatch):
    работа, аз = _за_проверка(сървър, monkeypatch, "losh-plan@primer.bg")
    ид = работа["id"]
    план = json.loads(заявка(сървър, "GET", f"/api/my/plans/{ид}/review", headers=аз)[2])["plan"]
    for развали, дума in ((lambda п: п["walls"].clear(), "стена"),
                          (lambda п: п["rooms"][0].update(name="  "), "име"),
                          (lambda п: п["openings"][0].update(width_mm=50), "ширината"),
                          (lambda п: п["walls"].append(dict(п["walls"][0])), "повтарящ")):
        лош = json.loads(json.dumps(план))
        развали(лош)
        код, _, отговор = заявка(сървър, "POST", f"/api/my/plans/{ид}/review", body=json.dumps({"plan": лош}).encode(), headers=аз)
        assert код == 400 and дума in json.loads(отговор)["error"], отговор
    assert (server.PLANS_DIR / ид / "plan.json").read_bytes() == (server.PLANS_DIR / ид / "plan-read.json").read_bytes()


def test_план_за_проверка_може_да_се_изтрие(сървър, monkeypatch):
    работа, аз = _за_проверка(сървър, monkeypatch, "iztrii-proverka@primer.bg")
    assert заявка(сървър, "POST", f"/api/my/plans/{работа['id']}/delete", body=b"{}", headers=аз)[0] == 200
    assert not (server.PLANS_DIR / работа["id"]).exists()


# --- докладът за клиента (core/report.py) -------------------------------------------------

def _jpeg() -> str:
    import base64
    import io

    from PIL import Image

    буфер = io.BytesIO()
    Image.new("RGB", (64, 36), (180, 170, 220)).save(буфер, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(буфер.getvalue()).decode()


def test_докладът_взима_цените_от_каталога_и_се_споделя_с_линк(сървър, monkeypatch):
    import providers.base
    from core import auth

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini())
    _, знак = auth.register("doklad@primer.bg", "parola-za-proba")
    аз = {"Cookie": f"{auth.COOKIE}={знак}", "Content-Type": "application/json"}
    _, _, тяло = заявка(сървър, "POST", "/api/plans?style=modern", body=png(), headers={"Content-Type": "image/png", "Cookie": аз["Cookie"]})
    ид = json.loads(тяло)["id"]
    # докато планът чака проверка — доклад не става
    изчакай(сървър, ид, потвърждава=False)
    подобен = json.dumps({"style": "modern", "items": [{"id": "x", "room": "Кухня"}], "shots": []}).encode()
    assert заявка(сървър, "POST", f"/api/my/plans/{ид}/reports", body=подобен, headers=аз)[0] == 409
    assert изчакай(сървър, ид)["stage"] == "готово"
    модел = json.loads((server.PLANS_DIR / ид / "model.json").read_text(encoding="utf-8"))
    предмети = модел["styles"]["modern"]["items"]
    # огледът праща какво има; „цена“ от браузъра се пренебрегва, непознат номер — без цена
    пратено = [{"id": i["item_id"], "room": i["room"], "price": 1} for i in предмети] + [{"id": "няма-такъв", "room": "Кухня"}]
    данни_ = {"style": "modern", "title": "Проба <b>за</b> клиент", "items": пратено, "shots": [_jpeg(), _jpeg()]}
    код, _, отговор = заявка(сървър, "POST", f"/api/my/plans/{ид}/reports", body=json.dumps(данни_).encode(), headers=аз)
    assert код == 201, отговор
    създаден = json.loads(отговор)
    знак_д = създаден["token"]
    assert създаден["url"] == f"/r/{знак_д}" and len(знак_д) == 22
    # публичен по линка, без профил
    код, _, отчет = заявка(сървър, "GET", f"/api/reports/{знак_д}")
    assert код == 200
    отчет = json.loads(отчет)
    assert отчет["totals"]["total_eur"] == pytest.approx(модел["styles"]["modern"]["total"]["total_eur"], abs=0.05)
    assert отчет["totals"]["unpriced_items"] == 1
    assert all(р["price"] > 1 or р["category"] in ("wall_art", "tray") for р in отчет["items"])
    assert all(р["url"].startswith("https://") and р["checked_on"] for р in отчет["items"])
    assert sum(отчет["totals"]["by_room"].values()) == pytest.approx(отчет["totals"]["total_eur"], abs=0.1)
    assert отчет["title"] == "Проба <b>за</b> клиент"           # текст, а не HTML — страницата го екранира
    assert отчет["plan_svg"] == "plan.svg" and отчет["shots"] == ["shot-1.jpg", "shot-2.jpg"]
    код, заглавки, страница = заявка(сървър, "GET", f"/r/{знак_д}", headers={"Cookie": "lang=bg"})
    assert код == 200 and "text/html" in заглавки.get("Content-Type", "")
    # прегледът на линка (Viber, WhatsApp): заглавието, сумата и първият кадър; търсачките — не
    страница = страница.decode("utf-8")
    assert "<title>Проба &lt;b&gt;за&lt;/b&gt; клиент — Dometria</title>" in страница
    assert re.search(rf'<meta property="og:image" content="http[^"]+/r/{знак_д}/shot-1\.jpg">', страница)
    assert 'content="noindex, nofollow"' in страница and 'id="rp-cta"' in страница
    # без избран език (роботът на линка): страницата е на английски, а прегледът —
    # на езика, на който е създаден докладът (тук български)
    без_език = заявка(сървър, "GET", f"/r/{знак_д}", headers={"Cookie": "lang="})[2].decode("utf-8")
    assert '<html lang="en"' in без_език and "план, 3D изгледи и продуктите" in без_език
    assert заявка(сървър, "GET", f"/r/{знак_д}/plan.svg")[0] == 200
    assert заявка(сървър, "GET", f"/r/{знак_д}/shot-1.jpg")[0] == 200
    assert заявка(сървър, "GET", f"/r/{знак_д}/report.json")[0] == 404         # само кадрите и чертежът
    assert заявка(сървър, "GET", f"/r/{знак_д}/../status.json")[0] == 404
    # списъкът и триенето — само собственикът
    списък = json.loads(заявка(сървър, "GET", f"/api/my/plans/{ид}/reports", headers=аз)[2])["reports"]
    assert [о["token"] for о in списък] == [знак_д]
    _, знак2 = auth.register("chuzhd-doklad@primer.bg", "parola-za-proba")
    чужд = {"Cookie": f"{auth.COOKIE}={знак2}", "Content-Type": "application/json"}
    assert заявка(сървър, "GET", f"/api/my/plans/{ид}/reports", headers=чужд)[0] == 404
    assert заявка(сървър, "POST", f"/api/my/plans/{ид}/reports", body=json.dumps(данни_).encode(), headers=чужд)[0] == 404
    assert заявка(сървър, "POST", f"/api/my/plans/{ид}/reports/{знак_д}/delete", body=b"{}", headers=чужд)[0] == 404
    assert заявка(сървър, "POST", f"/api/my/plans/{ид}/reports/{знак_д}/delete", body=b"{}", headers=аз)[0] == 200
    assert заявка(сървър, "GET", f"/api/reports/{знак_д}")[0] == 404
    assert заявка(сървър, "GET", f"/r/{знак_д}")[0] == 404


@pytest.mark.parametrize("развали, код", [
    (lambda д: д.update(style="барок"), 400),
    (lambda д: д.update(items=[]), 400),
    (lambda д: д.update(shots=["data:image/png;base64,iVBORw0KGgo="]), 400),
    (lambda д: д.update(shots=["data:image/jpeg;base64,AAAA"]), 400),
    (lambda д: д.update(shots=[_jpeg()] * 5), 400),
    (lambda д: д.update(items=[{"id": "няма", "room": "Кухня"}]), 400),
])
def test_лош_доклад_се_отказва(сървър, monkeypatch, развали, код):
    готов = [p for p in server.PLANS_DIR.glob("*/model.json")]
    if not готов:
        pytest.skip("няма готов план от предишните тестове")
    from core import auth

    папка = готов[0].parent
    собственик = server.Работа.прочети(папка.name).собственик
    аз = {"Cookie": f"{auth.COOKIE}={auth.new_session(собственик)}", "Content-Type": "application/json"}
    модел = json.loads(готов[0].read_text(encoding="utf-8"))
    стил = next(iter(модел["styles"]))
    данни_ = {"style": стил, "items": [{"id": i["item_id"], "room": i["room"]} for i in модел["styles"][стил]["items"][:5]],
              "shots": []}
    развали(данни_)
    assert заявка(сървър, "POST", f"/api/my/plans/{папка.name}/reports", body=json.dumps(данни_).encode(), headers=аз)[0] == код


def test_непознат_знак_на_доклад(сървър):
    assert заявка(сървър, "GET", "/api/reports/kratak")[0] == 404
    assert заявка(сървър, "GET", "/r/" + "A" * 22)[0] == 404


def test_видеото_се_дава_и_на_части(сървър):
    """Safari на iPhone пуска видео само ако сървърът дава части (Range → 206)."""
    път = "/assets/media/demo-9x16.mp4"
    код, заглавки, цяло = заявка(сървър, "GET", път)
    assert код == 200 and заглавки["Accept-Ranges"] == "bytes" and заглавки["Content-Type"] == "video/mp4"
    код, заглавки, част = заявка(сървър, "GET", път, headers={"Range": "bytes=0-1"})
    assert код == 206 and част == цяло[:2] and заглавки["Content-Range"] == f"bytes 0-1/{len(цяло)}"
    код, _, опашка = заявка(сървър, "GET", път, headers={"Range": "bytes=-10"})
    assert код == 206 and опашка == цяло[-10:]
    код, _, нататък = заявка(сървър, "GET", път, headers={"Range": f"bytes={len(цяло) - 5}-"})
    assert код == 206 and нататък == цяло[-5:]
    assert заявка(сървър, "GET", път, headers={"Range": f"bytes={len(цяло)}-"})[0] == 416
