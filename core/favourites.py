"""Любимите продукти на вписания човек (08.11.2026).

За вписаните — в базата (таблица favourites), за да ги вижда на всяко
устройство. Без профил каталогът ги пази в браузъра, и то само с разрешение
за функционалните бисквитки (web/assets/consent-store.js). Пази се само кой
продукт и кога — нищо повече."""
from __future__ import annotations

import time
from pathlib import Path

ПРЕДЕЛ = 300                       # колко любими най-много — каталогът е около 200


class FavouriteError(ValueError):
    pass


def _таблица(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS favourites (
        user_id INTEGER NOT NULL, item_id TEXT NOT NULL, created REAL NOT NULL,
        PRIMARY KEY (user_id, item_id))""")


def списък(user_id: int, db_path: Path | None = None) -> list[str]:
    from core import auth

    con = auth._db(db_path)
    try:
        _таблица(con)
        return [r[0] for r in con.execute(
            "SELECT item_id FROM favourites WHERE user_id = ? ORDER BY created DESC", (user_id,))]
    finally:
        con.close()


def промени(user_id: int, item_ids: list[str], on: bool, известни: set[str],
            db_path: Path | None = None) -> list[str]:
    """Добавя или маха; непознат продукт е грешка. Връща новия списък."""
    from core import auth

    if not isinstance(item_ids, list) or not item_ids or len(item_ids) > ПРЕДЕЛ \
            or not all(isinstance(i, str) for i in item_ids):
        raise FavouriteError("непознат продукт")
    if on and any(i not in известни for i in item_ids):
        raise FavouriteError("непознат продукт")
    con = auth._db(db_path)
    try:
        _таблица(con)
        if on:
            брой = con.execute("SELECT COUNT(*) FROM favourites WHERE user_id = ?", (user_id,)).fetchone()[0]
            if брой + len(item_ids) > ПРЕДЕЛ:
                raise FavouriteError(f"до {ПРЕДЕЛ} любими")
            сега = time.time()
            con.executemany("INSERT OR IGNORE INTO favourites VALUES (?, ?, ?)",
                            [(user_id, i, сега + n / 1000) for n, i in enumerate(item_ids)])
        else:
            con.executemany("DELETE FROM favourites WHERE user_id = ? AND item_id = ?",
                            [(user_id, i) for i in item_ids])
        con.commit()
    finally:
        con.close()
    return списък(user_id, db_path)
