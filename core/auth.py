"""Профили: имейл и парола, вход с Google или Discord, сесии.

Само стандартната библиотека:

* профилите и сесиите са в SQLite — `var/accounts.sqlite` (извън `web/`,
  не влиза в репото);
* паролите — scrypt (n=2¹⁴, r=8, p=1) със собствена сол за всеки профил;
  сравнението е в постоянно време;
* сесията е случаен знак в бисквитка `as_session` (HttpOnly, SameSite=Lax,
  Secure при HTTPS); в базата е само неговият SHA-256 — изтекла база не
  дава вход;
* грешните опити за вход се броят по адрес: 8 за 10 минути, после пауза.

Входът с Google е OAuth 2.0 / OpenID Connect с код за достъп и PKCE,
обменен на сървъра. Работи, щом в `.env` са ключовете:

    ARCHISTUDIO_PUBLIC_URL=https://…           адресът, на който сайтът се вижда (HTTPS)
    ARCHISTUDIO_APP_URL=https://app.…          таблото на свой поддомейн (по желание);
                                               Google връща там: <адресът>/auth/google/callback
    GOOGLE_CLIENT_ID=… GOOGLE_CLIENT_SECRET=…

Входът с Discord е OAuth 2.0 с код за достъп (обхват identify email guilds.join),
обменен на сървъра; профилът се намира по Discord номера или по потвърдения имейл,
а ботът го добавя в Discord сървъра с ролята на плана (core/discord.join) — без „Verify“.
Приложението е това на бота: Client ID се взима от токена му в
~/dometria-bot/config.json (първата част на токена е номерът на приложението;
DOMETRIA_BOT_CONFIG — друг път, DISCORD_CLIENT_ID — изрично). Client Secret
(Developer Portal → OAuth2) е отделен от токена на бота — записва се с
deploy/discord-login-keys.sh, а адресът <адресът>/auth/discord/callback се
добавя там в Redirects:

    DISCORD_CLIENT_SECRET=…

Без тях бутонът казва, че входът още не е настроен — не се преструва.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "var" / "accounts.sqlite"
AVATAR_DIR = ROOT / "var" / "avatars"     # профилните снимки — качени от самия човек
AVATAR_PX = 256
AVATAR_MAX_BYTES = 4 * 1024 * 1024
# Предпочитанията от настройките: стилът и мерните единици, с които тръгва
# новият план. Само тези ключове и стойности — нищо друго не се пази.
PREFS = {"style": ("modern", "nordic", "classic"),
         "units": ("", "метри", "сантиметри", "милиметри"),
         # разходките (web/assets/guide.js): видяна ли е — за да не се пуска при всяко влизане
         "guide_dashboard": ("", "done"),
         "guide_viewer": ("", "done")}
COOKIE = "as_session"
SESSION_DAYS = 30
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,24}$")
MIN_PASSWORD = 8
MAX_FAILS, FAIL_WINDOW = 8, 600

_lock = threading.Lock()
_fails: dict[str, list[float]] = {}
_states: dict[str, dict] = {}          # OAuth: state → {provider, next, verifier, at}


class AuthError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


# --- базата ---------------------------------------------------------------------

def _db(path: Path | None = None) -> sqlite3.Connection:
    path = path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL DEFAULT '',
            password TEXT, google_sub TEXT UNIQUE, created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at REAL NOT NULL, expires_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS usage_log(
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            plan_id TEXT, at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS ai_render_log(
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            plan_id TEXT, job TEXT, at REAL NOT NULL);
    """)
    колони = {r["name"] for r in con.execute("PRAGMA table_info(users)")}
    with con:
        if "plan" not in колони:
            con.execute("ALTER TABLE users ADD COLUMN plan TEXT NOT NULL DEFAULT 'free'")
        if "plan_until" not in колони:           # план с край (взет с промо код); NULL — без край
            con.execute("ALTER TABLE users ADD COLUMN plan_until REAL")
        if "avatar" not in колони:               # кога е качена снимката (за адреса ѝ); NULL — няма
            con.execute("ALTER TABLE users ADD COLUMN avatar REAL")
        if "prefs" not in колони:
            con.execute("ALTER TABLE users ADD COLUMN prefs TEXT NOT NULL DEFAULT '{}'")
        if "bonus" not in колони:                # подарени генерирания (add_bonus) — не изтичат с месеца
            con.execute("ALTER TABLE users ADD COLUMN bonus INTEGER NOT NULL DEFAULT 0")
        if "two_factor" not in колони:           # двуфакторна защита: код на имейла при всеки вход
            con.execute("ALTER TABLE users ADD COLUMN two_factor INTEGER NOT NULL DEFAULT 0")
        if "discord_id" not in колони:           # вход с Discord (не е ролята в сървъра — тя е в discord_links)
            con.execute("ALTER TABLE users ADD COLUMN discord_id TEXT")
            con.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_discord_id ON users(discord_id)")
        if "apartment" not in {r["name"] for r in con.execute("PRAGMA table_info(ai_render_log)")}:
            con.execute("ALTER TABLE ai_render_log ADD COLUMN apartment TEXT")   # планът (апартаментът) на рендера
        if "kind" not in {r["name"] for r in con.execute("PRAGMA table_info(usage_log)")}:
            # gen — от месечния лимит; bonus — от подарените; admin — отнето от администратор
            con.execute("ALTER TABLE usage_log ADD COLUMN kind TEXT NOT NULL DEFAULT 'gen'")
    return con


