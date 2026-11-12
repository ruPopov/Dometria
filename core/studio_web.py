"""Dometria Studio — вносът на продукти по адрес (core/ingest) на
studio.<домейна на сайта>; server.py пренасочва тук по заглавката Host.
Страниците са в web/studio (само на български), общото оформление — от админ
панела (web/admin/assets: admin.css, login.js). Влиза се с админ профилите
(core/admin.py) — отделна бисквитка за този адрес, както пощата.

    GET  /, /login                       студиото / входът
    GET  /assets/…                       web/studio/assets, после web/admin/assets
    GET  /lib/…                          three.js за 3D прегледа (viewer/lib)
    GET  /fonts/…, /favicon.svg, /icons.svg
    GET  /api/me, /api/overview
    GET  /api/products/<id>, /api/products/<id>/file/<път>
    POST /api/login, /api/logout
    POST /api/analyze {url, fresh?}
    POST /api/products/<id>/edit|retype|confirm|generate|approve|reject   (core/ingest/web.py)
    POST /api/products/<id>/delete        записът от вноса се маха (предметът в каталога остава)
    GET  /api/catalogue, /api/catalogue/<id>, /api/catalogue/<id>/model   каталогът (core/studio_catalogue.py)
    POST /api/catalogue/<id>/edit|hide|delete|remodel

Защита: бисквитка само за този адрес (HttpOnly, SameSite=Strict, Secure през
HTTPS), POST само с JSON от същия адрес, CSP без чужди скриптове (картата на
модулите за three.js е позволена по отпечатъка си). Адресите на продукти са
само в интернет (core/netguard.py) — студиото не чете сървъра и мрежата у дома.
"""
from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import re
from pathlib import Path
from urllib.parse import urlparse

from core import admin, auth
from core.admin_web import _ip

WEB = auth.ROOT / "web" / "studio"
SHARED = auth.ROOT / "web" / "admin" / "assets"
FONTS = auth.ROOT / "web" / "assets" / "fonts"
LIB = auth.ROOT / "viewer" / "lib"
BRAND = {"/favicon.svg": auth.ROOT / "web" / "assets" / "favicon.svg",
         "/icons.svg": auth.ROOT / "web" / "assets" / "icons.svg"}
COOKIE = "dm_studio"
BODY_LIMIT = 256 * 1024                      # описанието на мебел за „Поправи“ е JSON от няколко KB
_КАРТА = re.compile(r'<script type="importmap">(.*?)</script>', re.S)
_csp_кеш: tuple[float, str] = (0.0, "")


def is_studio_host(h) -> bool:
    сайт = urlparse(auth.site_url()).hostname
    return bool(сайт) and h.headers.get("Host", "").split(":")[0].lower() == f"studio.{сайт}"


