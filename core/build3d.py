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


def build_scene(project: Project, furniture: dict | None = None) -> trimesh.Scene:
    scene = trimesh.Scene()
    scene.add_geometry(build_walls(project), geom_name="Стени", node_name="Стени")
    scene.add_geometry(build_slab(project), geom_name="Под", node_name="Под")

    glazing = build_glazing(project)
    if glazing is not None:
        scene.add_geometry(glazing, geom_name="Остъкляване", node_name="Остъкляване")

    for name, mesh in (furniture or {}).items():
        scene.add_geometry(mesh, geom_name=name, node_name=name)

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
            "model_credit": "Kenney Furniture Kit, CC0",
            "product": None if product is None else {
                "shop": product.shop,
                "url": product.url,
                "price": product.price,
                "currency": product.currency,
                "price_label": product.price_label,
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


def export(project: Project, out_dir: Path, catalogue=None, placements: list | None = None) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    glb_path = out_dir / "apartment-shell.glb"
    meta_path = out_dir / "model.json"

    furniture = build_furniture(catalogue, placements) if placements else None
    scene = build_scene(project, furniture)
    glb_path.write_bytes(scene.export(file_type="glb"))

    metadata = build_metadata(project)
    if placements:
        names = {room.room_id: room.name for room in detect_rooms(project)}
        metadata["furniture"] = furniture_metadata(catalogue, placements, names)
        metadata["furniture_total"] = _furniture_total(catalogue, placements)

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

def _fit_transform(mesh: trimesh.Trimesh, item) -> np.ndarray:
    """Привежда модел от каталога към нашите оси и към реалните му размери.

    Файловете са в конвенцията на glTF (Y нагоре, метри). Вътре работим с
    Z нагоре и милиметри, затова първо се завърта, после се мащабира по
    трите оси поотделно — така схематичният модел приема габаритите на
    истинския продукт.
    """
    to_z_up = trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0])

    oriented = mesh.copy()
    oriented.apply_transform(to_z_up)
    size = oriented.extents
    if min(size) <= 0:
        raise ValueError(f"моделът {item.model!r} е плосък по някоя ос")

    scale = np.diag([
        item.width_mm / size[0],
        item.depth_mm / size[1],
        item.height_mm / size[2],
        1.0,
    ])

    # центрираме в план и стъпваме на пода
    centred = oriented.copy()
    centred.apply_transform(scale)
    low = centred.bounds[0]
    high = centred.bounds[1]
    recentre = trimesh.transformations.translation_matrix([
        -(low[0] + high[0]) / 2,
        -(low[1] + high[1]) / 2,
        -low[2],
    ])
    return recentre @ scale @ to_z_up


def build_furniture(catalogue, placements: list) -> dict[str, trimesh.Trimesh]:
    """Меш за всеки поставен предмет, с име, по което viewer-ът го разпознава."""
    cache: dict[str, trimesh.Trimesh] = {}
    pieces: dict[str, trimesh.Trimesh] = {}

    for index, placement in enumerate(placements):
        item = catalogue.get(placement.item_id)
        if item.model not in cache:
            loaded = trimesh.load(item.model_path, force="mesh", process=False)
            cache[item.model] = loaded
        mesh = cache[item.model].copy()
        mesh.apply_transform(_fit_transform(cache[item.model], item))

        mesh.apply_transform(
            trimesh.transformations.rotation_matrix(
                math.radians(placement.rotation_deg + MODEL_FACING_DEG), [0, 0, 1]
            )
        )
        mesh.apply_translation([
            placement.centre_mm[0],
            placement.centre_mm[1],
            placement.elevation_mm,
        ])
        pieces[f"{FURNITURE_PREFIX}{index:02d}{FURNITURE_SEPARATOR}{item.id}"] = mesh

    return pieces


# Моделите на Kenney гледат към +Z в собствения си файл, което след
# привеждането към нашите оси става -Y. Нашата уговорка е „лицето гледа
# към +Y", затова се добавят 180°.
MODEL_FACING_DEG = 180.0

# Разделителят е двойна долна черта, а не двоеточие. three.js прекарва
# имената през PropertyBinding.sanitizeNodeName, който маха ":" ".", "/",
# "[", "]" и заменя интервалите. С двоеточия "Мебел::00::диван" стига до
# браузъра като "Мебел00диван" и viewer-ът не разпознава нито една мебел.
FURNITURE_PREFIX = "Мебел__"
FURNITURE_SEPARATOR = "__"
RESERVED_IN_THREE = ":./[]"  # знаците, които three.js маха от имената