def _prefs(raw: str | None) -> dict:
    try:
        stored = json.loads(raw or "{}")
    except ValueError:
        stored = {}
    return {k: stored[k] if stored.get(k) in allowed else allowed[0] for k, allowed in PREFS.items()}


def _public(row) -> dict:
    return {"email": row["email"], "name": row["name"] or row["email"].split("@")[0],
            "providers": [p for p, k in (("password", "password"), ("google", "google_sub"), ("discord", "discord_id"))
                          if row[k]],
            # само ако файлът го има — иначе снимката е празно кръгче вместо началната буква
            "avatar": (f"/api/auth/avatar?v={int(row['avatar'])}"
                       if row["avatar"] and avatar_path(row["id"]).exists() else None),
            "prefs": _prefs(row["prefs"]), "created_at": row["created_at"],
            "two_factor": bool(row["two_factor"])}


# --- плановете ------------------------------------------------------------------
# Като при AI инструментите: всеки профил е на план (Безплатен, Про, Макс) с
# месечен лимит генерирания. Плановете и лимитите са в data/pricing.json.
# Генерирането се записва в usage_log; „Пусни наново" не се записва.

PRICING_PATH = ROOT / "data" / "pricing.json"


def pricing() -> dict:
    return json.loads(PRICING_PATH.read_text(encoding="utf-8"))


def _month_start(now: float | None = None) -> float:
    t = time.localtime(now or time.time())
    return time.mktime((t.tm_year, t.tm_mon, 1, 0, 0, 0, 0, 0, -1))


def _month_counts(con, user_id: int) -> tuple[int, int]:
    """(от месечния лимит, от подарените) — генериранията този месец."""
    редове = dict(con.execute("SELECT kind = 'bonus', COUNT(*) FROM usage_log WHERE user_id = ? AND at >= ? GROUP BY 1",
                              (user_id, _month_start())).fetchall())
    return редове.get(0, 0), редове.get(1, 0)


def usage(user_id: int, path: Path | None = None) -> dict:
    """Планът на профила, лимитът му и колко е използвано този месец.
    Подарените генерирания (bonus) се добавят към лимита и не изтичат с месеца:
    limit = лимитът на плана + останалите подарени + подарените, ползвани този месец."""
    with _db(path) as con:
        row = con.execute("SELECT plan, plan_until, bonus FROM users WHERE id = ?", (user_id,)).fetchone()
        if row and row["plan_until"] and row["plan_until"] < time.time():     # промо планът изтече
            con.execute("UPDATE users SET plan = 'free', plan_until = NULL WHERE id = ?", (user_id,))
            row = con.execute("SELECT plan, plan_until, bonus FROM users WHERE id = ?", (user_id,)).fetchone()
        от_плана, от_бонуса = _month_counts(con, user_id)
    plan_id = row["plan"] if row else "free"
    plan = next((p for p in pricing()["plans"] if p["id"] == plan_id), pricing()["plans"][0])
    бонус = row["bonus"] if row else 0
    return {"plan": plan["id"], "plan_name": plan["name"], "limit": plan["limit"] + бонус + от_бонуса,
            "used": от_плана + от_бонуса, "plan_limit": plan["limit"], "bonus": бонус,
            "until": row["plan_until"] if row else None, "resets": _next_month_start()}


def _next_month_start(now: float | None = None) -> float:
    t = time.localtime(now or time.time())
    година, месец = (t.tm_year + 1, 1) if t.tm_mon == 12 else (t.tm_year, t.tm_mon + 1)
    return time.mktime((година, месец, 1, 0, 0, 0, 0, 0, -1))


def usage_history(user_id: int, limit: int = 30, path: Path | None = None) -> list[dict]:
    """Последните генерирания — кога и на кой план."""
    with _db(path) as con:
        rows = con.execute("SELECT plan_id, at FROM usage_log WHERE user_id = ? AND kind != 'admin' "
                           "ORDER BY at DESC LIMIT ?", (user_id, limit)).fetchall()
    return [{"plan": r["plan_id"], "at": r["at"]} for r in rows]


