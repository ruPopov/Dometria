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
    POST /api/products/<id>/delete        записът и папката му се махат; редът в каталога остава
    POST /api/products/<id>/cutout        {"image": път, "box"?: [x0,y0,x1,y1] 0–1} — изрязан предмет (чернова)
    POST /api/products/<id>/cutout-save   {"file": чернова, "view"} — черновата става снимка за TRELLIS

Tripo от няколко изгледа (`core/ingest/candidates.py`) — кандидат за сравнение,
само по натискане на човек; ключът е на сървъра и не излиза оттук:

    POST /api/products/<id>/tripo-check        {"assignments"?} — кои снимки и като какъв изглед (без заявка към Tripo)
    POST /api/products/<id>/generate           {"method": "tripo_multiview", "assignments"?} — платено
    POST /api/products/<id>/candidate-resume   {"candidate"} — същата задача пак, без нова генерация
    POST /api/products/<id>/candidate-turn     {"candidate", "turn"} — нова посока на лицето, без Tripo
    POST /api/products/<id>/candidate-use      {"candidate"} — кандидатът става основен модел (после одобрение)
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from core.ingest import candidates, fal, pipeline, tripo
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
    from core.ingest.features import for_model

    d = rec.model_dump()
    d["dimensions_verified"] = rec.dimensions_verified
    d["features_text"] = for_model(rec.features)          # обявеното от магазина, с думи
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
    for c in d.get("candidates") or []:
        for img in c.get("images") or []:
            img["url"] = _url(rec.id, str(rec.folder / img.get("path", "")))
        if c.get("model"):
            c["model"]["url"] = _url(rec.id, c["model"]["path"])
        if c.get("validation"):
            c["validation"]["preview_urls"] = {k: _url(rec.id, v) for k, v in c["validation"]["previews"].items()}
        c.pop("raw_path", None)
        c["active"] = c.get("status") in candidates.ACTIVE
    d["tripo"] = tripo.config()
    d["fal"] = fal.config()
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
            "generators": {candidates.GENERATOR: candidates.LABEL} | fal.GENERATORS,
            "tripo": tripo.config(), "fal": fal.config(),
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


def _кандидат(rec_id: str, fn, *args) -> None:
    """Tripo във фонов поток: отдалечената част без ключа на Blender, а
    нормализирането — под него (по един модел наведнъж)."""
    try:
        fn(rec_id, *args, lock=_blender, waiting=_чакащи)
    finally:
        _работещи.discard(rec_id)


