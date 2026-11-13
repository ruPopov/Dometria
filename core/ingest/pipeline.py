"""Вносът от адрес до каталога: анализ → генериране → проверка → одобрение.

    analyze(url)             DISCOVERED → EXTRACTED   (или FAILED с полета за попълване)
    refresh(id)              страницата наново за внесен продукт: снимки, спецификации, варианти
    edit(id, полета)         човекът поправя/допълва; ръчните размери са потвърдени
    confirm_dimensions(id)   човекът потвърждава прочетените размери
    generate(id)             GENERATING → GENERATED → VALIDATED
    approve(id, стилове)     VALIDATED → APPROVED: ред в каталога и модел в assets/photo
    reject(id)               REJECTED

Одобрението е **винаги** на човек. Без потвърдени размери, без цена и без
модел редът не влиза в каталога. Моделът с ниска увереност се показва, но
бутонът иска изрично „одобрявам въпреки ниската увереност".
"""
from __future__ import annotations

import hashlib
import json
import shutil
import urllib.parse
from datetime import date
from pathlib import Path

from core.ingest.extract import ExtractedProduct, analyze_url
from core.ingest.images import ImageRef, cut_out, download_images
from core.ingest.record import PRODUCTS, Dimensions, Event, ModelInfo, ProductRecord, history, now  # noqa: F401

LOW_CONFIDENCE = 0.6
STYLES = ("modern", "nordic", "classic")
EDITABLE = ("name", "price", "currency", "category", "width_mm", "depth_mm", "height_mm", "material", "color")


def product_id(url: str, name: str = "") -> str:
    """Стабилно id от адреса: магазин + кратко име + отпечатък на адреса."""
    from tools.add_product import кратко

    host = urllib.parse.urlparse(url).netloc.lower().removeprefix("www.").split(".")[0]
    tail = hashlib.sha1(url.encode()).hexdigest()[:6]
    base = кратко(name, 28) if name else "produkt"
    return f"{host}_{base}_{tail}".lower().replace("--", "-")


def _dims(ex: ExtractedProduct) -> Dimensions:
    d = ex.dimensions
    if d is None:
        return Dimensions(missing=["width", "depth", "height"], notes=["размерите не са прочетени"])
    return Dimensions(width_mm=d.width, depth_mm=d.depth, height_mm=d.height, source=d.source,
                      confidence=d.confidence, verified=d.verified, missing=d.missing, notes=d.notes,
                      parts=d.parts,
                      candidates=[{"values": c.values, "source": c.source, "confidence": c.confidence,
                                   "raw": c.raw} for c in d.candidates])


def _основна_снимка(rec: ProductRecord) -> Path | None:
    for img in sorted(rec.images, key=lambda i: i.get("view") != "primary"):
        if img.get("path") and Path(img["path"]).exists():
            return Path(img["path"])
    return None


def _реши_вида(rec: ProductRecord, use_gemini: bool | None = None, provider=None) -> None:
    """Видът избира шаблона на геометрията — решава се от гласовете
    (`core.ingest.product_type`), с Gemini при съмнение. Изборът на човека
    не се пипа."""
    from core.ingest.product_type import decide

    if rec.category_source == "user":
        return
    d = decide(rec.name, rec.breadcrumbs, rec.declared_category, rec.dimensions.size, rec.description,
               _основна_снимка(rec), use_gemini=use_gemini, provider=provider)
    rec.type_decision = d.as_dict()
    if d.category and d.category != rec.category and rec.category:
        rec.warnings.append(f"видът е решен наново: {rec.category} → {d.category} ({d.source})")
    if d.category:
        rec.category, rec.category_source, rec.category_confidence = d.category, d.source, d.confidence
    for note in d.notes:
        if note not in rec.warnings:
            rec.warnings.append(note)
    rec.warnings = [w for w in rec.warnings if not (w.startswith("видът не е разпознат") and rec.category)]


