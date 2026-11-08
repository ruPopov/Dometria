"""Бисквитките в истински браузър (Playwright, Chromium): банерът, панелът,
хранилището, мрежата и клавиатурата. Сървърът е в този процес, с временна
база и ключ; снимките на продуктите не се теглят от магазините (подменени).

Без Playwright тестовете се пропускат."""
import io
import json
import threading
import time
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")

import server  # noqa: E402
from core import auth, consent, photos  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ФУНКЦИОНАЛЕН = "archistudio-dash-collapsed"


@pytest.fixture(scope="module")
def сайт(tmp_path_factory):
    папка = tmp_path_factory.mktemp("consent-browser")
    стари = (auth.DB_PATH, server.PLANS_DIR, consent.KEY_PATH, photos.get)
    auth.DB_PATH, server.PLANS_DIR, consent.KEY_PATH = папка / "accounts.sqlite", папка / "plans", папка / "consent.key"
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (210, 200, 190)).save(buf, "WEBP")
    photos.get = lambda url, timeout=15: buf.getvalue() if photos.allowed(url) else None   # без магазините
    _, знак = auth.register("bisk@primer.bg", "parola-za-proba")
    # разходката из таблото — видяна, иначе при нов профил тя се отваря и затваря менюто на профила
    auth.update_profile(auth.user_id_for(знак), prefs={"guide_dashboard": "done"})
    httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                   server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield {"url": f"http://127.0.0.1:{httpd.server_port}", "token": знак}
    httpd.shutdown()
    auth.DB_PATH, server.PLANS_DIR, consent.KEY_PATH, photos.get = стари


@pytest.fixture(scope="module")
def браузър():
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


class Страница:
    """Една страница с наблюдение: всяка заявка, грешките и CSP нарушенията."""

    def __init__(self, браузър, сайт, ширина=1366, височина=860, вход=False, език="bg"):
        self.сайт = сайт
        self.ctx = браузър.new_context(viewport={"width": ширина, "height": височина})
        бисквитки = [{"name": "lang", "value": език, "url": сайт["url"]}]
        if вход:
            бисквитки.append({"name": auth.COOKIE, "value": сайт["token"], "url": сайт["url"]})
        self.ctx.add_cookies(бисквитки)
        self.page = self.ctx.new_page()
        self.заявки, self.грешки = [], []
        self.page.on("request", lambda r: self.заявки.append(r.url))
        self.page.on("pageerror", lambda e: self.грешки.append(str(e)))
        self.page.on("console", lambda m: m.type == "error" and self.грешки.append(m.text))

    def отвори(self, път):
        self.page.goto(self.сайт["url"] + път, wait_until="networkidle")
        self.page.wait_for_timeout(300)
        return self.page

    def хранилище(self):
        return self.page.evaluate("Object.keys(localStorage)")

    def съгласие(self):
        for b in self.ctx.cookies():
            if b["name"] == consent.COOKIE:
                return consent.decode(b["value"])
        return None

    def чужди(self):
        return [u for u in self.заявки if not u.startswith((self.сайт["url"], "data:", "blob:"))]

    def затвори(self):
        self.ctx.close()


@pytest.fixture
def страница(браузър, сайт):
    отворени = []

    def нова(**kw):
        s = Страница(браузър, сайт, **kw)
        отворени.append(s)
        return s
    yield нова
    for s in отворени:
        s.затвори()


def опитай_да_запишеш(page):
    return page.evaluate(f"""async () => {{
      const m = await import('/assets/consent-store.js');
      m.prefs.set('{ФУНКЦИОНАЛЕН}', '1');
      return localStorage.getItem('{ФУНКЦИОНАЛЕН}');
    }}""")


# ------------------------------------------------------------------ 1, 2, 16: първото посещение

def test_първо_посещение_банер_и_нищо_незадължително(страница):
    s = страница()
    page = s.отвори("/")
    банер = page.locator(".ck-banner")
    assert банер.is_visible()
    assert банер.get_by_role("button", name="Приемане на всички").is_visible()
    assert банер.get_by_role("button", name="Отказ от незадължителните").is_visible()
    # двата бутона са еднакви — един клас, една големина
    a, r = банер.locator('[data-ck="all"]'), банер.locator('[data-ck="none"]')
    assert a.get_attribute("class") == r.get_attribute("class")
    assert abs(a.bounding_box()["height"] - r.bounding_box()["height"]) < 1
    assert s.съгласие() is None and s.хранилище() == []
    assert опитай_да_запишеш(page) is None                       # без съгласие — нищо
    assert [b["name"] for b in s.ctx.cookies()] == ["lang"]
    # навигацията не е съгласие
    page.mouse.wheel(0, 2400)
    page.wait_for_timeout(300)
    s.отвори("/catalog")
    assert page.locator(".ck-banner").is_visible() and s.съгласие() is None
    assert not s.чужди(), s.чужди()
    assert not [g for g in s.грешки if "Content Security Policy" in g], s.грешки


