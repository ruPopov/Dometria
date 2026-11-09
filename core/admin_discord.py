"""Съобщенията на бота от админ панела (раздел „Discord“ в web/admin).

Панелът съставя съобщението (текст с Discord markdown, карти, файлове, анкета,
бутони и менюта) и го праща тук; оттук то отива при бота на 127.0.0.1
(core/discord.py → ~/dometria-bot/admin-posts.js), който го праща в канала.
Всяко пратено се пази в discord_posts — кой, къде, кога и описанието му (без
съдържанието на файловете), за да може да се редактира, изтрие или прати пак.
"""
from __future__ import annotations

import json
import time

from core import admin, discord

# какво от описанието се пази и праща — нищо друго не минава
КЛЮЧОВЕ = ("channel", "content", "embeds", "components", "poll", "files", "mentions", "silent")


def _db():
    con = admin._db()
    con.executescript("""
        CREATE TABLE IF NOT EXISTS discord_posts(
            id INTEGER PRIMARY KEY, admin TEXT NOT NULL, channel_id TEXT NOT NULL, channel_name TEXT,
            message_id TEXT NOT NULL, url TEXT, payload TEXT NOT NULL, at REAL NOT NULL,
            edited_at REAL, deleted_at REAL);
    """)
    return con


def _bot(действие: str, тяло: dict, timeout: int = 90) -> dict:
    try:
        return discord._bot("/admin/" + действие, тяло, timeout=timeout)
    except discord.DiscordError as error:
        raise admin.AdminError(str(error), error.code) from None


def _clean(данни: dict) -> dict:
    описание = {k: данни[k] for k in КЛЮЧОВЕ if k in данни}
    if not str(описание.get("channel", "")).isdigit():
        raise admin.AdminError("Избери канал.")
    return описание


def _stored(описание: dict) -> str:
    """За историята — файловете само с имената (съдържанието е вече в Discord)."""
    копие = dict(описание)
    if копие.get("files"):
        копие["files"] = [{"name": f.get("name", "")} for f in копие["files"]]
    return json.dumps(копие, ensure_ascii=False)


def meta() -> dict:
    """Каналите, ролите и емоджитата на сървъра, името и снимката на бота."""
    return _bot("meta", {}, timeout=20)


def send(кой: dict, данни: dict) -> dict:
    описание = _clean(данни)
    отговор = _bot("send", описание)
    with _db() as con:
        номер = con.execute(
            "INSERT INTO discord_posts(admin, channel_id, channel_name, message_id, url, payload, at) VALUES(?, ?, ?, ?, ?, ?, ?)",
            (кой["email"], отговор["channel"], отговор.get("channel_name"), отговор["id"], отговор.get("url"),
             _stored(описание), time.time())).lastrowid
    return {**отговор, "post": номер}


def _post(номер: int) -> dict:
    with _db() as con:
        ред = con.execute("SELECT * FROM discord_posts WHERE id = ?", (номер,)).fetchone()
    if ред is None:
        raise admin.AdminError("Няма такова съобщение.", 404)
    return dict(ред)


def edit(кой: dict, номер: int, данни: dict) -> dict:
    ред = _post(номер)
    if ред["deleted_at"]:
        raise admin.AdminError("Съобщението е изтрито.", 409)
    описание = _clean({**данни, "channel": ред["channel_id"]})
    отговор = _bot("edit", {**описание, "message": ред["message_id"]})
    стари = json.loads(ред["payload"]).get("files") or []
    запис = dict(описание)
    if not запис.get("files") and стари:            # без нови файлове ботът пази старите
        запис["files"] = стари
    with _db() as con:
        con.execute("UPDATE discord_posts SET payload = ?, edited_at = ? WHERE id = ?", (_stored(запис), time.time(), номер))
    return {**отговор, "post": номер}


def delete(кой: dict, номер: int) -> dict:
    ред = _post(номер)
    if not ред["deleted_at"]:
        _bot("delete", {"channel": ред["channel_id"], "message": ред["message_id"]}, timeout=30)
        with _db() as con:
            con.execute("UPDATE discord_posts SET deleted_at = ? WHERE id = ?", (time.time(), номер))
    return {"ok": True}


def posts(limit: int = 60) -> list[dict]:
    with _db() as con:
        редове = con.execute("SELECT * FROM discord_posts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{**{k: р[k] for k in ("id", "admin", "channel_id", "channel_name", "message_id", "url", "at", "edited_at", "deleted_at")},
             "payload": json.loads(р["payload"])} for р in редове]
