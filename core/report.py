"""Докладът за клиента — моментна снимка на проекта, която се споделя с линк.

Създава се от 3D огледа (бутон „Доклад“): огледът праща кои предмети има в
апартамента в момента (след смяна на стил, бюджет, вариант, добавяне или
махане) и няколко кадъра. Цените, магазините, връзките и датите на проверка
НЕ идват от браузъра — взимат се от каталога на сървъра в момента на
създаването, за да не може докладът да покаже измислена сума.

    out/web/<план>/reports/<знак>/report.json   данните, замразени при създаването
                                     plan.svg      2D чертежът (tools/plan_svg.py)
                                     shot-1.jpg …  кадрите от огледа (до 4)

Знакът е случаен (secrets.token_urlsafe(16)): който има линка, вижда доклада;
собственикът го трие от таблото — тогава линкът спира да работи. Докладът не
е оферта: цените и наличностите се менят, а датата на проверка стои до всяка цена.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
import time
from pathlib import Path

ЗНАК = re.compile(r"^[A-Za-z0-9_-]{22}$")
МАКС_ПРЕДМЕТИ = 800
МАКС_КАДРИ = 4
МАКС_КАДЪР = 3 * 1024 * 1024
ДРУГО = "Друго"


class ReportError(ValueError):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def create(folder: Path, data: dict, catalogue, categories: dict[str, str], lang: str | None = None) -> dict:
    """Нов доклад в папката на плана. ``data`` е от огледа: {style, items: [{id, room}],
    shots: [байтове на JPEG], title?}; ``lang`` — езикът на създателя (за прегледа
    на линка, когато гледащият не е избрал език). Връща {token, created}."""
    from core.build3d import to_eur

    модел = _model(folder)
    стил = str(data.get("style") or "")
    if стил not in (модел.get("styles") or {}):
        raise ReportError("непознат стил")
    предмети = data.get("items")
    if not isinstance(предмети, list) or not предмети:
        raise ReportError("докладът няма предмети")
    if len(предмети) > МАКС_ПРЕДМЕТИ:
        raise ReportError("твърде много предмети")
    кадри = data.get("shots") or []
    if not isinstance(кадри, list) or len(кадри) > МАКС_КАДРИ:
        raise ReportError(f"до {МАКС_КАДРИ} кадъра")
    for кадър in кадри:
        if not isinstance(кадър, (bytes, bytearray)) or not кадър.startswith(b"\xff\xd8\xff"):
            raise ReportError("кадрите трябва да са JPEG")
        if len(кадър) > МАКС_КАДЪР:
            raise ReportError("кадърът е твърде голям")

    стаи = {r["name"]: r for r in модел.get("rooms", [])}
    по_ид = {i.id: i for i in catalogue.items}
    редове, без_продукт = [], 0
    for запис in предмети:
        if not isinstance(запис, dict):
            raise ReportError("лош предмет")
        ид = str(запис.get("id") or "")[:120]
        стая = str(запис.get("room") or "")[:60]
        стая = стая if стая in стаи else ДРУГО
        item = по_ид.get(ид)
        product = getattr(item, "product", None) if item else None
        if item is None or product is None or product.price is None:
            без_продукт += 1
            continue
        редове.append({
            "name": product.name or item.name, "category": item.category,
            "category_name": categories.get(item.category, item.category), "room": стая,
            "price": round(float(product.price), 2), "currency": product.currency or "EUR",
            "price_eur": round(to_eur(float(product.price), product.currency or "EUR"), 2),
            "shop": product.shop, "url": product.url, "google_url": _google(product.name or item.name),
            "checked_on": product.checked_on.isoformat() if product.checked_on else None,
            "match": product.match, "image": product.image,
        })
    if not редове:
        raise ReportError("нито един от предметите няма цена от магазин")
    # всичко към евро по фиксирания курс — както сметката в огледа (core/build3d.price_summary)
    по_стаи: dict[str, float] = {}
    по_видове: dict[str, float] = {}
    for р in редове:
        по_стаи[р["room"]] = round(по_стаи.get(р["room"], 0) + р["price_eur"], 2)
        по_видове[р["category_name"]] = round(по_видове.get(р["category_name"], 0) + р["price_eur"], 2)
    дати = sorted(р["checked_on"] for р in редове if р.get("checked_on"))

    знак = secrets.token_urlsafe(16)
    папка = folder / "reports" / знак
    папка.mkdir(parents=True)
    имена = []
    for номер, кадър in enumerate(кадри, 1):
        (папка / f"shot-{номер}.jpg").write_bytes(кадър)
        имена.append(f"shot-{номер}.jpg")
    чертеж = _plan_svg(folder)
    if чертеж:
        (папка / "plan.svg").write_text(чертеж, encoding="utf-8")
    отчет = {
        "token": знак, "created": time.time(), "lang": lang, "plan_name": модел.get("name") or "",
        "title": " ".join(str(data.get("title") or "").split())[:80] or None,
        "style": стил, "area_m2": модел.get("total_area_m2"), "ceiling_m": модел.get("ceiling_m"),
        "rooms": [{"name": r["name"], "area_m2": r.get("area_m2")} for r in модел.get("rooms", [])],
        "items": sorted(редове, key=lambda р: (р["room"], р["category_name"], р["name"])),
        "totals": {"total_eur": round(sum(р["price_eur"] for р in редове), 2), "items": len(редове),
                   "unpriced_items": без_продукт,
                   "by_room": dict(sorted(по_стаи.items(), key=lambda kv: -kv[1])),
                   "by_category": dict(sorted(по_видове.items(), key=lambda kv: -kv[1]))},
        "prices_checked": {"from": дати[0] if дати else None, "to": дати[-1] if дати else None},
        "shots": имена, "plan_svg": "plan.svg" if чертеж else None,
    }
    (папка / "report.json").write_text(json.dumps(отчет, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"token": знак, "created": отчет["created"]}


def find(plans_dir: Path, token: str) -> Path | None:
    """Папката на доклада по знака — или None (лош или изтрит знак)."""
    if not ЗНАК.match(token or ""):
        return None
    for кандидат in plans_dir.glob(f"*/reports/{token}/report.json"):
        return кандидат.parent
    return None


def load(folder: Path) -> dict:
    return json.loads((folder / "report.json").read_text(encoding="utf-8"))


def listing(folder: Path) -> list[dict]:
    """Докладите на един план — за таблото, най-новите първи."""
    отчети = []
    for файл in (folder / "reports").glob("*/report.json") if (folder / "reports").exists() else []:
        try:
            данни = json.loads(файл.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        отчети.append({"token": данни["token"], "created": данни["created"], "style": данни["style"],
                       "total_eur": данни["totals"]["total_eur"], "items": данни["totals"]["items"],
                       "title": данни.get("title")})
    return sorted(отчети, key=lambda о: -о["created"])


def delete(folder: Path, token: str) -> bool:
    if not ЗНАК.match(token or ""):
        return False
    папка = folder / "reports" / token
    if not (папка / "report.json").exists():
        return False
    shutil.rmtree(папка, ignore_errors=True)
    return True


def _model(folder: Path) -> dict:
    try:
        return json.loads((folder / "model.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ReportError("планът още няма 3D модел", 409) from None


def _plan_svg(folder: Path) -> str | None:
    try:
        from core.schema import Project
        from tools.plan_svg import svg

        return svg(Project.model_validate_json((folder / "plan.json").read_text(encoding="utf-8")))
    except Exception:                       # чертежът е помощ — без него докладът пак става
        return None


def _google(name: str) -> str:
    from urllib.parse import quote

    return "https://www.google.com/search?tbm=shop&q=" + quote(name)
