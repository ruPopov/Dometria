"""Прави 3D модел от снимките на истински продукт — с проверки на всяка стъпка.

Какво е различно от първия опит:

1. **Всички** снимки от страницата, не само първата. Първата е на три
   четвърти, защото така продуктът изглежда добре в списъка.
2. Възстановява се **най-фронталният** кадър. Тогава лицето на модела
   съвпада с оста на обектива и не остава произволен ъгъл за гадаене.
3. Мрежата се **изправя по хоризонтала** — наклоненият плот беше това,
   което се виждаше като „крив" предмет.
4. Готовият модел се сравнява със силуета от самата снимка и с обявените
   от магазина размери. Не мине ли проверката, **не влиза в каталога**.
5. Всички мерки се записват до модела, за да се вижда защо е приет.

Пуска се на GPU: `python -m tools.make_model --only armchair-modern`.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
VENDOR = ROOT / "vendor" / "triposr"
MODELS = ROOT / "assets" / "photo"

from core.catalogue import load, patch_item                      # noqa: E402
from core.mesh_fix import (back_side, biggest_part, extents_mm,   # noqa: E402
                           face_outward, level, simplify, smooth, stand_up,
                           tilt_deg, top_pieces, turn_to_front)
from core.photo_shape import (SAME_PRODUCT, cut_out, measure,     # noqa: E402
                              same_product)
from tools.product_photos import photos_of                        # noqa: E402

MIN_FRONTALITY = 0.80      # под това кадърът не е фронтален
MIN_SILHOUETTE = 0.80      # съвпадение между модела и силуета от снимката
MAX_TILT_DEG = 3.0         # остатъчен наклон след изправянето
MAX_SHAPE_ERROR = 0.30     # отклонение от обявените от магазина размери

# Колко дълбок има право да е плосък предмет спрямо широчината си.
# От една снимка дебелината не се вижда и възстановяването я надува до
# куб: картина 60×90 см излезе дълбока колкото е широка и застана в
# стаята като сандък. Истинската рамка е около 3 см, тоест 0.03.
FLAT_LIMIT = {
    "wall_art": 0.2,
    "mirror": 0.2,
    "rug": 0.12,
    "tv": 0.3,
    "curtain": 0.2,
}


@dataclass
class Report:
    """Мерките за един модел — записват се до него."""

    item_id: str
    product_url: str
    photos_found: int
    photo_used: str
    frontality: float
    likeness: float
    photos_skipped: int
    tilt_before: float
    tilt_fixed: float
    tilt_after: float
    silhouette: float
    category: str
    depth_ratio: float
    top_pieces: int
    turned_around: bool
    faces: int
    extents_mm: list[float]
    stated_mm: list[float] | None
    shape_error: float | None
    verdict: str
    why: str


def silhouette_of(mesh, azimuth: float, size: int = 256) -> np.ndarray:
    """Маска на модела, гледан от даден азимут."""
    from tools.render_views import BACKGROUND, render

    image = np.asarray(render(mesh, azimuth, size=size).convert("L")).astype(int)
    return np.abs(image - BACKGROUND) > 6


def fit_mask(mask: np.ndarray, size: int = 256) -> np.ndarray:
    """Изрязва силуета по габарита му и го свежда до един размер.

    Така се сравнява формата, а не кадрирането.
    """
    from PIL import Image

    rows = np.where(mask.any(axis=1))[0]
    columns = np.where(mask.any(axis=0))[0]
    if not len(rows) or not len(columns):
        return np.zeros((size, size), bool)
    cut = mask[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]
    scaled = Image.fromarray(cut.astype(np.uint8) * 255).resize((size, size))
    return np.asarray(scaled) > 127


def overlap(one: np.ndarray, other: np.ndarray) -> float:
    union = (one | other).sum()
    return round(float((one & other).sum() / union), 4) if union else 0.0


def as_array(photo) -> np.ndarray:
    from PIL import Image

    with Image.open(io.BytesIO(photo.data)) as opened:
        return np.asarray(opened.convert("RGB"))


def pick_photo(photos):
    """Най-фронталният кадър, но само сред кадрите на **същия** продукт.

    Опорният кадър е първият: `candidates()` слага начело ``og:image``,
    който магазинът сам обявява за продукта на тази страница. Всеки друг
    кадър трябва да му прилича по цвят, иначе е чужда вещ — „подобен
    артикул" или, когато адресът води към списък, съвсем друг продукт.
    """
    anchor = as_array(photos[0])
    best, skipped = None, 0
    for index, photo in enumerate(photos):
        array = as_array(photo)
        likeness = 1.0 if index == 0 else same_product(anchor, array)
        if likeness < SAME_PRODUCT:
            skipped += 1
            continue
        metrics = measure(array)
        if best is None or metrics.frontality > best[1].frontality:
            best = (photo, metrics, array, likeness)
    if best is None:
        metrics = measure(anchor)
        best = (photos[0], metrics, anchor, 1.0)
    return (*best, skipped)


def build(model, device: str, array: np.ndarray, resolution: int):
    """Възстановяване от един кадър."""
    sys.path.insert(0, str(VENDOR))
    import torch
    from PIL import Image as PilImage

    from tsr.utils import remove_background, resize_foreground

    prepared = PilImage.fromarray(array).convert("RGBA")
    alpha = cut_out(array)
    prepared.putalpha(PilImage.fromarray((alpha * 255).astype(np.uint8)))
    prepared = resize_foreground(prepared, 0.85)

    values = np.asarray(prepared).astype("float32") / 255.0
    flat = values[:, :, :3] * values[:, :, 3:4] + 0.5 * (1 - values[:, :, 3:4])
    ready = PilImage.fromarray((flat * 255.0).astype("uint8"))

    with torch.no_grad():
        codes = model([ready], device=device)
        meshes = model.extract_mesh(codes, True, resolution=resolution)
    return meshes[0]


def load_triposr(device: str):
    sys.path.insert(0, str(VENDOR))
    from tsr.system import TSR

    model = TSR.from_pretrained("stabilityai/TripoSR", config_name="config.yaml",
                                weight_name="model.ckpt")
    model.renderer.set_chunk_size(8192)
    model.to(device)
    return model


def depth_ratio(mesh) -> float:
    """Дълбочина спрямо широчина — колко „дебел" е предметът."""
    size = mesh.bounds[1] - mesh.bounds[0]
    return round(float(size[2] / size[0]), 3) if size[0] else 0.0


