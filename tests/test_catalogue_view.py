"""Каталогът (core/catalogue_view.py, /api/catalogue, /api/my/favourites, /img).

Главното: нищо не е измислено — марка, цвят и материал са само от името,
оценените размери са отбелязани, колекциите са от истински продукти, а
старите полета на API-то (за огледа и таблото) са на мястото си."""
import http.client
import io
import json
import threading
from datetime import date
from pathlib import Path

import pytest

import server
from core import catalogue_view as cv
from core.catalogue import load

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def каталог():
    return load()


@pytest.fixture(scope="module")
def данни(каталог):
    return cv.за_каталога(каталог, server.DEMO_DIR, днес=date(2026, 11, 8))


def test_всеки_продукт_е_в_стая_и_вид(данни, каталог):
    потвърдени = [i for i in каталог.items if i.confirmed and i.built]
    assert len(данни["products"]) == len(потвърдени)
    assert all(p["group"] in cv.ГРУПИ for p in данни["products"]), {p["category"] for p in данни["products"] if p["group"] not in cv.ГРУПИ}
    assert sum(g["count"] for g in данни["groups"]) == len(данни["products"])
    for g in данни["groups"]:                       # само групи с продукти, и подгрупите им сбират групата
        assert g["count"] > 0 and sum(s["count"] for s in g["subgroups"]) == g["count"]


def test_марка_цвят_и_материал_са_само_от_името(данни):
    for p in данни["products"]:
        име = p["name"].lower()
        if p["brand"]:
            assert p["brand"].lower().split()[0] in име, p["name"]
        for разчетено in p["colours"] + p["materials"]:
            assert разчетено["word"] in име, (p["name"], разчетено)
    # примери: истинските имена дават истински думи
    по_id = {p["id"]: p for p in данни["products"]}
    assert [c["id"] for c in по_id["sofa-divan-egedal-2-5-mesten"]["colours"]] == ["green"]
    assert {m["id"] for m in по_id["sofa-divan-egedal-2-5-mesten"]["materials"]} == {"fabric", "velvet"}
    assert по_id["ceiling_lamp-eglo-siruela"]["brand"] == "Eglo"
    assert по_id["sofa-divan-gedved-3-mesten-sv"]["brand"] is None             # собствената марка на JYSK — не
    assert cv.от_името("Лампа", cv.ЦВЕТОВЕ) == [] and cv.марка("Диван без марка") is None


def test_оценените_размери_са_отбелязани(данни, каталог):
    по_id = {i.id: i for i in каталог.items}
    for p in данни["products"]:
        оценка = по_id[p["id"]].size_from == "оценка"
        assert p["dimensions"]["verified"] is (not оценка)
        assert ("dimensions" in p["data"]["estimated"]) is оценка
        assert p["data"]["status"] == ("partial" if оценка or p["data"]["missing"] else "complete")


def test_старата_цена_е_отбелязана(каталог):
    item = next(i for i in каталог.items if i.confirmed and i.built and i.product.checked_on)
    проверена = item.product.checked_on
    from datetime import timedelta

    assert not cv.пълнота(item, проверена + timedelta(days=cv.ОСТАРЯЛА_СЛЕД_ДНИ))["price_outdated"]
    assert cv.пълнота(item, проверена + timedelta(days=cv.ОСТАРЯЛА_СЛЕД_ДНИ + 1))["price_outdated"]


def test_магазините_са_с_едно_име(данни):
    магазини = {p["shop"] for p in данни["products"]}
    assert "bauhaus.bg" not in магазини and "Bauhaus" in магазини


def test_колекциите_са_от_истински_продукти(данни):
    по_id = {p["id"]: p for p in данни["products"]}
    сурови = json.loads(cv.КОЛЕКЦИИ.read_text(encoding="utf-8"))["collections"]
    assert len(данни["collections"]) == len(сурови) >= 6
    for к, с in zip(данни["collections"], сурови):
        assert к["items"] == [i for i in с["items"] if i in по_id]
        assert len(к["items"]) == len(с["items"]), (к["id"], set(с["items"]) - set(по_id))   # няма изчезнали продукти
        assert к["total"] == pytest.approx(sum(по_id[i]["price"] for i in к["items"]), abs=0.01)
        for размер in (960, 1600):
            assert (ROOT / "web" / f"{к['image'].lstrip('/')}-{размер}.webp").is_file(), (к["id"], размер)


