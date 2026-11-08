"""Съгласието за бисквитките (core/consent.py, web/assets/consent*.js) и
снимките на продуктите през нашия сървър (core/photos.py).

Тук: подписът, проверката на избора, инвентарът срещу кода, сървърът
(записът, подменената бисквитка, CSP, /cookies, /img). В истински браузър
(мрежата, хранилището, банерът, клавиатурата) — tests/test_consent_browser.py."""
import http.client
import io
import json
import re
import threading
import time
from pathlib import Path

import pytest

import server
from core import consent, photos

ROOT = Path(__file__).resolve().parent.parent
JS_FILES = sorted((ROOT / "web" / "assets").glob("*.js")) + sorted((ROOT / "viewer").glob("*.js")) + [ROOT / "viewer" / "viewer.html"]


@pytest.fixture(autouse=True)
def ключ(tmp_path, monkeypatch):
    monkeypatch.setattr(consent, "KEY_PATH", tmp_path / "consent.key")


# ------------------------------------------------------------------ подписът и изборът

def test_подписаният_избор_се_чете_обратно():
    стойност, състояние = consent.record({"functional": True, "action": "all"}, db_path=Path(consent.KEY_PATH).parent / "a.sqlite")
    assert consent.decode(стойност) == състояние
    assert _изправно(състояние)
    assert consent.current(f"{consent.COOKIE}={стойност}")["f"] == 1


def _изправно(s):
    return s["p"] == consent.POLICY_VERSION and s["a"] == 0 and s["m"] == 0 and len(s["i"]) == 16


def test_подменена_бисквитка_не_минава():
    стойност, _ = consent.record({"functional": False, "action": "none"}, db_path=Path(consent.KEY_PATH).parent / "a.sqlite")
    версия, тяло, подпис = стойност.split(".")
    # „разрешавам си“ функционалните, като сменя данните — подписът вече не е верен
    данни = json.loads(consent._unb64(тяло))
    данни["f"] = 1
    подменено = f"{версия}.{consent._b64(json.dumps(данни, separators=(',', ':'), sort_keys=True).encode())}.{подпис}"
    assert consent.decode(подменено) is None
    assert consent.tampered(f"{consent.COOKIE}={подменено}")
    assert consent.decode(f"1.{тяло}.{подпис[:-2]}xx") is None
    assert consent.decode("нещо") is None and consent.decode("2.a.b") is None
    assert not consent.tampered("lang=bg") and not consent.tampered(None)


def test_стара_политика_и_изтекъл_срок_питат_отново():
    стара = consent.encode({"i": "0" * 16, "p": "2020-01-01", "k": "x", "t": int(time.time()), "f": 1, "a": 0, "m": 0, "x": "all"})
    assert consent.decode(стара) and consent.current(f"{consent.COOKIE}={стара}") is None
    отдавна = time.time() - (consent.REVIEW_DAYS + 1) * 86400
    изтекла = consent.encode({"i": "0" * 16, "p": consent.POLICY_VERSION, "k": "x", "t": int(отдавна), "f": 1, "a": 0, "m": 0, "x": "all"})
    assert consent.current(f"{consent.COOKIE}={изтекла}") is None
    assert consent.current(f"{consent.COOKIE}={изтекла}", now=отдавна + 60)["f"] == 1


@pytest.mark.parametrize("избор", [
    {"analytics": True},                                     # не се използва — не може да се разреши
    {"marketing": True, "action": "custom"},
    {"functional": "да"},                                    # само булево
    {"functional": False, "action": "all"},                  # „всички“ без всичко
    {"functional": True, "action": "none"},                  # „отказ“ с нещо разрешено
    {"functional": True, "action": "грешно"},
    [],
])
def test_невалиден_избор_се_отказва(избор):
    with pytest.raises(consent.ConsentError):
        consent.normalise(избор)


def test_отделен_избор_се_записва_точно():
    assert consent.normalise({"functional": True, "action": "custom"}) == \
        {"functional": True, "analytics": False, "marketing": False, "action": "custom"}
    assert consent.normalise({}) == {"functional": False, "analytics": False, "marketing": False, "action": "custom"}