def shape_error(mesh, stated: list[float] | None) -> float | None:
    """Отклонение на пропорциите от обявените от магазина размери.

    Мери се по формата, не по мащаба: модела го мащабираме по височината,
    затова се сравняват широчината и дълбочината спрямо нея.
    """
    if not stated or len(stated) < 3 or not stated[2]:
        return None
    got = extents_mm(mesh, stated[2])
    errors = [abs(got[i] - stated[i]) / stated[i] for i in (0, 1) if stated[i]]
    return round(max(errors), 4) if errors else None


def judge(report: Report) -> tuple[str, str]:
    """Годен ли е моделът. Причината се записва дословно."""
    if report.frontality < MIN_FRONTALITY:
        return "отказан", (f"няма фронтален кадър: най-добрият е "
                           f"{report.frontality:.2f} при нужни {MIN_FRONTALITY:.2f}")
    if report.tilt_after > MAX_TILT_DEG:
        return "отказан", f"остава наклонен с {report.tilt_after:.1f}°"
    if report.silhouette < MIN_SILHOUETTE:
        return "отказан", (f"силуетът съвпада само {report.silhouette:.0%} "
                           f"при нужни {MIN_SILHOUETTE:.0%}")
    if report.shape_error is not None and report.shape_error > MAX_SHAPE_ERROR:
        return "отказан", (f"пропорциите се разминават с "
                           f"{report.shape_error:.0%} от обявените")
    if report.top_pieces > 1:
        return "отказан", (f"горният край се е разпаднал на {report.top_pieces} "
                           f"части — облегалката е разцепена")
    limit = FLAT_LIMIT.get(report.category)
    if limit is not None and report.depth_ratio > limit:
        return "отказан", (f"плосък предмет, излязъл дебел: дълбочината е "
                           f"{report.depth_ratio:.2f} от широчината при "
                           f"допустими {limit:.2f}")
    return "годен", (f"фронталност {report.frontality:.2f}, силует "
                     f"{report.silhouette:.0%}, наклон {report.tilt_after:.1f}°")


