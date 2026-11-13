"""Скенерът в истински браузър (Playwright, Chromium в режим на телефон): от страницата
/scan през отбелязванията до плана в 3D, и прегледът на живо на „компютъра“.

Камерата е фалшивата на Chromium, а наклонът на телефона се подава като събития
deviceorientation — ъглите, които би дал телефон в известна стая (както в
test_scan.py). Това проверява целия път в браузъра и на сървъра; истинският
сензор на телефона се пробва на самия телефон. Без Playwright се пропуска."""
import json
import math
import os
import threading
import time

import pytest

pw = pytest.importorskip("playwright.sync_api")

import server  # noqa: E402
from core import auth, scan  # noqa: E402

H, РЪКА = 1400.0, scan.РЪКА_MM
КАДРИ = os.environ.get("SCAN_SHOTS")          # папка за снимки на екраните (по желание)
СТАЯ = [(0, 0), (5200, 0), (5200, 3400), (2600, 3400), (2600, 4800), (0, 4800)]
ЧОВЕК, ЗАВЪРТАНЕ = (1800, 1500), 37.0


def към(x, y, z):
    """Ъглите на телефона, при които кръстчето сочи към точката (виж test_scan.ъгли_към)."""
    x, y = x - ЧОВЕК[0], y - ЧОВЕК[1]
    a = math.radians(-ЗАВЪРТАНЕ)
    x, y = x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)
    ex, ey = x / math.hypot(x, y), y / math.hypot(x, y)
    for _ in range(4):
        dx, dy, dz = x - РЪКА * ex, y - РЪКА * ey, z - H
        r = math.hypot(dx, dy)
        ex, ey = dx / r, dy / r
    n = math.sqrt(dx * dx + dy * dy + dz * dz)
    return {"alpha": math.degrees(math.atan2(-dx / n, dy / n)), "beta": math.degrees(math.acos(-dz / n)), "gamma": 0.0}


@pytest.fixture(scope="module")
def сайт(tmp_path_factory):
    папка = tmp_path_factory.mktemp("scan-browser")
    стари = (auth.DB_PATH, server.PLANS_DIR, scan.SCANS)
    auth.DB_PATH, server.PLANS_DIR, scan.SCANS = папка / "accounts.sqlite", папка / "plans", папка / "scans"
    _, знак = auth.register("skaner@primer.bg", "parola-za-proba")
    auth.update_profile(auth.user_id_for(знак), prefs={"guide_dashboard": "done"})
    httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                   server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield {"url": f"http://127.0.0.1:{httpd.server_port}", "token": знак, "plans": папка / "plans"}
    httpd.shutdown()
    auth.DB_PATH, server.PLANS_DIR, scan.SCANS = стари


