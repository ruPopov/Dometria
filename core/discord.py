"""Discord: ролята в сървъра на Dometria — според плана на профила.

Ботът (~/dometria-bot) праща в Discord личен линк /discord?t=<знак>: знакът е
Discord номерът и срокът, подписани с DISCORD_LINK_SECRET (същият е в
config.json на бота). Влезлият профил натиска „Верифицирай“: ботът слага
ролята на плана (Free, Pro или Max) — без нея в сървъра се виждат само
welcome и verify — а връзката се записва в discord_links. Един профил — един
Discord: нов Discord сваля ролята на стария.

На всеки 5 минути ботът пуска `python -m core.discord` — връзките с плана
им сега — и сверява ролите: изтекъл промо план, спрян или неплатен абонамент
сменя ролята на Free (plan_of).

/account в бота (само за собственика) чете и сменя плана на вързан профил през
`python -m core.discord info|plan|gens|unlink …` (_cli); всяка смяна — в admin_grants
и admin_generations.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sys
import time
import urllib.error
import urllib.request

from core import auth

БОТ = "http://127.0.0.1:8795"          # само отвътре — ботът слуша на 127.0.0.1
# Неплатена вноска: сайтът пази плана, докато Creem опитва пак (core/billing.py),
# но в Discord ролята пада на Free веднага — Premium е само за платено.
НЕПЛАТЕНИ = {"past_due", "unpaid"}


class DiscordError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _secret() -> bytes:
    тайна = auth._env("DISCORD_LINK_SECRET")
    if not тайна:
        raise DiscordError("Връзката с Discord не е настроена.", 503)
    return тайна.encode()


def sign(discord_id: str, until: int) -> str:
    """Знакът от линка — същото прави ботът (index.js → linkFor)."""
    данни = f"{discord_id}.{until}"
    return данни + "." + hmac.new(_secret(), данни.encode(), hashlib.sha256).hexdigest()


def check(token: str | None, now: float | None = None) -> str:
    """Discord номерът от знака — ако подписът е верен и срокът не е минал."""
    части = str(token or "").split(".")
    if len(части) != 3 or not части[0].isdigit() or not части[1].isdigit() \
            or not hmac.compare_digest(sign(части[0], int(части[1])), str(token)):
        raise DiscordError("Линкът не е валиден — натиснете „Verify“ в Discord отново.")
    if int(части[1]) < (now or time.time()):
        raise DiscordError("Линкът изтече — натиснете „Verify“ в Discord отново.")
    return части[0]


def plan_of(user_id: int) -> dict:
    """Планът за ролята в Discord: този на профила (изтекъл промо план вече е Free),
    но при неплатена вноска — Free."""
    from core import billing

    сега = auth.usage(user_id)
    абонамент = billing.subscription(user_id)
    if сега["plan"] != "free" and абонамент and абонамент.get("status") in НЕПЛАТЕНИ:
        безплатен = auth.pricing()["plans"][0]
        сега = {**сега, "plan": безплатен["id"], "plan_name": безплатен["name"]}
    return сега


def _db():
    con = auth._db()
    con.execute("""CREATE TABLE IF NOT EXISTS discord_links(
        discord_id TEXT PRIMARY KEY, user_id INTEGER NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
        at REAL NOT NULL)""")
    return con


def _bot(път: str, тяло: dict, timeout: int = 15) -> dict:
    заявка = urllib.request.Request(БОТ + път, json.dumps(тяло).encode(),
                                    {"Content-Type": "application/json", "X-Secret": _secret().decode()})
    try:
        with urllib.request.urlopen(заявка, timeout=timeout) as отговор:
            return json.loads(отговор.read())
    except urllib.error.HTTPError as error:
        try:
            текст = json.loads(error.read()).get("error")
        except ValueError:
            текст = None
        raise DiscordError(текст or "Ботът в Discord отказа — опитайте отново.", 502) from None
    except (OSError, ValueError):
        raise DiscordError("Ботът в Discord не отговаря — опитайте след малко.", 503) from None


def verify(user_id: int, token: str | None) -> dict:
    """„Верифицирай“: ролята на плана за Discord профила от знака."""
    return _link(user_id, check(token))


def join(user_id: int, discord_id: str, access_token: str) -> dict:
    """Вход с Discord: ботът добавя човека в сървъра (обхват guilds.join — достъпът е
    от самия вход и не се пази) направо с ролята на плана и връзва профила —
    без „Verify“. Ако вече е в сървъра — само ролята и връзката."""
    return _link(user_id, str(discord_id), access_token)


def _link(user_id: int, discord_id: str, access_token: str | None = None) -> dict:
    сега = plan_of(user_id)
    with _db() as con:
        стари = [r["discord_id"] for r in con.execute(
            "SELECT discord_id FROM discord_links WHERE user_id = ? AND discord_id != ?", (user_id, discord_id))]
    заявка = {"discord_id": discord_id, "plan": сега["plan"], "drop": стари}
    if access_token:
        заявка["access_token"] = access_token
    отговор = _bot("/link", заявка)
    with _db() as con:                       # записва се чак щом ботът е сложил ролята
        con.execute("DELETE FROM discord_links WHERE user_id = ? OR discord_id = ?", (user_id, discord_id))
        con.execute("INSERT INTO discord_links(discord_id, user_id, at) VALUES(?, ?, ?)",
                    (discord_id, user_id, time.time()))
    return {"plan": сега["plan"], "plan_name": сега["plan_name"], "role": отговор.get("role"),
            "discord": отговор.get("name"), "guild": отговор.get("guild"), "joined": bool(отговор.get("joined"))}


def preview(token: str | None) -> dict:
    """Кой Discord профил ще се свърже — името и снимката от бота, преди „Верифицирай“.
    Страницата го показва, за да не се свърже профилът с чужд линк."""
    discord_id = check(token)
    кой = _bot("/whois", {"discord_id": discord_id})
    return {"id": discord_id, "expires": int(str(token).split(".")[1]),
            **{k: кой.get(k) for k in ("name", "username", "avatar", "guild", "guild_name", "current")}}


def members(discord_ids: list[str]) -> dict[str, dict | None]:
    """Името, снимката и ролята на Discord профилите — за админ панела.
    None — не е в сървъра. Ботът не отговаря → празно (панелът работи и без тях)."""
    ids = [str(i) for i in discord_ids if str(i).isdigit()][:100]
    if not ids:
        return {}
    try:
        return _bot("/whois", {"discord_ids": ids}).get("members", {})
    except DiscordError:
        return {}


def is_linked(user_id: int | None) -> bool:
    """Вързан ли е профилът с Discord — таблото не кани вързаните (discord-invite.js)."""
    if user_id is None:
        return False
    with _db() as con:
        return con.execute("SELECT 1 FROM discord_links WHERE user_id = ?", (user_id,)).fetchone() is not None


def links() -> dict[str, str]:
    """{Discord номер: план сега} — за сверката на бота."""
    with _db() as con:
        редове = con.execute("SELECT discord_id, user_id FROM discord_links").fetchall()
    return {r["discord_id"]: plan_of(r["user_id"])["plan"] for r in редове}


# --- управлението от Discord (/account в бота — само за собственика) ---------------

def _user_for(discord_id: str) -> int:
    with _db() as con:
        ред = con.execute("SELECT user_id FROM discord_links WHERE discord_id = ?", (str(discord_id),)).fetchone()
    if ред is None:
        raise DiscordError("Този човек няма вързан профил в Dometria — нека натисне „Verify“.", 404)
    return ред["user_id"]


def account(discord_id: str) -> dict:
    """Профилът зад Discord номера — за /account info."""
    from core import billing

    user_id = _user_for(discord_id)
    with _db() as con:
        връзка = con.execute("SELECT at FROM discord_links WHERE discord_id = ?", (str(discord_id),)).fetchone()
        потребител = con.execute("SELECT email, name, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
    if потребител is None:
        raise DiscordError("Профилът вече не съществува.", 404)
    сега, роля = auth.usage(user_id), plan_of(user_id)
    абонамент = billing.subscription(user_id)
    return {"user_id": user_id, "email": потребител["email"], "name": потребител["name"] or потребител["email"].split("@")[0],
            "created_at": потребител["created_at"], "linked_at": връзка["at"], "plan": сега["plan"],
            "plan_name": сега["plan_name"], "until": сега["until"], "used": сега["used"], "limit": сега["limit"],
            "plan_limit": сега["plan_limit"], "bonus": сега["bonus"], "role_plan": роля["plan"],
            "subscription": {k: абонамент[k] for k in ("plan", "status", "period_end")} if абонамент else None}


def admin_set_plan(discord_id: str, plan_id: str, seconds: int, by: str) -> dict:
    """Слага плана на профила зад Discord номера; seconds = 0 — без край. Записва се в admin_grants."""
    user_id = _user_for(discord_id)
    до = time.time() + seconds if seconds and plan_id != "free" else None
    auth.set_plan(user_id, plan_id, until=до)
    with _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS admin_grants(
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, discord_id TEXT, plan TEXT NOT NULL, until REAL,
            by_discord TEXT, at REAL NOT NULL)""")
        con.execute("INSERT INTO admin_grants(user_id, discord_id, plan, until, by_discord, at) VALUES(?, ?, ?, ?, ?, ?)",
                    (user_id, str(discord_id), plan_id, до, str(by), time.time()))
    return account(discord_id)