def record_generation(user_id: int, plan_id: str, path: Path | None = None) -> dict:
    """Записва едно генериране: първо от месечния лимит на плана, после от подарените."""
    сега = usage(user_id, path)
    with _db(path) as con:
        con.execute("BEGIN IMMEDIATE")              # двама наведнъж не минават над лимита
        от_плана, от_бонуса = _month_counts(con, user_id)
        бонус = con.execute("SELECT bonus FROM users WHERE id = ?", (user_id,)).fetchone()
        бонус = бонус[0] if бонус else 0
        if от_плана < сега["plan_limit"]:
            вид = "gen"
        elif бонус > 0:
            вид = "bonus"
            con.execute("UPDATE users SET bonus = bonus - 1 WHERE id = ?", (user_id,))
        else:
            con.rollback()
            raise AuthError(f"Използвахте {сега['limit']} от {сега['limit']} генерирания на план „{сега['plan_name']}“ "
                            "за този месец. Вижте плановете: /#ceni", 402)
        con.execute("INSERT INTO usage_log(user_id, plan_id, at, kind) VALUES(?, ?, ?, ?)",
                    (user_id, plan_id, time.time(), вид))
        con.commit()
    return usage(user_id, path)


# --- фотореалистичният изглед (core/ai_render.py) ---------------------------------
# Отделен месечен брой за всеки план (pricing.json → ai_renders), отделно от
# генериранията: изображение от Gemini струва пари, генерирането на план — не.
# Записва се само сполучлив рендер.

def ai_render_usage(user_id: int, path: Path | None = None) -> dict:
    сега = usage(user_id, path)
    plan = next((p for p in pricing()["plans"] if p["id"] == сега["plan"]), pricing()["plans"][0])
    with _db(path) as con:
        used = con.execute("SELECT COUNT(*) FROM ai_render_log WHERE user_id = ? AND at >= ?",
                           (user_id, _month_start())).fetchone()[0]
    return {"plan": сега["plan"], "plan_name": сега["plan_name"], "limit": int(plan.get("ai_renders", 0)),
            "used": used, "resets": _next_month_start()}


def record_ai_render(user_id: int, job: str, apartment: str | None = None, path: Path | None = None) -> dict:
    сега = ai_render_usage(user_id, path)
    with _db(path) as con:
        con.execute("INSERT INTO ai_render_log(user_id, plan_id, job, apartment, at) VALUES(?, ?, ?, ?, ?)",
                    (user_id, сега["plan"], job, apartment, time.time()))
    return ai_render_usage(user_id, path)


def ai_render_history(user_id: int, limit: int = 10, path: Path | None = None) -> list[dict]:
    """Последните фотореалистични изгледи — кога и от кой план (апартамент)."""
    with _db(path) as con:
        rows = con.execute("SELECT apartment, at FROM ai_render_log WHERE user_id = ? ORDER BY at DESC LIMIT ?",
                           (user_id, limit)).fetchall()
    return [{"plan": r["apartment"], "at": r["at"]} for r in rows]


def add_bonus(user_id: int, count: int, path: Path | None = None) -> dict:
    """Подарява генерирания (над месечния лимит, без срок)."""
    if count < 1:
        raise AuthError("броят трябва да е положителен")
    with _db(path) as con:
        if con.execute("UPDATE users SET bonus = bonus + ? WHERE id = ?", (count, user_id)).rowcount == 0:
            raise AuthError("няма такъв профил", 404)
    return usage(user_id, path)


def take_generations(user_id: int, count: int, path: Path | None = None) -> tuple[int, dict]:
    """Отнема генерирания: първо от подарените, после от оставащите за месеца
    (записват се като използвани, вид admin — не се виждат в историята).
    Връща колко са отнети наистина (не повече от наличните) и плана след това."""
    if count < 1:
        raise AuthError("броят трябва да е положителен")
    сега = usage(user_id, path)
    with _db(path) as con:
        con.execute("BEGIN IMMEDIATE")
        ред = con.execute("SELECT bonus FROM users WHERE id = ?", (user_id,)).fetchone()
        if ред is None:
            con.rollback()
            raise AuthError("няма такъв профил", 404)
        от_бонуса = min(count, ред[0])
        con.execute("UPDATE users SET bonus = bonus - ? WHERE id = ?", (от_бонуса, user_id))
        от_плана, _ = _month_counts(con, user_id)
        от_месеца = min(count - от_бонуса, max(0, сега["plan_limit"] - от_плана))
        сега_ = time.time()
        con.executemany("INSERT INTO usage_log(user_id, plan_id, at, kind) VALUES(?, 'admin', ?, 'admin')",
                        [(user_id, сега_)] * от_месеца)
        con.commit()
    return от_бонуса + от_месеца, usage(user_id, path)


def set_plan(user_id: int, plan_id: str, path: Path | None = None, until: float | None = None) -> None:
    """Слага профила на план; `until` — до кога (промо код), None — без край (абонамент)."""
    if plan_id not in {p["id"] for p in pricing()["plans"]}:
        raise AuthError(f"няма такъв план: {plan_id}")
    with _db(path) as con:
        con.execute("UPDATE users SET plan = ?, plan_until = ? WHERE id = ?", (plan_id, until, user_id))


