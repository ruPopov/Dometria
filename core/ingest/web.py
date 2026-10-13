"""Данните на Dometria Studio (studio.<домейна>, core/studio_web.py) —
вносът пише в каталога, затова е само за администраторите.

Пътищата се четат по място (api/<нещо>/<id>/…), затова и двата вида адреси
работят; файловете на продукта излизат като /api/products/<id>/file/<път>.

    GET  /api/ingest                      история, видове, какво е налично
    GET  /api/products/<id>               записът (пътищата — като адреси)
    GET  /api/products/<id>/file/<път>    снимка, изглед или модел от папката на продукта
    POST /api/ingest/analyze              {"url": …} — само адреси в интернет
    POST /api/products/<id>/edit          {"fields": {…}}
    POST /api/products/<id>/confirm       размерите са верни
    POST /api/products/<id>/generate      {"method"?, "overrides"?} — във фонов поток, по един наведнъж
    POST /api/products/<id>/approve       {"styles": […], "category", "accept_low_confidence": bool}
    POST /api/products/<id>/reject
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from core.ingest import pipeline
from core.ingest.record import ID, PRODUCTS, ProductRecord

_работещи: set[str] = set()
_чакащи: list[str] = []                    # чакат Blender — по един модел наведнъж
_blender = threading.Lock()


def _url(rec_id: str, path: str) -> str:
    if not path:
        return ""
    try:
        rel = Path(path).resolve().relative_to((PRODUCTS / rec_id).resolve())
    except ValueError:
        return ""
    return f"/api/products/{rec_id}/file/{rel.as_posix()}"


def за_страницата(rec: ProductRecord) -> dict:
    d = rec.model_dump()
    d["dimensions_verified"] = rec.dimensions_verified
    for img in d["images"]:
        img["url"] = _url(rec.id, img.get("path", ""))
        img["processed_url"] = _url(rec.id, img.get("processed", ""))
    if d.get("model"):
        d["model"]["url"] = _url(rec.id, d["model"]["path"])
    if d.get("validation"):
        d["validation"]["preview_urls"] = {k: _url(rec.id, v) for k, v in d["validation"]["previews"].items()}
    d["busy"] = rec.id in _работещи
    d["queued"] = _чакащи.index(rec.id) + 1 if rec.id in _чакащи else 0
    d["low_confidence_limit"] = pipeline.LOW_CONFIDENCE
    return d


def overview() -> dict:
    from core.catalogue import all_categories, builtin_categories
    from core.ingest.categories import MVP
    from core.site import category_name
    from core.ingest.fetch import browser_available
    from core.ingest.providers import ImageTo3DProvider

    image_ok, image_why = ImageTo3DProvider().available()
    вид = sorted(all_categories())
    история = pipeline.history()
    for ред in история:                         # снимката до името в списъка
        ред["thumb"] = _url(ред["id"], ред.pop("image", "")) or ред.pop("image_url", "")
        ред.pop("image_url", None)
        ред["busy"] = ред["id"] in _работещи
    return {"history": история, "categories": вид, "mvp": sorted(MVP),
            "category_names": {k: category_name(k) for k in вид},
            "custom_categories": [k for k in вид if k not in builtin_categories()],
            "methods": pipeline.METHODS,
            "styles": list(pipeline.STYLES), "browser": browser_available(),
            "image_to_3d": {"available": image_ok, "why": image_why}}


def file_of(rec_id: str, rel: str) -> Path | None:
    if not ID.match(rec_id):
        return None
    base = (PRODUCTS / rec_id).resolve()
    path = (base / rel).resolve()
    try:
        path.relative_to(base)
    except ValueError:
        return None
    return path if path.is_file() and path.name != "product.json" else None


def _генерирай(rec_id: str, options: dict) -> None:
    _чакащи.append(rec_id)
    try:
        with _blender:                          # Blender е тежък — и сайтът го ползва за плановете
            _чакащи.remove(rec_id)
            pipeline.generate(rec_id, **options)
    finally:
        if rec_id in _чакащи:
            _чакащи.remove(rec_id)
        _работещи.discard(rec_id)


def post(path: str, body: bytes, кой: str = "") -> tuple[int, dict]:
    """(код, отговор) за POST. Грешката на човека е 400 с обяснение;
    кой — имейлът на администратора (в историята на одобрение и отказ)."""
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        return 400, {"error": "тялото не е JSON"}
    parts = path.strip("/").split("/")          # api, ingest, …
    try:
        if parts[2:] == ["analyze"]:
            url = str(data.get("url", "")).strip()
            if not url.startswith(("http://", "https://")):
                return 400, {"error": "постави адрес на продукт (http/https)"}
            from core.netguard import public_url

            if not public_url(url):
                return 400, {"error": "това не е адрес на магазин в интернет"}
            return 200, за_страницата(pipeline.analyze(url, use_cache=not data.get("fresh")))
        if len(parts) != 4 or not ID.match(parts[2]):
            return 404, {"error": "няма такъв адрес"}
        rec_id, action = parts[2], parts[3]
        if rec_id in _работещи and action != "reject":
            return 409, {"error": "моделът още се генерира"}
        if action == "edit":
            return 200, за_страницата(pipeline.edit(rec_id, data.get("fields") or {}))
        if action == "retype":
            return 200, за_страницата(pipeline.retype(rec_id, use_gemini=True))
        if action == "confirm":
            return 200, за_страницата(pipeline.confirm_dimensions(rec_id))
        if action == "generate":
            rec = ProductRecord.load(rec_id)
            if rec.dimensions.size is None:
                return 400, {"error": "без трите размера не се генерира — въведи ги"}
            options = {k: data[k] for k in ("builder", "parts", "provider", "method") if data.get(k) not in (None, "")}
            if isinstance(data.get("overrides"), dict):
                options["overrides"] = data["overrides"]
            _работещи.add(rec_id)
            threading.Thread(target=_генерирай, args=(rec_id, options), daemon=True).start()
            rec.status = "GENERATING"
            return 202, за_страницата(rec)
        if action == "approve":
            rec = pipeline.approve(rec_id, list(data.get("styles") or []), bool(data.get("accept_low_confidence")),
                                   category=data.get("category") or None,
                                   category_name=data.get("category_name") or None)
            if кой:
                rec.history[-1].note += f" · одобрен от {кой}"
                rec.save()
            return 200, за_страницата(rec)
        if action == "reject":
            причина = str(data.get("why", "")).strip()[:300]
            return 200, за_страницата(pipeline.reject(rec_id, причина or (f"отказан от {кой}" if кой else "")))
    except FileNotFoundError:
        return 404, {"error": "няма такъв продукт"}
    except (ValueError, KeyError) as error:
        return 400, {"error": str(error).strip("'\"")}
    return 404, {"error": "няма такова действие"}


def get(path: str) -> tuple[int, dict | Path]:
    parts = path.strip("/").split("/")
    if parts == ["api", "ingest"]:
        return 200, overview()
    if len(parts) >= 3 and ID.match(parts[2]):
        if len(parts) >= 5 and parts[3] == "file":
            found = file_of(parts[2], "/".join(parts[4:]))
            return (200, found) if found else (404, {"error": "няма такъв файл"})
        if len(parts) == 3:
            try:
                return 200, за_страницата(ProductRecord.load(parts[2]))
            except (FileNotFoundError, KeyError):
                return 404, {"error": "няма такъв продукт"}
    return 404, {"error": "няма такъв адрес"}
