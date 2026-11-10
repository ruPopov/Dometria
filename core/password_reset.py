"""Забравена парола: писмо с връзка за нова парола (входът — web/login.html,
новата парола — web/reset.html).

    request(email, ip, lang)  ако има профил с парола: знак за 60 минути, писмо в
                              темата Dometria (core/mail_theme.py) по SMTP на
                              127.0.0.1. Отговорът е един и същ с или без профил.
    check(token)              важи ли връзката — и за кой имейл
    reset(token, password)    новата парола; знакът се изразходва, всички стари
                              сесии излизат, връща нова сесия (влиза се веднага)

В базата се пази само отпечатъкът на знака (sha256) — изтекла база не дава
връзки. Най-много 3 писма на час за един имейл и 10 от един адрес; профил,
влизал само с Google, също може да си зададе парола.
"""
from __future__ import annotations

import hashlib
import html as htmlmod
import secrets
import smtplib
import threading
import time
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid

from core import auth, mail_theme

TTL = 60 * 60
PER_EMAIL, PER_IP, WINDOW = 3, 10, 3600

_lock = threading.Lock()
_sent: dict[str, list[float]] = {}


class ResetError(auth.AuthError):
    pass


def _table(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS password_resets(
        token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        created_at REAL NOT NULL, expires_at REAL NOT NULL, used_at REAL, ip TEXT)""")


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _limit(key: str, most: int) -> bool:
    """Вярно, ако ключът още има право на писмо (и го отбелязва)."""
    now = time.time()
    with _lock:
        скорошни = [t for t in _sent.get(key, []) if now - t < WINDOW]
        if len(скорошни) >= most:
            _sent[key] = скорошни
            return False
        _sent[key] = скорошни + [now]
        return True


def _base() -> str:
    return (auth.app_url() or auth.site_url() or "https://app.dometria.app").rstrip("/")


TEXTS = {
    "bg": {"subject": "Смяна на паролата за Dometria", "title": "Нова парола",
           "hello": "Здравейте, {име},", "hello_anon": "Здравейте,",
           "lead": "Някой — надяваме се вие — поиска смяна на паролата за профила <b>{имейл}</b> в Dometria. "
                   "Натиснете бутона, за да зададете нова:",
           "button": "Задай нова парола",
           "note": "Връзката важи 60 минути и се ползва веднъж. Ако не сте поискали смяна, просто пренебрегнете "
                   "това писмо — паролата ви остава същата.",
           "fallback": "Бутонът не работи? Копирайте адреса в браузъра:",
           "preview": "Задайте нова парола за профила си в Dometria. Връзката важи 60 минути.",
           "team": "Екипът на Dometria"},
    "en": {"subject": "Reset your Dometria password", "title": "New password",
           "hello": "Hi {име},", "hello_anon": "Hi,",
           "lead": "Someone — hopefully you — asked to reset the password for <b>{имейл}</b> on Dometria. "
                   "Press the button to choose a new one:",
           "button": "Set a new password",
           "note": "The link works for 60 minutes and only once. If you didn't ask for this, just ignore this "
                   "email — your password stays the same.",
           "fallback": "Button not working? Paste this address into your browser:",
           "preview": "Choose a new password for your Dometria account. The link works for 60 minutes.",
           "team": "The Dometria team"},
}


def letter(*, email: str, name: str, url: str, lang: str = "bg") -> tuple[str, str, str]:
    """(тема, html, текст) на писмото — в темата Dometria, с голям бутон. На английски за всички
    (email_codes.ПИСМАТА); връзката води към страницата на езика на човека."""
    from core.email_codes import ПИСМАТА

    lang = ПИСМАТА
    from core import webmail

    т = TEXTS.get(lang, TEXTS["bg"])
    поздрав = т["hello"].format(име=htmlmod.escape(name)) if name else т["hello_anon"]
    адрес = htmlmod.escape(url)
    бутон = (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:26px 0 24px"><tr>'
             f'<td bgcolor="#274aff" style="border-radius:12px;background:#274aff;background-image:linear-gradient(110deg,#1e38e9,#3b67fe 55%,#5581ff);'
             f'box-shadow:0 10px 24px -12px rgba(39,74,255,.9)">'
             f'<a href="{адрес}" target="_blank" style="display:inline-block;padding:15px 30px;border-radius:12px;font:700 15px/1 '
             f'{mail_theme.FONT};color:#ffffff;text-decoration:none;letter-spacing:.01em">{т["button"]}</a></td></tr></table>')
    тяло = (f'<h1>{т["title"]}</h1><p>{поздрав}</p><p>{т["lead"].format(имейл=htmlmod.escape(email))}</p>{бутон}'
            f'<p style="color:#6c705f;font-size:13px;line-height:1.6">{т["note"]}</p>'
            f'<p style="margin-top:18px;color:#91907b;font-size:12px;line-height:1.6">{т["fallback"]}<br>'
            f'<a href="{адрес}" style="color:#274aff;word-break:break-all">{адрес}</a></p>')
    html = mail_theme.render("dometria", тяло, subject=т["subject"], name=т["team"], signature="",
                             address=webmail.address(), site=webmail.site(), social=webmail.social(),
                             preview=т["preview"], lang=lang)
    текст = (f"{т['title']}\n\n{(т['hello'].format(име=name) if name else т['hello_anon'])}\n\n"
             f"{webmail.to_text(т['lead'].format(имейл=email))}\n\n{url}\n\n{т['note']}\n\n-- \n{т['team']}\n{webmail.address()}")
    return т["subject"], html, текст


def _send(to: str, subject: str, html: str, text: str) -> None:
    from core import webmail

    msg = EmailMessage()
    msg["From"] = formataddr(("Dometria", webmail.address()))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = format_datetime(webmail.time_now())
    msg["Message-ID"] = make_msgid(domain=webmail.address().split("@")[1])
    msg["Auto-Submitted"] = "auto-generated"            # автоматично — без автоматични отговори
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(webmail._env("MAIL_SMTP_HOST", "127.0.0.1"), int(webmail._env("MAIL_SMTP_PORT", "25")), timeout=30) as smtp:
        smtp.send_message(msg)


def request(email: str, ip: str = "", lang: str = "bg", path=None) -> None:
    """Писмо с връзка — ако има профил. Не казва дали има: отговорът е един и същ."""
    email = auth._normal_email(email)
    if not _limit("ip:" + ip, PER_IP):
        raise ResetError("Твърде много опити. Опитайте отново след малко.", 429)
    with auth._db(path) as con:
        _table(con)
        ред = con.execute("SELECT id, name FROM users WHERE email = ?", (email,)).fetchone()
    if ред is None or not _limit("email:" + email, PER_EMAIL):
        return                                           # няма профил или вече са пратени три — тихо
    знак = secrets.token_urlsafe(32)
    сега = time.time()
    with auth._db(path) as con:
        _table(con)
        con.execute("DELETE FROM password_resets WHERE expires_at < ?", (сега - 86400,))
        con.execute("INSERT INTO password_resets(token, user_id, created_at, expires_at, ip) VALUES(?, ?, ?, ?, ?)",
                    (_digest(знак), ред["id"], сега, сега + TTL, ip))
    тема, html, текст = letter(email=email, name=ред["name"] or "", url=f"{_base()}/reset?t={знак}", lang=lang)
    try:
        _send(email, тема, html, текст)
    except (smtplib.SMTPException, OSError) as error:
        raise ResetError("Писмото не тръгна — опитайте пак след малко.", 502) from error


def _row(token: str, path=None):
    if not token or len(token) > 100:
        raise ResetError("Връзката не е пълна — отворете я от писмото още веднъж.", 400)
    with auth._db(path) as con:
        _table(con)
        ред = con.execute("""SELECT r.*, u.email FROM password_resets r JOIN users u ON u.id = r.user_id
                             WHERE r.token = ?""", (_digest(token),)).fetchone()
    if ред is None or ред["used_at"] or ред["expires_at"] < time.time():
        raise ResetError("Връзката е изтекла или вече е използвана — поискайте нова.", 410)
    return ред


def check(token: str, path=None) -> dict:
    return {"email": _row(token, path)["email"]}


def reset(token: str, password: str, path=None) -> tuple[dict, str]:
    ред = _row(token, path)
    if len(password or "") < auth.MIN_PASSWORD:
        raise ResetError(f"Паролата трябва да е поне {auth.MIN_PASSWORD} знака.")
    if len(password) > 256:
        raise ResetError("Паролата е твърде дълга.")
    with auth._db(path) as con:
        _table(con)
        # изразходва се точно веднъж — и при две едновременни заявки
        if con.execute("UPDATE password_resets SET used_at = ? WHERE token = ? AND used_at IS NULL",
                       (time.time(), ред["token"])).rowcount != 1:
            raise ResetError("Връзката е изтекла или вече е използвана — поискайте нова.", 410)
        con.execute("UPDATE password_resets SET used_at = ? WHERE user_id = ? AND used_at IS NULL", (time.time(), ред["user_id"]))
        con.execute("UPDATE users SET password = ? WHERE id = ?", (auth.hash_password(password), ред["user_id"]))
        con.execute("DELETE FROM sessions WHERE user_id = ?", (ред["user_id"],))     # навсякъде излиза
        профил = con.execute("SELECT * FROM users WHERE id = ?", (ред["user_id"],)).fetchone()
    return auth._public(профил), auth.new_session(ред["user_id"], path)