@pytest.mark.parametrize("път", ["/", "/catalog", "/cookies", "/privacy", "/demo/viewer.html"])
def test_никакви_заявки_към_чужди_сайтове(страница, път):
    s = страница()
    s.отвори(път)
    s.page.wait_for_timeout(800 if "viewer" in път else 200)
    assert not s.чужди(), s.чужди()
    assert not [g for g in s.грешки if "Content Security Policy" in g], s.грешки


# ------------------------------------------------------------------ 3, 4, 6: приемане и отказ

def test_приемане_на_всички(страница):
    s = страница()
    page = s.отвори("/")
    page.locator('.ck-banner [data-ck="all"]').click()
    page.locator(".ck-banner").wait_for(state="detached")
    състояние = s.съгласие()
    assert състояние["f"] == 1 and състояние["a"] == 0 and състояние["m"] == 0 and състояние["x"] == "all"
    assert опитай_да_запишеш(page) == "1"
    s.отвори("/")                                                  # и след презареждане
    assert page.locator(".ck-banner").count() == 0
    assert page.evaluate(f"localStorage.getItem('{ФУНКЦИОНАЛЕН}')") == "1"


def test_отказ_пази_само_необходимото(страница):
    s = страница()
    page = s.отвори("/")
    page.locator('.ck-banner [data-ck="none"]').click()
    page.locator(".ck-banner").wait_for(state="detached")
    състояние = s.съгласие()
    assert (състояние["f"], състояние["a"], състояние["m"], състояние["x"]) == (0, 0, 0, "none")
    assert опитай_да_запишеш(page) is None
    s.отвори("/?lang=en")                                          # езикът — необходим, работи
    assert {b["name"]: b["value"] for b in s.ctx.cookies()}["lang"] == "en"
    assert page.locator(".ck-banner").count() == 0


# ------------------------------------------------------------------ 5, 7, 8, 9, 10, 11: настройките

def test_настройки_отделен_избор_и_оттегляне(страница):
    s = страница()
    page = s.отвори("/")
    page.locator('.ck-banner [data-ck="settings"]').click()
    диалог = page.locator("dialog.ck-dialog")
    диалог.wait_for(state="visible")
    превключвател = диалог.locator('.ck-switch[data-cat="functional"]')
    assert превключвател.get_attribute("aria-checked") == "false"     # нищо не е избрано предварително
    assert диалог.locator('.ck-switch[data-locked="1"]').get_attribute("aria-checked") == "true"
    assert диалог.locator('.ck-switch[data-cat="analytics"]').count() == 0   # не се използва — без превключвател
    превключвател.click()
    диалог.locator('[data-ck="save"]').click()
    page.locator("dialog.ck-dialog").wait_for(state="hidden")
    assert s.съгласие()["f"] == 1
    # една външна услуга, вързана към „функционални“ — тръгва и спира с избора
    page.evaluate("""async () => {
      const m = await import('/assets/consent-store.js');
      window.__услуга = 'спряна';
      m.whenAllowed('functional', () => { window.__услуга = 'работи'; }, () => { window.__услуга = 'спряна'; });
    }""")
    assert page.evaluate("window.__услуга") == "работи"
    assert опитай_да_запишеш(page) == "1"
    # оттегляне — от връзката долу на страницата, без презареждане
    page.locator("footer [data-cookie-settings]").first.click()
    диалог.wait_for(state="visible")
    assert превключвател.get_attribute("aria-checked") == "true"
    превключвател.click()
    диалог.locator('[data-ck="save"]').click()
    page.locator("dialog.ck-dialog").wait_for(state="hidden")
    assert s.съгласие()["f"] == 0
    assert s.хранилище() == [] and page.evaluate("window.__услуга") == "спряна"
    assert опитай_да_запишеш(page) is None


