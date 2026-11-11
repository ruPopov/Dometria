"""Каталогът в Dometria Studio (studio.<домейна>, core/studio_web.py) —
разглеждане и редакция на редовете в `data/catalogue.json`.

    GET  /api/catalogue                    всички редове (и скритите), видовете, стиловете, магазините
    GET  /api/catalogue/<id>               един ред
    GET  /api/catalogue/<id>/model         3D моделът (.glb) — за прегледа
    POST /api/catalogue/<id>/edit          {"fields": {…}} — име, цена, магазин, адрес, размери, вид, стилове…
    POST /api/catalogue/<id>/hide          {"hidden": bool} — скрит от каталога и обзавеждането
    POST /api/catalogue/<id>/delete        редът се маха; той и моделът му отиват в .backup/catalogue-trash
    POST /api/catalogue/<id>/remodel       нов запис във вноса за същия продукт; одобрен, сменя модела на реда

Всяка промяна минава през схемата на каталога (`core.catalogue.Item`) и се
записва под заключването на файла (`patch_item`) — и други инструменти
пишат в него. Нищо не се трие безвъзвратно: махнатото се прибира.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import date, datetime
from pathlib import Path

from core import catalogue as каталог

ID = re.compile(r"^[a-z0-9][a-z0-9_-]{2,80}$")
СТИЛОВЕ = ("modern", "nordic", "classic")
ПРИБРАНИ = каталог.ROOT / ".backup" / "catalogue-trash"
ОТ_КЪДЕ = ("страница", "описание", "име", "оценка", "ръчно")
НАПАСВАНЕ = ("uniform", "stretch", "as_built")
ВРЪЗКА = ("exact", "similar", "dead")


def _път() -> Path:
    return каталог.CATALOGUE_PATH


def _папка() -> Path:
    return каталог.SOURCES["photo"]


def _редове() -> list[dict]:
    return json.loads(_път().read_text(encoding="utf-8"))["items"]


def _суров(item_id: str) -> dict:
    if not ID.match(item_id or ""):
        raise KeyError(item_id)
    for ред in _редове():
        if ред["id"] == item_id:
            return ред
    raise KeyError(item_id)


def _описание(item_id: str) -> dict:
    """Какво се знае за самия модел — файлът до него (`assets/photo/<id>.json`)."""
    try:
        d = json.loads((_папка() / f"{item_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: d.get(k) for k in ("builder", "method", "provider", "model_confidence", "faces", "parts", "built_on", "why")
            if d.get(k) not in (None, "")}


def за_страницата(ред: dict, ред_номер: int = 0) -> dict:
    """Един ред така, както го показва студиото — с изведеното от схемата."""
    from core.site import category_name

    item = каталог.Item.model_validate(ред)
    p = item.product
    файл = item.model_path
    try:
        печат = int(файл.stat().st_mtime)
    except OSError:
        печат = 0
    return {
        "id": item.id, "name": item.name, "category": item.category, "category_name": category_name(item.category),
        "styles": list(item.styles), "rooms": list(item.rooms), "hidden": item.hidden,
        "size_mm": [round(v) for v in item.target_mm], "natural_mm": [round(v) for v in item.natural_mm],
        "footprint_mm": [round(v) for v in item.footprint_mm], "scale": [round(v, 4) for v in item.scale],
        "size_from": item.size_from, "fit": item.fit, "yaw_deg": item.model_yaw_deg, "approximate": item.approximate,
        "note": item.note, "role": item.role,
        "light": {k: getattr(item, k) for k in ("watts", "lumens", "kelvin", "socket") if getattr(item, k) is not None},
        "shop": p.shop if p else "", "url": p.url if p else "", "price": p.price if p else None,
        "currency": p.currency if p else "EUR", "image": p.image if p else None,
        "match": p.match if p else None, "product_name": (p.name if p else None) or "",
        "checked_on": p.checked_on.isoformat() if p and p.checked_on else None,
        "price_age_days": (date.today() - p.checked_on).days if p and p.checked_on else None,
        "built": item.built, "confirmed": item.confirmed,
        "model_url": f"/api/catalogue/{item.id}/model?v={печат}" if item.built else None,
        "model_info": _описание(item.id), "order": ред_номер,
    }


def listing() -> dict:
    from core.site import category_name

    редове = [за_страницата(ред, n) for n, ред in enumerate(_редове())]
    видове = sorted(каталог.all_categories())
    return {"items": редове, "categories": видове,
            "category_names": {k: category_name(k) for k in видове},
            "styles": list(СТИЛОВЕ),
            "shops": sorted({р["shop"] for р in редове if р["shop"]})}


def one(item_id: str) -> dict:
    редове = _редове()
    for n, ред in enumerate(редове):
        if ред["id"] == item_id:
            return за_страницата(ред, n)
    raise KeyError(item_id)


def model_file(item_id: str) -> Path | None:
    if not ID.match(item_id or ""):
        return None
    try:
        item = каталог.Item.model_validate(_суров(item_id))
    except KeyError:
        return None
    return item.model_path if item.built else None


def _число(стойност, какво: str, най_малко: float = 0.0) -> float:
    try:
        число = float(str(стойност).replace(",", ".").replace(" ", ""))
    except (TypeError, ValueError):
        raise ValueError(f"{какво}: очаква се число") from None
    if not число > най_малко or число > 1_000_000:
        raise ValueError(f"{какво}: числото е извън разумното")
    return число


def edit(item_id: str, fields: dict, кой: str = "") -> dict:
    """Сменя подадените полета на един ред. Връща реда след промяната."""
    ред = _суров(item_id)
    if not isinstance(fields, dict) or not fields:
        raise ValueError("няма какво да се промени")
    промени: dict = {}
    продукт = dict(ред.get("product") or {})
    стар_продукт = dict(продукт)

    if "name" in fields:
        име = str(fields["name"]).strip()
        if not 2 <= len(име) <= 200:
            raise ValueError("името е от 2 до 200 знака")
        промени["name"] = име
        продукт["name"] = име                    # сайтът показва името на продукта
    if "category" in fields:
        вид = str(fields["category"]).strip().lower()
        if вид not in каталог.all_categories():
            raise ValueError(f"няма вид „{вид}“")
        промени["category"] = вид
    if "styles" in fields:
        стилове = [s for s in СТИЛОВЕ if s in (fields["styles"] or [])]
        if set(fields["styles"] or []) - set(СТИЛОВЕ):
            raise ValueError("непознат стил")
        промени["styles"] = стилове
    if "rooms" in fields:
        стаи = list(fields["rooms"] or [])
        if set(стаи) - {"kids"}:
            raise ValueError("непозната стая")
        промени["rooms"] = стаи
    if "size_mm" in fields:
        размери = fields["size_mm"]
        if not isinstance(размери, (list, tuple)) or len(размери) != 3:
            raise ValueError("размерите са три: ширина, дълбочина, височина")
        нови = [round(_число(v, име), 1) for v, име in zip(размери, ("ширина", "дълбочина", "височина"))]
        if [round(v, 1) for v in (ред.get("size_mm") or ред["natural_mm"])] != нови:
            промени["size_mm"] = нови
            промени["size_from"] = "ръчно"
    if "size_from" in fields and fields["size_from"] in ОТ_КЪДЕ:
        промени["size_from"] = fields["size_from"]
    if "fit" in fields:
        if fields["fit"] not in НАПАСВАНЕ:
            raise ValueError("непознато напасване")
        промени["fit"] = fields["fit"]
    if "yaw_deg" in fields:
        try:
            ъгъл = int(fields["yaw_deg"])
        except (TypeError, ValueError):
            raise ValueError("завъртането е 0, 90, 180 или 270°") from None
        if ъгъл not in (0, 90, 180, 270):
            raise ValueError("завъртането е 0, 90, 180 или 270°")
        промени["model_yaw_deg"] = ъгъл
    if "note" in fields:
        промени["note"] = str(fields["note"]).strip()[:500]

    if "shop" in fields:
        магазин = str(fields["shop"]).strip()
        if not 1 <= len(магазин) <= 60:
            raise ValueError("името на магазина е от 1 до 60 знака")
        продукт["shop"] = магазин
    if "url" in fields:
        адрес = str(fields["url"]).strip()
        if not адрес.startswith(("http://", "https://")) or len(адрес) > 600:
            raise ValueError("адресът на продукта започва с https://")
        продукт["url"] = адрес
    if "image" in fields:
        снимка = str(fields["image"] or "").strip()
        if снимка and (not снимка.startswith("https://") or len(снимка) > 600):
            raise ValueError("адресът на снимката започва с https://")
        продукт["image"] = снимка or None
    if "price" in fields:
        цена = round(_число(fields["price"], "цена"), 2)
        if цена != продукт.get("price"):
            продукт["price"] = цена
            продукт["checked_on"] = date.today().isoformat()     # цената е видяна днес — от човек
    if "currency" in fields:
        if fields["currency"] not in ("EUR", "BGN"):
            raise ValueError("валутата е EUR или BGN")
        продукт["currency"] = fields["currency"]
    if "match" in fields:
        if fields["match"] not in ВРЪЗКА:
            raise ValueError("непозната връзка с продукта")
        продукт["match"] = fields["match"]
    if "price_checked_today" in fields and fields["price_checked_today"]:
        продукт["checked_on"] = date.today().isoformat()
    if продукт != стар_продукт:
        for задължително in ("shop", "url"):
            if not продукт.get(задължително):
                raise ValueError("за продукта трябват магазин и адрес")
        промени["product"] = продукт

    if not промени:
        return one(item_id)
    каталог.Item.model_validate({**ред, **промени})            # целият ред по схемата — преди записа
    каталог.patch_item(item_id, промени, path=_път())
    return one(item_id)


def hide(item_id: str, hidden: bool) -> dict:
    _суров(item_id)
    if hidden:
        каталог.patch_item(item_id, {"hidden": True}, path=_път())
    else:
        каталог.patch_item(item_id, {}, remove=("hidden",), path=_път())
    return one(item_id)


def прибери(item_id: str, folder: Path | None = None, ред: dict | None = None, причина: str = "") -> Path | None:
    """Мести файловете на модела (и реда, ако е даден) при прибраните —
    `.backup/catalogue-trash/<кога>-<id>/`. Нищо не се губи."""
    folder = folder or _папка()
    файлове = [folder / f"{item_id}{край}" for край in (".glb", ".lod1.glb", ".json")]
    файлове = [f for f in файлове if f.exists()]
    if not файлове and ред is None:
        return None
    къде = ПРИБРАНИ / f"{datetime.now():%Y-%m-%d-%H%M%S}-{item_id}"
    къде.mkdir(parents=True, exist_ok=True)
    for файл in файлове:
        shutil.move(str(файл), str(къде / файл.name))
    if ред is not None:
        (къде / "row.json").write_text(json.dumps(ред, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if причина:
        (къде / "why.txt").write_text(причина + "\n", encoding="utf-8")
    return къде


def delete(item_id: str, кой: str = "") -> dict:
    """Редът излиза от каталога; той и моделът му се прибират."""
    _суров(item_id)
    ред = каталог.remove_item(item_id, path=_път())
    къде = прибери(item_id, ред=ред, причина=f"изтрит от каталога в Dometria Studio{' · ' + кой if кой else ''}")
    if къде is None:
        return {"ok": True, "id": item_id, "kept_in": None}
    try:
        къде = къде.relative_to(каталог.ROOT)
    except ValueError:
        pass
    return {"ok": True, "id": item_id, "kept_in": str(къде)}


def remodel(item_id: str) -> dict:
    """Нов 3D модел за ред от каталога: страницата на продукта се чете като
    при вноса, записът помни кой ред сменя, и при одобрение моделът влиза
    на мястото на стария (`core.ingest.pipeline._смени_модела`)."""
    from core.ingest import pipeline
    from core.ingest.record import Event, ProductRecord, history, now
    from core.netguard import public_url

    ред = _суров(item_id)
    адрес = (ред.get("product") or {}).get("url") or ""
    if not адрес.startswith(("http://", "https://")) or not public_url(адрес):
        raise ValueError("редът няма адрес на продукт в интернет — въведи го и запази")
    for запис in history():                      # вече пуснат и още недовършен — същият
        if запис.get("replaces") == item_id and запис["status"] not in ("APPROVED", "REJECTED"):
            return {"record": запис["id"], "existing": True}
    rec = pipeline.analyze(адрес)
    rec = ProductRecord.load(rec.id)
    rec.replaces = item_id
    if not rec.category:
        rec.category = ред["category"]
    rec.history.append(Event(status=rec.status, at=now(), note=f"нов 3D модел за „{item_id}“ от каталога"))
    rec.save()
    return {"record": rec.id, "existing": False}


def post(path: str, body: bytes, кой: str = "") -> tuple[int, dict]:
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        return 400, {"error": "тялото не е JSON"}
    parts = path.strip("/").split("/")              # api, catalogue, <id>, <действие>
    if len(parts) != 4 or not ID.match(parts[2]):
        return 404, {"error": "няма такъв адрес"}
    item_id, действие = parts[2], parts[3]
    try:
        if действие == "edit":
            return 200, edit(item_id, data.get("fields") or {}, кой)
        if действие == "hide":
            return 200, hide(item_id, bool(data.get("hidden")))
        if действие == "delete":
            return 200, delete(item_id, кой)
        if действие == "remodel":
            return 200, remodel(item_id)
    except KeyError:
        return 404, {"error": "няма такъв предмет в каталога"}
    except ValueError as error:                     # и грешките от схемата (pydantic) са ValueError
        текст = str(error)
        if "validation error" in текст:             # от схемата: само същественото
            текст = "; ".join(r.strip() for r in текст.splitlines()[1:] if r.strip() and not r.strip().startswith("For further"))[:300]
        return 400, {"error": текст.strip("'\"")}
    return 404, {"error": "няма такова действие"}


def get(path: str) -> tuple[int, dict | Path]:
    parts = path.strip("/").split("/")
    if parts == ["api", "catalogue"]:
        return 200, listing()
    if len(parts) >= 3 and ID.match(parts[2]):
        if len(parts) == 4 and parts[3] == "model":
            файл = model_file(parts[2])
            return (200, файл) if файл else (404, {"error": "няма модел"})
        if len(parts) == 3:
            try:
                return 200, one(parts[2])
            except KeyError:
                return 404, {"error": "няма такъв предмет в каталога"}
    return 404, {"error": "няма такъв адрес"}
