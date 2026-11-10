"""Пощата по HTTP — само на mail.<домейна на сайта> (server.py пренасочва тук по
заглавката Host). Страниците са в web/mail (само на български), писмата — от
core/webmail.py. Влиза се с админ профилите (core/admin.py): същият имейл и
парола като в админ панела, отделна бисквитка за този адрес.

    GET  /, /login                          пощата / входът
    GET  /assets/…, /fonts/…                файловете на пощата, шрифтовете на сайта
    GET  /api/me, /api/folders, /api/poll, /api/contacts, /api/settings
    GET  /api/messages?folder=&page=&q=&only=unread|starred
    GET  /api/message?id=папка/номер&images=1
    GET  /api/attachment?id=&part=&inline=1
    POST /api/login, /api/logout
    POST /api/flags {ids, seen?, flagged?} · /api/move {ids, to} · /api/delete {ids} · /api/empty {folder}
    POST /api/send {to, cc, bcc, subject, html, attachments, …} · /api/draft {…, draft_uid}
    POST /api/settings {name, signature}

Защита: бисквитка само за този адрес (HttpOnly, SameSite=Strict, Secure през
HTTPS), POST само с JSON от същия адрес, CSP без чужди скриптове. Писмото се
показва в iframe без скриптове; прикачените файлове се свалят (не се отварят
като страница) с CSP sandbox — HTML файл от чуждо писмо не може да изпълни нищо.
"""
from __future__ import annotations

import json
import mimetypes
import re
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from core import admin, auth, webmail
from core.admin_web import _asset, _ip, _redirect

WEB = auth.ROOT / "web" / "mail"
FONTS = auth.ROOT / "web" / "assets" / "fonts"
EMAIL = auth.ROOT / "web" / "assets" / "email"
BRAND = {"/favicon.svg": auth.ROOT / "web" / "assets" / "favicon.svg"}
COOKIE = "dm_mail"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
       "font-src 'self'; connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
BODY_SMALL, BODY_LARGE = 64 * 1024, 16 * 1024 * 1024        # писмо с файлове (≤10 MB, base64 — с ~1/3 повече); толкова пуска и Apache
SAFE_INLINE = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def is_mail_host(h) -> bool:
    сайт = urlparse(auth.site_url()).hostname
    return bool(сайт) and h.headers.get("Host", "").split(":")[0].lower() == f"mail.{сайт}"


def _send(h, code: int, body: bytes, ctype: str, headers: dict | None = None, csp: str = CSP) -> None:
    h.send_response(code)
    h.send_header("Content-Type", ctype)
    h.send_header("Content-Length", str(len(body)))
    h.send_header("Cache-Control", "no-store")
    h.send_header("Content-Security-Policy", csp)
    h.send_header("X-Frame-Options", "SAMEORIGIN")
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
    вид = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if вид.startswith("text/") or вид in ("application/javascript", "image/svg+xml"):
        вид += "; charset=utf-8"
    _send(h, 200, path.read_bytes(), вид)


def _token(h) -> str | None:
    for part in (h.headers.get("Cookie") or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v
    return None


def _cookie(h, token: str, max_age: int) -> str:
    secure = "; Secure" if h.headers.get("X-Forwarded-Proto") == "https" else ""
    return f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}{secure}"


def _body(h, limit: int) -> dict | None:
    """JSON тялото на POST — само от същия адрес и само JSON."""
    произход = h.headers.get("Origin")
    if произход and urlparse(произход).netloc != h.headers.get("Host", ""):
        _error(h, 403, "заявката не е от пощата")
        return None
    if h.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
        _error(h, 415, "очаква се JSON")
        return None
    try:
        дължина = int(h.headers.get("Content-Length", "0"))
    except ValueError:
        дължина = 0
    if дължина > limit:
        _error(h, 413, "Файловете са твърде големи — най-много 10 MB в едно писмо.")
        return None
    try:
        данни = json.loads(h.rfile.read(дължина) or b"{}") if дължина else {}
    except ValueError:
        данни = None
    if not isinstance(данни, dict):
        _error(h, 400, "лоша заявка")
        return None
    return данни


def handle(h) -> None:
    адрес = urlparse(h.path)
    път = адрес.path.rstrip("/") or "/"
    параметри = {k: v[0] for k, v in parse_qs(адрес.query).items()}
    кой = admin.admin_for(_token(h))
    try:
        with webmail.store().session():
            if h.command in ("GET", "HEAD"):
                return _get(h, път, параметри, кой)
            if h.command == "POST":
                return _post(h, път, кой)
            return _error(h, 405, "непозволен метод")
    except (admin.AdminError, webmail.MailError) as error:
        return _error(h, error.code, str(error))