def test_от_сканирането_до_3d_плана(сайт):
    with pw.sync_playwright() as p:
        b = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        бисквитки = [{"name": "lang", "value": "bg", "url": сайт["url"]},
                     {"name": auth.COOKIE, "value": сайт["token"], "url": сайт["url"]}]
        телефон = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, bypass_csp=True,
                                permissions=["camera", "accelerometer", "gyroscope", "magnetometer"])
        телефон.add_cookies(бисквитки)
        компютър = b.new_context(viewport={"width": 1366, "height": 860}, bypass_csp=True)   # само за проверките на теста
        компютър.add_cookies(бисквитки)
        грешки = []
        t = телефон.new_page()
        t.on("pageerror", lambda e: грешки.append(str(e)))
        t.on("console", lambda m: грешки.append(m.text) if m.type == "error" else None)
        к = компютър.new_page()
        к.on("pageerror", lambda e: грешки.append(str(e)))
        к.goto(сайт["url"] + "/scan")                              # компютърът: гледа, не сканира
        к.wait_for_selector("#watch:not([hidden])")

        t.goto(сайт["url"] + "/scan?phone=1&manual")
        if КАДРИ:
            t.screenshot(path=f"{КАДРИ}/1-start.png")
        t.click('[data-ck="none"]')                                # лентата за бисквитките — отговорено на началния екран
        t.fill("#s-name", "Пробен дом")
        t.select_option("#s-room", "Дневна")
        t.fill("#s-height", "140")
        t.click("#start-go")
        t.wait_for_selector("#live:not([hidden])")
        assert t.evaluate("document.querySelector('#cam').srcObject !== null")      # камерата е тръгнала

        # „сензорът“: подава текущия наклон непрекъснато, както телефонът (на ~30 ms)
        t.evaluate("""() => { window.__a = null; setInterval(() => { if (window.__a)
            window.dispatchEvent(new DeviceOrientationEvent('deviceorientation', window.__a)); }, 30); }""")

        def отбележи(ъгли, бутон="#mark"):
            t.evaluate("a => { window.__a = a; }", ъгли)
            t.wait_for_timeout(450)                               # старите показания изтичат (прозорецът е 0,35 s)
            t.wait_for_function("document.querySelector('.scan-cross').classList.contains('steady')")
            with t.expect_response(lambda r: "/mark" in r.url) as отговор:
                t.click(бутон)
            assert отговор.value.status == 200, отговор.value.text()
            t.wait_for_function("!document.querySelector('#mark').disabled || document.querySelector('#modes') !== null")

        # разстоянието под кръстчето — живо, преди отбелязването
        t.evaluate("a => { window.__a = a; }", към(5200, 0, 0))
        t.wait_for_function("document.querySelector('#read-dist').textContent.includes('3,')")     # ~3,7 м до ъгъла

        for i, (x, y) in enumerate(СТАЯ):
            отбележи(към(x, y, 0))
            if i == 0:
                assert "таван" in t.inner_text("#step-title").lower()
                отбележи(към(x, y, 2650))
        к.wait_for_function("document.querySelector('#watch-info').textContent.includes('6')")      # на живо: 6 ъгъла
        if КАДРИ:
            t.screenshot(path=f"{КАДРИ}/2-corners.png")
        with t.expect_response(lambda r: "/mark" in r.url):
            t.click("#next")                                                                    # „Затвори стаята“
        t.wait_for_selector("#modes:not([hidden])")

        t.click('#modes [data-mode="opening"]')
        отбележи(към(3000, 0, 0))
        отбележи(към(3900, 0, 2050))
        t.click('#modes [data-mode="furniture"]')
        t.click('#cats [data-cat="sofa"]')
        отбележи(към(900, 1800, 0))
        отбележи(към(900, 4000, 0))
        отбележи(към(900, 2900, 850))

        if КАДРИ:
            t.screenshot(path=f"{КАДРИ}/3-furniture.png")
            к.screenshot(path=f"{КАДРИ}/5-desktop-live.png")
        t.click('#modes [data-mode="check"]')
        t.wait_for_selector("#check:not([hidden])")
        if КАДРИ:
            t.screenshot(path=f"{КАДРИ}/4-check.png", full_page=True)
        стени = t.inner_text("#walls")
        assert "5,20" in стени and "1,40" in стени and "4,80" in стени             # дължините в метри
        к.wait_for_function("document.querySelector('#watch-info').textContent.includes('21.3')")   # площта на живо
        with t.expect_navigation():
            t.click("#finish")
        assert "/upload#plan/" in t.url
        ид = t.url.rsplit("/", 1)[-1]
        b.close()
    assert not грешки, грешки

    край = time.time() + 300                                        # строежът в опашката
    while time.time() < край:
        състояние = json.loads((сайт["plans"] / ид / "status.json").read_text(encoding="utf-8"))
        if състояние["етап"] in ("готово", "грешка"):
            break
        time.sleep(1)
    assert състояние["етап"] == "готово", състояние.get("грешка")
    assert състояние["резултат"]["area_m2"] == pytest.approx(21.3, abs=0.5)
    модел = json.loads((сайт["plans"] / ид / "model.json").read_text(encoding="utf-8"))
    стил = модел["styles"]["modern"]
    assert стил["scanned"] is True
    диван, = [i for i in стил["items"] if i.get("scan")]
    assert диван["category"] == "sofa" and диван["scan"]["measured_mm"] == pytest.approx([2200, 900, 850], abs=8)
    assert (сайт["plans"] / ид / "scan.json").exists()              # суровото сканиране остава
    assert (scan.SCANS / json.loads((сайт["plans"] / ид / "scan.json").read_text())["id"] / "f01.jpg").exists()   # кадърът на мебелта
    if КАДРИ:                                                    # готовият план в огледа
        with pw.sync_playwright() as p:
            b = p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader"])
            c = b.new_context(viewport={"width": 1366, "height": 860})
            c.add_cookies([{"name": "lang", "value": "bg", "url": сайт["url"]},
                           {"name": auth.COOKIE, "value": сайт["token"], "url": сайт["url"]}])
            v = c.new_page()
            v.goto(сайт["url"] + f"/plans/{ид}/viewer.html")
            v.wait_for_timeout(15000)
            v.screenshot(path=f"{КАДРИ}/6-viewer.png")
            b.close()
