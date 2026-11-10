"""Кукленска къща за 3D принтер: апартаментът от огледа, с подвижен покрив.

Къщата е самият апартамент: външните и вътрешните стени в истинската
височина на тавана, вратите и прозорците — истински отвори. Вътре е всеки
предмет от огледа — същият модел, на същото място, със същата посока,
наклон и мащаб (`viewer/furniture.js` → `makePiece`, повторено тук). Без
таванните тела (лунички, полилеи, релси) — тавана го няма, има покрив,
който се маха.

Части:

* `kukla-kashta.stl` — подът и стените; на пода са гравирани отпечатъците
  на мебелите, за да се наредят точно както в огледа;
* `kukla-pokriv.stl` — двускатният покрив (легнал на скат — без подпори);
  отдолу има ръбче, което влиза в стените, с прорези за вътрешните;
* `kukla-mebeli-<стая>.stl` — мебелите на всяка стая, наредени за печат;
* `kukla-vsichko.stl` — къщата с всичко на мястото му в едно (за принтер
  на смола или с подпори).

Тънкото се удебелява само колкото да се отпечата (крачетата и пръчките —
до 0,8 мм, стоящите плочки — до 0,8 мм, хоризонталните — до 0,4 мм);
останалото е едно към едно.

    python -m tools.make_dollhouse                    # примерният апартамент, 1:60
    python -m tools.make_dollhouse --scale 75         # за по-малка маса на принтера
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import trimesh
from manifold3d import Error, Manifold, Mesh
from shapely.geometry import LineString, MultiPoint, Polygon, box
from shapely.ops import unary_union

from tools.make_print_models import ROOT, запиши, тяло

OUT = ROOT / "out" / "print"
ПОД = 2.0                         # дебелина на пода (мм на принтера)
ТЯСНО_ХОР, ТЯСНО_ВЕРТ = 0.8, 0.4  # най-тънкото, което се печата: настрани и на височина
ТАВАННИ = {"downlight", "ceiling_lamp", "track", "track_spot"}
СКАТ = 35.0
СТРЕХА = 4.0
ПОКРИВ = 2.0                      # дебелина на покрива
ХЛАБИНА = 0.3


# --- предметите, както в огледа -----------------------------------------------------------

def _части(път: Path) -> list[trimesh.Trimesh]:
    """Мрежите на модела в координатите на сцената (glTF: метри, y нагоре)."""
    сцена = trimesh.load(път, force="scene")
    out = []
    for възел in сцена.graph.nodes_geometry:
        матрица, име = сцена.graph[възел]
        g = сцена.geometry[име]
        g = trimesh.Trimesh(np.asarray(g.vertices, dtype=float), np.asarray(g.faces), process=False)
        g.apply_transform(матрица)
        g.merge_vertices(merge_tex=True, merge_norm=True)
        out.extend(g.split(only_watertight=False))
    return out


def _завъртане(yaw_deg: float, lean_deg: float) -> np.ndarray:
    """Като `piece.rotation.set(lean, yaw, 0, 'YXZ')` в three.js: Ry · Rx."""
    y, x = math.radians(yaw_deg), math.radians(lean_deg)
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rx = np.array([[1, 0, 0], [0, math.cos(x), -math.sin(x)], [0, math.sin(x), math.cos(x)]])
    return ry @ rx


# glTF (x, y нагоре, z) → принтер (X = x, Y = −z, Z = y): завъртане, не огледално
КЪМ_ПРИНТЕРА = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=float)


def _обвивка(g: trimesh.Trimesh) -> trimesh.Trimesh | None:
    """Изпъкналата обвивка — или нищо, ако частта е плоска (под 4 точки извън равнина)."""
    try:
        h = g.convex_hull
    except Exception:
        return None
    return h if h.is_watertight and h.volume > 0 else None


def _удебели(g: trimesh.Trimesh, мм_на_м: float) -> trimesh.Trimesh | None:
    """Частта в мм на принтера (още в осите на модела): тънкото — до печатаемото.
    y на модела е височината."""
    g = g.copy()
    g.apply_scale(мм_на_м)
    if not g.is_watertight:
        # отворена част (листа, плат без дъно) — като обвивката си; в 1:60
        # растението е корона, а не листа по 0,01 мм
        g = _обвивка(g)
        if g is None:
            return None
    if g.volume < 0:
        g.invert()
    lo, hi = g.bounds
    размер = hi - lo
    център = (lo + hi) / 2
    мащаб = np.ones(3)
    for ос, най_малко in ((0, ТЯСНО_ХОР), (1, ТЯСНО_ВЕРТ), (2, ТЯСНО_ХОР)):
        if 0 < размер[ос] < най_малко:
            мащаб[ос] = най_малко / размер[ос]
    if (мащаб != 1).any():
        g.vertices = (g.vertices - център) * мащаб + център
    return g


def предмет(entry: dict, out_dir: Path, мм_на_м: float, кеш: dict) -> list[Manifold]:
    """Едно парче от огледа — частите му като тела в мм на принтера, на мястото си."""
    url = entry["model_url"]
    if url not in кеш:
        кеш[url] = _части(out_dir / url)
    части = кеш[url]
    if not части:
        return []
    S = np.diag(entry.get("scale") or [1, 1, 1])
    R = _завъртане(entry.get("yaw_deg", 0.0), entry.get("lean_deg", 0.0) or 0.0)
    M = R @ S
    # центърът и дъното — от целия предмет, както прави огледът
    всички = np.vstack([ч.vertices for ч in части]) @ M.T
    lo, hi = всички.min(axis=0), всички.max(axis=0)
    px, py, pz = entry["position"]
    отместване = np.array([px - (lo[0] + hi[0]) / 2,
                           py - lo[1] - (entry.get("sink_mm") or 0) / 1000.0,
                           pz - (lo[2] + hi[2]) / 2])
    тела = []
    for ч in части:
        # удебеляването — в осите на модела, след мащаба на предмета
        мащабирана = trimesh.Trimesh(ч.vertices @ S.T, ч.faces, process=False)
        g = _удебели(мащабирана, мм_на_м)
        if g is None:
            continue
        тяло_ = _на_място(g, R, отместване, мм_на_м)
        if тяло_.status() != Error.NoError:
            # затворена за trimesh, но не и като тяло (докосващи се върхове) — обвивката ѝ
            обвивка = _обвивка(g)
            if обвивка is None:
                continue
            тяло_ = _на_място(обвивка, R, отместване, мм_на_м)
        if тяло_.status() == Error.NoError and not тяло_.is_empty():
            тела.append(тяло_)
    return тела


def _на_място(g: trimesh.Trimesh, R: np.ndarray, отместване: np.ndarray, мм_на_м: float) -> Manifold:
    """От осите на модела (мм) — обратно в метри, завъртяно и на мястото, после в мм на принтера."""
    v = (g.vertices / мм_на_м) @ R.T + отместване
    v = (v @ КЪМ_ПРИНТЕРА.T) * мм_на_м
    return Manifold(Mesh(vert_properties=np.asarray(v, dtype=np.float32),
                         tri_verts=np.asarray(g.faces, dtype=np.uint32)))


def _сбор(тела: list[Manifold]) -> Manifold:
    out = Manifold()
    for t in тела:
        out = out + t
    return out


# --- къщата -------------------------------------------------------------------------------

def _отвор(w, о, мм_на_мм: float) -> Polygon:
    дълж = math.dist(w.start, w.end)
    ux, uy = (w.end[0] - w.start[0]) / дълж, (w.end[1] - w.start[1]) / дълж
    a = (w.start[0] + ux * (о.offset_mm - о.width_mm / 2), w.start[1] + uy * (о.offset_mm - о.width_mm / 2))
    b = (w.start[0] + ux * (о.offset_mm + о.width_mm / 2), w.start[1] + uy * (о.offset_mm + о.width_mm / 2))
    return LineString([a, b]).buffer(w.thickness_mm / 2 + 30, cap_style=2)


def къща(project, k: float):
    """Подът и стените (k — мм на принтера за мм в действителност)."""
    from core.geometry import outer_boundary, wall_joined
    from shapely.affinity import scale as мащабирай

    в_мм = lambda f: мащабирай(f, k, k, origin=(0, 0))
    височина = project.ceiling_mm * k
    стени = unary_union([wall_joined(project, w) for w in project.walls])
    тела = [тяло(в_мм(стени), ПОД - 0.01, ПОД + височина)]
    по_id = {w.id: w for w in project.walls}
    for о in project.openings:
        w = по_id.get(о.wall_id)
        if w is None:
            continue
        долу = 0.0 if о.kind != "window" else о.sill_mm
        горе = min(долу + о.height_mm, project.ceiling_mm - 60)
        отвор = в_мм(_отвор(w, о, k))
        тела[0] = тела[0] - тяло(отвор, ПОД + долу * k, ПОД + горе * k)
    контур = в_мм(outer_boundary(project))
    под = тяло(контур, 0, ПОД)
    външни = [w for w in project.walls if w.exterior]
    if външни:
        вътре = контур.difference(в_мм(unary_union([wall_joined(project, w) for w in външни]))).buffer(0)
        вътре = max(getattr(вътре, "geoms", [вътре]), key=lambda p: p.area)
    else:
        вътре = контур.buffer(-max(w.thickness_mm for w in project.walls) * k)
    return тела[0] + под, в_мм(стени), контур, вътре, височина


def покрив(контур: Polygon, стени: Polygon, вътре: Polygon, височина: float) -> Manifold:
    """Двускатен капак над правоъгълника на апартамента; билото — по дългата
    страна. Отдолу — плоча по външните стени и ръбче, което влиза покрай
    вътрешния им ръб, с прорези там, където стигат вътрешните стени: така
    капакът ляга, без да се плъзга и без да се клати. `вътре` е всичко,
    оградено от външните стени."""
    x0, y0, x1, y1 = контур.bounds
    дълго_по_x = (x1 - x0) >= (y1 - y0)
    ширина = (y1 - y0) if дълго_по_x else (x1 - x0)
    дължина = (x1 - x0) if дълго_по_x else (y1 - y0)
    половин = ширина / 2 + СТРЕХА
    горе = половин * math.tan(math.radians(СКАТ))
    t = ПОКРИВ
    външен = Polygon([(-половин, 0), (половин, 0), (0, горе)])
    вътрешен = Polygon([(-половин + t / math.sin(math.radians(СКАТ)), 0),
                        (половин - t / math.sin(math.radians(СКАТ)), 0),
                        (0, горе - t / math.cos(math.radians(СКАТ)))])
    в_xz = [[0, 0, 1, 0], [1, 0, 0, 0], [0, 1, 0, 0]]        # (u, v, w) → (w, u, v): u — напреки, w — по билото
    l0, l1 = -СТРЕХА, дължина + СТРЕХА
    капак = (тяло(външен.difference(вътрешен), l0, l1) + тяло(вътрешен, l0, l0 + t)
             + тяло(вътрешен, l1 - t, l1)).transform(в_xz)
    if дълго_по_x:
        капак = капак.translate([x0, (y0 + y1) / 2, 0])
    else:
        капак = капак.rotate([0, 0, 90]).translate([(x0 + x1) / 2, y0, 0])
    плоча = тяло(контур.difference(вътре.buffer(-ХЛАБИНА - 1.6)).buffer(0), 0, 1.2)
    пръстен = вътре.buffer(-ХЛАБИНА).difference(вътре.buffer(-ХЛАБИНА - 1.6)).difference(стени.buffer(ХЛАБИНА))
    ръбче = тяло(пръстен, -3.0, 0.01)
    return (капак + плоча + ръбче).translate([0, 0, ПОД + височина])


def за_печат_на_скат(капак: Manifold, дълго_по_x: bool) -> Manifold:
    """Легнал на единия скат: външната му страна надолу — без подпори."""
    капак = капак.rotate([180 - СКАТ, 0, 0]) if дълго_по_x else капак.rotate([0, СКАТ - 180, 0])
    lo = капак.bounding_box()
    return капак.translate([-lo[0], -lo[1], -lo[2]])


# --- всичко ---------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    from core.schema import Project

    parser = argparse.ArgumentParser(description="Кукленска къща: апартаментът от огледа, с подвижен покрив")
    parser.add_argument("--plan", type=Path, default=ROOT / "samples" / "demo_apartment" / "plan.json")
    parser.add_argument("--model", type=Path, default=ROOT / "out" / "demo_apartment" / "model.json")
    parser.add_argument("--style", default="")
    parser.add_argument("--scale", type=float, default=60.0, help="мащаб 1:N")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    project = Project.model_validate_json(args.plan.read_text(encoding="utf-8"))
    meta = json.loads(args.model.read_text(encoding="utf-8"))
    стил = args.style or meta.get("default_style") or next(iter(meta["styles"]))
    данни = meta["styles"][стил]
    k = 1.0 / args.scale                 # мм на принтера за мм в действителност
    мм_на_м = 1000.0 * k

    сграда, стени, контур, вътре, височина = къща(project, k)
    кеш: dict = {}
    по_стаи: dict[str, list] = {}
    отпечатъци = []
    for entry in данни["items"] + данни.get("decor", []):
        if entry.get("category") in ТАВАННИ:
            continue
        тела = предмет(entry, args.model.parent, мм_на_м, кеш)
        if not тела:
            continue
        парче = _сбор(тела).translate([0, 0, ПОД])
        по_стаи.setdefault(entry.get("room") or "друго", []).append((entry, парче))
        if entry["position"][1] < 0.01 and entry.get("node", "").startswith("Мебел"):
            # отпечатъкът на пода: обвивката на долните точки
            mesh = парче.to_mesh()
            v = np.asarray(mesh.vert_properties)[:, :3]
            долу = v[v[:, 2] < ПОД + 0.6][:, :2]
            if len(долу) >= 3:
                обвивка = MultiPoint([tuple(p) for p in долу]).convex_hull
                if обвивка.area > 4:
                    отпечатъци.append(обвивка)

    # гравюрата на пода — линия 0,5 мм, 0,3 мм дълбока, не под стените
    линии = unary_union([о.buffer(0.25).difference(о.buffer(-0.25)) for о in отпечатъци]).difference(стени)
    къща_с_гравюра = сграда - тяло(линии, ПОД - 0.3, ПОД + 0.01)

    капак = покрив(контур, стени, вътре, височина)
    x0, y0, x1, y1 = контур.bounds
    дълго_по_x = (x1 - x0) >= (y1 - y0)

    файлове = [запиши(къща_с_гравюра, args.out / "kukla-kashta.stl"),
               запиши(за_печат_на_скат(капак, дълго_по_x), args.out / "kukla-pokriv.stl")]
    # мебелите — по стаи, наредени в редица за печат, всяко стъпило на масата
    ИМЕНА = {"Дневна": "dnevna", "Кухня": "kuhnya", "Спалня": "spalnya", "Баня": "banya", "Антре": "antre",
             "Килер": "kiler", "Балкон": "balkon"}
    for стая, парчета in по_стаи.items():
        нареди, x, y, ред = [], 0.0, 0.0, 0.0
        for _, парче in sorted(парчета, key=lambda e: -(e[1].bounding_box()[3] - e[1].bounding_box()[0])):
            lo = парче.bounding_box()
            w, d = lo[3] - lo[0], lo[4] - lo[1]
            if x + w > 180:
                x, y, ред = 0.0, y + ред + 3, 0.0
            нареди.append(парче.translate([x - lo[0], y - lo[1], -lo[2]]))
            x += w + 3
            ред = max(ред, d)
        плоча = _сбор(нареди)
        if not плоча.is_empty():
            файлове.append(запиши(плоча, args.out / f"kukla-mebeli-{ИМЕНА.get(стая, 'drugo')}.stl"))
    всичко = _сбор([сграда] + [p for парчета in по_стаи.values() for _, p in парчета])
    файлове.append(запиши(всичко, args.out / "kukla-vsichko.stl"))
    файлове.append(запиши(капак, args.out / "kukla-pokriv-na-mqsto.stl"))

    print(f"кукленска къща 1:{args.scale:g}, стил {стил}: {x1 - x0:.0f} × {y1 - y0:.0f} мм, стени {височина:.0f} мм, "
          f"{sum(len(p) for p in по_стаи.values())} предмета в {len(по_стаи)} стаи, {len(отпечатъци)} отпечатъка на пода")
    for f in файлове:
        m = trimesh.load(f)
        print(f"  {f.name}: {m.extents[0]:.1f} × {m.extents[1]:.1f} × {m.extents[2]:.1f} мм, "
              f"затворен={m.is_watertight}, тела={len(m.split(only_watertight=False))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
