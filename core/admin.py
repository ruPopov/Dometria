"""Админ панелът (admin.<домейна на сайта>, core/admin_web.py) — данните и действията.

Администраторите са отделни от профилите в сайта: имейл и парола (scrypt, като
auth.hash_password) в admin_users, сесиите — в admin_sessions (пази се само
отпечатъкът на знака). Входът се спира след 8 грешни опита от адрес за 10
минути и след 25 общо — срещу налучкване от много адреси.

Добавяне или нова парола (паролата идва от стандартния вход, не от командния ред):
    echo 'парола' | python -m core.admin add ime@primer.bg

Действията от панела (план, генерирания, Discord, изтриване) се записват в admin_audit.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sys
import threading
import time

from core import auth

COOKIE = "dm_admin"
SESSION_HOURS = 12
MAX_FAILS, MAX_FAILS_ALL, FAIL_WINDOW = 8, 25, 600
MIN_PASSWORD = 12

_lock = threading.Lock()
_fails: dict[str, list[float]] = {}


class AdminError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _db():
    con = auth._db()
    con.executescript("""
        CREATE TABLE IF NOT EXISTS admin_users(
            id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
            created_at REAL NOT NULL, last_login REAL);
        CREATE TABLE IF NOT EXISTS admin_sessions(
            token TEXT PRIMARY KEY, admin_id INTEGER NOT NULL REFERENCES admin_users(id) ON DELETE CASCADE,
            created_at REAL NOT NULL, expires_at REAL NOT NULL, ip TEXT);
        CREATE TABLE IF NOT EXISTS admin_audit(
            id INTEGER PRIMARY KEY, admin TEXT NOT NULL, action TEXT NOT NULL, user_id INTEGER,
            details TEXT NOT NULL DEFAULT '{}', at REAL NOT NULL);
    """)
    return con


def _has(con, table: str) -> bool:
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone())


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# --- вход -------------------------------------------------------------------------

def _throttle(ip: str) -> None:
    now = time.time()
    with _lock:
        for k in list(_fails):
            _fails[k] = [t for t in _fails[k] if now - t < FAIL_WINDOW]
        if len(_fails.get(ip, [])) >= MAX_FAILS or sum(map(len, _fails.values())) >= MAX_FAILS_ALL:
            raise AdminError("Твърде много опити. Опитай отново след няколко минути.", 429)


def _failed(ip: str) -> None:
    with _lock:
        _fails.setdefault(ip, []).append(time.time())


def set_admin(email: str, password: str) -> None:
    """Нов администратор или нова парола на съществуващ."""
    email = email.strip().lower()
    if "@" not in email:
        raise AdminError("невалиден имейл")
    if len(password) < MIN_PASSWORD:
        raise AdminError(f"паролата трябва да е поне {MIN_PASSWORD} знака")
    with _db() as con:
        con.execute("""INSERT INTO admin_users(email, password, created_at) VALUES(?, ?, ?)
                       ON CONFLICT(email) DO UPDATE SET password = excluded.password""",
                    (email, auth.hash_password(password), time.time()))


def login(email: str, password: str, ip: str) -> tuple[dict, str]:
    _throttle(ip)
    with _db() as con:
        row = con.execute("SELECT * FROM admin_users WHERE email = ?", (str(email).strip().lower(),)).fetchone()
    if row is None or not auth.check_password(str(password), row["password"]):
        _failed(ip)
        if row is None:
            auth.check_password(str(password), auth.hash_password("x"))    # едно и също време с или без профил
        raise AdminError("Грешен имейл или парола.", 401)
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _db() as con:
        con.execute("DELETE FROM admin_sessions WHERE expires_at < ?", (now,))
        con.execute("INSERT INTO admin_sessions(token, admin_id, created_at, expires_at, ip) VALUES(?, ?, ?, ?, ?)",
                    (_digest(token), row["id"], now, now + SESSION_HOURS * 3600, ip))
        con.execute("UPDATE admin_users SET last_login = ? WHERE id = ?", (now, row["id"]))
    return {"email": row["email"]}, token


def admin_for(token: str | None) -> dict | None:
    if not token:
        return None
    with _db() as con:
        row = con.execute("""SELECT a.id, a.email, a.last_login, s.expires_at FROM admin_sessions s
                             JOIN admin_users a ON a.id = s.admin_id WHERE s.token = ? AND s.expires_at > ?""",
                          (_digest(token), time.time())).fetchone()
    return dict(row) if row else None


def logout(token: str | None, everywhere_for: int | None = None) -> None:
    with _db() as con:
        if everywhere_for is not None:
            con.execute("DELETE FROM admin_sessions WHERE admin_id = ?", (everywhere_for,))
        elif token:
            con.execute("DELETE FROM admin_sessions WHERE token = ?", (_digest(token),))


def change_password(admin: dict, old: str, new: str, ip: str) -> None:
    _throttle(ip)
    with _db() as con:
        row = con.execute("SELECT password FROM admin_users WHERE id = ?", (admin["id"],)).fetchone()
    if not row or not auth.check_password(str(old), row["password"]):
        _failed(ip)
        raise AdminError("Старата парола не е вярна.", 403)
    set_admin(admin["email"], str(new))


# --- данните ----------------------------------------------------------------------

def _effective_plan_sql(now: float, t: str = "") -> str:
    """Планът сега: промо план с изтекъл срок е вече Безплатен (както auth.usage)."""
    return f"CASE WHEN {t}plan_until IS NOT NULL AND {t}plan_until < {now:.0f} THEN 'free' ELSE {t}plan END"


def _days(con, sql: str, args: tuple, days: int = 30) -> list[dict]:
    """Брой по дни за последните `days` дни (местно време), включително празните."""
    start = time.mktime(time.localtime(time.time() - (days - 1) * 86400)[:3] + (0, 0, 0, 0, 0, -1))
    counts = {}
    for (at,) in con.execute(sql, (*args, start)):
        ден = time.strftime("%Y-%m-%d", time.localtime(at))
        counts[ден] = counts.get(ден, 0) + 1
    out = []
    for k in range(days):
        ден = time.strftime("%Y-%m-%d", time.localtime(start + k * 86400 + 3600))
        out.append({"day": ден, "count": counts.get(ден, 0)})
    return out


def stats() -> dict:
    now = time.time()
    цени = {p["id"]: p for p in auth.pricing()["plans"]}
    with _db() as con:
        total = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        week = con.execute("SELECT COUNT(*) FROM users WHERE created_at >= ?", (now - 7 * 86400,)).fetchone()[0]
        prev_week = con.execute("SELECT COUNT(*) FROM users WHERE created_at >= ? AND created_at < ?",
                                (now - 14 * 86400, now - 7 * 86400)).fetchone()[0]
        plans = dict(con.execute(f"SELECT {_effective_plan_sql(now)} AS p, COUNT(*) FROM users GROUP BY p").fetchall())
        month = auth._month_start()
        gens_month = con.execute("SELECT COUNT(*) FROM usage_log WHERE at >= ? AND kind != 'admin'", (month,)).fetchone()[0]
        signups = _days(con, "SELECT created_at FROM users WHERE created_at >= ?", ())
        gens = _days(con, "SELECT at FROM usage_log WHERE kind != 'admin' AND at >= ?", ())
        subs, mrr, revenue = [], 0.0, {}
        if _has(con, "billing"):
            subs = con.execute("SELECT plan, status FROM billing WHERE status IN ('active', 'trialing', 'past_due')").fetchall()
            for s in subs:
                if s["status"] != "past_due":
                    revenue[s["plan"]] = round(revenue.get(s["plan"], 0) + цени.get(s["plan"], {}).get("monthly", 0), 2)
            mrr = sum(revenue.values())
        linked = con.execute("SELECT COUNT(*) FROM discord_links").fetchone()[0] if _has(con, "discord_links") else 0
        bonus = con.execute("SELECT COALESCE(SUM(bonus), 0) FROM users").fetchone()[0]
    paid = plans.get("pro", 0) + plans.get("max", 0)
    return {"users": total, "users_week": week, "users_prev_week": prev_week,
            "plans": {p: plans.get(p, 0) for p in цени}, "plan_names": {p: v["name"] for p, v in цени.items()},
            "paid": paid, "subscriptions": len(subs), "gifted_paid": max(0, paid - len(subs)),
            "mrr": round(mrr, 2), "revenue": revenue, "currency": auth.pricing().get("currency", "EUR"),
            "generations_month": gens_month, "signups": signups, "generations": gens,
            "discord_linked": linked, "bonus_total": bonus, "activity": activity(8)}


def _plan_row(user_id: int) -> dict:
    сега = auth.usage(user_id)
    return {k: сега[k] for k in ("plan", "plan_name", "until", "used", "limit", "plan_limit", "bonus")}


def users(q: str = "", plan: str = "", offset: int = 0, limit: int = 25) -> dict:
    now = time.time()
    where, args = [], []
    if q:
        where.append("(u.email LIKE ? OR u.name LIKE ?)")
        args += [f"%{q.strip()}%"] * 2
    if plan in {p["id"] for p in auth.pricing()["plans"]}:
        where.append(f"({_effective_plan_sql(now, 'u.')}) = ?")
        args.append(plan)
    sql_where = ("WHERE " + " AND ".join(where)) if where else ""
    with _db() as con:
        join = "LEFT JOIN discord_links d ON d.user_id = u.id" if _has(con, "discord_links") else ""
        discord_col = "d.discord_id" if join else "NULL"
        total = con.execute(f"SELECT COUNT(*) FROM users u {sql_where}", args).fetchone()[0]
        rows = con.execute(f"""SELECT u.id, u.email, u.name, u.created_at, u.google_sub IS NOT NULL AS google,
                                      {discord_col} AS discord FROM users u {join} {sql_where}
                               ORDER BY u.created_at DESC LIMIT ? OFFSET ?""", (*args, limit, offset)).fetchall()
    from core import discord

    хора = discord.members([r["discord"] for r in rows if r["discord"]])      # имената и снимките от бота
    return {"total": total, "offset": offset,
            "users": [{"id": r["id"], "email": r["email"], "name": r["name"] or r["email"].split("@")[0],
                       "created_at": r["created_at"], "google": bool(r["google"]), "discord": r["discord"],
                       "discord_user": хора.get(r["discord"]) if r["discord"] else None,
                       **_plan_row(r["id"])} for r in rows]}


def user(user_id: int) -> dict:
    from core import billing

    with _db() as con:
        r = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if r is None:
            raise AdminError("Няма такъв профил.", 404)
        sub = con.execute("SELECT plan, status, period_end, customer_id FROM billing WHERE user_id = ?",
                          (user_id,)).fetchone() if _has(con, "billing") else None
        link = con.execute("SELECT discord_id, at FROM discord_links WHERE user_id = ?",
                           (user_id,)).fetchone() if _has(con, "discord_links") else None
        history = con.execute("SELECT plan_id, at, kind FROM usage_log WHERE user_id = ? ORDER BY at DESC LIMIT 40",
                              (user_id,)).fetchall()
        sessions = con.execute("SELECT COUNT(*) FROM sessions WHERE user_id = ? AND expires_at > ?",
                               (user_id, time.time())).fetchone()[0]
    return {"id": r["id"], "email": r["email"], "name": r["name"] or r["email"].split("@")[0],
            "created_at": r["created_at"], "providers": [p for p, k in (("парола", "password"), ("Google", "google_sub"), ("Discord", "discord_id"))
                          if k in r.keys() and r[k]],
            "sessions": sessions, **_plan_row(user_id),
            "subscription": dict(sub) if sub else None,
            "paid_active": billing.is_active(dict(sub) if sub else None),     # тогава не се трие
            "discord": dict(link) if link else None,
            "discord_user": _discord_user(link["discord_id"]) if link else None,
            "history": [{"job": h["plan_id"], "at": h["at"], "kind": h["kind"]} for h in history],
            "events": [e for e in activity(200) if e.get("user_id") == user_id][:30]}


def _discord_user(discord_id: str) -> dict:
    """Discord профилът от бота; {"missing": True} — не е в сървъра или ботът не отговаря."""
    from core import discord

    return discord.members([discord_id]).get(str(discord_id)) or {"missing": True}


# --- действията (записват се в admin_audit) --------------------------------------------

def _audit(admin: dict, action: str, user_id: int, **details) -> None:
    with _db() as con:
        con.execute("INSERT INTO admin_audit(admin, action, user_id, details, at) VALUES(?, ?, ?, ?, ?)",
                    (admin["email"], action, user_id, json.dumps(details, ensure_ascii=False), time.time()))


def set_plan(admin: dict, user_id: int, plan: str, seconds: int) -> dict:
    user(user_id)                                     # 404, ако няма такъв
    if seconds < 0 or seconds > 5 * 365 * 86400:
        raise AdminError("Невалидна продължителност.")
    преди = auth.usage(user_id)["plan"]
    до = time.time() + seconds if seconds and plan != "free" else None
    try:
        auth.set_plan(user_id, plan, until=до)
    except auth.AuthError as error:
        raise AdminError(str(error))
    _audit(admin, "plan", user_id, before=преди, plan=plan, until=до)
    return user(user_id)


def generations(admin: dict, user_id: int, change: int) -> dict:
    user(user_id)
    if not change or abs(change) > 1000:
        raise AdminError("Броят трябва да е от 1 до 1000.")
    if change > 0:
        auth.add_bonus(user_id, change)
        реално = change
    else:
        реално = -auth.take_generations(user_id, -change)[0]
    _audit(admin, "generations", user_id, change=реално)
    return {**user(user_id), "change": реално}


def unlink_discord(admin: dict, user_id: int) -> dict:
    with _db() as con:
        if not _has(con, "discord_links"):
            raise AdminError("Няма вързан Discord.", 404)
        ред = con.execute("SELECT discord_id FROM discord_links WHERE user_id = ?", (user_id,)).fetchone()
        if ред is None:
            raise AdminError("Няма вързан Discord.", 404)
        con.execute("DELETE FROM discord_links WHERE user_id = ?", (user_id,))
    _audit(admin, "unlink", user_id, discord=ред["discord_id"])
    return user(user_id)


def delete_user(admin: dict, user_id: int, confirm: str, remove) -> dict:
    """Изтрива профила завинаги. confirm — имейлът му (срещу грешен клик);
    remove(user_id) → брой изтрити планове: server.py, който знае папките им
    (там е и самото триене — auth.delete_account). Не и при течащ платен
    абонамент — Creem ще продължи да таксува човека."""
    from core import billing

    профил = user(user_id)
    if (confirm or "").strip().lower() != профил["email"].lower():
        raise AdminError("Напиши имейла на профила, за да потвърдиш.")
    if billing.is_active(billing.subscription(user_id)):
        raise AdminError("Има течащ платен абонамент — първо го прекрати в Creem, иначе ще продължи да се таксува.", 409)
    try:
        планове = remove(user_id)
    except auth.AuthError as error:
        raise AdminError(str(error), error.code)
    _audit(admin, "delete", user_id, email=профил["email"], plans=планове)
    return {"ok": True, "email": профил["email"], "plans": планове}


# --- активността --------------------------------------------------------------------

def activity(limit: int = 60, kind: str = "") -> list[dict]:
    """Последните събития: регистрации, абонаменти, Discord и действията от панела и от Discord."""
    имена = {p["id"]: p["name"] for p in auth.pricing()["plans"]}
    events: list[dict] = []
    with _db() as con:
        emails = {r["id"]: r["email"] for r in con.execute("SELECT id, email FROM users")}
        for r in con.execute("SELECT id, created_at FROM users ORDER BY created_at DESC LIMIT ?", (limit,)):
            events.append({"type": "signup", "at": r["created_at"], "user_id": r["id"], "text": "Нов профил"})
        for r in con.execute("SELECT * FROM admin_audit ORDER BY at DESC LIMIT ?", (limit,)):
            d = json.loads(r["details"] or "{}")
            text = {"plan": lambda: f"План → {имена.get(d.get('plan'), d.get('plan'))}"
                            + (f" до {time.strftime('%d.%m.%Y', time.localtime(d['until']))}" if d.get("until") else ""),
                    "generations": lambda: f"{'+' if d.get('change', 0) > 0 else ''}{d.get('change')} генерирания",
                    "unlink": lambda: "Развързан Discord",
                    "delete": lambda: "Изтрит профил"}.get(r["action"], lambda: r["action"])()
            events.append({"type": r["action"], "at": r["at"], "user_id": r["user_id"], "text": text, "by": r["admin"],
                           **({"email": d.get("email"), "gone": True} if r["action"] == "delete" else {})})
        if _has(con, "admin_grants"):
            for r in con.execute("SELECT * FROM admin_grants ORDER BY at DESC LIMIT ?", (limit,)):
                до = f" до {time.strftime('%d.%m.%Y', time.localtime(r['until']))}" if r["until"] else ""
                events.append({"type": "plan", "at": r["at"], "user_id": r["user_id"],
                               "text": f"План → {имена.get(r['plan'], r['plan'])}{до}", "by": "Discord"})
        if _has(con, "admin_generations"):
            for r in con.execute("SELECT * FROM admin_generations ORDER BY at DESC LIMIT ?", (limit,)):
                events.append({"type": "generations", "at": r["at"], "user_id": r["user_id"],
                               "text": f"{'+' if r['change'] > 0 else ''}{r['change']} генерирания", "by": "Discord"})
        if _has(con, "billing"):
            for r in con.execute("SELECT * FROM billing WHERE updated_at IS NOT NULL ORDER BY updated_at DESC LIMIT ?", (limit,)):
                events.append({"type": "billing", "at": r["updated_at"], "user_id": r["user_id"],
                               "text": f"Абонамент {имена.get(r['plan'], r['plan'] or '')} · {r['status']}"})
        if _has(con, "discord_links"):
            for r in con.execute("SELECT * FROM discord_links ORDER BY at DESC LIMIT ?", (limit,)):
                events.append({"type": "discord", "at": r["at"], "user_id": r["user_id"], "text": "Вързан Discord"})
    if kind:
        events = [e for e in events if e["type"] == kind]
    events.sort(key=lambda e: e["at"] or 0, reverse=True)
    for e in events[:limit]:
        e["email"] = emails.get(e["user_id"]) or e.get("email")      # изтритите — от журнала
    return events[:limit]


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "add":
        парола = sys.stdin.readline().rstrip("\n")
        try:
            set_admin(sys.argv[2], парола)
        except AdminError as error:
            sys.exit(f"грешка: {error}")
        print(f"администратор: {sys.argv[2].strip().lower()}")
    else:
        sys.exit("употреба: echo 'парола' | python -m core.admin add ime@primer.bg")
