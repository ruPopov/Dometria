"""Построяване на 3D обвивката на апартамента и експорт към glTF/GLB.

Подходът е изцяло детерминистичен:

1. всяка стена се екструдира от правоъгълника на осевата си линия;
2. за всеки отвор се прави "нож" — паралелепипед, който пробива стената,
   и се изважда с булева разлика (engine ``manifold``);
3. подовата плоча се екструдира от външния контур надолу;
4. прозорците получават тънки стъкла в отделен слой.

Вътрешно всичко е в милиметри и Z нагоре. Чак при експорта сцената се
завърта и мащабира до конвенцията на glTF: **метри и Y нагоре**.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import trimesh
from shapely.geometry import LineString, Polygon

from core.geometry import detect_rooms, outer_boundary, wall_rectangle
from core.schema import Opening, Project, Wall

def _material(name: str, rgba: tuple[float, float, float, float], roughness: float = 0.9):
    """glTF PBR материал. Прозрачните получават alphaMode=BLEND."""
    material = trimesh.visual.material.PBRMaterial(
        name=name,
        baseColorFactor=rgba,
        metallicFactor=0.0,
        roughnessFactor=roughness,
    )
    if rgba[3] < 1.0:
        material.alphaMode = "BLEND"
    return material


# Материали на "clay" модела
MAT_WALL = lambda: _material("Стена", (0.84, 0.82, 0.80, 1.0))
MAT_SLAB = lambda: _material("Под", (0.69, 0.67, 0.65, 1.0))
MAT_GLASS = lambda: _material("Стъкло", (0.54, 0.69, 0.75, 0.35), roughness=0.1)

GLASS_THICKNESS_MM = 30.0
CUT_MARGIN_MM = 60.0  # колко да излиза ножът извън стената, за да няма копланарни стени


def _direction(wall: Wall) -> tuple[float, float]:
    (x1, y1), (x2, y2) = wall.start, wall.end
    length = wall.length_mm
    return (x2 - x1) / length, (y2 - y1) / length


def _point_along(wall: Wall, distance: float) -> tuple[float, float]:
    dx, dy = _direction(wall)
    return wall.start[0] + dx * distance, wall.start[1] + dy * distance


def opening_footprint(wall: Wall, opening: Opening, margin: float) -> Polygon:
    """Правоъгълникът в план, който отворът изрязва от стената."""
    half = opening.width_mm / 2.0
    start = _point_along(wall, opening.offset_mm - half)
    end = _point_along(wall, opening.offset_mm + half)
    return LineString([start, end]).buffer(
        wall.thickness_mm / 2.0 + margin, cap_style="flat", join_style="mitre"
    )


def _prism(polygon: Polygon, z_from: float, z_to: float) -> trimesh.Trimesh:
    mesh = trimesh.creation.extrude_polygon(polygon, height=z_to - z_from)
    mesh.apply_translation([0, 0, z_from])
    return mesh


def build_walls(project: Project) -> trimesh.Trimesh:
    """Всички стени, слети в един меш, с изрязани отвори."""
    solids: list[trimesh.Trimesh] = []
    for wall in project.walls:
        height = project.wall_height(wall)
        solid = _prism(wall_rectangle(wall), 0.0, height)

        for opening in project.openings_of(wall.id):
            cutter = _prism(
                opening_footprint(wall, opening, CUT_MARGIN_MM),
                opening.sill_mm,
                min(opening.top_mm, height),
            )
            solid = solid.difference(cutter, engine="manifold")

        solids.append(solid)

    walls = trimesh.util.concatenate(solids)
    walls.visual = trimesh.visual.TextureVisuals(material=MAT_WALL())
    return walls


def build_slab(project: Project) -> trimesh.Trimesh:
    """Подова плоча под целия апартамент."""
    slab = _prism(outer_boundary(project), -project.slab_mm, 0.0)
    slab.visual = trimesh.visual.TextureVisuals(material=MAT_SLAB())
    return slab


def build_glazing(project: Project) -> trimesh.Trimesh | None:
    """Тънки стъкла в прозоречните отвори — отделен слой."""
    panes: list[trimesh.Trimesh] = []
    for opening in project.openings:
        if opening.kind != "window":
            continue
        wall = project.wall_by_id(opening.wall_id)
        footprint = opening_footprint(wall, opening, -(wall.thickness_mm - GLASS_THICKNESS_MM) / 2.0)
        panes.append(_prism(footprint, opening.sill_mm, opening.top_mm))

    if not panes:
        return None
    glazing = trimesh.util.concatenate(panes)
    glazing.visual = trimesh.visual.TextureVisuals(material=MAT_GLASS())
    return glazing


def _to_gltf_frame() -> np.ndarray:
    """mm + Z-нагоре  →  метри + Y-нагоре (конвенцията на glTF)."""
    rotate = trimesh.transformations.rotation_matrix(-math.pi / 2, [1, 0, 0])
    scale = trimesh.transformations.scale_matrix(0.001)
    return rotate @ scale


def build_scene(project: Project) -> trimesh.Scene:
    scene = trimesh.Scene()
    scene.add_geometry(build_walls(project), geom_name="Стени", node_name="Стени")
    scene.add_geometry(build_slab(project), geom_name="Под", node_name="Под")

    glazing = build_glazing(project)
    if glazing is not None:
        scene.add_geometry(glazing, geom_name="Остъкляване", node_name="Остъкляване")

    scene.apply_transform(_to_gltf_frame())
    return scene


def furniture_metadata(catalogue, placements: list, room_names: dict) -> list[dict]:
    """Какво viewer-ът показва, когато щракнеш върху предмет."""
    entries = []
    for index, placement in enumerate(placements):
        item = catalogue.get(placement.item_id)
        product = item.product
        entries.append({
            "node": f"{FURNITURE_PREFIX}{index:02d}{FURNITURE_SEPARATOR}{item.id}",
            "item_id": item.id,
            "name": item.name,
            "category": item.category,
            "room": room_names.get(placement.room_id, ""),
            "size_mm": list(item.size_mm),
            "note": item.note,
        "tint": item.tint,
        "approximate": item.approximate,
            "model_credit": "Kenney Furniture Kit, CC0",
            "options": [
            {
                "name": option.name,
                "shop": option.shop,
                "url": option.url,
                "price": option.price,
                "currency": option.currency,
                "price_label": option.price_label,
                "image": option.image,
                "product_page": option.product_page,
            }
            for option in item.options
        ],
        "product": None if product is None else {
                "shop": product.shop,
                "url": product.url,
                "price": product.price,
                "currency": product.currency,
                "price_label": product.price_label,
            "match": product.match,
            "image": product.image,
                "checked_on": product.checked_on.isoformat() if product.checked_on else None,
            },
        })
    return entries


def build_metadata(project: Project) -> dict:
    """Придружаващ JSON за viewer-а: етикети на стаите, площи, габарити."""
    rooms = []
    for geom in detect_rooms(project):
        marker = next(r.marker for r in project.rooms if r.id == geom.room_id)
        centroid = geom.polygon.representative_point()
        rooms.append(
            {
                "id": geom.room_id,
                "name": geom.name,
                # позиция на етикета в координатите на glTF (метри, Y нагоре)
                "label": [centroid.x / 1000.0, 1.2, -centroid.y / 1000.0],
                "marker": [marker[0] / 1000.0, -marker[1] / 1000.0],
                "area_m2": round(geom.area_m2, 2),
                "perimeter_m": round(geom.perimeter_m, 2),
                "stated_area_m2": geom.stated_area_m2,
                "area_error_pct": None if geom.area_error_pct is None else round(geom.area_error_pct, 2),
            }
        )

    bounds = outer_boundary(project).bounds  # minx, miny, maxx, maxy в mm
    return {
        "name": project.name,
        "ceiling_m": project.ceiling_mm / 1000.0,
        "rooms": rooms,
        "total_area_m2": round(sum(r["area_m2"] for r in rooms), 2),
        "bounds_m": {
            "min": [bounds[0] / 1000.0, -bounds[3] / 1000.0],
            "max": [bounds[2] / 1000.0, -bounds[1] / 1000.0],
        },
    }


def export(project: Project, out_dir: Path, styles: dict | None = None,
           floors: list | None = None) -> dict[str, Path]:
    """Записва обвивката и метаданните.

    ``styles`` е речник {име на стил: списък от редове за viewer-а},
    ``floors`` — настилките с цените им за площта на този апартамент.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    glb_path = out_dir / "apartment-shell.glb"
    meta_path = out_dir / "model.json"

    glb_path.write_bytes(build_scene(project).export(file_type="glb"))

    metadata = build_metadata(project)
    if styles:
        metadata["styles"] = styles
        metadata["default_style"] = next(iter(styles))
    if floors:
        metadata["floors"] = floors

    meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"glb": glb_path, "meta": meta_path}


