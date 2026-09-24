"""Строи модел на плосък предмет от снимката и обявените размери.

Възстановяването от снимка не вижда дебелината и надува плоското до куб.
При тези предмети обаче не е нужно да се гадае: магазинът обявява
размерите, а снимката е самото лице. Затова моделът се **построява** и е
точен по построение — 200×140 см си остават 200×140 см.

Размерите идват от реда в каталога или от името на продукта, както го е
написал магазинът. Няма размери — няма модел.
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
MODELS = ROOT / "assets" / "photo"

from core.catalogue import load, patch_item              # noqa: E402
from core.dims import dims_from_name                     # noqa: E402
from core.panel import BOXY, THICKNESS_MM, build, panel_for  # noqa: E402
from core.photo_shape import (SAME_PRODUCT, cut_out,     # noqa: E402
                              measure, same_product)
from tools.make_model import accept, as_array, pick_photo, restore   # noqa: E402
from tools.product_photos import photos_of               # noqa: E402

MIN_COVERAGE = 0.10        # под това на кадъра няма предмет, а обстановка


@dataclass
class PanelReport:
    item_id: str
    category: str
    product_url: str
    photo_used: str
    likeness: float
    coverage: float
    size_mm: list[float]
    size_from: str
    thickness_mm: float
    verdict: str
    why: str


def size_for(item) -> tuple[tuple[float, float] | None, str]:
    """Широчина и височина в милиметри, и откъде са дошли."""
    if item.size_mm:
        width, _, height = item.size_mm
        return (float(width), float(height)), "от реда в каталога"
    parsed = dims_from_name(item.name)
    if parsed and len(parsed) >= 2:
        return (float(parsed[0]), float(parsed[1])), "от името на продукта"
    return None, "няма обявени размери"


def pick_by_aspect(photos, target: float):
    """Кадърът, чийто силует най-прилича на обявения правоъгълник.

    Изборът по фронталност гони симетрия и при хладилника избра кадъра
    **с отворени врати** — те са симетрични, а и целият предмет е в кадъра.
    Но магазинът е казал 550 широк и 1613 висок: силует с такова съотношение
    може да е само затвореният хладилник.

    Така обявените размери работят два пъти — веднъж като размер на модела
    и веднъж като проверка кой кадър показва предмета както се ползва.
    """
    from tools.make_model import as_array

    кадри = [as_array(photo) for photo in photos]
    мерки = [measure(a) for a in кадри]

    # Опората е кадърът, на който предметът е **най-едър**, а не първият.
    # `og:image` при JYSK често е снимка на цяла стая: там предметът заема
    # 7 % от кадъра и спрямо нея истинските продуктови кадри с 72 %
    # покритие излизаха „чужд продукт" и всички отпадаха.
    опора = max(range(len(кадри)), key=lambda i: мерки[i].coverage)
    anchor = кадри[опора]

    best, skipped = None, 0
    for index, photo in enumerate(photos):
        array = кадри[index]
        likeness = 1.0 if index == опора else same_product(anchor, array)
        if likeness < SAME_PRODUCT:
            skipped += 1
            continue
        metrics = мерки[index]
        if metrics.coverage < MIN_COVERAGE or not metrics.aspect:
            continue
        разлика = abs(metrics.aspect - target) / target
        if best is None or разлика < best[0]:
            best = (разлика, photo, metrics, array, likeness)
    if best is None:
        return None
    _, photo, metrics, array, likeness = best
    return photo, metrics, array, likeness, skipped


def depth_for(item) -> float | None:
    """Обявената дълбочина — дебелината на кутиевидните мебели.

    Плоските си имат дебелина по вид; при шкаф тя е същината: „138×32×41"
    значи шкаф, дълбок 32 сантиметра, и точно това се строи.
    """
    if item.size_mm:
        return float(item.size_mm[1])
    parsed = dims_from_name(item.name)
    if parsed and len(parsed) == 3:
        return float(parsed[1])
    return None


def crop_to_object(image: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    rows = np.where(mask.any(axis=1))[0]
    columns = np.where(mask.any(axis=0))[0]
    if not len(rows) or not len(columns):
        return image, mask
    box = (slice(rows[0], rows[-1] + 1), slice(columns[0], columns[-1] + 1))
    return image[box], mask[box]


def one_item(item, write: bool) -> PanelReport | None:
    if item.product is None or not item.product.url:
        return None

    size, source = size_for(item)
    depth = depth_for(item)
    photos, why = photos_of(item.product.url, name=item.name)
    if not photos:
        print(f"  {item.id}: {why}")
        if write:
            restore(item)
        return None

    # при кутиите кадърът се избира по съотношението на обявените размери,
    # а не по фронталност — виж `pick_by_aspect`
    избран = None
    if item.category in BOXY and size:
        избран = pick_by_aspect(photos, size[0] / size[1])
    photo, metrics, array, likeness, skipped = избран or pick_photo(photos)
    mask = cut_out(array)
    report = PanelReport(
        item_id=item.id, category=item.category, product_url=item.product.url,
        photo_used=photo.url, likeness=likeness, coverage=metrics.coverage,
        size_mm=list(size or []), size_from=source,
        thickness_mm=(depth if item.category in BOXY and depth
                      else THICKNESS_MM.get(item.category, 25.0)),
        verdict="", why="",
    )

    if size is None:
        report.verdict, report.why = "отказан", source
    elif item.category in BOXY and not depth:
        report.verdict = "отказан"
        report.why = "кутиевидна мебел без обявена дълбочина"
    elif metrics.coverage < MIN_COVERAGE:
        report.verdict = "отказан"
        report.why = f"предметът заема само {metrics.coverage:.0%} от кадъра"
    else:
        report.verdict = "годен"
        габарит = (f"{size[0]:.0f}×{report.thickness_mm:.0f}×{size[1]:.0f}"
                   if item.category in BOXY else f"{size[0]:.0f}×{size[1]:.0f}")
        report.why = (f"{габарит} мм {source}, "
                      f"кадър с покритие {metrics.coverage:.0%}")

    print(f"  {item.id}: {report.verdict} — {report.why}")
    if report.verdict != "годен":
        if write:
            restore(item)
        return report

    cropped, cropped_mask = crop_to_object(array, mask)
    mesh = build(panel_for(item.category, size[0], size[1], depth),
                 cropped, cropped_mask)

    MODELS.mkdir(parents=True, exist_ok=True)
    mesh.export(MODELS / f"{item.id}.glb")
    (MODELS / f"{item.id}.json").write_text(
        json.dumps(asdict(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if write:
        accept(item)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Модел на плосък предмет от снимка и размери")
    parser.add_argument("--only", nargs="*", default=None)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    catalogue = load()
    строими = set(THICKNESS_MM) | BOXY
    items = [item for item in catalogue.items
             if item.category in строими and (not args.only or item.id in args.only)]
    if not items:
        print("Няма предмети за строене по размери.")
        return 1

    good = 0
    for item in items:
        report = one_item(item, args.write)
        if report is not None and report.verdict == "годен":
            good += 1
    print(f"\nГодни: {good} от {len(items)}.")
    if not args.write:
        print("В каталога не е записано нищо — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
