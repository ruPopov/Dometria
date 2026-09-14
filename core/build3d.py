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


def export(project: Project, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    glb_path = out_dir / "apartment-shell.glb"
    meta_path = out_dir / "model.json"

    scene = build_scene(project)
    glb_path.write_bytes(scene.export(file_type="glb"))
    meta_path.write_text(
        json.dumps(build_metadata(project), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"glb": glb_path, "meta": meta_path}