def _furniture_total(catalogue, placements: list) -> dict:
    """Сбор на цените — по валута, защото каталогът смесва лева и евро."""
    totals: dict[str, float] = {}
    unpriced = 0
    for placement in placements:
        product = catalogue.get(placement.item_id).product
        if product is None or product.price is None:
            unpriced += 1
            continue
        totals[product.currency] = totals.get(product.currency, 0.0) + product.price
    return {"by_currency": {k: round(v, 2) for k, v in totals.items()},
            "unpriced_items": unpriced,
            "total_items": len(placements)}


# --------------------------------------------------------------------------
# Мебели
# --------------------------------------------------------------------------
#
# Мебелите НЕ се пекат в GLB файла на апартамента, а се описват в model.json
# и се зареждат от viewer-а. Причините са три:
#
#   * един и същ апартамент може да се покаже в няколко стила, без да се
#     строи наново;
#   * предметите се местят и връщат по местата им, защото всеки е отделен
#     обект, а не част от общ меш;
#   * обвивката остава около 10 KB вместо десетки мегабайти.

FURNITURE_PREFIX = "Мебел__"
FURNITURE_SEPARATOR = "__"
RESERVED_IN_THREE = ":./[]"  # знаците, които three.js маха от имената

# Накъде гледа моделът в собствения си файл.
#
# Kenney и Poly Haven изнасят от Blender с лице към +Z, затова им трябва
# завъртане на 180°, за да съвпаднат с „напред" = -Z на three.js.
#
# Моделите от снимки излизат с лице към -Z и поправка НЕ им трябва.
# Измерено геометрично: облегалката — плътната и висока част — стои към
# +Z, значи лицето е към -Z. Веднъж ги обърнах на 180°, защото
# проверочната страница рисуваше стрелка по +Z вместо по -Z и показваше
# всичко наопаки.
#
# И двата източника изнасят от Blender, където предметите са обърнати към -Y;
# при изнасяне това става +Z. Тоест лицето сочи натам, накъдето three.js гледа
# назад — оттам идват 180°. Проверено със страницата viewer/sheet.html:
# облегалката на дивана и вратите на витрината бяха с гръб към стаята.
# Моделите от снимки излизат с лице по -Z по построение: тръбата обръща
# на 180°, което е безопасно за закотвяне — габаритният куб остава точен.
FACING_DEG = {"kenney": 180.0, "polyhaven": 180.0, "photo": 0.0}