def retype(product_id_: str, use_gemini: bool = True, provider=None) -> ProductRecord:
    """Видът наново — по желание с Gemini, дори без съмнение."""
    rec = ProductRecord.load(product_id_)
    if rec.category_source == "user":
        rec.category_source = "name"          # човекът поиска наново — пита се отначало
    _реши_вида(rec, use_gemini=use_gemini, provider=provider)
    rec.mark(rec.status if rec.status != "VALIDATED" else "EXTRACTED",
             f"видът наново: {rec.category} ({rec.category_source}, {rec.category_confidence})")
    rec.save()
    return rec


def analyze(url: str, use_cache: bool = True, allow_browser: bool = True,
            download: bool = True, use_gemini: bool | None = None, provider=None) -> ProductRecord:
    """Адрес → запис. Не хвърля: неуспехът е запис със статус FAILED и
    полета за ръчно попълване."""
    ex = analyze_url(url, use_cache=use_cache, allow_browser=allow_browser)
    rec = ProductRecord(id=product_id(url, ex.name), source_url=url, store=ex.store)
    rec.mark("DISCOVERED", f"адрес: {url}")
    if not ex.ok:
        rec.error = ("Продуктът не може да се извлече автоматично. " + "; ".join(ex.warnings)).strip()
        rec.warnings = ex.warnings
        rec.mark("FAILED", rec.error)
        rec.save()
        return rec
    rec.name, rec.brand, rec.sku, rec.mpn, rec.gtin = ex.name, ex.brand, ex.sku, ex.mpn, ex.gtin
    rec.price, rec.currency, rec.availability = ex.price, ex.currency, ex.availability
    rec.price_source = ex.sources.get("price", "")
    rec.description, rec.breadcrumbs = ex.description, ex.breadcrumbs
    rec.category, rec.category_source, rec.category_confidence = ex.category, ex.category_source, ex.category_confidence
    rec.dimensions = _dims(ex)
    rec.materials, rec.color = ex.materials, ex.colour
    rec.specs, rec.features, rec.variants = ex.specs, ex.features, ex.variants
    rec.page_read_at = now()
    rec.warnings = list(ex.warnings)
    rec.declared_category = ex.declared_category
    _снимки(rec, ex, download)
    _реши_вида(rec, use_gemini=use_gemini, provider=provider)
    rec.mark("EXTRACTED", f"прочетено ({ex.method}); размери: {rec.dimensions.source or 'няма'} "
                          f"({rec.dimensions.confidence})")
    rec.save()
    return rec


def _снимки(rec: ProductRecord, ex: ExtractedProduct, download: bool = True) -> None:
    """Снимките на продукта в записа: свалени наново (старите файлове се махат —
    имената им идват от адреса и иначе остават сираци) и изрязани."""
    if not download:
        rec.images = [ImageRef(u, source=s, **(ex.image_hints.get(u) or {})).as_dict() for u, s in ex.image_urls]
        return
    for папка in ("source", "processed"):
        for стар in (rec.folder / папка).glob("*") if (rec.folder / папка).is_dir() else ():
            if стар.is_file():
                стар.unlink()
    refs = download_images(ex.image_urls, rec.folder / "source", hints=ex.image_hints)
    for ref in refs:
        ref.processed = cut_out(ref, rec.folder / "processed")
    rec.images = [r.as_dict() for r in refs]
    if not refs:
        rec.warnings.append("не е свалена нито една снимка")


