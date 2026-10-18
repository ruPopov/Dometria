"""Кой прави 3D модела — независимо от конкретен доставчик.

``ThreeDProvider`` е общият договор: ``available()`` (може ли изобщо),
``suitable(record, images)`` (става ли за този продукт) и
``generate(images, record, out_dir)`` → `GenerationResult`.

**BlenderProceduralProvider** строи модела от истинските размери, вида и
материала със строителите в `blender/furniture.py` — същите, от които са
всички модели в каталога. Геометрията е чиста и предвидима, но е
**представяне по вид**, не копие на продукта: силуетът, пропорциите,
краката, чекмеджетата, вратите и стъклото са там, декоративните детайли
на конкретния модел — не.

**ImageTo3DProvider** е договорът за реконструкция от снимки (много
изгледа или един) през собствена услуга (`ARCHISTUDIO_IMAGE3D_URL`).
TripoSR беше опитан и махнат на 25.09.2026 (4 от 23 годни модела).

**Tripo от няколко изгледа** не е тук: той прави **кандидат за сравнение**
до основния модел, само когато човек го пусне в Dometria Studio, и харчи
кредити (`core/ingest/tripo.py`, `core/ingest/candidates.py`). Изборът по
подразбиране не го ползва.

Изборът (`choose`):

    прост геометричен вид и има строител → Blender
    иначе, няколко снимки на равен фон и настроен доставчик → много изгледа
    иначе, една снимка и настроен доставчик → един изглед (ниска увереност)
    иначе — не се генерира, казва се защо
"""
from __future__ import annotations

import json
import os
import shutil
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

# видовете, които се описват геометрично — по тях Blender дава по-чист
# модел от всяка реконструкция
PROCEDURAL = {"sofa", "armchair", "chair", "bar_stool", "ottoman", "dining_table", "coffee_table", "side_table",
              "desk", "bed", "nightstand", "cabinet", "wardrobe", "tv_stand", "shoe_rack", "vanity",
              "bath_cabinet", "bathtub", "sink", "mirror", "toilet", "shower_screen", "shower_set",
              "towel_rail", "ceiling_lamp", "floor_lamp", "sconce", "basin_faucet", "coat_rack",
              "kitchen_run", "rug", "curtain", "blind", "downlight"}


@dataclass
class GenerationResult:
    glb: Path
    lod1: Path | None
    provider: str
    method: str                      # procedural | multi_view | single_image
    kind: str                        # procedural_representation | reconstruction
    model_confidence: float
    builder: str = ""
    parts: int = 0
    generated_mm: list[float] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class ThreeDProvider(ABC):
    name = "provider"

    @abstractmethod
    def available(self) -> tuple[bool, str]: ...

    @abstractmethod
    def suitable(self, record, images: list[dict]) -> tuple[bool, str]: ...

    @abstractmethod
    def generate(self, images: list[dict], record, out_dir: Path, **options) -> GenerationResult: ...


def catalogue_item(record, item_id: str | None = None):
    """Записът като ред от каталога — за строителите (същата схема)."""
    from core.catalogue import Item

    size = list(record.dimensions.size or (0, 0, 0))
    return Item.model_validate({
        "id": item_id or record.id.replace("_", "-"),
        "name": record.name, "category": record.category,
        "model": f"photo:{item_id or record.id.replace('_', '-')}",
        "natural_mm": size, "size_mm": size, "size_from": "страница", "fit": "stretch",
        "styles": record.styles or ["modern", "nordic", "classic"],
        "note": (f"цвят „{record.color.get('name')}“ от описанието" if record.color.get("name")
                 and record.color.get("source") != "product_name" else ""),
        "product": {"shop": record.store or "магазин", "url": record.source_url,
                    "price": record.price, "currency": record.currency if record.currency in ("BGN", "EUR") else "EUR",
                    "match": "exact", "name": record.name},
    })