def test_записът_е_без_лични_данни_и_се_чисти(tmp_path):
    база = tmp_path / "accounts.sqlite"
    consent.record({"functional": True, "action": "all"}, db_path=база, now=time.time() - (consent.KEEP_RECORDS_DAYS + 5) * 86400)
    consent.record({"action": "none"}, db_path=база)
    import sqlite3

    con = sqlite3.connect(база)
    колони = [r[1] for r in con.execute("PRAGMA table_info(consent_log)")]
    редове = con.execute("SELECT action, functional, policy FROM consent_log").fetchall()
    con.close()
    assert колони == ["id", "created", "policy", "inventory", "action", "functional", "analytics", "marketing"]
    assert редове == [("none", 0, consent.POLICY_VERSION)]          # старият — изтрит при новия запис


def test_ключът_за_подписа_е_само_за_собственика():
    consent._key()
    assert consent.KEY_PATH.stat().st_mode & 0o077 == 0


# ------------------------------------------------------------------ инвентарът срещу кода

def _регулярни(име: str) -> list[str]:
    js = (ROOT / "web" / "assets" / "consent-store.js").read_text(encoding="utf-8")
    тяло = re.search(rf"const {име} = \[(.*?)\];", js, re.S).group(1)
    return re.findall(r"/(\^[^/]*)/", тяло)


def test_хранилището_в_js_съвпада_с_инвентара():
    inv = consent.inventory()
    for категория, име in (("necessary", "NECESSARY"), ("functional", "FUNCTIONAL")):
        от_инвентара = sorted(i["match"] for i in inv["items"] if i["category"] == категория and i["kind"] == "localStorage")
        assert sorted(_регулярни(име)) == от_инвентара, категория


def test_всеки_ключ_в_браузъра_е_в_инвентара():
    """Всяка константа с ключ за хранилището и всеки ключ, подаден на prefs, е описан в data/cookies.json."""
    шаблони = [re.compile(i["match"]) for i in consent.inventory()["items"] if i.get("match")]
    ключове = set()
    for f in JS_FILES:
        s = f.read_text(encoding="utf-8")
        ключове |= set(re.findall(r"[A-Z_]*KEY\s*=\s*'([^']+)'", s))
        ключове |= set(re.findall(r"prefs\.(?:get|set|remove)\('([^']+)'", s))
        ключове |= set(re.findall(r"return '(archistudio-[a-z-]+:)'", s))
    ключове |= {"mail-notify"}                                  # служебната поща (web/mail) — извън сайта
    assert ключове >= {"archistudio-dash-collapsed", "dometria-walk-lens", "dometria-guide-viewer"}
    без_ред = sorted(k for k in ключове if not any(ш.search(k) for ш in шаблони))
    assert not без_ред, f"добави ги в data/cookies.json: {без_ред}"


def test_никой_не_пипа_хранилището_покрай_prefs():
    for f in JS_FILES:
        if f.name in ("consent-store.js",):
            continue
        s = f.read_text(encoding="utf-8")
        assert not re.search(r"\b(?:localStorage|sessionStorage)\s*[.\[]", s), f.name
        if f.name != "i18n.js":                                    # i18n.js пише само бисквитката за езика
            assert "document.cookie" not in s or f.name == "consent.js", f.name


def test_версиите_в_js_и_на_сървъра_са_едни():
    js = (ROOT / "web" / "assets" / "consent-store.js").read_text(encoding="utf-8")
    assert re.search(r"export const POLICY = '([^']+)'", js).group(1) == consent.POLICY_VERSION
    assert int(re.search(r"export const REVIEW_DAYS = (\d+)", js).group(1)) == consent.REVIEW_DAYS


def test_всяка_бисквитка_на_сървъра_е_в_инвентара():
    from core import admin, auth, i18n, mail_web, studio_web

    имена = " ".join(i["name"] for i in consent.inventory()["items"] if i["kind"] == "cookie")
    for име in (auth.COOKIE, i18n.COOKIE, consent.COOKIE, admin.COOKIE, mail_web.COOKIE, studio_web.COOKIE):
        assert re.search(rf"\b{re.escape(име)}\b", имена), име
    assert {i["category"] for i in consent.inventory()["items"]} <= set(consent.CATEGORIES)