def refresh(product_id_: str, use_cache: bool = False, allow_browser: bool = True) -> ProductRecord:
    """Страницата се чете наново за вече внесен продукт: снимките (всички, в
    най-големия размер, с изгледа според магазина), таблицата със спецификации,
    вариантите и описанието. Името, видът, размерите, цената, моделът и
    поправките на човека не се пипат — за тях е `edit`."""
    rec = ProductRecord.load(product_id_)
    ex = analyze_url(rec.source_url, use_cache=use_cache, allow_browser=allow_browser)
    if not ex.ok:
        raise ValueError("страницата не се чете: " + "; ".join(ex.warnings))
    преди = len(rec.images)
    if ex.image_urls:
        _снимки(rec, ex)
    rec.specs, rec.features, rec.variants = ex.specs, ex.features, ex.variants
    if ex.description and not rec.description:
        rec.description = ex.description
    rec.view_analysis = {}              # изгледите се решават наново по новите снимки
    rec.updated_at = rec.page_read_at = now()
    rec.history.append(Event(status=rec.status, at=rec.updated_at,
                             note=f"страницата е прочетена наново: {len(rec.images)} снимки (бяха {преди}), "
                                  f"{len(rec.specs)} реда спецификации"))
    rec.save()
    return rec


def edit(product_id_: str, fields: dict) -> ProductRecord:
    """Поправка от човека. Ръчно въведените размери са потвърдени — човекът
    ги е видял; всяка промяна се пише в историята."""
    rec = ProductRecord.load(product_id_)
    промени = []
    for key, value in fields.items():
        if key not in EDITABLE or value in (None, ""):
            continue
        if key in ("width_mm", "depth_mm", "height_mm"):
            value = float(value)
            if not 10 <= value <= 6000:
                raise ValueError(f"{key}: {value} мм не е размер на мебел")
            setattr(rec.dimensions, key, value)
            промени.append(f"{key}={value:.0f}")
        elif key == "price":
            rec.price, rec.price_source = float(value), "user"
            промени.append(f"цена={value}")
        elif key == "category":
            from core.catalogue import all_categories

            if value not in all_categories():
                raise ValueError(f"непознат вид: {value} — нов вид се създава при одобрението")
            rec.category, rec.category_source, rec.category_confidence = value, "user", 1.0
            промени.append(f"вид={value}")
        elif key == "material":
            from core.ingest.materials import normalize_material

            rec.materials = normalize_material(str(value), "user") or [
                {"material_type": "", "material_name": str(value), "finish": "", "source": "user"}]
            промени.append(f"материал={value}")
        elif key == "color":
            from core.ingest.materials import extract_colour

            rec.color = extract_colour("", str(value)) | {"source": "user"}
            промени.append(f"цвят={value}")
        else:
            setattr(rec, key, value)
            промени.append(f"{key}={value}")
    if any(k in fields for k in ("width_mm", "depth_mm", "height_mm")):
        d = rec.dimensions
        d.missing = [a for a, v in (("width", d.width_mm), ("depth", d.depth_mm), ("height", d.height_mm)) if not v]
        d.source, d.confidence = "user", 1.0 if not d.missing else 0.0
        d.verified = not d.missing
    if rec.status in ("FAILED", "REJECTED") and rec.name:
        rec.error = ""
    # само цената не пипа модела — проверката му остава в сила
    остава = rec.status == "VALIDATED" and set(fields) <= {"price", "currency"}
    rec.mark(rec.status if остава else "EXTRACTED", "поправено от човек: " + ", ".join(промени))
    rec.save()
    return rec


def confirm_dimensions(product_id_: str) -> ProductRecord:
    rec = ProductRecord.load(product_id_)
    if rec.dimensions.size is None:
        raise ValueError("липсват размери — въведи ги")
    rec.dimensions.verified = True
    rec.dimensions.source = (rec.dimensions.source + "+user").lstrip("+")
    rec.mark(rec.status, f"размерите потвърдени от човек: {rec.dimensions.size}")
    rec.save()
    return rec


METHODS = {"assembly": "по изгледите или сглобка — по-доброто (без вид)", "assembly_only": "само сглобка от части",
           "silhouette": "само по изрязаните изгледи на снимките", "case": "корпус по описание",
           "wardrobe_photo": "гардероб, премерен по снимката", "procedural": "по вида, без снимки"}


