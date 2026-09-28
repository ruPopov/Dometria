"""Уеб приложението (`server.py`) отвън — през истински HTTP, без интернет.

Gemini се подменя с доставчик, който връща записан отговор за демо
чертежа (`fixtures/demo-gemini-reply.json` — истинският отговор на Gemini,
в нормализираното поле 0–1000). Така качването минава целия път:
чертеж → план → 3D модел в три стила → оглед.
"""
import http.client
import json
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


@pytest.fixture(scope="module")
def сървър(tmp_path_factory):
    """Сървър на свободен порт, с демото и обработките във временна папка."""
    папка = tmp_path_factory.mktemp("web")
    стари = server.DEMO_DIR, server.PLANS_DIR
    server.DEMO_DIR, server.PLANS_DIR = папка / "demo", папка / "plans"
    server.осигури_демото()
    данни = server.Данни(брой_тестове=False)
    опашка = server.Опашка()
    httpd = server.http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), server.направи_обработчик(данни, опашка))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()
    server.DEMO_DIR, server.PLANS_DIR = стари


def заявка(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    conn.request(method, path, body=body, headers=headers or {})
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


def изчакай(port, ид, срок=120):
    край = time.monotonic() + срок
    while time.monotonic() < край:
        _, _, тяло = заявка(port, "GET", f"/api/plans/{ид}")
        работа = json.loads(тяло)
        if работа["done"]:
            return работа
        time.sleep(0.3)
    raise AssertionError("обработката не приключи навреме")


# --- страници и данни ---------------------------------------------------------

@pytest.mark.parametrize("path, title", [
    ("/", "ArchiStudio — От план до 3D апартамент"),
    ("/catalog", "Каталог — ArchiStudio"),
    ("/upload", "Започни с план — ArchiStudio"),
])
def test_страниците_се_отварят(сървър, path, title):
    status, headers, тяло = заявка(сървър, "GET", path)
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert f"<title>{title}</title>" in тяло.decode("utf-8")


@pytest.mark.parametrize("path, target", [
    ("/viewer", "/demo/viewer.html"),
    ("/materials", "/demo/viewer.html?tab=materials"),
    ("/lighting", "/demo/viewer.html?time=night&tab=light"),
])
def test_кратките_адреси_водят_към_огледа(сървър, path, target):
    status, headers, _ = заявка(сървър, "GET", path)
    assert status == 302 and headers["Location"] == target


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
    """Началото показва чертежа от plan.json и живия оглед на същия
    апартамент — не рисувана картинка."""
    import re

    _, _, тяло = заявка(сървър, "GET", "/")
    страница = тяло.decode("utf-8")
    assert 'src="/assets/demo-plan.svg"' in страница
    assert 'id="hero-live"' in страница
    assert 'data-src="/demo/viewer.html?embed=1&amp;view=hero' in страница
    assert "hero-apartment" not in страница and "hero-thumb" not in страница
    # всяка картинка на страницата я има
    for път in re.findall(r'(?:src|href)="(/assets/[^"]+\.(?:svg|webp|png))"', страница):
        status, _, _ = заявка(сървър, "GET", път)
        assert status == 200, път


def test_каталогът_е_пълен(сървър):
    _, _, тяло = заявка(сървър, "GET", "/api/catalogue")
    продукти = json.loads(тяло)["products"]
    assert продукти and all(p["price"] and p["url"].startswith("https://") for p in продукти)


def test_огледът_е_от_изходния_код(сървър):
    """Огледът под /demo/ е от viewer/, не старото копие до модела."""
    _, _, тяло = заявка(сървър, "GET", "/demo/viewer.html")
    assert тяло == (server.VIEWER / "viewer.html").read_bytes()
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


def test_кадрите_се_приемат_само_с_dev(сървър):
    status, _, _ = заявка(сървър, "POST", "/api/dev/render?name=x", body=b"RIFF0000WEBP")
    assert status == 404


def test_сървърът_слуша_само_на_този_компютър():
    import inspect

    assert '("127.0.0.1", кандидат)' in inspect.getsource(server.пусни)


# --- качване -------------------------------------------------------------------

def test_не_изображение_се_отказва(сървър):
    status, _, тяло = заявка(сървър, "POST", "/api/plans?name=x", body=b"%PDF-1.7 ...",
                             headers={"Content-Type": "application/pdf"})
    assert status == 415
    assert "PNG, JPEG или WebP" in json.loads(тяло)["error"]


def test_празно_тяло_се_отказва(сървър):
    status, _, _ = заявка(сървър, "POST", "/api/plans", body=b"",
                          headers={"Content-Length": "0"})
    assert status == 400


def test_лоша_площ_се_отказва(сървър):
    status, _, тяло = заявка(сървър, "POST", "/api/plans?area=3", body=png())
    assert status == 400 and "площта" in json.loads(тяло)["error"]


def test_чертеж_става_3d_апартамент(сървър, monkeypatch):
    import providers.base

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini())
    status, _, тяло = заявка(сървър, "POST", "/api/plans?name=" + quote("Демо"), body=png(),
                             headers={"Content-Type": "image/png"})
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
                        headers={"Content-Type": "image/png"})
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
                        headers={"Content-Type": "image/png"})
    ид = json.loads(тяло)["id"]
    изчакай(сървър, ид)
    прочетена = server.Работа.прочети(ид)
    assert прочетена is not None and прочетена.етап == "грешка"


def test_непознат_номер(сървър):
    status, _, _ = заявка(сървър, "GET", "/api/plans/000000000000")
    assert status == 404
