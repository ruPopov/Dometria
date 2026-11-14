"""Сканирането „като видео“ в истински браузър (Playwright, Chromium като телефон).

Телефонът „обикаля“ — подават се събития deviceorientation; страницата сама снима и праща
кадрите, сървърът ги гледа заедно и връща модел, който се вижда на телефона и на компютъра.
Камерата е фалшивата на Chromium, а мрежата — лъчево проследяване на известна стая (както в
test_scan_video.py). Проверява се целият път до плана в 3D. Без Playwright се пропуска."""
import importlib.util
import json
import os
import threading
import time
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")

import server  # noqa: E402
from core import auth, scan, scan3d, scan_video  # noqa: E402

_spec = importlib.util.spec_from_file_location("_видео_сцена", Path(__file__).with_name("test_scan_video.py"))
В = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(В)
КАДРИ = os.environ.get("SCAN_SHOTS")


class Места:
    """Човекът се върти на място: камерата е на една ръка от оста, посоката е тази от „сензора“."""

    def __getitem__(self, ъгли):
        R = scan3d.матрица(*ъгли)
        return scan3d.око(R, 1400.0, scan.РЪКА_MM), list(ъгли)


@pytest.fixture(scope="module")
def сайт(tmp_path_factory):
    папка = tmp_path_factory.mktemp("scan-video-browser")
    стари = (auth.DB_PATH, server.PLANS_DIR, scan.SCANS, scan_video.много_кадри, auth.app_url)
    auth.DB_PATH, server.PLANS_DIR, scan.SCANS = папка / "accounts.sqlite", папка / "plans", папка / "scans"
    auth.app_url = lambda: ""
    scan_video.много_кадри = В.мрежа_за(*В.Т.сцена(В.Т.СТАЯ, [В.Т.ДИВАН, В.Т.МАСА]), Места())
    _, знак = auth.register("video@primer.bg", "parola-za-proba")
    auth.update_profile(auth.user_id_for(знак), prefs={"guide_dashboard": "done"})
    httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                   server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield {"url": f"http://127.0.0.1:{httpd.server_port}", "token": знак, "plans": папка / "plans"}
    httpd.shutdown()
    auth.DB_PATH, server.PLANS_DIR, scan.SCANS, scan_video.много_кадри, auth.app_url = стари


def test_обикаляш_и_моделът_расте(сайт):
    with pw.sync_playwright() as p:
        b = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                                    "--use-gl=swiftshader", "--enable-unsafe-swiftshader"])
        бисквитки = [{"name": "lang", "value": "bg", "url": сайт["url"]},
                     {"name": auth.COOKIE, "value": сайт["token"], "url": сайт["url"]}]
        телефон = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, bypass_csp=True,
                                permissions=["camera", "accelerometer", "gyroscope", "magnetometer"])
        телефон.add_cookies(бисквитки)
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

        t.goto(сайт["url"] + "/scan?phone=1")
        assert "видео" in t.inner_text("#lead-auto")
        t.click('[data-ck="none"]')
        t.fill("#s-height", "140")
        # „сензорът“: телефонът се върти равномерно и през няколко секунди сменя наклона — надолу, направо, нагоре
        t.evaluate("""() => { window.__spin = {yaw: 0, rate: 22, last: performance.now(), start: performance.now()};
            setInterval(() => { const s = window.__spin, now = performance.now();
              s.yaw = (s.yaw + s.rate * (now - s.last) / 1000) % 360; s.last = now;
              const pitch = [-26, 4, 30][Math.floor((now - s.start) / 5500) % 3];
              window.dispatchEvent(new DeviceOrientationEvent('deviceorientation',
                {alpha: (s.yaw - 90 + 360) % 360, beta: 90 + pitch, gamma: 0})); }, 30); }""")
        t.click("#start-go")
        t.wait_for_selector("#auto:not([hidden])")                  # направо снимане — нищо не се посочва
        t.wait_for_function("document.querySelector('#cam2').srcObject !== null")
        assert t.is_visible("#ring") and t.is_hidden("#auto-walk")
        t.wait_for_function("/расте|Завъртете|Празно|заснето/.test(document.querySelector('#auto-title').textContent)", timeout=60000)   # първият модел
        к.wait_for_selector("#watch-cloud:not([hidden])", timeout=15000)
        t.wait_for_function("parseInt(document.querySelector('#auto-count').textContent) >= 36", timeout=90000)
        t.wait_for_function("document.querySelector('#auto-done').classList.contains('go')", timeout=30000)
        t.evaluate("() => { window.__spin.rate = 0; }")
        if КАДРИ:
            t.wait_for_timeout(2500)
            t.screenshot(path=f"{КАДРИ}/v1-phone.png")
            к.wait_for_timeout(2500)
            к.screenshot(path=f"{КАДРИ}/v2-desktop.png")
        with t.expect_response(lambda r: r.url.endswith("/outline"), timeout=120000) as отговор:
            t.click("#auto-done")
        assert отговор.value.status == 200, отговор.value.text()
        t.wait_for_selector("#check:not([hidden])")
        стени = t.inner_text("#walls")
        assert стени.count("4,") == 2 and стени.count("3,") == 2, стени             # 4,6 × 3,6 м ± няколко процента
        assert "много кадри" in t.inner_text("#acc")
        if КАДРИ:
            t.screenshot(path=f"{КАДРИ}/v3-check.png", full_page=True)
        with t.expect_navigation():
            t.click("#finish")
        ид = t.url.rsplit("/", 1)[-1]
        b.close()
    assert not грешки, грешки

    край = time.time() + 300
    while time.time() < край:
        състояние = json.loads((сайт["plans"] / ид / "status.json").read_text(encoding="utf-8"))
        if състояние["етап"] in ("готово", "грешка"):
            break
        time.sleep(1)
    assert състояние["етап"] == "готово", състояние.get("грешка")
    assert състояние["резултат"]["area_m2"] == pytest.approx(16.56, abs=1.6)