def _възстановяване(method: str):
    from core.reconstruct.assembly import AssemblyReconstructor
    from core.reconstruct.case import CaseReconstructor
    from core.reconstruct.reconstructor import WardrobeReconstructor

    if method == "assembly_only":
        return AssemblyReconstructor(only="assembly")
    if method == "silhouette":
        return AssemblyReconstructor(only="hull")
    return {"assembly": AssemblyReconstructor, "case": CaseReconstructor,
            "wardrobe_photo": WardrobeReconstructor}[method]()


def _има_галерия(url: str) -> bool:
    """Магазинът изброява ли сам кадрите на продукта с вида им (core.ingest.gallery)."""
    from core.ingest.extract import GenericExtractor, extractor_for

    return type(extractor_for(url)).gallery is not GenericExtractor.gallery


def generate(product_id_: str, **options) -> ProductRecord:
    """Модел по снимките и размерите → GLB → изгледи → проверки.

    Видът не решава формата. По подразбиране предметът се описва като
    сглобка от части (`core.reconstruct.assembly`) — каквото е на снимката.
    Човекът може да избере и друг начин (`method`): корпус по описание,
    гардероб, премерен по снимката, или по вида (само без снимки има смисъл).
    Без снимки и с известен вид — представяне по вида, както досега."""
    from core.ingest.normalize import measure_glb
    from core.ingest.providers import PROVIDERS, choose
    from core.ingest.validate import final_confidence, validate

    rec = ProductRecord.load(product_id_)
    if rec.dimensions.size is None:
        raise ValueError("без трите размера не се генерира — въведи ги")
    if not rec.page_read_at and rec.source_url and _има_галерия(rec.source_url) \
            and options.get("method") != "procedural" and not options.get("provider"):
        # запис отпреди галерията и спецификациите: страницата се чете наново веднъж —
        # снимките в най-големия размер и с обявения изглед дават много по-точен модел
        try:
            rec = refresh(rec.id, use_cache=True)
        except Exception as error:              # магазинът не отговаря — строи се с каквото има
            rec.page_read_at = now()
            rec.warnings.append(f"страницата не се прочете наново ({str(error)[:80]}) — моделът е по старите снимки")
            rec.save()
    if "overrides" in options:
        rec.overrides = {k: v for k, v in (options.get("overrides") or {}).items() if v not in (None, "")}
    if rec.overrides and "method" not in rec.overrides:     # поправки отпреди начините — за строения модел
        по_строителя = {"assembly": "assembly", "silhouette": "assembly", "case_spec": "case",
                        "wardrobe_photo": "wardrobe_photo"}
        rec.overrides["method"] = (по_строителя.get(rec.model.builder if rec.model else "")
                                   or ("case" if "spec" in rec.overrides else "wardrobe_photo"))
    method = options.get("method") or rec.overrides.get("method") or ""
    if method and method not in METHODS:
        raise ValueError(f"непознат начин „{method}“ — {', '.join(METHODS)}")
    if method and method != rec.overrides.get("method"):
        rec.overrides = {"method": method}        # поправките на другия начин не важат
    снимки = any(i.get("path") for i in rec.images)
    if not method:
        method = "assembly" if снимки or not rec.category else "procedural"
    rec.mark("GENERATING", METHODS[method])
    rec.error = ""                  # грешката от предишен опит не важи за този
    rec.save()
    try:
        if method != "procedural" and not options.get("provider"):
            възстановяване = _възстановяване(method)
            try:
                rec = _reconstruct(rec, възстановяване)
            except ValueError as why:              # напр. няма изглед отпред за гардероба
                if method == "assembly":
                    raise
                rec.warnings.append(f"{METHODS[method]} не става ({why}) — сглобка по описание")
                rec = _reconstruct(rec, _възстановяване("assembly"))
            # Без описание от Gemini и без изгледи за ваене сглобката е една кутия с
            # габарита. Ако видът е известен и има строител за него, по-вярно е
            # представянето по вида: същите размери и цвят, но с форма на диван, а не кутия.
            if not (method in ("assembly", "silhouette") and _само_габарит(rec) and rec.category
                    and choose(rec, rec.images)[0] is not None):
                return rec
            rec.warnings.append("описание на формата няма (Gemini не е на разположение) и изгледите не стигат "
                                "за ваене — моделът е по вида, с размерите и цвета от страницата")
            rec.mark("GENERATING", METHODS["procedural"])
        if not rec.category:
            raise ValueError("без снимки моделът се строи по вида — избери вида или добави снимки")
        if options.get("provider"):
            provider = next(p for p in PROVIDERS if p.name == options["provider"])
            why = "избран на ръка"
        else:
            provider, why = choose(rec, rec.images)
        if provider is None:
            raise RuntimeError(why)
        model_dir = rec.folder / "model"
        if model_dir.exists():
            shutil.rmtree(model_dir)
        result = provider.generate(rec.images, rec, model_dir,
                                   **{k: v for k, v in options.items() if k in ("builder", "parts")})
        # истинските размери са източникът на истина: габаритът се мери и,
        # ако се разминава, моделът се мащабира по оси и се мери пак
        from core.ingest.normalize import accuracy, rescale_glb

        m = measure_glb(result.glb)
        generated, scale = m["size_mm"], [1.0, 1.0, 1.0]
        if accuracy(rec.dimensions.size, m["size_mm"]) < 0.998 or abs(m["floor_mm"]) > 0.5 \
                or max(abs(v) for v in m["centre_xz_mm"]) > 0.5:
            fix = rescale_glb(result.glb, rec.dimensions.size)
            if result.lod1 and result.lod1.exists():
                rescale_glb(result.lod1, rec.dimensions.size)
            scale = fix["scale"]
            result.notes.append("габаритът е поправен: " + " × ".join(f"{k:.3f}" for k in scale))
            m = measure_glb(result.glb)
        rec.model = ModelInfo(path=str(result.glb), lod1=str(result.lod1 or ""), provider=result.provider,
                              method=result.method, kind=result.kind, builder=result.builder,
                              parts=result.parts, generated_mm=generated, final_mm=m["size_mm"],
                              scale_correction=scale, faces=m["faces"], notes=[why] + result.notes)
        rec.mark("GENERATED", f"{result.provider} / {result.method}")
        rec.validation = validate(result.glb, rec.dimensions.size, rec.images, rec.folder / "previews")
        rec.model.model_confidence = final_confidence(result.model_confidence, rec.validation)
        rec.mark("VALIDATED", f"увереност {rec.model.model_confidence}")
    except Exception as error:          # последната защита: съобщение, не срив
        rec.error = f"{type(error).__name__}: {error}"
        rec.mark("FAILED", rec.error)
    rec.save()
    return rec


