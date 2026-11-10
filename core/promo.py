"""Промо кодове — планът безплатно, без карта.

Кодовете са в ``var/promo.json`` (не влиза в репото — кодовете са тайни):

    {"codes": [
      {"code": "ARCHI100", "percent": 100, "plans": ["pro", "max"], "months": null,
       "max_uses": 20, "expires": "2026-12-31", "note": "за приятели"}
    ]}

* ``percent`` 100 — планът се взима веднага, без плащане; по-малко —
  отстъпка при плащане през Creem: същият код трябва да го има и в
  Creem → Discounts (там се смята сумата);
* ``plans`` — за кои планове важи (празно — за всички платени);
* ``months`` — за колко месеца; null — колкото периода (1 при месечно, 12
  при годишно);
* ``max_uses`` — общо колко пъти; всеки профил ползва код веднъж.

Управлява се с ``tools/promo.py`` (add / list / remove).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from core import auth

PROMO_PATH = auth.ROOT / "var" / "promo.json"
MONTH_S = 30.44 * 86400          # среден месец — 12 месеца са 365 дни


class PromoError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def load(path: Path | None = None) -> list[dict]:
    p = path or PROMO_PATH
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8")).get("codes", [])


def save(codes: list[dict], path: Path | None = None) -> None:
    p = path or PROMO_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"codes": codes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _db():
    con = auth._db()
    con.executescript("""CREATE TABLE IF NOT EXISTS promo_redemptions(
        code TEXT NOT NULL, user_id INTEGER NOT NULL, plan TEXT, at REAL NOT NULL, PRIMARY KEY(code, user_id));""")
    return con


def _find(code: str) -> dict | None:
    code = (code or "").strip().upper()
    return next((c for c in load() if c["code"].upper() == code), None) if code else None


def check(code: str, plan_id: str, cycle: str, user_id: int | None = None) -> dict:
    """Важи ли кодът за този план. Връща {code, percent, months, free} или вдига PromoError."""
    c = _find(code)
    if c is None:
        raise PromoError("Няма такъв промо код.")
    if c.get("expires") and time.strftime("%Y-%m-%d") > c["expires"]:
        raise PromoError("Промо кодът е изтекъл.")
    if c.get("plans") and plan_id not in c["plans"]:
        имена = {p["id"]: p["name"] for p in auth.pricing()["plans"]}
        raise PromoError("Кодът важи само за " + ", ".join(f"„{имена.get(p, p)}“" for p in c["plans"]) + ".")
    with _db() as con:
        used = con.execute("SELECT COUNT(*) FROM promo_redemptions WHERE code = ?", (c["code"],)).fetchone()[0]
        mine = user_id is not None and con.execute(
            "SELECT 1 FROM promo_redemptions WHERE code = ? AND user_id = ?", (c["code"], user_id)).fetchone()
    if c.get("max_uses") and used >= c["max_uses"]:
        raise PromoError("Промо кодът вече е използван докрай.")
    if mine:
        raise PromoError("Вече сте използвали този код.")
    months = c.get("months") or (12 if cycle == "year" else 1)
    return {"code": c["code"], "percent": int(c.get("percent", 100)), "months": months,
            "free": int(c.get("percent", 100)) >= 100}


def redeem(user_id: int, code: str, plan_id: str, cycle: str) -> dict:
    """Взима плана с код от 100 % — без плащане, за `months` месеца."""
    оферта = check(code, plan_id, cycle, user_id)
    if not оферта["free"]:
        raise PromoError("Този код дава отстъпка, не безплатен план — продължете към плащане.")
    до = time.time() + оферта["months"] * MONTH_S
    with _db() as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            con.execute("INSERT INTO promo_redemptions(code, user_id, plan, at) VALUES(?, ?, ?, ?)",
                        (оферта["code"], user_id, plan_id, time.time()))
        except Exception:
            con.rollback()
            raise PromoError("Вече сте използвали този код.")
        con.commit()
    auth.set_plan(user_id, plan_id, until=до)
    return {**оферта, "plan": plan_id, "until": до}
