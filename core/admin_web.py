"""Админ панелът по HTTP — само на admin.<домейна на сайта> (server.py пренасочва
тук по заглавката Host). Страниците са в web/admin (само на български — не минават
през превода на сайта), данните — от core/admin.py.

    GET  /, /login                    панелът / входът
    GET  /assets/…, /fonts/…          файловете на панела, шрифтовете на сайта
    GET  /api/me, /api/stats, /api/activity?kind=
    GET  /api/users?q=&plan=&offset=, /api/users/<id>
    GET  /api/integrations            настроени ли са външните услуги (Tripo) — без ключовете
    POST /api/tripo-balance           проверка на ключа на Tripo (балансът — безплатна заявка)
    POST /api/login, /api/logout, /api/logout-all, /api/password
    POST /api/users/<id>/plan {plan, seconds} · /generations {change} · /unlink
         /api/users/<id>/delete {confirm: имейлът} — профилът и плановете му (server.py)
    GET  /api/discord/meta, /api/discord/posts      каналите и ролите; пратеното от панела
    POST /api/discord/send · /api/discord/posts/<id>/edit · /delete   съобщения от бота
         (core/admin_discord.py; с файловете — до 14 MB)

Защита: бисквитка само за този адрес (HttpOnly, SameSite=Strict, Secure през
HTTPS), POST само с JSON от същия адрес, CSP без чужди скриптове, без iframe.
"""
from __future__ import annotations

import ipaddress
import json
import mimetypes
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core import admin, auth

WEB = auth.ROOT / "web" / "admin"
FONTS = auth.ROOT / "web" / "assets" / "fonts"
BRAND = {"/favicon.svg": auth.ROOT / "web" / "assets" / "favicon.svg",
         "/icons.svg": auth.ROOT / "web" / "assets" / "icons.svg"}
ИМЕ = re.compile(r"^[\w.-]+$")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; "
       "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def is_admin_host(h) -> bool:
    сайт = urlparse(auth.site_url()).hostname
    return bool(сайт) and h.headers.get("Host", "").split(":")[0].lower() == f"admin.{сайт}"


def _ip(h) -> str:
    """Адресът на човека: зад Apache — последният в X-Forwarded-For (него го добавя Apache)."""
    адрес = h.client_address[0]
    try:
        отвътре = ipaddress.ip_address(адрес).is_loopback
    except ValueError:
        отвътре = False
    напред = h.headers.get("X-Forwarded-For", "")
    return напред.split(",")[-1].strip() if отвътре and напред else адрес


def _send(h, code: int, body: bytes, ctype: str, headers: dict | None = None) -> None:
    h.send_response(code)
    h.send_header("Content-Type", ctype)
    h.send_header("Content-Length", str(len(body)))
    h.send_header("Cache-Control", "no-store")
    h.send_header("Content-Security-Policy", CSP)
    h.send_header("X-Frame-Options", "DENY")
    h.send_header("X-Content-Type-Options", "nosniff")
    h.send_header("Referrer-Policy", "no-referrer")
    h.send_header("X-Robots-Tag", "noindex, nofollow")
    for k, v in (headers or {}).items():
        for value in (v if isinstance(v, list) else [v]):
            h.send_header(k, value)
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
    вид = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if вид.startswith("text/") or вид in ("application/javascript", "image/svg+xml"):
        вид += "; charset=utf-8"
    _send(h, 200, path.read_bytes(), вид)


def _redirect(h, where: str) -> None:
    _send(h, 302, b"", "text/plain", {"Location": where})