def _само_габарит(rec: ProductRecord) -> bool:
    """Сглобката е само кутия с габарита (`core.reconstruct.assembly.default_spec`)."""
    m = rec.model
    return bool(m and m.builder == "assembly"
                and str((m.params or {}).get("summary", "")).startswith("само габаритът"))


def _json_ready(obj):
    """Числата на numpy (bool_, float64) → обикновени — иначе JSON отказва."""
    import numpy as np

    if isinstance(obj, dict):
        return {k: _json_ready(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_ready(v) for v in obj]
    if isinstance(obj, np.generic):
        return obj.item()
    return obj


def _reconstruct(rec: ProductRecord, възстановяване) -> ProductRecord:
    """Конкретният продукт по снимките: анализ → параметри → Blender →
    сравнение с еталона → увереност по части."""
    from core.ingest.normalize import measure_glb
    from core.ingest.record import Validation
    from core.ingest.validate import render_previews

    model_dir = rec.folder / "model"
    if model_dir.exists():
        shutil.rmtree(model_dir)
    r = възстановяване.reconstruct(rec, model_dir, rec.overrides)
    m = measure_glb(r.glb)
    отпред = sum(1 for v in r.views if v["kind"] == "front")
    rec.model = ModelInfo(
        path=str(r.glb), lod1=str(r.lod1 or ""), provider="photo_reconstruction",
        method=({"case_spec": "described_parametric", "assembly": "described_assembly",
                 "silhouette": "silhouette_hull"}.get(възстановяване.builder)
                or ("multi_view_parametric" if отпред > 1 else "single_view_parametric")),
        kind="reconstruction", builder=възстановяване.builder,
        parts=len(r.params.get("parts") or []) or int(r.params.get("doors", 0)),
        model_confidence=r.confidences["overall"], generated_mm=m["size_mm"], final_mm=m["size_mm"],
        scale_correction=[1.0, 1.0, 1.0], faces=m["faces"], params=r.params, evidence=r.evidence,
        views=r.views, iterations=r.iterations,
        notes=(["без вид: сглобка от части и обвивка по силуетите, сравнени със снимките по изгледите"]
               if възстановяване.kind == "assembly" else
               ["описан по снимките и текста, построен по описанието; сравнен със снимката"]
               if възстановяване.kind == "case" else
               [f"възстановен по {отпред} изглед(а) отпред от {len(r.views)} снимки; строен по мерките, "
                f"без разпъване"]) + r.notes)
    rec.mark("GENERATED", f"по снимките, {r.iterations} строеж(а)")
    previews = render_previews(r.glb, rec.folder / "previews")
    for extra in ("compare_front", "compare_side", "compare_34", "compare_back"):
        if (rec.folder / "previews" / f"{extra}.png").exists():
            previews[extra] = str(rec.folder / "previews" / f"{extra}.png")
    from core.ingest.normalize import accuracy, geometry_warnings

    rec.validation = Validation(
        dimension_accuracy=accuracy(rec.dimensions.size, m["size_mm"]),
        geometry_warnings=geometry_warnings(m, rec.dimensions.size), previews=previews,
        checks=[_json_ready({"what": c.what, "reference": c.reference, "generated": c.generated,
                             "ok": bool(c.ok), "note": c.note}) for c in r.checks],
        confidences=_json_ready(r.confidences), review_required=bool(r.review_required))
    rec.mark("VALIDATED", f"увереност {r.confidences['overall']}"
                          + (" — нужен преглед" if r.review_required else ""))
    rec.save()
    return rec


def _size_from(source: str) -> str:
    """Откъде са размерите за каталога. „+user“ е потвърждение на прочетеното — то си
    остава от страницата; „ръчно“ е само когато човекът е въвел числата."""
    основа = (source or "").split("+")[0]
    if основа == "user":
        return "ръчно"
    if основа == "product_name":
        return "име"
    if основа.startswith("estimate"):
        return "оценка"
    return "страница"


def catalogue_row(rec: ProductRecord, styles: list[str], catalogue_path: Path | None = None) -> dict:
    """Редът за каталога — в същия вид като редовете от `tools.add_product`."""
    from core.catalogue import CATALOGUE_PATH, load
    from tools.add_product import кратко

    ид = f"{rec.category}-{кратко(rec.name)}"
    съществуващи = {i.id for i in load(catalogue_path or CATALOGUE_PATH).items}
    n = 2
    base = ид
    while ид in съществуващи:
        ид, n = f"{base}-{n}", n + 1
    primary = next((i for i in rec.images if i.get("view") == "primary"), rec.images[0] if rec.images else {})
    бележки = [f"внесен от адрес ({rec.model.method}, увереност {rec.model.model_confidence})"]
    if rec.color.get("name") and rec.color.get("source") != "product_name":
        бележки.insert(0, f"цвят „{rec.color['name']}“ от описанието")
    return {
        "id": ид, "name": rec.name, "category": rec.category, "model": f"photo:{ид}",
        "natural_mm": list(rec.model.final_mm), "size_mm": list(rec.dimensions.size),
        "size_from": _size_from(rec.dimensions.source), "fit": "stretch", "styles": styles,
        "product": {"shop": rec.store, "url": rec.source_url, "price": rec.price,
                    "currency": rec.currency if rec.currency in ("BGN", "EUR") else "EUR",
                    "checked_on": date.today().isoformat(), "match": "exact",
                    "image": primary.get("image_url"), "name": rec.name},
        "note": "; ".join(бележки),
    }


def choose_category(rec: ProductRecord, category: str | None, new_name: str | None = None) -> tuple[str, bool]:
    """Видът при одобрението — от човека: съществуващ, или нов (с име).
    Без избор остава предложеният, ако е познат. Връща (вид, нов ли е)."""
    from core.catalogue import add_category, all_categories

    вид = (category or "").strip().lower() or (rec.category or "")
    if not вид:
        raise ValueError("избери вида — или създай нов")
    if вид in all_categories():
        return вид, False
    if not (new_name or "").strip():
        raise ValueError(f"вид „{вид}“ го няма — дай му име, за да се създаде")
    add_category(вид, new_name.strip())
    return вид, True


def approve(product_id_: str, styles: list[str], accept_low_confidence: bool = False,
            catalogue_path: Path | None = None, models_dir: Path | None = None,
            category: str | None = None, category_name: str | None = None) -> ProductRecord:
    """Човекът одобрява: избира вида (или създава нов), редът влиза в
    каталога, моделът — при другите. Видът не е пипал модела — той е за
    подреждането в стаята; нов вид няма рецепта и не се слага сам."""
    from core.catalogue import CATALOGUE_PATH, SOURCES, append_item

    rec = ProductRecord.load(product_id_)
    if rec.status != "VALIDATED":
        raise ValueError(f"само проверен модел се одобрява (сега: {rec.status})")
    if not rec.dimensions_verified:
        raise ValueError("размерите не са потвърдени — потвърди или въведи ги")
    if rec.price is None:
        raise ValueError("без цена редът не влиза в каталога")
    if not styles or not set(styles) <= set(STYLES):
        raise ValueError("избери поне един стил")
    if rec.validation and rec.validation.review_required and not accept_low_confidence:
        неуспешни = [c["what"] for c in rec.validation.checks if not c["ok"]]
        raise ValueError("нужен преглед" + (f" — не минават: {', '.join(неуспешни)}" if неуспешни else "")
                         + "; одобри изрично, ако моделът все пак е верен")
    if rec.model.model_confidence < LOW_CONFIDENCE and not accept_low_confidence:
        raise ValueError(f"увереността в модела е {rec.model.model_confidence} — "
                         f"одобри изрично въпреки ниската увереност")
    from core.catalogue import load

    if rec.replaces:                            # нов модел на предмет, който вече е в каталога
        return _смени_модела(rec, styles, catalogue_path or CATALOGUE_PATH, models_dir or SOURCES["photo"],
                             category, category_name)
    вече = next((i.id for i in load(catalogue_path or CATALOGUE_PATH).items
                 if i.product and i.product.url.split("?")[0].rstrip("/") == rec.source_url.split("?")[0].rstrip("/")),
                None)
    if вече:
        raise ValueError(f"този продукт вече е в каталога като „{вече}“")
    вид, нов = choose_category(rec, category, category_name)
    if вид != rec.category:
        rec.warnings.append(f"видът е избран при одобрението: {rec.category or '—'} → {вид}")
    rec.category, rec.category_source, rec.category_confidence = вид, "user", 1.0
    row = catalogue_row(rec, styles, catalogue_path)
    folder = models_dir or SOURCES["photo"]
    src = Path(rec.model.path)
    shutil.copy2(src, folder / f"{row['id']}.glb")
    if rec.model.lod1 and Path(rec.model.lod1).exists():
        shutil.copy2(rec.model.lod1, folder / f"{row['id']}.lod1.glb")
    (folder / f"{row['id']}.json").write_text(json.dumps({
        "item_id": row["id"], "category": rec.category, "builder": rec.model.builder,
        "product_url": rec.source_url, "size_mm": list(rec.dimensions.size), "size_from": row["size_from"],
        "parts": rec.model.parts, "faces": rec.model.faces, "built_on": date.today().isoformat(),
        # строителите слагат лицето по −Z (напред в three.js), както при всички модели
        "faces_minus_z": True,
        "verdict": "годен", "provider": rec.model.provider, "method": rec.model.method,
        "model_confidence": rec.model.model_confidence,
        "why": f"внесен от {rec.store}: {rec.model.method}, одобрен от човек",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        append_item(row, catalogue_path or CATALOGUE_PATH)
    except Exception:
        for suffix in (".glb", ".lod1.glb", ".json"):
            (folder / f"{row['id']}{suffix}").unlink(missing_ok=True)
        raise
    rec.catalogue_id, rec.styles = row["id"], list(styles)
    rec.mark("APPROVED", f"в каталога като {row['id']}"
                         + (f" (нов вид „{вид}“ — без рецепта за стаята, не се слага сам)" if нов else "")
                         + (" (въпреки ниската увереност)" if rec.model.model_confidence < LOW_CONFIDENCE else ""))
    rec.save()
    return rec


def _смени_модела(rec: ProductRecord, styles: list[str], catalogue_path: Path, folder: Path,
                  category: str | None, category_name: str | None) -> ProductRecord:
    """Одобрение на запис, пуснат от каталога в Dometria Studio („Нов 3D
    модел“): редът остава същият (id, продукт, цена), сменят се моделът и
    размерите му. Старите файлове отиват при прибраните — не се губят."""
    from core.catalogue import load, patch_item
    from core.studio_catalogue import прибери

    ид = rec.replaces
    стар = next((i for i in load(catalogue_path).items if i.id == ид), None)
    if стар is None:
        raise ValueError(f"ред „{ид}“ вече го няма в каталога — внеси продукта като нов")
    вид, _ = choose_category(rec, category or стар.category, category_name)
    rec.category, rec.category_source, rec.category_confidence = вид, "user", 1.0
    size_from = _size_from(rec.dimensions.source)
    прибери(ид, folder, причина="сменен модел")
    shutil.copy2(Path(rec.model.path), folder / f"{ид}.glb")
    if rec.model.lod1 and Path(rec.model.lod1).exists():
        shutil.copy2(rec.model.lod1, folder / f"{ид}.lod1.glb")
    (folder / f"{ид}.json").write_text(json.dumps({
        "item_id": ид, "category": rec.category, "builder": rec.model.builder,
        "product_url": rec.source_url, "size_mm": list(rec.dimensions.size), "size_from": size_from,
        "parts": rec.model.parts, "faces": rec.model.faces, "built_on": date.today().isoformat(),
        "faces_minus_z": True,
        "verdict": "годен", "provider": rec.model.provider, "method": rec.model.method,
        "model_confidence": rec.model.model_confidence,
        "why": f"нов модел от Dometria Studio: {rec.model.method}, одобрен от човек",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    patch_item(ид, {"model": f"photo:{ид}", "category": вид, "styles": list(styles),
                    "natural_mm": list(rec.model.final_mm), "size_mm": list(rec.dimensions.size),
                    "size_from": size_from, "fit": "stretch",
                    "note": f"нов модел от Dometria Studio ({rec.model.method}, увереност {rec.model.model_confidence})"},
               remove=("model_yaw_deg",), path=catalogue_path)
    rec.catalogue_id, rec.styles = ид, list(styles)
    rec.mark("APPROVED", f"новият модел смени стария на {ид}"
                         + (" (въпреки ниската увереност)" if rec.model.model_confidence < LOW_CONFIDENCE else ""))
    rec.save()
    return rec


def reject(product_id_: str, why: str = "") -> ProductRecord:
    rec = ProductRecord.load(product_id_)
    rec.mark("REJECTED", why or "отказан от човек")
    rec.save()
    return rec
