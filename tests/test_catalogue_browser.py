"""Каталогът в истински браузър (Playwright): търсене, филтри, подреждане,
продуктът с 3D модела, сравнение, любими и „Добави в апартамента“ до
примерния апартамент. Снимките на продуктите не се теглят от магазините."""
import io
import threading

import pytest

pw = pytest.importorskip("playwright.sync_api")

import server  # noqa: E402
from core import auth, consent, photos  # noqa: E402


@pytest.fixture(scope="module")
def сайт(tmp_path_factory):
    папка = tmp_path_factory.mktemp("catalogue-browser")
    стари = (auth.DB_PATH, server.PLANS_DIR, consent.KEY_PATH, photos.get)
    auth.DB_PATH, server.PLANS_DIR, consent.KEY_PATH = папка / "accounts.sqlite", папка / "plans", папка / "consent.key"
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (210, 200, 190)).save(buf, "WEBP")
    photos.get = lambda url, timeout=15, edge=900: buf.getvalue() if photos.allowed(url) else None
    httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                   server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    auth.DB_PATH, server.PLANS_DIR, consent.KEY_PATH, photos.get = стари


@pytest.fixture(scope="module")
def браузър():
    with pw.sync_playwright() as p:
        b = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        yield b
        b.close()


@pytest.fixture
def страница(браузър, сайт):
    ctx = браузър.new_context(viewport={"width": 1440, "height": 900})
    ctx.add_cookies([{"name": "lang", "value": "bg", "url": сайт}])
    page = ctx.new_page()
    page.грешки = []
    page.on("pageerror", lambda e: page.грешки.append(str(e)))
    page.goto(сайт + "/catalog", wait_until="networkidle")
    page.locator(".ck-banner [data-ck='all']").click()            # с функционалните — любимите се пазят
    page.locator(".ck-banner").wait_for(state="detached")
    yield page
    ctx.close()


def брой(page):
    return int(page.locator(".cg-count").inner_text().split()[0])


def test_търсене_филтри_и_подреждане(страница):
    page = страница
    общо = брой(page)
    assert общо > 150 and page.locator(".cg-card").count() == 24          # на порции
    page.fill("#cg-q", "диван")
    page.locator("#cg-suggest .cg-sg").first.wait_for()         # предложенията идват докато се пише
    page.locator("#cg-q").press("Enter")
    for _ in range(50):                            # CSP не пуска wait_for_function с низ — чакаме отвън
        if брой(page) < 30:
            break
        page.wait_for_timeout(100)
    дивани = брой(page)
    assert 0 < дивани < 30 and "диван" in page.locator(".cg-card .cg-name").first.inner_text().lower()
    page.click(".cg-q-clear")
    page.locator("#cg-rooms [data-room='bathroom']").click()
    page.wait_for_timeout(300)
    assert 0 < брой(page) < общо and page.locator("#cg-browse-h").inner_text() == "Баня"
    page.select_option("#cg-sort", "price-asc")
    page.wait_for_timeout(300)
    цени = [float(x.replace("€", "").replace(" ", "").replace(",", ".")) for x in page.locator(".cg-price").all_inner_texts()[:6]]
    assert цени == sorted(цени)
    page.locator("#cg-chips .cg-chip").first.click()             # махане на избрания филтър от лентата
    page.wait_for_timeout(300)
    assert брой(page) == общо
    assert not page.грешки, page.грешки


def test_продуктът_3d_и_сравнение(страница):
    page = страница
    page.locator(".cg-card [data-open]").first.click()
    sheet = page.locator("#cg-sheet")
    sheet.wait_for(state="visible")
    assert "#p=" in page.url
    магазин = sheet.locator("a.cg-btn[target=_blank]")
    assert магазин.get_attribute("href").startswith("https://")      # „Виж в магазина“ — истинската страница
    sheet.locator("[data-view='3d']").click()
    sheet.locator("canvas").wait_for(timeout=30000)
    page.keyboard.press("Escape")
    sheet.wait_for(state="hidden")
    assert "#p=" not in page.url
    for i in range(2):
        card = page.locator(".cg-card").nth(i)
        card.hover()
        card.locator("[data-act='compare']").click()
    page.locator("[data-compare-open]").click()
    page.locator("#cg-compare .cg-ctable").wait_for()
    assert page.locator("#cg-compare thead .cg-cprod").count() == 2
    assert not page.грешки, page.грешки


def test_любимите_се_пазят(страница, сайт):
    page = страница
    card = page.locator(".cg-card").first
    ид = card.get_attribute("data-id")
    card.hover()
    card.locator("[data-act='fav']").click()
    assert page.locator("[data-cg='fav-count']").inner_text() == "1"
    page.reload(wait_until="networkidle")
    assert page.locator("[data-cg='fav-count']").inner_text() == "1"
    page.locator(".cg-fav-toggle").click()
    page.wait_for_timeout(300)
    assert [c.get_attribute("data-id") for c in page.locator(".cg-card").all()] == [ид]


def test_колекция_филтрира(страница):
    page = страница
    page.locator(".cg-colcard").nth(1).click()
    page.wait_for_timeout(300)
    assert брой(page) >= 3 and page.locator(".cg-chip").count() >= 1


def test_добави_в_примерния_апартамент(страница):
    page = страница
    card = page.locator(".cg-card").first
    име = card.locator(".cg-name").inner_text()
    card.locator("[data-act='add']").click()
    dlg = page.locator("#cg-add")
    dlg.wait_for(state="visible")
    dlg.locator("select[name=room] option[value]").first.wait_for(state="attached")
    dlg.locator("button[type='submit']").click()
    page.wait_for_url("**/demo/viewer.html?add=*", timeout=20000)
    # огледът поставя предмета, избира го и чисти адреса
    page.wait_for_function("!location.search.includes('add=')", timeout=120000)
    page.wait_for_function("document.getElementById('productName').textContent.trim().length > 0", timeout=60000)
    assert page.locator("#productName").inner_text().strip() == име.strip()   # поставеният продукт е избран
