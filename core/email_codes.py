"""Кодове по имейл: потвърждаване на имейла при регистрация, двуфакторен вход
и включване/изключване на двуфакторната защита.

    start(цел, имейл, …)   нова заявка: код от 6 цифри в писмо → {ticket, email (скрит), purpose}
    resend(ticket)          нов код за същата заявка — след 45 секунди
    peek(ticket)            за коя цел и кой имейл (скрит) е заявката — за страницата за вход
    verify(ticket, код)     верен ли е кодът; заявката се изразходва → редът ѝ

Кодът важи 10 минути; след 5 грешни опита заявката отпада и се иска нов код.
Браузърът държи само знака на заявката (`ticket`); кодът идва в писмото и се
въвежда за нея. В базата е само отпечатъкът и на двете (sha256) — изтекла
база не дава нито вход, нито кодове. Най-много 6 писма на час за един имейл.

Регистрацията не създава профил, докато имейлът не се потвърди: името и
отпечатъкът на паролата чакат в заявката (`data`). Писмата са в темата
Dometria (core/mail_theme.py) и тръгват като тези за забравена парола.
"""
from __future__ import annotations

import hashlib
import hmac
import html as htmlmod
import json
import math
import secrets
import smtplib
import threading
import time

from core import auth, mail_theme

TTL = 10 * 60
ОПИТИ = 5
ПАУЗА = 45
НА_ЧАС = 6
ДО_НОВ_КОД = 60 * 60          # нов код за заявката — до час след първия
ЦЕЛИ = ("register", "login", "2fa-on", "2fa-off")
# Писмата са на английски за всички (решение от 09.11.2026) — българските текстове остават в TEXTS
ПИСМАТА = "en"

_lock = threading.Lock()
_писма: dict[str, list[float]] = {}


