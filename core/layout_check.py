"""Проверка на подредбата: къде обзавеждането е сбъркано и защо.

Разполагането се пише правило по правило и всяко поотделно изглежда
разумно. Сбърканото излиза, когато правилата се срещнат: картината
„над дивана" пада върху прозореца, защото диванът е под него; завесата
стига до пода, а пред прозореца вече стои етажерка; аплиците се лепят
на стената, която вече е облицована с ламели, и потъват в тях.

Затова проверката не гледа правилата, а **резултата** — всички
поставени предмети заедно, в три измерения, с отворите и облицовката.
Всяка грешка идва с име на вид, за да може да се брои и да се пази с
тест, че не се връща.
"""
from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import LineString, Polygon

from core.build3d import CUT_MARGIN_MM, opening_footprint
from core.catalogue import Catalogue
from core.furnish import Placement
from core.geometry import detect_rooms
from core.schema import Project

# Окачени по стената — за тях отворите и облицовката са пречка.
ПО_СТЕНАТА = {"wall_art", "mirror", "sconce", "kitchen_upper"}

# Нарочно стоят един в друг: възглавницата е в габарита на дивана, защото
# лежи на седалката му; килимът е под всичко.
ВЪТРЕ_В = {
    "cushion": {"sofa", "bed", "armchair"},
    "throw": {"sofa", "bed", "armchair"},
}
ПОД_ВСИЧКО = {"rug"}

# Поставени върху друг предмет: допирът отгоре е нарочен.
ОТГОРЕ = {"vase", "tray", "bowl", "plant_small", "tv", "books"}

ПЛАН_ТЪРПИМОСТ = 0.02      # дял от по-малкия отпечатък
ВИСОЧИНА_ТЪРПИМОСТ = 15.0  # мм — допир отгоре не е застъпване


@dataclass
class Проблем:
    вид: str
    стая: str
    предмет: str
    пояснение: str

    def __str__(self) -> str:
        return f"[{self.вид}] {self.стая}: {self.предмет} — {self.пояснение}"


def _облицовки(project: Project) -> dict[str, Polygon]:
    from core.build3d import cladding_footprints

    return cladding_footprints(project)


def _отвори(project: Project) -> list[tuple[str, Polygon, float, float]]:
    """Всеки отвор: вид, отпечатък в план (с малко навътре), долу, горе."""
    out = []
    for wall in project.walls:
        for opening in project.openings_of(wall.id):
            следа = opening_footprint(wall, opening, CUT_MARGIN_MM + 250.0)
            долу = opening.sill_mm if opening.kind == "window" else 0.0
            out.append((opening.kind, следа, долу, долу + opening.height_mm))
    return out


def _кутия(catalogue: Catalogue, p: Placement):
    item = catalogue.get(p.item_id)
    return (item, p.footprint, p.elevation_mm,
            p.elevation_mm + item.height_mm * getattr(p, "scale_z", 1.0))


def check(project: Project, catalogue: Catalogue,
          placements: list[Placement]) -> list[Проблем]:
    """Всички намерени проблеми в една подредба."""
    стаи = {room.room_id: room for room in detect_rooms(project)}
    облицовки = _облицовки(project)
    отвори = _отвори(project)
    проблеми: list[Проблем] = []

    def име(p: Placement) -> str:
        return catalogue.get(p.item_id).name[:38]

    def стая(p: Placement) -> str:
        return стаи[p.room_id].name if p.room_id in стаи else p.room_id

    кутии = [(_кутия(catalogue, p), p) for p in placements]

    for (item, следа, долу, горе), p in кутии:
        # 1. в облицовката: всичко, което я пресича, освен килима на пода
        облицовка = облицовки.get(p.room_id)
        if (облицовка is not None and item.category not in ПОД_ВСИЧКО
                and следа.intersection(облицовка).area > 50.0):
            проблеми.append(Проблем(
                "в_облицовката", стая(p), име(p),
                f"влиза {следа.intersection(облицовка).area / 1000:.0f} см² в ламелите"))

        # 2. окачено върху отвор
        if item.category in ПО_СТЕНАТА:
            for вид, отпечатък, от, до in отвори:
                if (следа.intersects(отпечатък) and долу < до and горе > от
                        and следа.intersection(отпечатък).area > 100.0):
                    проблеми.append(Проблем(
                        "върху_отвор", стая(p), име(p),
                        "виси върху " + ("прозорец" if вид == "window" else "врата")))
                    break

        # 3. окачено, но не на стена — виси във въздуха
        if item.category in ПО_СТЕНАТА and p.room_id in стаи:
            граница = стаи[p.room_id].polygon.exterior
            до_стената = следа.distance(граница)
            if облицовка is not None:
                до_стената = min(до_стената, следа.distance(облицовка))
            if до_стената > 80.0:
                проблеми.append(Проблем(
                    "във_въздуха", стая(p), име(p),
                    f"на {до_стената / 10:.0f} см от най-близката стена"))

    # 4. застъпване в три измерения
    for индекс, ((а, сл_а, д_а, г_а), p_а) in enumerate(кутии):
        for (б, сл_б, д_б, г_б), p_б in кутии[индекс + 1:]:
            if p_а.room_id != p_б.room_id:
                continue
            if а.category in ПОД_ВСИЧКО or б.category in ПОД_ВСИЧКО:
                continue
            if б.category in ВЪТРЕ_В.get(а.category, set()) or \
               а.category in ВЪТРЕ_В.get(б.category, set()):
                continue
            if min(г_а, г_б) - max(д_а, д_б) <= ВИСОЧИНА_ТЪРПИМОСТ:
                continue          # единият е над другия, допират се най-много
            общо = сл_а.intersection(сл_б).area
            if общо <= ПЛАН_ТЪРПИМОСТ * min(сл_а.area, сл_б.area):
                continue
            # поставеното отгоре лежи в габарита на основата си — ако
            # стъпва на горната ѝ плоскост, не е застъпване
            if а.category in ОТГОРЕ and abs(д_а - г_б) <= ВИСОЧИНА_ТЪРПИМОСТ:
                continue
            if б.category in ОТГОРЕ and abs(д_б - г_а) <= ВИСОЧИНА_ТЪРПИМОСТ:
                continue
            вид = ("завеса_в_мебел"
                   if "curtain" in (а.category, б.category) else "застъпване")
            проблеми.append(Проблем(
                вид, стая(p_а), f"{име(p_а)} × {име(p_б)}",
                f"{общо / 100:.0f} см² в план"))

    return проблеми


def по_вид(проблеми: list[Проблем]) -> dict[str, int]:
    брой: dict[str, int] = {}
    for п in проблеми:
        брой[п.вид] = брой.get(п.вид, 0) + 1
    return брой


def main(argv=None) -> int:
    import argparse
    import json
    from pathlib import Path

    from core.catalogue import load
    from core.furnish import furnish

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, nargs="?",
                        default=Path("samples/demo/plan.json"))
    parser.add_argument("--style", action="append", default=None)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    project = Project.model_validate(json.loads(args.plan.read_text(encoding="utf-8")))
    catalogue = load()
    общо = 0
    for style in args.style or ["modern", "nordic", "classic"]:
        placements = furnish(project, catalogue, style)
        проблеми = check(project, catalogue, placements)
        общо += len(проблеми)
        print(f"{style:8s} {len(placements):3d} предмета · {len(проблеми):2d} проблема  "
              + "  ".join(f"{k} {v}" for k, v in sorted(по_вид(проблеми).items())))
        if args.verbose:
            for п in проблеми:
                print("   ", п)
    return 1 if общо else 0


if __name__ == "__main__":
    raise SystemExit(main())