def test_незадължителните_без_съдържание_не_се_предлагат():
    assert consent.offered() == ["functional"]
    кат = {c["id"]: c for c in consent.inventory()["categories"]}
    assert кат["analytics"].get("unused") and кат["marketing"].get("unused") and кат["necessary"].get("always")


def test_политиката_описва_всичко_от_инвентара():
    страница = (ROOT / "web" / "cookies.html").read_text(encoding="utf-8")
    for ред in consent.inventory()["items"]:
        assert f"<code>{ред['name']}</code>" in страница.replace("&lt;", "<"), ред["name"]
        assert ред["duration"] in страница, ред["name"]


def test_настройките_са_на_всяка_страница_с_футър():
    for f in sorted((ROOT / "web").glob("*.html")):
        s = f.read_text(encoding="utf-8")
        if "<footer" in s and f.name not in ("discord.html",):
            assert "data-cookie-settings" in s, f.name
            assert re.search(r'src="/assets/(site|consent|upload|catalog|home)\.js"', s) or "report.js" in s, f.name
    assert "data-cookie-settings" in (ROOT / "web" / "upload.html").read_text(encoding="utf-8")


def test_снимките_не_се_теглят_от_магазините_в_страниците():
    """Всяка снимка на продукт минава през photo() — в каталога, началото, таблото и огледа."""
    for f in JS_FILES:
        s = f.read_text(encoding="utf-8")
        assert not re.search(r"<img[^>]*referrerpolicy", s), f.name          # снимка направо от магазина
        # само снимките на продукти (от магазините); колекциите са наши файлове в /assets
        for m in re.finditer(r"(?:src=\"\$\{text\(|url\(&quot;\$\{esc\(|'url\(\"' \+ |url\(&quot;' \+ )([^)]*?(?:\bp|product|option)\.image)\b", s):
            assert "photo(" in m.group(0), (f.name, m.group(0))


# ------------------------------------------------------------------ сървърът

@pytest.fixture(scope="module")
def сайт(tmp_path_factory):
    from core import auth

    папка = tmp_path_factory.mktemp("consent")
    стари = auth.DB_PATH, server.PLANS_DIR, photos.CACHE
    auth.DB_PATH, server.PLANS_DIR = папка / "accounts.sqlite", папка / "plans"
    photos.CACHE = папка / "img"
    httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                   server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()
    auth.DB_PATH, server.PLANS_DIR, photos.CACHE = стари


def заявка(порт, метод, път, тяло=None, заглавки=None):
    c = http.client.HTTPConnection("127.0.0.1", порт, timeout=30)
    c.request(метод, път, body=тяло, headers=заглавки or {})
    r = c.getresponse()
    return r.status, r.getheaders(), r.read()


def бисквитки(заглавки):
    return [v for k, v in заглавки if k.lower() == "set-cookie"]


def test_изборът_се_записва_само_от_нашите_страници(сайт):
    json_ = {"Content-Type": "application/json"}
    assert заявка(сайт, "POST", "/api/consent", b'{"action":"none"}')[0] == 403                    # не е JSON
    assert заявка(сайт, "POST", "/api/consent", b'{"action":"none"}', {**json_, "Origin": "https://evil.example"})[0] == 403
    status, _, тяло = заявка(сайт, "POST", "/api/consent", b'{"analytics":true}', json_)
    assert status == 400
    status, заглавки, тяло = заявка(сайт, "POST", "/api/consent", b'{"functional":true,"action":"all"}', json_)
    assert status == 200 and json.loads(тяло)["consent"]["f"] == 1
    [бисквитка] = бисквитки(заглавки)
    assert бисквитка.startswith(f"{consent.COOKIE}=1.") and "SameSite=Lax" in бисквитка and "HttpOnly" not in бисквитка
    assert f"Max-Age={consent.REVIEW_DAYS * 86400}" in бисквитка
    стойност = бисквитка.split(";")[0].split("=", 1)[1]
    # валидната остава; подменената се трие при следващата страница
    assert not [b for b in бисквитки(заявка(сайт, "GET", "/cookies", заглавки={"Cookie": f"{consent.COOKIE}={стойност}"})[1])
                if b.startswith(consent.COOKIE)]
    подменена = стойност[:-3] + "abc"
    изтрити = бисквитки(заявка(сайт, "GET", "/cookies", заглавки={"Cookie": f"{consent.COOKIE}={подменена}"})[1])
    assert any(b.startswith(f"{consent.COOKIE}=;") and "Max-Age=0" in b for b in изтрити)