def test_всеки_продукт_има_модел_за_апартамента(данни):
    for p in данни["products"]:
        assert p["model"] and p["model"]["entry"] == f"/api/catalogue/entry/{p['id']}" and p["model"]["made_by"] == "dometria"


# ------------------------------------------------------------------ сървърът

@pytest.fixture(scope="module")
def сайт(tmp_path_factory):
    from core import auth, photos

    папка = tmp_path_factory.mktemp("catalogue")
    стари = auth.DB_PATH, server.PLANS_DIR, photos.CACHE
    auth.DB_PATH, server.PLANS_DIR, photos.CACHE = папка / "accounts.sqlite", папка / "plans", папка / "img"
    _, знак = auth.register("katalog@primer.bg", "parola-za-proba")
    httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                   server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield {"port": httpd.server_port, "cookie": f"{auth.COOKIE}={знак}"}
    httpd.shutdown()
    auth.DB_PATH, server.PLANS_DIR, photos.CACHE = стари


def заявка(порт, метод, път, тяло=None, заглавки=None):
    c = http.client.HTTPConnection("127.0.0.1", порт, timeout=60)
    c.request(метод, път, body=тяло, headers=заглавки or {})
    r = c.getresponse()
    return r.status, dict(r.getheaders()), r.read()


def test_апи_пази_старите_полета_и_дава_новите(сайт):
    status, _, тяло = заявка(сайт["port"], "GET", "/api/catalogue", заглавки={"Cookie": "lang=bg"})
    d = json.loads(тяло)
    assert status == 200 and d["categories"] and d["groups"] and d["collections"]
    p = d["products"][0]
    for поле in ("id", "name", "category", "category_name", "price", "currency", "shop", "url", "image", "size_mm", "styles"):
        assert поле in p, поле                     # огледът и таблото ги ползват
    for поле in ("group", "subgroup", "colours", "materials", "dimensions", "data", "model", "added_order", "in_demo"):
        assert поле in p, поле
    # на английски — и групите, и колекциите
    _, _, тяло = заявка(сайт["port"], "GET", "/api/catalogue", заглавки={"Cookie": "lang=en"})
    en = json.loads(тяло)
    assert [g["name"] for g in en["groups"]][:2] == ["Living room", "Bedroom"]
    assert en["collections"][0]["title"] == "The Living Room Edit"


def test_любимите_на_вписания(сайт, каталог):
    порт, аз = сайт["port"], {"Cookie": сайт["cookie"], "Content-Type": "application/json"}
    assert заявка(порт, "GET", "/api/my/favourites")[0] == 401
    assert заявка(порт, "POST", "/api/my/favourites", b'{"items":["x"]}', {"Content-Type": "application/json"})[0] == 401
    assert заявка(порт, "POST", "/api/my/favourites", b'{"items":["x"]}', {"Cookie": сайт["cookie"]})[0] == 403   # не е JSON
    ид = next(i.id for i in каталог.items if i.confirmed and i.built)
    assert заявка(порт, "POST", "/api/my/favourites", json.dumps({"items": ["няма-такъв"]}).encode(), аз)[0] == 400
    status, _, тяло = заявка(порт, "POST", "/api/my/favourites", json.dumps({"items": [ид], "on": True}).encode(), аз)
    assert status == 200 and json.loads(тяло)["items"] == [ид]
    assert json.loads(заявка(порт, "GET", "/api/my/favourites", заглавки=аз)[2])["items"] == [ид]
    _, _, тяло = заявка(порт, "POST", "/api/my/favourites", json.dumps({"items": [ид], "on": False}).encode(), аз)
    assert json.loads(тяло)["items"] == []


