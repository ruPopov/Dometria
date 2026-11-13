"""Автоматичното сканиране в истински браузър (Playwright, Chromium като телефон).

Телефонът „се върти“ — подават се събития deviceorientation, както при бавно завъртане
на място; страницата сама снима и праща кадрите. Камерата е фалшивата на Chromium, а
дълбочината идва от лъчево проследяване на известна стая (както в test_scan3d.py) —
мрежата се пробва отделно. Проверява се целият път: кадрите, моделът на живо на телефона
и на компютъра, „Готово“, проверката и строежът в 3D. Без Playwright се пропуска."""
import importlib.util
import json
import os
import threading
import time
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")

import server  # noqa: E402
from core import auth, scan, scan3d  # noqa: E402

_spec = importlib.util.spec_from_file_location("_scan3d_сцена", Path(__file__).with_name("test_scan3d.py"))
сцена_ = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(сцена_)
КАДРИ = os.environ.get("SCAN_SHOTS")


@pytest.fixture(scope="module")
def сайт(tmp_path_factory):
    папка = tmp_path_factory.mktemp("scan3d-browser")
    стари = (auth.DB_PATH, server.PLANS_DIR, scan.SCANS, scan3d.дълбочина)
    истински_адрес, auth.app_url = auth.app_url, lambda: ""     # QR кодът сочи към пробния сървър
    auth.DB_PATH, server.PLANS_DIR, scan.SCANS = папка / "accounts.sqlite", папка / "plans", папка / "scans"
    scan3d.дълбочина = сцена_.фалшива_мрежа(*сцена_.сцена(сцена_.СТАЯ, [сцена_.ДИВАН, сцена_.МАСА]), шум=0.01)
    _, знак = auth.register("skaner3d@primer.bg", "parola-za-proba")
    auth.update_profile(auth.user_id_for(знак), prefs={"guide_dashboard": "done"})
    _, друг = auth.register("drug@primer.bg", "parola-za-proba")           # телефонът е влязъл в друг профил
    httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                   server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield {"url": f"http://127.0.0.1:{httpd.server_port}", "token": знак, "other": друг, "plans": папка / "plans"}
    httpd.shutdown()
    auth.DB_PATH, server.PLANS_DIR, scan.SCANS, scan3d.дълбочина = стари
    auth.app_url = истински_адрес


