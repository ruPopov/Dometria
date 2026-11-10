"""Сваляне на страница за внос на продукт — внимателно към магазина.

Един адрес, избран от човека, е една контролирана сесия. Нищо не се
обхожда: няма следване на връзки, няма страниране, няма търсене.

* **robots.txt** — ако магазинът забранява адреса, той не се сваля;
* **пауза** — поне `DELAY_S` секунди между две заявки към един магазин;
* **един повторен опит** и краен срок за всяка заявка;
* **кеш** — страницата се пази `CACHE_TTL_S` и повторният анализ не тропа
  по магазина.

Само адреси в интернет (core/netguard.py) — и при пренасочване, и в
браузъра: студиото е на публичен адрес и не бива да чете сървъра или
мрежата у дома.

Браузър (Playwright) се пуска само ако страницата в суров вид не обявява
продукт — сайтове, които строят всичко с JavaScript. Той не натиска
бутони за съгласие, не влиза в профили и не решава CAPTCHA: ако
съдържанието е зад такава стена, вносът спира с ясно съобщение.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from dataclasses import dataclass, field
from pathlib import Path

from core.netguard import open_public, public_url
from tools.find_products import UA

ROOT = Path(__file__).resolve().parent.parent.parent
CACHE = ROOT / ".cache" / "ingest"
DELAY_S = 3.0
TIMEOUT_S = 20
RETRIES = 1
CACHE_TTL_S = 24 * 3600
MAX_BYTES = 3_000_000

_последно: dict[str, float] = {}
_роботи: dict[str, urllib.robotparser.RobotFileParser | None] = {}
_ключ = threading.Lock()


@dataclass
class Page:
    url: str
    html: str = ""
    status: str = "ok"            # ok | blocked:<код> | gone:<код> | robots | error:<текст>
    method: str = "http"          # http | cache | browser
    json_payloads: list = field(default_factory=list)   # продуктови данни от мрежата (браузър)

    @property
    def ok(self) -> bool:
        return self.status == "ok" and bool(self.html)


def _host(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower()


def _изчакай(host: str) -> None:
    with _ключ:
        чакай = DELAY_S - (time.monotonic() - _последно.get(host, -1e9))
        if чакай > 0:
            time.sleep(чакай)
        _последно[host] = time.monotonic()


def allowed_by_robots(url: str) -> bool:
    """Позволява ли robots.txt на магазина този адрес. Не се ли чете
    robots.txt (няма го, мрежа), се приема, че е позволено — така
    постъпват и търсачките."""
    parts = urllib.parse.urlparse(url)
    host = parts.netloc.lower()
    if host not in _роботи:
        rp = urllib.robotparser.RobotFileParser()
        try:
            _изчакай(host)
            req = urllib.request.Request(f"{parts.scheme}://{host}/robots.txt", headers={"User-Agent": UA})
            with open_public(req, TIMEOUT_S) as r:
                rp.parse(r.read(200_000).decode("utf-8", "ignore").splitlines())
        except (urllib.error.URLError, OSError, ValueError):
            rp = None
        _роботи[host] = rp
    rp = _роботи[host]
    return True if rp is None else rp.can_fetch("*", url)


def _cache_path(url: str, method: str) -> Path:
    return CACHE / (hashlib.sha1(f"{method}:{url}".encode()).hexdigest() + ".json")


def _from_cache(url: str, method: str) -> Page | None:
    path = _cache_path(url, method)
    if not path.exists() or time.time() - path.stat().st_mtime > CACHE_TTL_S:
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return Page(url, data["html"], "ok", "cache", data.get("json_payloads", []))


def _to_cache(page: Page, method: str) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    _cache_path(page.url, method).write_text(
        json.dumps({"html": page.html, "json_payloads": page.json_payloads}, ensure_ascii=False),
        encoding="utf-8")


def fetch_page(url: str, use_cache: bool = True) -> Page:
    """Страницата в суров вид — с robots.txt, пауза, повторен опит и кеш."""
    if not url.startswith(("http://", "https://")):
        return Page(url, status="error:адресът трябва да е http(s)")
    if not public_url(url):
        return Page(url, status="error:вътрешен адрес — само магазини в интернет")
    if use_cache and (cached := _from_cache(url, "http")):
        return cached
    if not allowed_by_robots(url):
        return Page(url, status="robots")
    host = _host(url)
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "bg,en;q=0.8"})
    status = "error:мрежа"
    for attempt in range(RETRIES + 1):
        _изчакай(host)
        try:
            with open_public(request, TIMEOUT_S) as response:
                html = response.read(MAX_BYTES).decode("utf-8", "ignore")
                page = Page(url, html, "ok", "http")
                _to_cache(page, "http")
                return page
        except urllib.error.HTTPError as error:
            status = (f"gone:{error.code}" if error.code in (404, 410)
                      else f"blocked:{error.code}")
            if error.code in (401, 403, 404, 410, 451):
                break               # отказ или липса — повторният опит не помага
        except (urllib.error.URLError, OSError, ValueError) as error:
            status = f"error:{type(error).__name__}"
    return Page(url, status=status)


def browser_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False
    return True


def render_page(url: str, use_cache: bool = True, wait_ms: int = 2500) -> Page:
    """Страницата, както я строи браузърът — за магазини, които пишат
    продукта с JavaScript. Събира и JSON отговорите от мрежата, в които има
    цена (продуктовите данни често идват така)."""
    if use_cache and (cached := _from_cache(url, "browser")):
        return cached
    if not browser_available():
        return Page(url, status="error:няма Playwright (pip install playwright && playwright install chromium)")
    if not public_url(url):
        return Page(url, status="error:вътрешен адрес — само магазини в интернет")
    if not allowed_by_robots(url):
        return Page(url, status="robots")
    from playwright.sync_api import sync_playwright

    payloads: list = []
    _изчакай(_host(url))
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(user_agent=UA, locale="bg-BG")

            def събери(response):
                if "json" not in (response.headers.get("content-type") or ""):
                    return
                try:
                    body = response.text()
                except Exception:           # отговор без тяло, пренасочване
                    return
                if '"price"' in body and len(body) < 2_000_000:
                    try:
                        payloads.append(json.loads(body))
                    except ValueError:
                        pass

            page.on("response", събери)
            # и страницата не стига до вътрешни адреси (скриптове, снимки, пренасочване)
            публични: dict[str, bool] = {}

            def пусни(route):
                адрес = route.request.url
                if адрес.startswith(("data:", "blob:")):
                    return route.continue_()
                име = urllib.parse.urlparse(адрес).netloc.lower()
                if име not in публични:
                    публични[име] = public_url(адрес)
                return route.continue_() if публични[име] else route.abort()

            page.route("**/*", пусни)
            отговор = page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT_S * 1000)
            if отговор is not None and отговор.status >= 400:
                browser.close()
                return Page(url, status=f"blocked:{отговор.status}")
            page.wait_for_timeout(wait_ms)
            html = page.content()
            browser.close()
    except Exception as error:              # браузърът не тръгна, изтече времето
        return Page(url, status=f"error:{type(error).__name__}")
    result = Page(url, html, "ok", "browser", payloads[:10])
    _to_cache(result, "browser")
    return result