def node_name(index: int, item_id: str) -> str:
    return f"{FURNITURE_PREFIX}{index:02d}{FURNITURE_SEPARATOR}{item_id}"


def placement_entry(index: int, placement, item, room_name: str) -> dict:
    """Един ред за viewer-а: кой модел, къде, как е завъртян и мащабиран.

    Координатите са вече в конвенцията на glTF: метри и Y нагоре. Планът
    е в милиметри с Y нагоре в равнината, затова Z на сцената е −Y на плана.
    """
    product = item.product
    yaw = placement.rotation_deg + item.model_yaw_deg + FACING_DEG[item.source]
    return {
        "node": node_name(index, item.id),
        "item_id": item.id,
        "name": item.name,
        "category": item.category,
        "room": room_name,
        "model_url": item.model_url,
        "position": [
            placement.centre_mm[0] / 1000.0,
            placement.elevation_mm / 1000.0,
            -placement.centre_mm[1] / 1000.0,
        ],
        "yaw_deg": round((yaw + 180) % 360 - 180, 3),
        # поправката само за източника, без разположението — нужна е на
        # проверочната страница, за да показва модела както го слага планът
        "facing_deg": FACING_DEG[item.source] + item.model_yaw_deg,
        "scale": [round(value, 6) for value in item.scale],
        "size_mm": [round(value) for value in item.target_mm],
        "footprint_mm": [round(value) for value in item.footprint_mm],
        "note": item.note,
        "tint": item.tint,
        "approximate": item.approximate,
        "credit": {
            "polyhaven": "Poly Haven, CC0",
            "photo": "направен от снимките на самия продукт (TripoSR, MIT)",
            "kenney": "Kenney Furniture Kit, CC0",
        }[item.source],
        "options": [
            {
                "name": option.name,
                "shop": option.shop,
                "url": option.url,
                "price": option.price,
                "currency": option.currency,
                "price_label": option.price_label,
                "image": option.image,
                "product_page": option.product_page,
            }
            for option in item.options
        ],
        "product": None if product is None else {
            "shop": product.shop,
            "url": product.url,
            "price": product.price,
            "currency": product.currency,
            "price_label": product.price_label,
            "match": product.match,
            "image": product.image,
            "checked_on": product.checked_on.isoformat() if product.checked_on else None,
        },
    }


def furniture_metadata(catalogue, placements: list, room_names: dict) -> list[dict]:
    """Редовете за viewer-а, всеки с предложени магазини за търсене."""
    from core.shops import load as load_shops

    shops = load_shops()
    entries = []
    for index, placement in enumerate(placements):
        item = catalogue.get(placement.item_id)
        entry = placement_entry(index, placement, item, room_names.get(placement.room_id, ""))
        entry["search"] = shops.for_category(item.category)
        entries.append(entry)
    return entries


# Фиксираният курс на еврото към лева. Не е приблизителен и не се мени,
# затова превръщането е точно, а не оценка.
BGN_PER_EUR = 1.95583


def to_eur(amount: float, currency: str) -> float:
    return amount / BGN_PER_EUR if currency == "BGN" else amount


def price_summary(catalogue, placements: list) -> dict:
    """Сбор на цените.

    Магазините пишат кой в лева, кой в евро. Сбор от вида
    „2643 € + 663 лв." не е използваемо число за сметка, затова всичко се
    привежда към евро по фиксирания курс, а левовете се дават наред с тях.
    Разбивката по валути остава, за да се вижда откъде идва сборът.
    """
    totals: dict[str, float] = {}
    unpriced = 0
    for placement in placements:
        product = catalogue.get(placement.item_id).product
        if product is None or product.price is None:
            unpriced += 1
            continue
        totals[product.currency] = totals.get(product.currency, 0.0) + product.price

    eur = sum(to_eur(value, currency) for currency, value in totals.items())
    return {"by_currency": {k: round(v, 2) for k, v in totals.items()},
            "total_eur": round(eur, 2),
            "total_bgn": round(eur * BGN_PER_EUR, 2),
            "unpriced_items": unpriced,
            "total_items": len(placements)}