def one_item(item, model, device: str, resolution: int, views: Path | None,
             write: bool = False) -> Report | None:
    product = item.product
    if product is None or not product.url:
        print(f"  {item.id}: няма продукт с адрес")
        return None

    photos, why = photos_of(product.url, name=item.name)
    if not photos:
        print(f"  {item.id}: {why} — {product.url[:64]}")
        if write:
            restore(item)
        return None
    photo, metrics, array, likeness, skipped = pick_photo(photos)
    print(f"  {item.id}: {len(photos)} кадъра ({why})"
          f"{f', {skipped} на чужд продукт' if skipped else ''}"
          f", избран е с фронталност {metrics.frontality:.2f}")

    mesh = build(model, device, array, resolution)
    mesh = face_outward(stand_up(mesh))
    before = tilt_deg(mesh)
    mesh, fixed = level(mesh)
    mesh = smooth(biggest_part(mesh))
    mesh, was = simplify(mesh)

    mesh, turned = turn_to_front(mesh)
    # изгледът от 180° гледа страната -Z, тоест лицето
    score = overlap(fit_mask(silhouette_of(mesh, 180.0)), fit_mask(cut_out(array)))

    stated = list(item.size_mm) if item.size_mm else None
    report = Report(
        item_id=item.id, product_url=product.url, photos_found=len(photos),
        photo_used=photo.url, frontality=metrics.frontality,
        likeness=likeness, photos_skipped=skipped,
        tilt_before=before, tilt_fixed=fixed, tilt_after=tilt_deg(mesh),
        silhouette=score, category=item.category, depth_ratio=depth_ratio(mesh),
        top_pieces=top_pieces(mesh),
        turned_around=turned, faces=len(mesh.faces),
        extents_mm=list(extents_mm(mesh, stated[2] if stated else 1000.0)),
        stated_mm=stated, shape_error=shape_error(mesh, stated),
        verdict="", why="",
    )
    report.verdict, report.why = judge(report)
    print(f"      {report.verdict}: {report.why}  ({was} → {len(mesh.faces)} стени)")

    MODELS.mkdir(parents=True, exist_ok=True)
    target = MODELS / f"{item.id}.glb"
    mesh.export(target)
    (MODELS / f"{item.id}.json").write_text(
        json.dumps(asdict(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if views:
        from tools.render_views import contact_sheet

        views.mkdir(parents=True, exist_ok=True)
        contact_sheet(mesh, size=260).save(views / f"{item.id}.png")
        (views / f"{item.id}-снимка.jpg").write_bytes(photo.data)
    return report


def accept(item) -> None:
    """Записва модела от снимки, помнейки какво е стояло на реда."""
    changes = {"model": f"photo:{item.id}"}
    if item.source != "photo":
        changes["library_model"] = item.model
    patch_item(item.id, changes)


def restore(item) -> None:
    """Връща библиотечния модел, ако редът сочи към отказано възстановяване.

    Иначе един ред би останал да сочи файл, който вече не е минал
    проверката — точно както стана с „вазата", която се оказа картина.
    """
    if item.source != "photo":
        return
    if not item.library_model:
        print(f"      {item.id}: няма запомнен библиотечен модел — редът остава")
        return
    patch_item(item.id, {"model": item.library_model})
    print(f"      върнат е {item.library_model}")


def main(argv: list[str] | None = None) -> int:
    import torch
    import trimesh  # noqa: F401  — проверка, че средата е цяла

    parser = argparse.ArgumentParser(description="3D модел от снимките на продукт")
    parser.add_argument("--only", nargs="*", default=None, help="кои редове (id)")
    parser.add_argument("--resolution", type=int, default=256)
    parser.add_argument("--views", type=Path, default=None,
                        help="папка за изгледите на готовия модел")
    parser.add_argument("--write", action="store_true",
                        help="записва в каталога само годните модели")
    args = parser.parse_args(argv)

    catalogue = load()
    items = [item for item in catalogue.items
             if item.product is not None and (not args.only or item.id in args.only)]
    if not items:
        print("Няма подходящи редове.")
        return 1

    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Устройство: {device}, разделителност {args.resolution}\n")
    model = load_triposr(device)

    good = 0
    for item in items:
        report = one_item(item, model, device, args.resolution, args.views, args.write)
        if report is None:
            continue
        if report.verdict == "годен":
            good += 1
            if args.write:
                accept(item)
        elif args.write:
            restore(item)

    print(f"\nГодни: {good} от {len(items)}. Моделите и мерките са в {MODELS}.")
    if not args.write:
        print("В каталога не е записано нищо — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
