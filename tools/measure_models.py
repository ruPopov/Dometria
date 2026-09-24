"""Измерва естествените размери на 3D моделите.

Размерите трябват на два места: при разполагането (за да се знае колко
място заема предметът) и при мащабирането (за да се сведе моделът до
размерите на истинския продукт). Затова се вадят веднъж и се записват в
каталога, вместо да се четат при всяко пускане.

За моделите от Poly Haven числата идват от самото API, което ги дава в
милиметри. За останалите се мери габаритната кутия на меша.

    python -m tools.measure_models            # показва
    python -m tools.measure_models --write    # записва в data/catalogue.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
CATALOGUE = ROOT / "data" / "catalogue.json"


def resolve(model: str) -> Path:
    """'polyhaven:Sofa_01' или 'kenney:toilet' → път до файла.

    Списъкът с източници живее на едно място — в ``core.catalogue`` —
    за да не се разминават двата.
    """
    from core.catalogue import SOURCES

    source, _, name = model.partition(":")
    folder = SOURCES.get(source)
    if folder is None:
        raise ValueError(f"непознат източник в {model!r}; познати: {', '.join(SOURCES)}")
    if source == "polyhaven":
        found = sorted((folder / name).glob("*.gltf")) or sorted((folder / name).glob("*.glb"))
        if not found:
            raise FileNotFoundError(f"няма модел в {folder / name}")
        return found[0]
    return folder / f"{name}.glb"


# Кои категории са по-широки, отколкото дълбоки, и кои обратното.
# Авторите на моделите не спазват обща ориентация: един диван лежи по X,
# друг по Z. Без изправяне холната маса излиза 60 см широка и 120 дълбока.
WIDER_THAN_DEEP = {
    "sofa", "coffee_table", "dining_table", "cabinet", "wardrobe", "tv",
    "desk", "kitchen_run", "sink", "shoe_rack", "mirror", "rug", "shower",
}
DEEPER_THAN_WIDE = {"bed", "toilet"}


def raw_extents(model: str) -> tuple[float, float, float]:
    """Габарит на файла в милиметри, в конвенцията на glTF (Y е нагоре)."""
    import trimesh

    mesh = trimesh.load(resolve(model), force="mesh", process=False)
    x, y, z = (float(v) * 1000.0 for v in mesh.extents)
    return (round(x, 1), round(z, 1), round(y, 1))   # ширина, дълбочина, височина


def построен_в_blender(model: str) -> bool:
    """Има ли до модела доклад от нашето построяване.

    За модел, изваден от снимка, не се знае накъде е обърнат — затова се
    изправя по правило. Построеният от нас обаче е сглобен точно по
    обявените ширина, дълбочина и височина: завъртян „да се изправи", той
    става обратното на себе си, а после напасването до обявения размер го
    сплесква. Точно така холната маса TRAPPEDAL 50×100 излизаше лента
    широка 25 см.
    """
    if not model.startswith("photo:"):
        return False
    доклад = (CATALOGUE.parent.parent / "assets" / "photo"
              / f"{model.removeprefix('photo:')}.json")
    if not доклад.exists():
        return False
    try:
        return bool(json.loads(доклад.read_text(encoding="utf-8")).get("builder"))
    except Exception:                                      # noqa: BLE001
        return False


def orient(category: str, extents: tuple[float, float, float],
           built: bool = False) -> tuple[int, tuple]:
    """Колко да се завърти моделът, за да легне ширината му по оста X."""
    width, depth, height = extents
    if built:
        return 0, extents
    turn = (category in WIDER_THAN_DEEP and depth > width * 1.15) or \
           (category in DEEPER_THAN_WIDE and width > depth * 1.15)
    return (90, (depth, width, height)) if turn else (0, extents)


def measure(model: str, category: str = "") -> tuple[float, float, float]:
    return orient(category, raw_extents(model), построен_в_blender(model))[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Измерва моделите в каталога")
    parser.add_argument("--write", action="store_true", help="записва natural_mm в каталога")
    args = parser.parse_args(argv)

    data = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    changed = 0
    for item in data["items"]:
        try:
            yaw, natural = orient(item.get("category", ""),
                                  raw_extents(item["model"]),
                                  построен_в_blender(item["model"]))
        except Exception as error:
            print(f"  {item['id']:<28} ГРЕШКА: {error}", file=sys.stderr)
            continue
        same = (item.get("natural_mm") and
                [round(v, 1) for v in item["natural_mm"]] == list(natural) and
                item.get("model_yaw_deg", 0) == yaw)
        mark = " " if same else "*"
        turned = "  ↻ изправен" if yaw else ""
        print(f" {mark}{item['id']:<28} {natural[0]:7.0f} × {natural[1]:6.0f} × {natural[2]:6.0f} mm{turned}")
        if not same:
            item["natural_mm"] = list(natural)
            if yaw:
                item["model_yaw_deg"] = yaw
            else:
                item.pop("model_yaw_deg", None)
            changed += 1

    if args.write and changed:
        CATALOGUE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nЗаписани {changed} промени в {CATALOGUE}")
    elif changed:
        print(f"\n{changed} реда се различават; пусни с --write, за да ги запишеш")
    return 0


if __name__ == "__main__":
    sys.exit(main())