def test_малката_снимка_е_от_голямата(сайт, monkeypatch):
    from urllib.parse import quote

    from PIL import Image

    from core import netguard, photos

    big = io.BytesIO()
    Image.new("RGB", (1400, 1000), (180, 170, 160)).save(big, "PNG")

    class Отговор(io.BytesIO):
        headers = {"Content-Type": "image/png"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    заявки = []
    monkeypatch.setattr(netguard, "public_url", lambda u: True)
    monkeypatch.setattr(netguard, "open_public", lambda req, t: (заявки.append(1), Отговор(big.getvalue()))[1])
    адрес = list(dict.fromkeys(photos.catalogue_images()))[3]
    s, h, малка = заявка(сайт["port"], "GET", "/img?u=" + quote(адрес, safe="") + "&w=480")
    assert s == 200 and max(Image.open(io.BytesIO(малка)).size) <= 480
    s, h, голяма = заявка(сайт["port"], "GET", "/img?u=" + quote(адрес, safe=""))
    assert s == 200 and max(Image.open(io.BytesIO(голяма)).size) == 900 and len(заявки) == 1   # магазинът — веднъж
    assert заявка(сайт["port"], "GET", "/img?u=" + quote(адрес, safe="") + "&w=123")[0] == 404


def test_каталогът_пуска_three_по_отпечатък(сайт):
    s, h, тяло = заявка(сайт["port"], "GET", "/catalog")
    import base64
    import hashlib
    import re

    карта = re.search(rb'<script type="importmap">(.*?)</script>', тяло, re.S).group(1)
    отпечатък = base64.b64encode(hashlib.sha256(карта).digest()).decode()
    assert f"'sha256-{отпечатък}'" in h["Content-Security-Policy"]
    assert "unsafe-inline" not in h["Content-Security-Policy"].split("style-src")[0]
    assert заявка(сайт["port"], "GET", "/demo/lib/three.module.js")[0] == 200


def test_стаите_на_плана_за_каталога(tmp_path):
    """Каталогът е на сайта, а /plans/… — на таблото: стаите идват през API, само на собственика."""
    from types import SimpleNamespace

    from core import auth

    стари = auth.DB_PATH, server.PLANS_DIR
    auth.DB_PATH, server.PLANS_DIR = tmp_path / "accounts.sqlite", tmp_path / "plans"
    try:
        _, аз = auth.register("staite@primer.bg", "parola-za-proba")
        _, друг = auth.register("drug@primer.bg", "parola-za-proba")
        ид, без_модел = "a1b2c3d4e5f6", "0f0f0f0f0f0f"
        (server.PLANS_DIR / ид).mkdir(parents=True)
        (server.PLANS_DIR / ид / "model.json").write_text(json.dumps({"rooms": [
            {"id": "R1", "name": "Спалня", "area_m2": 12.5, "label": [0, 0, 0]}, {"name": "без номер"}]}), encoding="utf-8")

        class Опашка(server.Опашка):
            def вземи(self, ид_):
                return SimpleNamespace(собственик=auth.user_id_for(аз)) if ид_ in (ид, без_модел) else None

        httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                       server.направи_обработчик(server.Данни(брой_тестове=False), Опашка()))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        порт = httpd.server_port
        бисквитка = lambda знак: {"Cookie": f"{auth.COOKIE}={знак}; lang=bg"}
        assert заявка(порт, "GET", f"/api/my/plans/{ид}/rooms")[0] == 401
        assert заявка(порт, "GET", f"/api/my/plans/{ид}/rooms", заглавки=бисквитка(друг))[0] == 404      # чужд план
        s, _, тяло = заявка(порт, "GET", f"/api/my/plans/{ид}/rooms", заглавки=бисквитка(аз))
        assert s == 200 and json.loads(тяло) == {"rooms": [{"id": "R1", "name": "Спалня", "area_m2": 12.5}]}
        assert заявка(порт, "GET", f"/api/my/plans/{без_модел}/rooms", заглавки=бисквитка(аз))[0] == 409
        httpd.shutdown()
    finally:
        auth.DB_PATH, server.PLANS_DIR = стари