def test_телефонът_сам_снима_и_моделът_расте(сайт):
    with pw.sync_playwright() as p:
        b = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                                    "--use-gl=swiftshader", "--enable-unsafe-swiftshader"])
        бисквитки = [{"name": "lang", "value": "bg", "url": сайт["url"]},
                     {"name": auth.COOKIE, "value": сайт["token"], "url": сайт["url"]}]
        телефон = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, bypass_csp=True,
                                permissions=["camera", "accelerometer", "gyroscope", "magnetometer"])
        телефон.add_cookies([бисквитки[0], {"name": auth.COOKIE, "value": сайт["other"], "url": сайт["url"]}])
        компютър = b.new_context(viewport={"width": 1366, "height": 860}, bypass_csp=True)
        компютър.add_cookies(бисквитки)
        грешки = []
        t = телефон.new_page()
        t.on("pageerror", lambda e: грешки.append(str(e)))
        t.on("console", lambda m: грешки.append(m.text) if m.type == "error" else None)
        к = компютър.new_page()
        к.on("pageerror", lambda e: грешки.append(str(e)))
        к.goto(сайт["url"] + "/scan")
        к.wait_for_selector("#watch:not([hidden])")
        # компютърът показва QR код; телефонът отваря адреса от него — работи за профила на компютъра
        к.wait_for_selector("#pair:not([hidden])")
        адрес = к.get_attribute("#pair-qr", "data-url")
        assert адрес.startswith(сайт["url"] + "/scan?k=") and к.get_attribute("#pair-qr", "src").startswith("data:image/svg+xml")
        if КАДРИ:
            к.screenshot(path=f"{КАДРИ}/a0-qr.png")
        непознат = b.new_context(viewport={"width": 390, "height": 844}).new_page()   # без вход и без ключ → към входа
        непознат.goto(сайт["url"] + "/scan?k=" + "0" * 32)
        assert "/login" in непознат.url
        непознат.goto(адрес)                                        # без вход, но с ключа → страницата на скенера
        assert "/scan?k=" in непознат.url and непознат.is_visible("#paired")

        t.goto(адрес)
        assert "сам снима" in t.inner_text("#lead-auto") and t.is_hidden("#lead-manual")
        if КАДРИ:
            t.screenshot(path=f"{КАДРИ}/a1-start.png", full_page=True)
        t.click('[data-ck="none"]')
        t.fill("#s-name", "Пробен дом")
        t.fill("#s-height", "140")
        # „сензорът“: или сочи към точка (aim), или се върти равномерно — 20°/s
        t.evaluate("""() => { window.__spin = {yaw: 0, pitch: -24, rate: 20, last: performance.now(), aim: {alpha: 0, beta: 60, gamma: 0}};
            setInterval(() => { const s = window.__spin, now = performance.now();
              s.yaw = (s.yaw + s.rate * (now - s.last) / 1000) % 360; s.last = now;
              window.dispatchEvent(new DeviceOrientationEvent('deviceorientation', s.aim ||
                {alpha: (s.yaw - 90 + 360) % 360, beta: 90 + s.pitch, gamma: 0})); }, 30); }""")
        t.click("#start-go")
        # 1) ъглите на стаята: първият долу и горе (оттам е височината), останалите горе, накрая пак първият
        t.wait_for_selector("#live:not([hidden])")
        assert "пода" in t.inner_text("#step-hint")
        точки = [(*сцена_.СТАЯ[0], 0.0), *[(x, y, 2640.0) for x, y in сцена_.СТАЯ], (*сцена_.СТАЯ[0], 2640.0)]
        for x, y, z in точки:
            a = scan3d._ъгли_към(*сцена_.към_човека(x, y), z, 1400.0, scan.РЪКА_MM)
            t.evaluate("a => { window.__spin.aim = {alpha: a[0], beta: a[1], gamma: a[2]}; }", a)
            t.wait_for_timeout(450)
            t.wait_for_function("document.querySelector('.scan-cross').classList.contains('steady')")
            with t.expect_response(lambda r: "/mark" in r.url) as отговор:
                t.click("#mark")
            assert отговор.value.status == 200, отговор.value.text()
        t.wait_for_function("document.querySelector('#next').dataset.act === 'auto'")     # затвори се сама
        assert "16.56" in t.inner_text("#step-hint") and "4,60" in t.inner_text("#step-hint")   # размерите — за проверка
        if КАДРИ:
            t.screenshot(path=f"{КАДРИ}/a1b-corners.png")
        # 2) сканирането
        t.evaluate("() => { window.__spin.aim = null; }")
        t.click("#next")                                            # „Сканирай в 3D“
        t.wait_for_selector("#auto:not([hidden])")
        t.wait_for_function("document.querySelector('#cam2').srcObject !== null")   # камерата е тръгнала
        assert t.is_hidden("#live")

        # без нито едно докосване: кадрите тръгват сами и моделът се пълни
        t.wait_for_function("parseInt(document.querySelector('#auto-count').textContent) >= 5", timeout=30000)
        assert t.is_disabled("#auto-done")                         # с толкова малко още не може да се завърши
        к.wait_for_selector("#watch-cloud:not([hidden])", timeout=15000)
        if КАДРИ:
            t.wait_for_timeout(1500)
            t.screenshot(path=f"{КАДРИ}/a2-half.png")
        # едната обиколка: подът и стените; после — нагоре, към тавана
        def чакай(дума):
            try:
                t.wait_for_function(f"document.querySelector('#auto-title').textContent.includes('{дума}')", timeout=70000)
            except pw.TimeoutError:
                s_ = scan.latest(auth.user_id_for(сайт["token"]))
                raise AssertionError((t.inner_text("#auto-title"), t.inner_text("#auto-hint"), t.inner_text("#auto-count"),
                                      scan3d.summary(s_))) from None

        чакай("нагоре")
        t.evaluate("() => { window.__spin.pitch = 20; }")
        чакай("заснета")
        t.evaluate("() => { window.__spin.rate = 0; }")
        if КАДРИ:
            t.wait_for_timeout(1500)
            t.screenshot(path=f"{КАДРИ}/a3-done.png")
            к.wait_for_timeout(1500)
            к.screenshot(path=f"{КАДРИ}/a4-desktop.png")
        assert "go" in t.get_attribute("#auto-done", "class")
        assert к.evaluate("document.querySelector('#watch-cloud') !== null")
        with t.expect_response(lambda r: r.url.endswith("/outline"), timeout=90000) as отговор:
            t.click("#auto-done")
        assert отговор.value.status == 200, отговор.value.text()
        t.wait_for_selector("#check:not([hidden])")
        стени = t.inner_text("#walls")
        assert стени.count("4,60") == 2 and стени.count("3,60") == 2, стени         # стените са от ъглите — точни
        assert t.locator("#furn select").count() >= 2                              # диванът и масичката
        if КАДРИ:
            t.screenshot(path=f"{КАДРИ}/a5-check.png", full_page=True)
        брой = t.locator("#furn select").count()
        with t.expect_response(lambda r: "/mark" in r.url):
            t.locator("#furn select").last.select_option("")                        # „не е мебел“ — маха се
        t.wait_for_function(f"document.querySelectorAll('#furn select').length === {брой - 1}")
        t.click("#finish")
        t.wait_for_selector("#handed:not([hidden])")                # телефонът: „планът се отваря на компютъра“
        к.wait_for_url("**/upload#plan/*", timeout=20000)           # компютърът сам отваря плана
        ид = к.url.rsplit("/", 1)[-1]
        b.close()
    свой, чужд = auth.user_id_for(сайт["token"]), auth.user_id_for(сайт["other"])
    assert scan.latest(свой)["plan"] == ид and scan.latest(чужд) is None      # в профила на компютъра, не на телефона
    assert not грешки, грешки

    край = time.time() + 300
    while time.time() < край:
        състояние = json.loads((сайт["plans"] / ид / "status.json").read_text(encoding="utf-8"))
        if състояние["етап"] in ("готово", "грешка"):
            break
        time.sleep(1)
    assert състояние["етап"] == "готово", състояние.get("грешка")
    assert състояние["резултат"]["area_m2"] == pytest.approx(16.56, abs=0.3)
    модел = json.loads((сайт["plans"] / ид / "model.json").read_text(encoding="utf-8"))
    assert модел["styles"]["modern"]["scanned"] is True
    assert any(i.get("scan") for i in модел["styles"]["modern"]["items"])