def test_страниците_пускат_само_наши_скриптове(сайт):
    for път in ("/", "/cookies", "/privacy", "/catalog", "/terms"):
        status, заглавки, _ = заявка(сайт, "GET", път)
        csp = dict((k.lower(), v) for k, v in заглавки).get("content-security-policy", "")
        # само наши скриптове; вградената карта на модулите (каталогът) — по отпечатък, без 'unsafe-inline'
        assert status == 200 and re.search(r"script-src 'self'( 'sha256-[A-Za-z0-9+/=]+')*;", csp), път
        assert "img-src 'self' data: blob:;" in csp and "object-src 'none'" in csp and "'unsafe-inline';" not in csp.split("style-src")[0], път


def test_инвентарът_за_панела_е_преведен(сайт):
    status, _, тяло = заявка(сайт, "GET", "/api/cookies", заглавки={"Cookie": "lang=en"})
    данни = json.loads(тяло)
    assert status == 200 and данни["offered"] == ["functional"] and данни["policy"] == consent.POLICY_VERSION
    assert "match" not in данни["items"][0]
    assert not re.search("[а-яА-Я]", json.dumps([данни["categories"], данни["items"]], ensure_ascii=False))
    assert [c["name"] for c in данни["categories"]] == ["Necessary", "Functional", "Analytics", "Marketing"]


def test_политиката_е_в_картата_на_сайта(сайт):
    _, _, тяло = заявка(сайт, "GET", "/sitemap.xml")
    assert b"/cookies</loc>" in тяло
    _, _, страница = заявка(сайт, "GET", "/cookies", заглавки={"Cookie": "lang=bg"})
    assert "Политика за бисквитките".encode() in страница and b"data-cookie-settings" in страница


def _снимка_png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1200, 800), (200, 180, 160)).save(buf, "PNG")
    return buf.getvalue()


class _Отговор(io.BytesIO):
    def __init__(self, данни, вид):
        super().__init__(данни)
        self.headers = {"Content-Type": вид}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_снимката_на_продукт_минава_през_нас(сайт, monkeypatch):
    from core import netguard

    снимки = list(dict.fromkeys(photos.catalogue_images()))
    адрес = снимки[0]
    видени = []
    monkeypatch.setattr(netguard, "public_url", lambda u: True)
    monkeypatch.setattr(netguard, "open_public", lambda req, t: (видени.append(req.full_url), _Отговор(_снимка_png(), "image/png"))[1])
    from urllib.parse import quote

    status, заглавки, тяло = заявка(сайт, "GET", "/img?u=" + quote(адрес, safe=""))
    assert status == 200 and тяло[:4] == b"RIFF" and dict(заглавки)["Content-Type"] == "image/webp"
    from PIL import Image

    assert max(Image.open(io.BytesIO(тяло)).size) <= photos.MAX_EDGE
    assert заявка(сайт, "GET", "/img?u=" + quote(адрес, safe=""))[0] == 200 and видени == [адрес]   # второто — от кеша
    # чужд сървър, вътрешен адрес, не-снимка — не
    for лош in ("https://evil.example/a.jpg", "http://127.0.0.1:8090/", "file:///etc/passwd", ""):
        assert заявка(сайт, "GET", "/img?u=" + quote(лош, safe=""))[0] == 404, лош
    monkeypatch.setattr(netguard, "open_public", lambda req, t: _Отговор(b"<html>", "text/html"))
    assert заявка(сайт, "GET", "/img?u=" + quote(снимки[1], safe=""))[0] == 404