# --- настройките на профила -------------------------------------------------------

def _row(user_id: int, path: Path | None = None):
    with _db(path) as con:
        row = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise AuthError("няма такъв профил", 404)
    return row


def update_profile(user_id: int, name: str | None = None, prefs: dict | None = None,
                   path: Path | None = None) -> dict:
    """Името и предпочитанията от настройките."""
    row = _row(user_id, path)
    нови = {}
    if name is not None:
        name = " ".join(str(name).split())
        if not name:
            raise AuthError("Името не може да е празно.")
        if len(name) > 80:
            raise AuthError("Името е до 80 знака.")
        нови["name"] = name
    if prefs is not None:
        if not isinstance(prefs, dict):
            raise AuthError("лоши предпочитания")
        сега = _prefs(row["prefs"])
        for k, v in prefs.items():
            if k not in PREFS or v not in PREFS[k]:
                raise AuthError(f"непозната настройка: {k}")
            сега[k] = v
        нови["prefs"] = json.dumps(сега, ensure_ascii=False)
    if нови:
        with _db(path) as con:
            con.execute(f"UPDATE users SET {', '.join(k + ' = ?' for k in нови)} WHERE id = ?",
                        (*нови.values(), user_id))
    return _public(_row(user_id, path))


def avatar_path(user_id: int) -> Path:
    return AVATAR_DIR / f"{user_id}.webp"


def set_avatar(user_id: int, data: bytes, path: Path | None = None) -> dict:
    """Профилна снимка: проверява се, че е снимка, изрязва се на квадрат и
    се записва наново като WebP 256×256 — без EXIF (място, апарат)."""
    from io import BytesIO

    from PIL import Image, ImageOps

    if not data or len(data) > AVATAR_MAX_BYTES:
        raise AuthError("Снимката трябва да е до 4 MB.")
    try:
        with Image.open(BytesIO(data)) as img:
            if img.format not in ("PNG", "JPEG", "WEBP", "GIF"):
                raise AuthError("Снимката трябва да е PNG, JPEG или WebP.")
            if img.width * img.height > 40_000_000:
                raise AuthError("Снимката е твърде голяма.")
            img = ImageOps.exif_transpose(img).convert("RGB")
            img = ImageOps.fit(img, (AVATAR_PX, AVATAR_PX), Image.LANCZOS)
    except AuthError:
        raise
    except Exception:
        raise AuthError("Файлът не е снимка.")
    AVATAR_DIR.mkdir(parents=True, exist_ok=True)
    временен = avatar_path(user_id).with_suffix(".tmp")
    img.save(временен, "WEBP", quality=86)
    временен.replace(avatar_path(user_id))
    with _db(path) as con:
        con.execute("UPDATE users SET avatar = ? WHERE id = ?", (time.time(), user_id))
    return _public(_row(user_id, path))


def remove_avatar(user_id: int, path: Path | None = None) -> dict:
    avatar_path(user_id).unlink(missing_ok=True)
    with _db(path) as con:
        con.execute("UPDATE users SET avatar = NULL WHERE id = ?", (user_id,))
    return _public(_row(user_id, path))


def logout_all(user_id: int, path: Path | None = None) -> int:
    """Изход от всички устройства — всички сесии на профила."""
    with _db(path) as con:
        return con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,)).rowcount


def delete_account(user_id: int, path: Path | None = None) -> None:
    """Профилът, сесиите, историята, снимката, връзката с Discord и връзките
    за нова парола. Плановете се трият от сървъра (той знае папките им);
    използваните промо кодове остават, за да не се взимат наново с нов профил."""
    with _db(path) as con:
        con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        con.execute("DELETE FROM usage_log WHERE user_id = ?", (user_id,))
        for таблица in ("billing", "discord_links", "password_resets", "ai_render_log"):    # външните ключове не са включени в SQLite
            if con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (таблица,)).fetchone():
                con.execute(f"DELETE FROM {таблица} WHERE user_id = ?", (user_id,))
        con.execute("DELETE FROM users WHERE id = ?", (user_id,))
    avatar_path(user_id).unlink(missing_ok=True)


# --- паролите -------------------------------------------------------------------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$16384$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def check_password(password: str, stored: str | None) -> bool:
    try:
        _, n, r, p, salt, digest = (stored or "").split("$")
        got = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt),
                             n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


def _normal_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL.match(email):
        raise AuthError("Това не прилича на имейл адрес.")
    return email


def _throttle(ip: str) -> None:
    now = time.time()
    with _lock:
        recent = [t for t in _fails.get(ip, []) if now - t < FAIL_WINDOW]
        _fails[ip] = recent
        if len(recent) >= MAX_FAILS:
            raise AuthError("Твърде много опити. Опитайте отново след няколко минути.", 429)


def _failed(ip: str) -> None:
    with _lock:
        _fails.setdefault(ip, []).append(time.time())