def test_връзката_в_политиката_и_в_таблото(страница):
    s = страница()
    page = s.отвори("/cookies#nastroiki-biskvitki")                # без JS води тук; с JS отваря панела
    page.locator("dialog.ck-dialog").wait_for(state="visible")
    page.keyboard.press("Escape")
    assert not page.locator("dialog.ck-dialog").is_visible()
    s2 = страница(вход=True)
    page = s2.отвори("/upload#tablo")
    page.locator('.ck-banner [data-ck="none"]').click()
    page.locator(".ck-banner").wait_for(state="detached")
    page.locator(".dash-account-btn").click()
    page.locator(".dash-account-menu [data-cookie-settings]").click()
    page.locator("dialog.ck-dialog").wait_for(state="visible")
    # свиването на лентата без съгласие не се помни
    page.keyboard.press("Escape")
    page.locator(".dash-collapse").click()
    assert ФУНКЦИОНАЛЕН not in s2.хранилище()


def test_оттеглянето_трие_старо_незадължително(страница):
    """Записано отпреди (или от друг код) — трие се, щом няма съгласие."""
    s = страница()
    page = s.отвори("/privacy")
    page.evaluate(f"localStorage.setItem('{ФУНКЦИОНАЛЕН}', '1'); localStorage.setItem('archistudio-edits:/demo:modern', '{{}}')")
    s.отвори("/privacy")
    assert s.хранилище() == ["archistudio-edits:/demo:modern"]     # промените в огледа са необходими — остават


# ------------------------------------------------------------------ 13: нова версия, подменена бисквитка

def test_нова_политика_и_подменен_избор_питат_отново(страница, сайт):
    s = страница()
    стара = consent.encode({"i": "0" * 16, "p": "2026-01-01", "k": "x", "t": int(time.time()), "f": 1, "a": 0, "m": 0, "x": "all"})
    s.ctx.add_cookies([{"name": consent.COOKIE, "value": стара, "url": сайт["url"]}])
    page = s.отвори("/")
    assert page.locator(".ck-banner").is_visible()
    assert опитай_да_запишеш(page) is None
    # „разрешено“ на ръка, без нашия подпис — сървърът я трие, банерът пита
    тяло = consent._b64(json.dumps({"i": "1" * 16, "p": consent.POLICY_VERSION, "k": "x", "t": int(time.time()),
                                     "f": 1, "a": 0, "m": 0, "x": "all"}, separators=(",", ":"), sort_keys=True).encode())
    s.ctx.add_cookies([{"name": consent.COOKIE, "value": f"1.{тяло}.подпис", "url": сайт["url"]}])
    s.отвори("/catalog")
    assert s.съгласие() is None and page.locator(".ck-banner").is_visible()


# ------------------------------------------------------------------ 14, 15: телефон и клавиатура

def test_на_телефона(страница):
    s = страница(ширина=390, височина=844)
    page = s.отвори("/")
    банер = page.locator(".ck-banner").bounding_box()
    assert банер["x"] >= 0 and банер["x"] + банер["width"] <= 390 and банер["y"] + банер["height"] <= 844
    for b in ("all", "none", "settings"):
        бокс = page.locator(f'.ck-banner [data-ck="{b}"]').bounding_box()
        assert бокс["height"] >= 44 and бокс["y"] + бокс["height"] <= 844, b
    assert page.evaluate("document.documentElement.scrollWidth") <= 390
    page.locator('.ck-banner [data-ck="settings"]').click()
    page.locator("dialog.ck-dialog").wait_for(state="visible")
    диалог = page.locator("dialog.ck-dialog").bounding_box()
    assert диалог["width"] <= 390 and диалог["height"] <= 844
    assert page.locator('dialog [data-ck="all"]').is_visible()


def test_с_клавиатурата(страница):
    s = страница()
    page = s.отвори("/")
    стигнати = []
    for _ in range(4):
        page.keyboard.press("Tab")
        стигнати.append(page.evaluate("document.activeElement.closest('.ck-banner') ? document.activeElement.textContent.trim() : document.activeElement.className"))
    assert "Приемане на всички" in стигнати, стигнати                # банерът е сред първите стъпки
    page.locator('.ck-banner [data-ck="settings"]').focus()
    page.keyboard.press("Enter")
    page.locator("dialog.ck-dialog").wait_for(state="visible")
    page.wait_for_timeout(200)
    фокус = page.evaluate("document.activeElement.getAttribute('data-cat')")
    assert фокус == "functional"
    page.keyboard.press("Space")
    assert page.locator('.ck-switch[data-cat="functional"]').get_attribute("aria-checked") == "true"
    page.keyboard.press("Escape")                                    # затваря, без да записва
    assert not page.locator("dialog.ck-dialog").is_visible()
    assert s.съгласие() is None
    assert page.evaluate("document.activeElement.dataset.ck") == "settings"   # фокусът се връща