def _ids(данни: dict) -> list[str]:
    ids = данни.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > 500:
        raise webmail.MailError("няма избрани писма")
    return [str(i) for i in ids]


def _get(h, път: str, параметри: dict, кой: dict | None) -> None:
    if път.startswith("/assets/"):
        return _file(h, _asset(WEB / "assets", път[8:]))
    if път.startswith("/fonts/"):
        return _file(h, _asset(FONTS, път[7:]))
    if път.startswith("/email/"):                        # логата на темите — за прегледа в новото писмо
        return _file(h, _asset(EMAIL, път[7:]))
    if път in BRAND:
        return _file(h, BRAND[път])
    if път == "/login":
        return _redirect(h, "/") if кой else _file(h, WEB / "login.html")
    if not път.startswith("/api/"):
        return _file(h, WEB / "index.html") if кой else _redirect(h, "/login")
    if кой is None:
        return _error(h, 401, "влезте отново")
    store = webmail.store()
    if път == "/api/me":
        return _json(h, {"email": кой["email"], "configured": webmail.configured(), **webmail.settings()})
    if път == "/api/folders":
        return _json(h, {"folders": store.folders()})
    if път == "/api/poll":
        return _json(h, store.poll())
    if път == "/api/contacts":
        return _json(h, {"contacts": store.contacts()})
    if път == "/api/settings":
        return _json(h, webmail.settings())
    if път == "/api/messages":
        try:
            страница = max(0, int(параметри.get("page", "0")))
        except ValueError:
            страница = 0
        return _json(h, store.listing(параметри.get("folder", "INBOX"), страница,
                                      параметри.get("q", "")[:200], параметри.get("only", "")))
    папка, _, uid = параметри.get("id", "").partition("/")
    if път in ("/api/message", "/api/attachment") and not uid.isdigit():
        return _error(h, 400, "лош номер на писмо")
    if път == "/api/message":
        return _json(h, store.message(папка, int(uid), images=параметри.get("images") == "1"))
    if път == "/api/attachment":
        try:
            част = int(параметри.get("part", ""))
        except ValueError:
            return _error(h, 400, "лош номер на файл")
        данни, име, вид = webmail.attachment(store.raw(папка, int(uid)), част)
        вграден = параметри.get("inline") == "1" and вид in SAFE_INLINE
        безопасно = re.sub(r'[\r\n"\\]', "_", име)
        return _send(h, 200, данни, вид if вграден else "application/octet-stream",
                     {"Content-Disposition": f"{'inline' if вграден else 'attachment'}; filename=\"{безопасно}\"; "
                                             f"filename*=UTF-8''{quote(име)}"},
                     csp="sandbox; default-src 'none'; img-src 'self' data:")
    return _error(h, 404, "няма такъв адрес")


def _post(h, път: str, кой: dict | None) -> None:
    данни = _body(h, BODY_LARGE if път in ("/api/send", "/api/draft") else BODY_SMALL)
    if данни is None:
        return None
    if път == "/api/login":
        профил, знак = admin.login(str(данни.get("email", "")), str(данни.get("password", "")), _ip(h))
        return _json(h, профил, headers={"Set-Cookie": _cookie(h, знак, admin.SESSION_HOURS * 3600)})
    if кой is None:
        return _error(h, 401, "влезте отново")
    store = webmail.store()
    if път == "/api/logout":
        admin.logout(_token(h))
        return _json(h, {"ok": True}, headers={"Set-Cookie": _cookie(h, "", 0)})
    if път == "/api/flags":
        seen, flagged = данни.get("seen"), данни.get("flagged")
        store.flags(_ids(данни), seen=None if seen is None else bool(seen),
                    flagged=None if flagged is None else bool(flagged))
        return _json(h, {"ok": True})
    if път == "/api/move":
        return _json(h, {"ok": True, "moved": store.move(_ids(данни), str(данни.get("to", "")))})
    if път == "/api/delete":
        return _json(h, {"ok": True, "moved": store.delete(_ids(данни))})
    if път == "/api/empty":
        store.empty(str(данни.get("folder", "")))
        return _json(h, {"ok": True})
    if път == "/api/send":
        return _json(h, store.send(данни))
    if път == "/api/draft":
        замества = данни.get("draft_uid")
        uid = store.save_draft(данни, int(замества) if str(замества or "").isdigit() else None)
        return _json(h, {"draft_uid": uid})
    if път == "/api/settings":
        return _json(h, webmail.save_settings(данни))
    return _error(h, 404, "няма такъв адрес")