class BlenderProceduralProvider(ThreeDProvider):
    name = "blender_procedural"

    def available(self) -> tuple[bool, str]:
        from tools.make_furniture import BLENDER

        return (BLENDER.exists(), "" if BLENDER.exists() else f"няма Blender в {BLENDER}")

    def suitable(self, record, images) -> tuple[bool, str]:
        from tools.make_furniture import строител_за

        if record.category not in PROCEDURAL:
            return False, f"видът „{record.category}“ не се описва геометрично"
        if record.dimensions.size is None:
            return False, "без трите размера не се строи"
        if строител_за(catalogue_item(record)) is None:
            return False, f"няма строител за „{record.category}“"
        return True, "прост геометричен вид — строи се по размерите"

    def generate(self, images, record, out_dir: Path, **options) -> GenerationResult:
        from tools.make_furniture import СТРОИТЕЛИ, параметри, построй

        item = catalogue_item(record, "product")
        p = параметри(item)
        builder = options.get("builder") or p["builder"]
        parts = int(options.get("parts", p["parts"] if builder == p["builder"] else СТРОИТЕЛИ.get(
            record.category, (builder, 0))[1]))
        glb = построй(item, record.dimensions.size, builder, parts, p["цвят"], p["детайл"], p["legs"],
                      p["видове"], p["вариант"], папка=out_dir)
        lod1 = glb.with_suffix(".lod1.glb")
        бележки = [f"строител „{builder}“ ({parts} части), материали {p['видове'][0]}/{p['видове'][1]}"]
        if p["откъде_цвят"]:
            бележки.append(f"цвят „{p['откъде_цвят']}“ от името")
        else:
            бележки.append("цветът не е обявен в името — строителят е с цвета по вида")
        # увереност: представяне по вид, не копие; по-висока, ако строителят
        # е избран по модела на продукта (като SIMON → конзола)
        from tools.make_furniture import ПО_МОДЕЛ

        по_модел = any(k in record.name.lower() for k in ПО_МОДЕЛ)
        return GenerationResult(glb, lod1 if lod1.exists() else None, self.name, "procedural",
                                "procedural_representation", 0.8 if по_модел else 0.7, builder, parts,
                                list(record.dimensions.size), бележки)


class ImageTo3DProvider(ThreeDProvider):
    """Реконструкция от снимки през външна услуга (много изгледа или един)."""

    name = "image_to_3d"
    ENV = "ARCHISTUDIO_IMAGE3D_URL"

    def available(self) -> tuple[bool, str]:
        if os.environ.get(self.ENV):
            return True, ""
        return False, (f"не е настроен доставчик на снимка→3D ({self.ENV}); "
                       "TripoSR е махнат на 25.09.2026 — 4 от 23 годни модела")

    def suitable(self, record, images) -> tuple[bool, str]:
        годни = [i for i in images if i.get("type") == "product"]
        if not годни:
            return False, "няма снимка на равен фон"
        return True, f"{len(годни)} снимки на равен фон"

    def generate(self, images, record, out_dir: Path, **options) -> GenerationResult:
        from core.ingest.normalize import normalize_external

        годни = [i for i in images if i.get("type") == "product"]
        method = "multi_view" if len(годни) >= 2 else "single_image"
        out_dir.mkdir(parents=True, exist_ok=True)
        raw = out_dir / "raw.glb"
        body = json.dumps({"images": [i.get("processed") or i["path"] for i in годни],
                           "category": record.category, "size_mm": list(record.dimensions.size)}).encode()
        req = urllib.request.Request(os.environ[self.ENV], data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r, raw.open("wb") as f:
            shutil.copyfileobj(r, f)
        glb = out_dir / "product.glb"
        report = normalize_external(raw, glb, record.dimensions.size, record.category or "")
        # една снимка не вижда гърба и страните — моделът е временен
        увереност = 0.6 if method == "multi_view" else 0.35
        return GenerationResult(glb, Path(report["lod1"]) if report.get("lod1") else None, self.name, method,
                                "reconstruction", увереност, "", 0, report["generated_mm"],
                                report.get("notes", []))


PROVIDERS: list[ThreeDProvider] = [BlenderProceduralProvider(), ImageTo3DProvider()]


def choose(record, images: list[dict]) -> tuple[ThreeDProvider | None, str]:
    """Хибридният избор — с обяснение."""
    blender, image = PROVIDERS
    ok, why = blender.suitable(record, images)
    if ok and blender.available()[0]:
        return blender, why
    причини = [why]
    has, why_not = image.available()
    if not has:
        причини.append(why_not)
        return None, "; ".join(причини)
    ok2, why2 = image.suitable(record, images)
    if ok2:
        return image, why2
    причини.append(why2)
    return None, "; ".join(причини)