def _table(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS email_codes(
        ticket TEXT PRIMARY KEY, purpose TEXT NOT NULL, email TEXT NOT NULL, user_id INTEGER,
        code TEXT NOT NULL, data TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL,
        sent_at REAL NOT NULL, expires_at REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        used_at REAL, ip TEXT)""")


def _h(*части: str) -> str:
    return hashlib.sha256("|".join(части).encode()).hexdigest()


def скрит(email: str) -> str:
    """ivan.petrov@gmail.com → iv•••••••@gmail.com — на страницата, не в писмото."""
    име, _, домейн = email.partition("@")
    видимо = име[:2] if len(име) > 3 else име[:1]
    return видимо + "•" * max(2, len(име) - len(видимо)) + "@" + домейн


def _има_право(email: str) -> bool:
    """Вярно, ако имейлът още може да получи писмо този час (и го отбелязва)."""
    сега = time.time()
    with _lock:
        скорошни = [t for t in _писма.get(email, []) if сега - t < 3600]
        if len(скорошни) >= НА_ЧАС:
            _писма[email] = скорошни
            return False
        _писма[email] = скорошни + [сега]
        return True


def _нов_код() -> str:
    return f"{secrets.randbelow(10 ** 6):06d}"


# --- писмата ---------------------------------------------------------------------------

TEXTS = {
    "bg": {
        "register": ("Потвърдете имейла си", "Потвърдете имейла",
                     "Въведете този код, за да създадем профила ви в Dometria:"),
        "login": ("Кодът за вход в Dometria", "Код за вход",
                  "Някой — надяваме се вие — влиза в профила <b>{имейл}</b>. Кодът за вход е:"),
        "2fa-on": ("Включване на двуфакторната защита", "Двуфакторна защита",
                   "Въведете този код, за да включите двуфакторната защита на профила <b>{имейл}</b>:"),
        "2fa-off": ("Изключване на двуфакторната защита", "Двуфакторна защита",
                    "Въведете този код, за да изключите двуфакторната защита на профила <b>{имейл}</b>:"),
        "subject": "{код} е кодът ви за Dometria",
        "note": "Кодът важи 10 минути. Ако не сте го поискали вие, пренебрегнете писмото — без кода никой не влиза.",
        "note_login": "Кодът важи 10 минути. Ако не влизате вие, някой знае паролата ви — сменете я от "
                      "Настройки → Сигурност.",
        "hello": "Здравейте, {име},", "hello_anon": "Здравейте,", "team": "Екипът на Dometria",
        "password-set": ("В профила ви е добавена парола", "Добавена парола",
                         "Вече можете да влизате в профила <b>{имейл}</b> и с имейл и парола, не само с Google."),
        "password-changed": ("Паролата ви е сменена", "Сменена парола",
                             "Паролата за профила <b>{имейл}</b> в Dometria беше сменена."),
        "notice_note": "Ако не сте били вие, задайте нова парола от „Забравена парола“ на страницата за вход "
                       "и ни пишете на support@dometria.app.",
    },
    "en": {
        "register": ("Confirm your email", "Confirm your email",
                     "Enter this code to create your Dometria account:"),
        "login": ("Your Dometria sign-in code", "Sign-in code",
                  "Someone — hopefully you — is signing in to <b>{имейл}</b>. Your sign-in code is:"),
        "2fa-on": ("Turn on two-step verification", "Two-step verification",
                   "Enter this code to turn on two-step verification for <b>{имейл}</b>:"),
        "2fa-off": ("Turn off two-step verification", "Two-step verification",
                    "Enter this code to turn off two-step verification for <b>{имейл}</b>:"),
        "subject": "{код} is your Dometria code",
        "note": "The code works for 10 minutes. If you didn't ask for it, ignore this email — nobody gets in without it.",
        "note_login": "The code works for 10 minutes. If this isn't you, someone knows your password — change it in "
                      "Settings → Security.",
        "hello": "Hi {име},", "hello_anon": "Hi,", "team": "The Dometria team",
        "password-set": ("A password was added to your account", "Password added",
                         "You can now sign in to <b>{имейл}</b> with your email and password, not only with Google."),
        "password-changed": ("Your password was changed", "Password changed",
                             "The password for <b>{имейл}</b> on Dometria was changed."),
        "notice_note": "If this wasn't you, set a new password with “Forgot password” on the sign-in page and "
                       "write to us at support@dometria.app.",
    },
}


def _писмо(заглавие: str, тяло: str, тема: str, преглед: str, lang: str, текст: str) -> tuple[str, str, str]:
    from core import webmail

    т = TEXTS.get(lang, TEXTS["bg"])
    html = mail_theme.render("dometria", f"<h1>{заглавие}</h1>{тяло}", subject=тема, name=т["team"], signature="",
                             address=webmail.address(), site=webmail.site(), social=webmail.social(),
                             preview=преглед, lang=lang)
    return тема, html, f"{текст}\n\n-- \n{т['team']}\n{webmail.address()}"


def letter(purpose: str, *, code: str, email: str, name: str = "", lang: str = "bg") -> tuple[str, str, str]:
    """(тема, html, текст) на писмото с кода — голям и слят: Gmail (и iOS) го разпознават като код
    за потвърждение и предлагат „Копиране на кода“ само когато цифрите са едно цяло до думата „код“;
    с „123 456“ не го разпознаваха. Разредени са само на вид (letter-spacing)."""
    lang = ПИСМАТА
    from core import webmail

    т = TEXTS.get(lang, TEXTS["bg"])
    _, заглавие, увод = т[purpose]
    поздрав = т["hello"].format(име=htmlmod.escape(name)) if name else т["hello_anon"]
    бележка = т["note_login"] if purpose == "login" else т["note"]
    кутия = (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:22px 0 22px"><tr>'
             f'<td style="padding:16px 26px;border-radius:14px;background:#f2f0ea;border:1px solid #e0dacf;'
             f'font:700 34px/1 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;letter-spacing:.18em;color:#343a2c">'
             f'{code}</td></tr></table>')
    тяло = (f'<p>{поздрав}</p><p>{увод.format(имейл=htmlmod.escape(email))}</p>{кутия}'
            f'<p style="color:#6c705f;font-size:13px;line-height:1.6">{бележка}</p>')
    тема = т["subject"].format(код=code)
    текст = (f"{заглавие}\n\n{(т['hello'].format(име=name) if name else т['hello_anon'])}\n\n"
             f"{webmail.to_text(увод.format(имейл=email))}\n\n    {code}\n\n{бележка}")
    return _писмо(заглавие, тяло, тема, т["subject"].format(код=code), lang, текст)


def notice(kind: str, *, email: str, name: str = "", lang: str = "bg") -> tuple[str, str, str]:
    """Писмото „добавена/сменена парола“ — без код, за сведение."""
    lang = ПИСМАТА
    from core import webmail

    т = TEXTS.get(lang, TEXTS["bg"])
    тема, заглавие, увод = т[kind]
    поздрав = т["hello"].format(име=htmlmod.escape(name)) if name else т["hello_anon"]
    тяло = (f'<p>{поздрав}</p><p>{увод.format(имейл=htmlmod.escape(email))}</p>'
            f'<p style="color:#6c705f;font-size:13px;line-height:1.6">{т["notice_note"]}</p>')
    текст = f"{заглавие}\n\n{webmail.to_text(увод.format(имейл=email))}\n\n{т['notice_note']}"
    return _писмо(заглавие, тяло, тема, тема, lang, текст)


def _прати(to: str, писмо: tuple[str, str, str]) -> None:
    from core import password_reset

    тема, html, текст = писмо
    password_reset._send(to, тема, html, текст)


def tell(kind: str, email: str, name: str = "", lang: str = "bg") -> None:
    """Писмо за сведение; ако не тръгне — не спира действието (то вече е станало)."""
    try:
        _прати(email, notice(kind, email=email, name=name, lang=lang))
    except (smtplib.SMTPException, OSError):
        pass


# --- заявките ----------------------------------------------------------------------------

def start(purpose: str, email: str, *, user_id: int | None = None, name: str = "", data: dict | None = None,
          ip: str = "", lang: str = "bg", path=None) -> dict:
    """Нова заявка с код в писмо. Връща знака за браузъра (не кода)."""
    if purpose not in ЦЕЛИ:
        raise ValueError(purpose)
    if not _има_право(email):
        raise auth.AuthError("Пратихме ви вече няколко кода — опитайте отново след малко.", 429)
    знак, код, сега = secrets.token_urlsafe(24), _нов_код(), time.time()
    with auth._db(path) as con:
        _table(con)
        con.execute("DELETE FROM email_codes WHERE created_at < ?", (сега - 86400,))
        # една жива заявка за цел и имейл: новата заменя старата
        con.execute("DELETE FROM email_codes WHERE purpose = ? AND email = ? AND used_at IS NULL", (purpose, email))
        con.execute("""INSERT INTO email_codes(ticket, purpose, email, user_id, code, data, created_at, sent_at,
                       expires_at, ip) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (_h(знак), purpose, email, user_id, _h(знак, код), json.dumps(data or {}), сега, сега,
                     сега + TTL, ip))
    try:
        _прати(email, letter(purpose, code=код, email=email, name=name, lang=lang))
    except (smtplib.SMTPException, OSError) as error:
        with auth._db(path) as con:
            con.execute("DELETE FROM email_codes WHERE ticket = ?", (_h(знак),))
        raise auth.AuthError("Писмото с кода не тръгна — опитайте пак след малко.", 502) from error
    return {"ticket": знак, "email": скрит(email), "purpose": purpose, "expires_in": TTL}