def _фон(rec_id: str, fn, *args) -> None:
    _работещи.add(rec_id)
    threading.Thread(target=_кандидат, args=(rec_id, fn, *args), daemon=True).start()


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
        if action == "refresh":                 # страницата наново: всички снимки, изгледите, спецификациите
            return 200, за_страницата(pipeline.refresh(rec_id))
        if action == "confirm":
            return 200, за_страницата(pipeline.confirm_dimensions(rec_id))
        if action == "tripo-check":
            rec = ProductRecord.load(rec_id)
            if rec.dimensions.size is None:
                return 400, {"error": "без трите размера изгледите не се разпознават — въведи ги"}
            views = candidates.analyse_views(rec)
            rec.save()
            избор = candidates.select(rec, views, data.get("assignments") if isinstance(data.get("assignments"), dict) else None)
            return 200, {"selection": избор.as_dict() | {"inputs": {k: candidates._rel(rec, v) for k, v in избор.inputs.items()}},
                         "views": [{"path": candidates._rel(rec, v["path"]), "kind": v.get("kind"), "aspect": v.get("aspect"),
                                    "reasons": v.get("reasons", [])[-2:],
                                    "url": _url(rec.id, v["path"])} for v in views],
                         "notes": rec.view_analysis.get("notes", []), "tripo": tripo.config()}
        if action == "generate" and data.get("method") == candidates.GENERATOR:
            _, кандидат = candidates.prepare(rec_id, data.get("assignments") if isinstance(data.get("assignments"), dict) else None)
            _фон(rec_id, candidates.run, кандидат.id)
            return 202, за_страницата(ProductRecord.load(rec_id))
        if action == "generate" and data.get("method") in fal.GENERATORS:      # TRELLIS през fal.ai — платено
            _, кандидат = candidates.prepare_trellis(rec_id, data["method"])
            _фон(rec_id, candidates.run, кандидат.id)
            return 202, за_страницата(ProductRecord.load(rec_id))
        if action == "trellis-check":                                         # кои снимки ще отидат — без заявка навън
            if data.get("method") not in fal.GENERATORS:
                raise ValueError("непознат генератор")
            rec = ProductRecord.load(rec_id)
            return 200, {"inputs": [i | {"url": _url(rec.id, str(rec.folder / i["path"]))}
                                    for i in candidates.trellis_inputs(rec, data["method"])],
                         "fal": fal.config()}
        if action == "candidate-resume":
            candidates.resume_check(rec_id, str(data.get("candidate", "")))
            _фон(rec_id, candidates.resume, str(data.get("candidate", "")))
            return 202, за_страницата(ProductRecord.load(rec_id))
        if action == "candidate-turn":
            try:
                ъгъл = int(data.get("turn"))
            except (TypeError, ValueError):
                return 400, {"error": "посоката е 0, 90, 180 или 270°"}
            candidates.renormalize_check(rec_id, str(data.get("candidate", "")), ъгъл)
            _фон(rec_id, candidates.renormalize, str(data.get("candidate", "")), ъгъл)
            return 202, за_страницата(ProductRecord.load(rec_id))
        if action == "candidate-use":
            rec = candidates.use(rec_id, str(data.get("candidate", "")))
            if кой:
                rec.history[-1].note += f" · {кой}"
                rec.save()
            return 200, за_страницата(rec)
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
        if action == "cutout":                  # изрязване на предмета — чернова за преглед
            from core.ingest import cutout

            rec = ProductRecord.load(rec_id)
            src = file_of(rec_id, str(data.get("image", "")))
            if src is None:
                return 400, {"error": "няма такава снимка"}
            кутия = data.get("box")
            if кутия is not None and (not isinstance(кутия, list) or len(кутия) != 4):
                return 400, {"error": "правоъгълникът е четири числа"}
            for стара in (rec.folder / "cut").glob("draft-*.png"):
                стара.unlink(missing_ok=True)
            out = rec.folder / "cut" / f"draft-{src.stem}-{int(__import__('time').time())}.png"
            рез = cutout.cut(src, out, tuple(кутия) if кутия else None)
            return 200, {"preview": _url(rec_id, str(out)), "file": out.relative_to(rec.folder).as_posix(),
                         "share": рез["share"], "size": рез["size"]}
        if action == "cutout-save":
            from datetime import datetime

            rec = ProductRecord.load(rec_id)
            изглед = str(data.get("view", ""))
            if изглед not in candidates.TRELLIS_VIEWS:
                return 400, {"error": "избери от коя страна е снимано"}
            чернова = file_of(rec_id, str(data.get("file", "")))
            if чернова is None or not чернова.name.startswith("draft-") or чернова.parent.name != "cut":
                return 400, {"error": "няма такава чернова — изрежи пак"}
            готова = чернова.with_name(чернова.name.removeprefix("draft-").rsplit("-", 1)[0]
                                       + f"-{изглед}-{datetime.now():%H%M%S}.png")
            чернова.rename(готова)
            from PIL import Image

            with Image.open(готова) as im:
                w, h = im.size
            rec.images.insert(0, {"path": str(готова), "processed": str(готова), "type": "product", "view": "",
                                  "view_hint": изглед, "source": "cut", "width": w, "height": h})
            rec.warnings.append(f"изрязана снимка ({candidates.TRELLIS_VIEWS[изглед]}) — за TRELLIS")
            rec.save()
            return 200, за_страницата(rec)
        if action == "delete":                  # само записът от вноса — каталогът не се пипа
            ProductRecord.load(rec_id)
            import shutil

            shutil.rmtree(PRODUCTS / rec_id)
            return 200, {"ok": True, "id": rec_id}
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