def admin_generations(discord_id: str, action: str, count: int, by: str) -> dict:
    """Дава (give) или отнема (take) генерирания на профила зад Discord номера. Записва се в admin_generations."""
    user_id = _user_for(discord_id)
    if action == "give":
        auth.add_bonus(user_id, count)
        промяна = count
    elif action == "take":
        промяна = -auth.take_generations(user_id, count)[0]
    else:
        raise DiscordError("лоша команда")
    with _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS admin_generations(
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, discord_id TEXT, change INTEGER NOT NULL,
            by_discord TEXT, at REAL NOT NULL)""")
        con.execute("INSERT INTO admin_generations(user_id, discord_id, change, by_discord, at) VALUES(?, ?, ?, ?, ?)",
                    (user_id, str(discord_id), промяна, str(by), time.time()))
    return {**account(discord_id), "change": промяна}


def unlink(discord_id: str) -> dict:
    """Развързва Discord профила (ролите ги сваля ботът)."""
    user_id = _user_for(discord_id)
    with _db() as con:
        con.execute("DELETE FROM discord_links WHERE discord_id = ?", (str(discord_id),))
    return {"user_id": user_id, "unlinked": True}


def _cli(args: list[str]) -> object:
    """python -m core.discord                       → {Discord: план} (сверката на бота)
       python -m core.discord info <discord>
       python -m core.discord plan <discord> <free|pro|max> <секунди|0> <от кого>
       python -m core.discord gens <discord> <give|take> <брой> <от кого>
       python -m core.discord unlink <discord>"""
    if not args:
        return links()
    try:
        if args[0] == "info" and len(args) == 2:
            return account(args[1])
        if args[0] == "plan" and len(args) == 5 and args[3].isdigit():
            return admin_set_plan(args[1], args[2], int(args[3]), args[4])
        if args[0] == "gens" and len(args) == 5 and args[3].isdigit():
            return admin_generations(args[1], args[2], int(args[3]), args[4])
        if args[0] == "unlink" and len(args) == 2:
            return unlink(args[1])
    except (DiscordError, auth.AuthError) as error:
        return {"error": str(error)}
    return {"error": "лоша команда"}


if __name__ == "__main__":
    json.dump(_cli(sys.argv[1:]), sys.stdout, ensure_ascii=False)
