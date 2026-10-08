"""План отгоре на обзаведения апартамент — за да се види подредбата.

Рендерът в перспектива показва как изглежда стаята, но не и дали е
подредена разумно: кое е пред прозореца, кое пречи на вратата, кое
виси във въздуха. Това се вижда отгоре, в мащаб, с отворите и
облицовката. Проблемите от `core.layout_check` се оцветяват в червено.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from core.build3d import CUT_MARGIN_MM, opening_footprint
from core.catalogue import load
from core.furnish import furnish
from core.geometry import detect_rooms, wall_rectangle
from core.layout_check import ПО_СТЕНАТА, _облицовки, check
from core.schema import Project

ШРИФТ = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

# кратки имена, за да се четат върху малките отпечатъци
КРАТКО = {
    "sofa": "диван", "armchair": "кресло", "coffee_table": "маса",
    "side_table": "масичка", "tv_stand": "тв", "cabinet": "шкаф",
    "rug": "килим", "floor_lamp": "лампион", "plant": "растение",
    "plant_small": "саксия", "vase": "ваза", "wall_art": "картина",
    "ceiling_lamp": "полилей", "cushion": "възгл.", "throw": "одеяло",
    "tray": "поднос", "bowl": "купа", "sconce": "аплик",
    "curtain": "завеса", "blind": "щора", "kitchen_run": "кухня", "kitchen_upper": "горен",
    "dining_table": "маса", "chair": "стол", "shoe_rack": "обувки",
    "coat_rack": "закачалка", "mirror": "огледало", "toilet": "WC",
    "sink": "мивка", "shower": "душ", "bed": "легло",
    "nightstand": "нощно", "wardrobe": "гардероб", "desk": "бюро",
    "downlight": "луна", "vanity": "умивалник", "bath_cabinet": "колона",
    "shower_screen": "стъкло", "shower_set": "душ", "towel_rail": "лира",
    "basin_faucet": "", "bathtub": "вана",
}

ЦВЕТ = {
    "седене": (122, 168, 120), "съхранение": (196, 164, 120),
    "маси": (150, 110, 80), "светлина": (232, 200, 90),
    "текстил": (140, 170, 210), "стена": (170, 120, 190),
    "санитария": (150, 190, 200), "друго": (180, 180, 180),
}
ГРУПА = {
    "sofa": "седене", "armchair": "седене", "chair": "седене", "bed": "седене",
    "cabinet": "съхранение", "tv_stand": "съхранение", "shoe_rack": "съхранение",
    "wardrobe": "съхранение", "nightstand": "съхранение", "kitchen_run": "съхранение",
    "kitchen_upper": "съхранение",
    "desk": "съхранение", "coffee_table": "маси", "side_table": "маси",
    "dining_table": "маси", "floor_lamp": "светлина", "ceiling_lamp": "светлина",
    "sconce": "светлина", "downlight": "светлина", "rug": "текстил", "curtain": "текстил", "blind": "текстил",
    "cushion": "текстил", "throw": "текстил", "wall_art": "стена", "mirror": "стена",
    "toilet": "санитария", "sink": "санитария", "shower": "санитария",
    "vanity": "санитария", "bathtub": "санитария", "shower_screen": "санитария",
    "shower_set": "санитария", "basin_faucet": "санитария",
    "bath_cabinet": "съхранение", "towel_rail": "стена",
}


def нарисувай(project: Project, style: str, мащаб: float = 0.085):
    catalogue = load()
    placements = furnish(project, catalogue, style)
    проблеми = check(project, catalogue, placements)
    сбъркани = {думата for п in проблеми for думата in п.предмет.split(" × ")}

    xs = [x for w in project.walls for x in (w.start[0], w.end[0])]
    ys = [y for w in project.walls for y in (w.start[1], w.end[1])]
    ниско_x, ниско_y = min(xs) - 400, min(ys) - 400
    широко = (max(xs) - ниско_x + 400) * мащаб
    високо = (max(ys) - ниско_y + 400) * мащаб
    лист = Image.new("RGB", (int(широко), int(високо) + 40), (252, 251, 248))
    перо = ImageDraw.Draw(лист, "RGBA")
    дребен = ImageFont.truetype(ШРИФТ, 10)
    едър = ImageFont.truetype(ШРИФТ, 15)

    def т(x, y):
        # y нагоре в плана, надолу в картинката
        return ((x - ниско_x) * мащаб, високо - (y - ниско_y) * мащаб + 40)

    def многоъгълник(poly, **kw):
        перо.polygon([т(*c) for c in poly.exterior.coords], **kw)

    for room in detect_rooms(project):
        многоъгълник(room.polygon, fill=(244, 241, 234))
    for wall in project.walls:
        многоъгълник(wall_rectangle(wall), fill=(90, 88, 84))
    for wall in project.walls:
        for opening in project.openings_of(wall.id):
            следа = opening_footprint(wall, opening, CUT_MARGIN_MM)
            цвят = (120, 180, 230) if opening.kind == "window" else (230, 110, 100)
            многоъгълник(следа, fill=цвят)
    for облицовка in _облицовки(project).values():
        многоъгълник(облицовка, fill=(120, 80, 45))

    # първо подът, после мебелите, накрая окаченото — както се вижда отгоре
    ред = sorted(placements, key=lambda p: (
        catalogue.get(p.item_id).category != "rug",
        catalogue.get(p.item_id).category in ПО_СТЕНАТА | {"curtain", "blind"},
        p.elevation_mm))
    # подът на walk-in душа — зад стъклото
    for p in placements:
        if getattr(p, "зона", None) is not None:
            многоъгълник(p.зона, fill=(150, 200, 225, 110), outline=(90, 140, 170))
    for p in ред:
        item = catalogue.get(p.item_id)
        цвят = ЦВЕТ[ГРУПА.get(item.category, "друго")]
        грешно = item.name[:38] in сбъркани
        прозрачност = 90 if item.category == "rug" else 200
        многоъгълник(p.footprint, fill=цвят + (прозрачност,),
                     outline=(210, 30, 30) if грешно else (60, 60, 60))
        if грешно:
            многоъгълник(p.footprint.buffer(40), outline=(210, 30, 30))
        c = p.footprint.centroid
        перо.text(т(c.x, c.y), КРАТКО.get(item.category, item.category),
                  fill=(20, 20, 20), font=дребен, anchor="mm")

    for room in detect_rooms(project):
        c = room.polygon.representative_point()
        перо.text(т(c.x, c.y + 450), room.name, fill=(90, 90, 90), font=едър, anchor="mm")
    перо.text((10, 10), f"{style} · {len(placements)} предмета · {len(проблеми)} проблема",
              fill=(20, 20, 20), font=едър)
    return лист, проблеми


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, nargs="?", default=Path("samples/demo/plan.json"))
    parser.add_argument("--save", type=Path, default=Path("out/sverka/plan.png"))
    args = parser.parse_args(argv)

    project = Project.model_validate(json.loads(args.plan.read_text(encoding="utf-8")))
    листове = [нарисувай(project, стил)[0] for стил in ("modern", "nordic", "classic")]
    общо = Image.new("RGB", (sum(л.width for л in листове) + 20 * len(листове),
                             max(л.height for л in листове)), (255, 255, 255))
    x = 0
    for л in листове:
        общо.paste(л, (x, 0))
        x += л.width + 20
    args.save.parent.mkdir(parents=True, exist_ok=True)
    общо.save(args.save)
    print(args.save)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