def _token(h) -> str | None:
    for part in (h.headers.get("Cookie") or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == admin.COOKIE:
            return v
    return None


def _cookie(h, token: str, max_age: int) -> str:
    secure = "; Secure" if h.headers.get("X-Forwarded-Proto") == "https" else ""
    return f"{admin.COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}{secure}"


def _body(h, предел: int = 16 * 1024) -> dict | None:
    """JSON тялото на POST — само от същия адрес и само JSON (обикновена форма от чужд сайт не минава)."""
    произход = h.headers.get("Origin")
    if произход and urlparse(произход).netloc != h.headers.get("Host", ""):
        _error(h, 403, "заявката не е от панела")
        return None
    if h.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
        _error(h, 415, "очаква се JSON")
        return None
    try:
        дължина = int(h.headers.get("Content-Length", "0"))
    except ValueError:
        дължина = 0
    if дължина > предел:
        _error(h, 413, "твърде голяма заявка")
        return None
    try:
        данни = json.loads(h.rfile.read(дължина) or b"{}") if дължина else {}
    except ValueError:
        данни = None
    if not isinstance(данни, dict):
        _error(h, 400, "лоша заявка")
        return None
    return данни


def _asset(base: Path, name: str) -> Path | None:
    return base / name if ИМЕ.match(name) else None


def handle(h) -> None:
    адрес = urlparse(h.path)
    път = адрес.path.rstrip("/") or "/"
    параметри = {k: v[0] for k, v in parse_qs(адрес.query).items()}
    кой = admin.admin_for(_token(h))
    try:
        if h.command in ("GET", "HEAD"):
            return _get(h, път, параметри, кой)
        if h.command == "POST":
            return _post(h, път, кой)
        return _error(h, 405, "непозволен метод")
    except admin.AdminError as error:
        return _error(h, error.code, str(error))


def _get(h, път: str, параметри: dict, кой: dict | None) -> None:
    if път.startswith("/assets/"):
        return _file(h, _asset(WEB / "assets", път[8:]))
    if път.startswith("/fonts/"):
        return _file(h, _asset(FONTS, път[7:]))
    if път in BRAND:
        return _file(h, BRAND[път])
    if път == "/login":
        return _redirect(h, "/") if кой else _file(h, WEB / "login.html")
    if not път.startswith("/api/"):
        return _file(h, WEB / "index.html") if кой else _redirect(h, "/login")
    if кой is None:
        return _error(h, 401, "влез отново")
    if път == "/api/me":
        return _json(h, {"email": кой["email"], "last_login": кой["last_login"], "expires_at": кой["expires_at"]})
    if път == "/api/stats":
        return _json(h, admin.stats())
    if път == "/api/activity":
        return _json(h, {"events": admin.activity(150, параметри.get("kind", ""))})
    if път == "/api/integrations":
        from core.ingest import tripo

        return _json(h, {"tripo": tripo.config()})
    if път == "/api/discord/meta":
        from core import admin_discord

        return _json(h, admin_discord.meta())
    if път == "/api/discord/posts":
        from core import admin_discord

        return _json(h, {"posts": admin_discord.posts()})
    if път == "/api/users":
        try:
            offset = max(0, int(параметри.get("offset", "0")))
        except ValueError:
            offset = 0
        return _json(h, admin.users(параметри.get("q", "")[:100], параметри.get("plan", ""), offset))
    части = път.split("/")
    if len(части) == 4 and части[2] == "users" and части[3].isdigit():
        return _json(h, admin.user(int(части[3])))
    return _error(h, 404, "няма такъв адрес")


def _post(h, път: str, кой: dict | None) -> None:
    данни = _body(h, 14 * 1024 * 1024 if път.startswith("/api/discord/") and кой else 16 * 1024)
    if данни is None:
        return None
    if път == "/api/login":
        профил, знак = admin.login(str(данни.get("email", "")), str(данни.get("password", "")), _ip(h))
        return _json(h, профил, headers={"Set-Cookie": _cookie(h, знак, admin.SESSION_HOURS * 3600)})
    if кой is None:
        return _error(h, 401, "влез отново")
    if път == "/api/logout":
        admin.logout(_token(h))
        return _json(h, {"ok": True}, headers={"Set-Cookie": _cookie(h, "", 0)})
    if път == "/api/logout-all":
        admin.logout(None, everywhere_for=кой["id"])
        return _json(h, {"ok": True}, headers={"Set-Cookie": _cookie(h, "", 0)})
    if път == "/api/password":
        admin.change_password(кой, str(данни.get("old", "")), str(данни.get("new", "")), _ip(h))
        return _json(h, {"ok": True})
    if път == "/api/tripo-balance":                # само когато админът натисне „Провери ключа“
        from core.ingest import tripo

        try:
            return _json(h, tripo.Client.from_env().balance())
        except tripo.TripoError as error:
            return _error(h, 400, tripo.redact(error.message))
    if път.startswith("/api/discord/"):
        from core import admin_discord

        if път == "/api/discord/send":
            return _json(h, admin_discord.send(кой, данни))
        части = път.split("/")
        if len(части) == 6 and части[3] == "posts" and части[4].isdigit():
            if части[5] == "edit":
                return _json(h, admin_discord.edit(кой, int(части[4]), данни))
            if части[5] == "delete":
                return _json(h, admin_discord.delete(кой, int(части[4])))
        return _error(h, 404, "няма такъв адрес")
    части = път.split("/")
    if len(части) == 5 and части[2] == "users" and части[3].isdigit():
        номер, действие = int(части[3]), части[4]
        if действие == "plan":
            try:
                секунди = int(данни.get("seconds") or 0)
            except (TypeError, ValueError):
                return _error(h, 400, "невалидна продължителност")
            return _json(h, admin.set_plan(кой, номер, str(данни.get("plan", "")), секунди))
        if действие == "generations":
            try:
                промяна = int(данни.get("change") or 0)
            except (TypeError, ValueError):
                return _error(h, 400, "невалиден брой")
            return _json(h, admin.generations(кой, номер, промяна))
        if действие == "unlink":
            return _json(h, admin.unlink_discord(кой, номер))
        if действие == "delete":
            изтрий = getattr(h, "изтрий_профил", None)                 # плановете ги знае server.py
            if изтрий is None:
                return _error(h, 503, "изтриването не е достъпно")
            return _json(h, admin.delete_user(кой, номер, str(данни.get("confirm", "")), изтрий))
    return _error(h, 404, "няма такъв адрес")