def _row(ticket: str, path=None):
    if not ticket or len(ticket) > 100:
        return None
    with auth._db(path) as con:
        _table(con)
        return con.execute("SELECT * FROM email_codes WHERE ticket = ?", (_h(ticket),)).fetchone()


def peek(ticket: str, path=None) -> dict:
    ред = _row(ticket, path)
    if ред is None or ред["used_at"] or time.time() - ред["created_at"] > ДО_НОВ_КОД:
        raise auth.AuthError("Заявката е изтекла — започнете отначало.", 410)
    return {"email": скрит(ред["email"]), "purpose": ред["purpose"]}


def resend(ticket: str, ip: str = "", lang: str = "bg", path=None) -> dict:
    ред = _row(ticket, path)
    сега = time.time()
    if ред is None or ред["used_at"] or сега - ред["created_at"] > ДО_НОВ_КОД:
        raise auth.AuthError("Заявката е изтекла — започнете отначало.", 410)
    остава = ПАУЗА - (сега - ред["sent_at"])
    if остава > 0:
        raise auth.AuthError(f"Изчакайте {math.ceil(остава)} секунди за нов код.", 429)
    if not _има_право(ред["email"]):
        raise auth.AuthError("Пратихме ви вече няколко кода — опитайте отново след малко.", 429)
    код = _нов_код()
    with auth._db(path) as con:
        con.execute("UPDATE email_codes SET code = ?, sent_at = ?, expires_at = ?, attempts = 0 WHERE ticket = ?",
                    (_h(ticket, код), сега, сега + TTL, ред["ticket"]))
    име = ""
    if ред["user_id"]:
        with auth._db(path) as con:
            профил = con.execute("SELECT name FROM users WHERE id = ?", (ред["user_id"],)).fetchone()
        име = профил["name"] if профил else ""
    else:
        име = json.loads(ред["data"] or "{}").get("name", "")
    try:
        _прати(ред["email"], letter(ред["purpose"], code=код, email=ред["email"], name=име, lang=lang))
    except (smtplib.SMTPException, OSError) as error:
        raise auth.AuthError("Писмото с кода не тръгна — опитайте пак след малко.", 502) from error
    return {"ticket": ticket, "email": скрит(ред["email"]), "purpose": ред["purpose"], "expires_in": TTL}


def verify(ticket: str, code: str, ip: str = "", path=None):
    """Верен ли е кодът — заявката се изразходва точно веднъж; връща реда ѝ."""
    auth._throttle(ip)
    ред = _row(ticket, path)
    if ред is None or ред["used_at"]:
        raise auth.AuthError("Заявката е изтекла — започнете отначало.", 410)
    if ред["attempts"] >= ОПИТИ:
        raise auth.AuthError("Твърде много грешни опити — поискайте нов код.", 429)
    if ред["expires_at"] < time.time():
        raise auth.AuthError("Кодът е изтекъл — поискайте нов.", 410)
    код = "".join(ch for ch in str(code or "") if ch.isdigit())
    if not hmac.compare_digest(ред["code"], _h(ticket, код)):
        with auth._db(path) as con:
            con.execute("UPDATE email_codes SET attempts = attempts + 1 WHERE ticket = ?", (ред["ticket"],))
        auth._failed(ip)
        остават = ОПИТИ - ред["attempts"] - 1
        if остават <= 0:
            raise auth.AuthError("Твърде много грешни опити — поискайте нов код.", 429)
        raise auth.AuthError(f"Грешен код. Остават {остават} опита.", 400)
    with auth._db(path) as con:
        if con.execute("UPDATE email_codes SET used_at = ? WHERE ticket = ? AND used_at IS NULL",
                       (time.time(), ред["ticket"])).rowcount != 1:
            raise auth.AuthError("Заявката е изтекла — започнете отначало.", 410)
    return ред