def _csp() -> str:
    """CSP с отпечатъка на картата на модулите (inline importmap) от index.html."""
    global _csp_кеш
    страница = WEB / "index.html"
    try:
        време = страница.stat().st_mtime
    except OSError:
        време = 0.0
    if _csp_кеш[0] != време or not _csp_кеш[1]:
        карта = _КАРТА.search(страница.read_text(encoding="utf-8")) if време else None
        отпечатък = (" 'sha256-" + base64.b64encode(hashlib.sha256(карта.group(1).encode()).digest()).decode() + "'"
                     if карта else "")
        _csp_кеш = (време, "default-src 'self'; script-src 'self'" + отпечатък + "; style-src 'self' 'unsafe-inline'; "
                           "img-src 'self' data: blob: https:; font-src 'self'; connect-src 'self' blob: data:; "
                           "worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    return _csp_кеш[1]


def _send(h, code: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
    h.send_response(code)
    h.send_header("Content-Type", ctype)
    h.send_header("Content-Length", str(len(body)))
    h.send_header("Cache-Control", "no-store")
    h.send_header("Content-Security-Policy", _csp())
    h.send_header("X-Frame-Options", "DENY")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("Referrer-Policy", "no-referrer")
    h.send_header("X-Robots-Tag", "noindex, nofollow")
    for k, v in (headers or {}).items():
        h.send_header(k, v)
    h.end_headers()
    if h.command != "HEAD":
        h.wfile.write(body)


def _json(h, data, code: int = 200, headers: dict | None = None) -> None:
    _send(h, code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", headers)


def _error(h, code: int, text: str) -> None:
    _json(h, {"error": text}, code)


def _file(h, path: Path | None) -> None:
    if path is None or not path.is_file():
        return _error(h, 404, "няма такъв файл")
    вид = mimetypes.guess_type(path.name)[0] or ("model/gltf-binary" if path.suffix == ".glb" else "application/octet-stream")
    if вид.startswith("text/") or вид in ("application/javascript", "image/svg+xml"):
        вид += "; charset=utf-8"
    _send(h, 200, path.read_bytes(), вид)


def _redirect(h, where: str) -> None:
    _send(h, 302, b"", "text/plain", {"Location": where})


def _inside(base: Path, rel: str) -> Path | None:
    """Файл в папката — без излизане от нея (../, абсолютни пътища)."""
    if not rel or "\\" in rel or rel.startswith("/"):
        return None
    път = (base / rel).resolve()
    try:
        път.relative_to(base.resolve())
    except ValueError:
        return None
    return път


def _token(h) -> str | None:
    for part in (h.headers.get("Cookie") or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v
    return None


def _cookie(h, token: str, max_age: int) -> str:
    secure = "; Secure" if h.headers.get("X-Forwarded-Proto") == "https" else ""
    return f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}{secure}"


def _body(h) -> bytes | None:
    """Суровото JSON тяло на POST — само от същия адрес и само JSON."""
    произход = h.headers.get("Origin")
    if произход and urlparse(произход).netloc != h.headers.get("Host", ""):
        _error(h, 403, "заявката не е от студиото")
        return None
    if h.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
        _error(h, 415, "очаква се JSON")
        return None
    try:
        дължина = int(h.headers.get("Content-Length", "0"))
    except ValueError:
        дължина = 0
    if дължина > BODY_LIMIT:
        _error(h, 413, "твърде голяма заявка")
        return None
    тяло = h.rfile.read(дължина) if дължина > 0 else b"{}"
    try:
        if not isinstance(json.loads(тяло or b"{}"), dict):
            raise ValueError
    except ValueError:
        _error(h, 400, "лоша заявка")
        return None
    return тяло


def handle(h) -> None:
    път = urlparse(h.path).path.rstrip("/") or "/"
    кой = admin.admin_for(_token(h))
    try:
        if h.command in ("GET", "HEAD"):
            return _get(h, път, кой)
        if h.command == "POST":
            return _post(h, път, кой)
        return _error(h, 405, "непозволен метод")
    except admin.AdminError as error:
        return _error(h, error.code, str(error))


def _get(h, път: str, кой: dict | None) -> None:
    if път.startswith("/assets/"):
        име = път[len("/assets/"):]
        return _file(h, _inside(WEB / "assets", име) if (WEB / "assets" / име).is_file() else _inside(SHARED, име))
    if път.startswith("/lib/"):
        return _file(h, _inside(LIB, път[len("/lib/"):]))
    if път.startswith("/fonts/"):
        return _file(h, _inside(FONTS, път[len("/fonts/"):]))
    if път in BRAND:
        return _file(h, BRAND[път])
    if път == "/login":
        return _redirect(h, "/") if кой else _file(h, WEB / "login.html")
    if not път.startswith("/api/"):
        return _file(h, WEB / "index.html") if кой else _redirect(h, "/login")
    if кой is None:
        return _error(h, 401, "влез отново")
    from core.ingest import web as внос

    if път == "/api/me":
        return _json(h, {"email": кой["email"], "expires_at": кой["expires_at"]})
    if път == "/api/overview":
        код, отговор = внос.get("/api/ingest")
    elif път.startswith("/api/products/"):
        код, отговор = внос.get(път)
    elif път == "/api/batch":
        return _json(h, _пакет())
    elif път == "/api/catalogue" or път.startswith("/api/catalogue/"):
        from core import studio_catalogue

        код, отговор = studio_catalogue.get(път)
    else:
        return _error(h, 404, "няма такъв адрес")
    return _file(h, отговор) if isinstance(отговор, Path) else _json(h, отговор, код)


def _пакет() -> dict:
    """Пакетният внос (tools/batch_trellis.py): броят по състояния, разходът,
    стиловете и стаите на одобрените, неуспешните с причината."""
    import collections

    файл = auth.ROOT / "var" / "batch-trellis.json"
    try:
        d = json.loads(файл.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"exists": False}
    items = d.get("items", {})
    по = collections.Counter(i.get("status") for i in items.values())
    одобрени = [i for i in items.values() if i.get("status") == "approved"]
    return {"exists": True, "running": d.get("running", False), "started": d.get("started"), "finished": d.get("finished"),
            "target": d.get("target"), "max_usd": d.get("max_usd"), "spent_usd": round(d.get("submits", 0) * d.get("price_usd", 0), 2),
            "counts": dict(по), "styles": dict(collections.Counter(i.get("style") for i in одобрени)),
            "rooms": dict(collections.Counter(i.get("room") for i in одобрени)),
            "failed": [{"name": i.get("name") or u.rsplit("/", 1)[-1], "url": u, "record": i.get("record"), "note": i.get("note"),
                        "room": i.get("room")} for u, i in items.items() if i.get("status") == "failed"][-60:]}


def _post(h, път: str, кой: dict | None) -> None:
    тяло = _body(h)
    if тяло is None:
        return None
    if път == "/api/login":
        данни = json.loads(тяло)
        профил, знак = admin.login(str(данни.get("email", "")), str(данни.get("password", "")), _ip(h))
        return _json(h, профил, headers={"Set-Cookie": _cookie(h, знак, admin.SESSION_HOURS * 3600)})
    if кой is None:
        return _error(h, 401, "влез отново")
    if път == "/api/logout":
        admin.logout(_token(h))
        return _json(h, {"ok": True}, headers={"Set-Cookie": _cookie(h, "", 0)})
    from core.ingest import web as внос

    if път == "/api/analyze":
        код, отговор = внос.post("/api/ingest/analyze", тяло)
    elif път.startswith("/api/products/"):
        код, отговор = внос.post(път, тяло, кой=кой["email"])
    elif път.startswith("/api/catalogue/"):
        from core import studio_catalogue

        код, отговор = studio_catalogue.post(път, тяло, кой=кой["email"])
    else:
        return _error(h, 404, "няма такъв адрес")
    return _json(h, отговор, код)