# --- профили и сесии -------------------------------------------------------------

def email_status(email: str, path: Path | None = None) -> dict:
    """Има ли профил с този имейл и как се влиза в него — за формата „имейл първо"."""
    email = _normal_email(email)
    with _db(path) as con:
        row = con.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if not row:
        return {"exists": False}
    return {"exists": True, "password": bool(row["password"]),
            "providers": _public(row)["providers"]}


def register(email: str, password: str, name: str = "", path: Path | None = None) -> tuple[dict, str]:
    email = _normal_email(email)
    if len(password or "") < MIN_PASSWORD:
        raise AuthError(f"Паролата трябва да е поне {MIN_PASSWORD} знака.")
    if len(password) > 256:
        raise AuthError("Паролата е твърде дълга.")
    name = (name or "").strip()[:80]
    with _db(path) as con:
        row = con.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row and row["password"]:
            raise AuthError("Вече има профил с този имейл — влезте с паролата си.", 409)
        if row:                                     # влизал е с Google/Discord — паролата си я задава от настройките
            raise AuthError(само_с_доставчик(row), 409)
        cur = con.execute("INSERT INTO users(email, name, password, created_at) VALUES(?, ?, ?, ?)",
                          (email, name, hash_password(password), time.time()))
        user_id = cur.lastrowid
        row = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _public(row), new_session(user_id, path)


def login(email: str, password: str, ip: str = "", path: Path | None = None) -> tuple[dict, str]:
    _throttle(ip)
    email = _normal_email(email)
    with _db(path) as con:
        row = con.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    # пресмята се и без профил — времето на отговора не издава кой имейл съществува
    ok = check_password(password or "", row["password"] if row else hash_password("x" * 12))
    if not row or not ok:
        _failed(ip)
        raise AuthError("Грешен имейл или парола.", 401)
    return _public(row), new_session(row["id"], path)


# --- код на имейла: регистрация, двуфакторен вход, парола (core/email_codes.py) ----
# `register` и `login` създават профил и сесия веднага — за админ панела и
# тестовете. През сайта минава всичко през тези: регистрацията чака кода,
# а при включена двуфакторна защита входът — също.

САМО_GOOGLE = ("Този имейл е свързан с вход през Google — влезте оттам; парола може да си зададете "
               "от Настройки → Сигурност.")
САМО_DISCORD = ("Този имейл е свързан с вход през Discord — влезте оттам; парола може да си зададете "
                "от Настройки → Сигурност.")


def само_с_доставчик(row) -> str:
    """Профил без парола: с какво се влиза в него."""
    return САМО_GOOGLE if row["google_sub"] or not row["discord_id"] else САМО_DISCORD


def _нова_парола(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise AuthError(f"Паролата трябва да е поне {MIN_PASSWORD} знака.")
    if len(password) > 256:
        raise AuthError("Паролата е твърде дълга.")


def start_registration(email: str, password: str, name: str = "", ip: str = "", lang: str = "bg",
                       path: Path | None = None) -> dict:
    """Регистрацията през сайта: код на имейла; профилът се създава с него (`complete`)."""
    from core import email_codes

    _throttle(ip)
    email = _normal_email(email)
    _нова_парола(password)
    name = (name or "").strip()[:80]
    with _db(path) as con:
        row = con.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if row and row["password"]:
        raise AuthError("Вече има профил с този имейл — влезте с паролата си.", 409)
    if row:
        raise AuthError(само_с_доставчик(row), 409)
    return email_codes.start("register", email, name=name, ip=ip, lang=lang, path=path,
                             data={"name": name, "password": hash_password(password)})


def password_login(email: str, password: str, ip: str = "", lang: str = "bg", path: Path | None = None) -> dict:
    """Входът през сайта: {"user", "token"} — или {"verify"} (код на имейла) при двуфакторна защита."""
    from core import email_codes

    _throttle(ip)
    email = _normal_email(email)
    with _db(path) as con:
        row = con.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    ok = check_password(password or "", row["password"] if row else hash_password("x" * 12))
    if not row or not ok:
        _failed(ip)
        raise AuthError("Грешен имейл или парола.", 401)
    if row["two_factor"]:
        return {"verify": email_codes.start("login", email, user_id=row["id"], name=row["name"] or "",
                                            ip=ip, lang=lang, path=path)}
    return {"user": _public(row), "token": new_session(row["id"], path)}


def complete(ticket: str, code: str, user_id: int | None = None, ip: str = "", path: Path | None = None) -> dict:
    """Кодът от писмото → новият профил, входът или смяната на защитата.
    Връща {"user", "token"} (нова сесия) или {"user"} (смяна от настройките)."""
    from core import email_codes

    заявка = email_codes.verify(ticket, code, ip, path)
    цел = заявка["purpose"]
    if цел == "register":
        данни = json.loads(заявка["data"] or "{}")
        with _db(path) as con:
            if con.execute("SELECT 1 FROM users WHERE email = ?", (заявка["email"],)).fetchone():
                raise AuthError("Вече има профил с този имейл — влезте с паролата си.", 409)
            cur = con.execute("INSERT INTO users(email, name, password, created_at) VALUES(?, ?, ?, ?)",
                              (заявка["email"], данни.get("name", ""), данни["password"], time.time()))
            row = con.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
        return {"user": _public(row), "token": new_session(row["id"], path), "created": True}
    with _db(path) as con:
        row = con.execute("SELECT * FROM users WHERE id = ?", (заявка["user_id"],)).fetchone()
    if row is None:
        raise AuthError("Профилът вече го няма.", 410)
    if цел == "login":
        return {"user": _public(row), "token": new_session(row["id"], path)}
    if user_id != row["id"]:                        # защитата се сменя само от самия профил
        raise AuthError("Влезте в профила си, за да смените защитата.", 403)
    with _db(path) as con:
        con.execute("UPDATE users SET two_factor = ? WHERE id = ?", (int(цел == "2fa-on"), row["id"]))
        row = con.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
    return {"user": _public(row)}


def start_two_factor(user_id: int, enable: bool, ip: str = "", lang: str = "bg", path: Path | None = None) -> dict:
    """Включване или изключване на двуфакторната защита — и двете с код на имейла."""
    from core import email_codes

    row = _row(user_id, path)
    if bool(row["two_factor"]) == bool(enable):
        raise AuthError("Двуфакторната защита вече е включена." if enable
                        else "Двуфакторната защита вече е изключена.", 409)
    return email_codes.start("2fa-on" if enable else "2fa-off", row["email"], user_id=user_id,
                             name=row["name"] or "", ip=ip, lang=lang, path=path)


def set_password(user_id: int, password: str, current: str | None = None, keep_token: str | None = None,
                 lang: str = "bg", path: Path | None = None) -> dict:
    """Парола от настройките. Профил само с Google си задава първа парола — влязъл
    е, това стига; иначе трябва и сегашната. Другите сесии излизат; идва писмо."""
    from core import email_codes

    _нова_парола(password)
    row = _row(user_id, path)
    имаше = bool(row["password"])
    if имаше and not check_password(current or "", row["password"]):
        raise AuthError("Сегашната парола не е вярна.", 403)
    запази = hashlib.sha256(keep_token.encode()).hexdigest() if keep_token else ""
    with _db(path) as con:
        con.execute("UPDATE users SET password = ? WHERE id = ?", (hash_password(password), user_id))
        con.execute("DELETE FROM sessions WHERE user_id = ? AND token != ?", (user_id, запази))
        row = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    email_codes.tell("password-changed" if имаше else "password-set", row["email"], row["name"] or "", lang)
    return _public(row)


def new_session(user_id: int, path: Path | None = None) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _db(path) as con:
        con.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
        con.execute("INSERT INTO sessions VALUES(?, ?, ?, ?)",
                    (hashlib.sha256(token.encode()).hexdigest(), user_id, now, now + SESSION_DAYS * 86400))
    return token


def user_for(token: str | None, path: Path | None = None) -> dict | None:
    if not token or len(token) > 100:
        return None
    with _db(path) as con:
        row = con.execute("""SELECT users.* FROM sessions JOIN users ON users.id = sessions.user_id
                             WHERE sessions.token = ? AND sessions.expires_at > ?""",
                          (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
    return _public(row) if row else None


def user_id_for(token: str | None, path: Path | None = None) -> int | None:
    """Номерът на профила за сесията — за да се знае чии са плановете."""
    if not token or len(token) > 100:
        return None
    with _db(path) as con:
        row = con.execute("SELECT user_id FROM sessions WHERE token = ? AND expires_at > ?",
                          (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
    return row["user_id"] if row else None


def logout(token: str | None, path: Path | None = None) -> None:
    if token:
        with _db(path) as con:
            con.execute("DELETE FROM sessions WHERE token = ?", (hashlib.sha256(token.encode()).hexdigest(),))


def token_from_cookie(header: str | None) -> str | None:
    for part in (header or "").split(";"):
        key, _, value = part.strip().partition("=")
        if key == COOKIE:
            return value
    return None


def cookie(token: str, secure: bool, domain: str | None = None) -> str:
    return (f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={SESSION_DAYS * 86400}"
            + ("; Secure" if secure else "") + (f"; Domain={domain}" if domain else ""))


def clear_cookie(secure: bool, domain: str | None = None) -> str:
    return (f"{COOKIE}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0" + ("; Secure" if secure else "")
            + (f"; Domain={domain}" if domain else ""))


def safe_next(target: str | None) -> str:
    """Само път в същия сайт — никакво пренасочване навън."""
    target = target or "/upload"
    return target if target.startswith("/") and not target.startswith("//") and "\\" not in target else "/upload"


# --- Google -------------------------------------------------------------------------

def _env(name: str) -> str:
    from providers.base import load_dotenv

    load_dotenv()
    return os.environ.get(name, "").strip()


def site_url() -> str:
    return _env("ARCHISTUDIO_PUBLIC_URL").rstrip("/")


def app_url() -> str:
    """Адресът на таблото (ARCHISTUDIO_APP_URL, например https://app.dometria.app);
    празно — таблото е на адреса на сайта."""
    return _env("ARCHISTUDIO_APP_URL").rstrip("/")


def cookie_domain(host: str) -> str | None:
    """Таблото на поддомейн на сайта → бисквитката е за целия домейн, иначе
    началната страница не знае, че сте влезли. Само за заявка към този домейн —
    по адрес в домашната мрежа бисквитката остава за самия адрес."""
    site = urllib.parse.urlparse(site_url()).hostname or ""
    app = urllib.parse.urlparse(app_url()).hostname or ""
    host = host.split(":")[0].lower()
    if site and app.endswith("." + site) and (host == site or host.endswith("." + site)):
        return site
    return None


def providers() -> dict:
    """Настроени ли са входовете с Google и Discord. Без публичен HTTPS адрес не тръгват."""
    сайт = bool(_env("ARCHISTUDIO_PUBLIC_URL"))
    return {"google": bool(сайт and _env("GOOGLE_CLIENT_ID") and _env("GOOGLE_CLIENT_SECRET")),
            "discord": bool(сайт and discord_client_id() and _env("DISCORD_CLIENT_SECRET"))}


def discord_client_id() -> str:
    """Client ID на приложението на бота: от .env или от токена в config.json на бота —
    първата част на токена е номерът на бота, който е и номерът на приложението.
    От токена не се пази нищо друго."""
    изрично = _env("DISCORD_CLIENT_ID")
    if изрично:
        return изрично
    път = Path(_env("DOMETRIA_BOT_CONFIG") or Path.home() / "dometria-bot" / "config.json")
    try:
        част = str(json.loads(път.read_text(encoding="utf-8")).get("token") or "").split(".")[0]
        номер = base64.urlsafe_b64decode(част + "=" * (-len(част) % 4)).decode("ascii")
    except (OSError, ValueError, UnicodeDecodeError, AttributeError):
        return ""
    return номер if номер.isdigit() and 15 <= len(номер) <= 22 else ""


def _callback(provider: str = "google") -> str:
    return (app_url() or site_url()) + f"/auth/{provider}/callback"


def _remember_state(next_: str, verifier: str, provider: str = "google") -> str:
    state = secrets.token_urlsafe(24)
    now = time.time()
    with _lock:
        for k in [k for k, v in _states.items() if now - v["at"] > 600]:
            del _states[k]
        _states[state] = {"provider": provider, "next": safe_next(next_), "verifier": verifier, "at": now}
    return state


def _take_state(state: str, provider: str = "google") -> dict:
    with _lock:
        data = _states.pop(state or "", None)
    # state от входа с Google не става за връщането от Discord и обратно
    if not data or time.time() - data["at"] > 600 or data["provider"] != provider:
        raise AuthError("Входът изтече или не е започнат оттук — опитайте отново.")
    return data


def start_url(next_: str, provider: str = "google") -> str:
    if provider == "discord":
        return discord_start_url(next_)
    if not providers()["google"]:
        raise AuthError("Входът с Google още не е настроен.", 503)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {"client_id": _env("GOOGLE_CLIENT_ID"), "redirect_uri": _callback(),
             "response_type": "code", "scope": "openid email profile", "prompt": "select_account",
             "state": _remember_state(next_, verifier),
             "code_challenge": challenge, "code_challenge_method": "S256"}
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(query)


# Discord връща 403 (Cloudflare 1010) на заявки с подписа по подразбиране на urllib
_UA = {"User-Agent": "Dometria (https://dometria.app, 1.0)", "Accept": "application/json"}


def _post_form(url: str, data: dict) -> dict:
    request = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded", **_UA})
    return _json_reply(request)


def _get_json(url: str, token: str) -> dict:
    return _json_reply(urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", **_UA}))


def _json_reply(request) -> dict:
    try:
        with urllib.request.urlopen(request, timeout=15) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as error:        # в дневника — какво точно каза Google/Discord
        try:
            body = json.loads(error.read())
        except ValueError:
            body = {}
        host = urllib.parse.urlparse(request.full_url).hostname
        raise RuntimeError(f"{host} {error.code}: {body.get('error')} — {body.get('error_description')}") from None


def _jwt_claims(token: str) -> dict:
    """Съдържанието на id_token, получен направо от Google по TLS срещу нашия
    таен ключ — затова подписът му не се проверява отделно."""
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def finish(params: dict, path: Path | None = None, provider: str = "google") -> tuple[dict, str, str]:
    """Връщането от Google или Discord → (профил, сесия, накъде)."""
    row, напред = oauth_user(provider, params, path)
    return _public(row), new_session(row["id"], path), напред


def oauth_user(provider: str, params: dict, path: Path | None = None):
    return (discord_user if provider == "discord" else google_user)(params, path)


def google_user(params: dict, path: Path | None = None):
    """Връщането от Google → (редът на профила, накъде) — без сесия: при
    двуфакторна защита сървърът първо иска кода от имейла."""
    if params.get("error"):
        raise AuthError("Входът беше отказан.")
    state = _take_state(params.get("state", ""))
    code = params.get("code", "")
    if not code:
        raise AuthError("Липсва код за вход.")
    tokens = _post_form("https://oauth2.googleapis.com/token", {
        "code": code, "client_id": _env("GOOGLE_CLIENT_ID"), "client_secret": _env("GOOGLE_CLIENT_SECRET"),
        "redirect_uri": _callback(), "grant_type": "authorization_code", "code_verifier": state["verifier"]})
    claims = _jwt_claims(tokens["id_token"])
    if claims.get("aud") != _env("GOOGLE_CLIENT_ID") or not claims.get("email_verified"):
        raise AuthError("Google не потвърди имейла.")
    sub, email, name = claims["sub"], claims.get("email", ""), claims.get("name", "")
    with _db(path) as con:
        row = con.execute("SELECT * FROM users WHERE google_sub = ?", (sub,)).fetchone()
        if not row and email:
            email = _normal_email(email)
            row = con.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if row:                                # същият имейл — свързва се с профила
                con.execute("UPDATE users SET google_sub = ? WHERE id = ?", (sub, row["id"]))
            else:
                cur = con.execute("INSERT INTO users(email, name, google_sub, created_at) VALUES(?, ?, ?, ?)",
                                  (email, name[:80], sub, time.time()))
                row = con.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
            row = con.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
        if not row:
            raise AuthError("Google не даде имейл — не може да се създаде профил.")
    return row, state["next"]


# --- Discord ------------------------------------------------------------------------

def discord_start_url(next_: str) -> str:
    if not providers()["discord"]:
        raise AuthError("Входът с Discord още не е настроен.", 503)
    query = {"client_id": discord_client_id(), "redirect_uri": _callback("discord"),
             "response_type": "code", "scope": "identify email guilds.join", "prompt": "none",
             "state": _remember_state(next_, "", "discord")}
    return "https://discord.com/oauth2/authorize?" + urllib.parse.urlencode(query)


def discord_user(params: dict, path: Path | None = None):
    """Връщането от Discord → (редът на профила, накъде) — без сесия, като google_user.
    Discord номерът е самоличността; имейлът се приема само потвърден."""
    if params.get("error"):
        raise AuthError("Входът беше отказан.")
    state = _take_state(params.get("state", ""), "discord")
    code = params.get("code", "")
    if not code:
        raise AuthError("Липсва код за вход.")
    tokens = _post_form("https://discord.com/api/oauth2/token", {
        "code": code, "client_id": discord_client_id(), "client_secret": _env("DISCORD_CLIENT_SECRET"),
        "redirect_uri": _callback("discord"), "grant_type": "authorization_code"})
    me = _get_json("https://discord.com/api/users/@me", tokens["access_token"])
    discord_id = str(me.get("id") or "")
    if not discord_id.isdigit():
        raise AuthError("Discord не върна профил.")
    with _db(path) as con:
        row = con.execute("SELECT * FROM users WHERE discord_id = ?", (discord_id,)).fetchone()
        if not row:
            if not me.get("email") or not me.get("verified"):
                raise AuthError("Discord не потвърди имейла — потвърдете го в Discord и опитайте пак.")
            email = _normal_email(me["email"])
            name = (me.get("global_name") or me.get("username") or "")[:80]
            row = con.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if row:                                # същият имейл — свързва се с профила
                con.execute("UPDATE users SET discord_id = ? WHERE id = ?", (discord_id, row["id"]))
                row_id = row["id"]
            else:
                row_id = con.execute("INSERT INTO users(email, name, discord_id, created_at) VALUES(?, ?, ?, ?)",
                                     (email, name, discord_id, time.time())).lastrowid
            row = con.execute("SELECT * FROM users WHERE id = ?", (row_id,)).fetchone()
    _into_discord_server(row["id"], discord_id, tokens.get("access_token", ""))
    return row, state["next"]


def _into_discord_server(user_id: int, discord_id: str, access_token: str) -> None:
    """В Discord сървъра с ролята на плана. Входът не зависи от това: бот, който не
    отговаря, само се записва в дневника — „Verify“ остава като резервен път."""
    from core import discord

    try:
        discord.join(user_id, discord_id, access_token)
    except Exception as error:                     # noqa: BLE001 — входът продължава
        import sys

        sys.stderr.write(f"  Discord сървър при вход: {error}\n")
