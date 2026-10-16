"""Още подаръци за 3D принтер, всичките с марката (виж и tools/make_print_models.py).

* **Литофан** — дневната от огледа като тънка плочка: срещу светлината
  тъмното е дебело, светлото — тънко, и се вижда картината. Стои на крачето
  си, с логото отпред; печата се изправен, както е.
* **Подложки за чаши** — с чертежа на примерния апартамент и със знака,
  гравирани (чашата стои на равното).
* **Стойка за телефон** — наклон 65°, с прозорче-къщичка в облегалката и
  надписа отпред.
* **Мебели в миниатюра** — истинските продукти от каталога (диванът,
  креслото, леглото…) в 1:20, от същите модели като в огледа.

    python -m tools.make_print_gifts
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
import trimesh
from manifold3d import Manifold, Mesh
from PIL import Image, ImageOps
from shapely.affinity import affine_transform
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from tools.make_print_models import ROOT, _в_мм, запиши, лого, тяло

OUT = ROOT / "out" / "print"
RENDERS = ROOT / "web" / "assets" / "renders"


def _в_тяло(mesh: trimesh.Trimesh) -> Manifold:
    return Manifold(Mesh(vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
                         tri_verts=np.asarray(mesh.faces, dtype=np.uint32)))


def _завърти(m: Manifold, градуси_x: float = 0, градуси_z: float = 0) -> Manifold:
    return m.rotate([градуси_x, 0, градуси_z])


# --- литофанът ---------------------------------------------------------------------------

def литофан(картинка: Path, широко: float = 100.0, стъпка: float = 0.3,
            тънко: float = 0.8, дебело: float = 3.0, рамка: float = 3.0) -> Manifold:
    """Плочката с картината, изправена: отпред (−y) е равно, релефът е отзад."""
    img = ImageOps.autocontrast(Image.open(картинка).convert("L"), cutoff=1)
    високо = широко * img.height / img.width
    nx, nz = int(round(широко / стъпка)) + 1, int(round(високо / стъпка)) + 1
    яркост = np.asarray(img.resize((nx, nz), Image.LANCZOS), dtype=float) / 255.0
    яркост = яркост ** 0.9                               # средните тонове — малко по-светли
    y = тънко + (1.0 - яркост) * (дебело - тънко)        # тъмното е дебело

    xs = np.linspace(0, широко, nx)
    zs = np.linspace(високо, 0, nz)                      # първият ред на картинката е горе
    X, Z = np.meshgrid(xs, zs)
    отзад = np.column_stack([X.ravel(), y.ravel(), Z.ravel()])
    отпред = np.column_stack([X.ravel(), np.zeros(X.size), Z.ravel()])
    върхове = np.vstack([отзад, отпред])
    n = X.size
    idx = np.arange(n).reshape(nz, nx)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel()
    стени = [np.column_stack([a, c, b]), np.column_stack([b, c, d]),                 # отзад
             np.column_stack([a + n, b + n, c + n]), np.column_stack([b + n, d + n, c + n])]  # отпред
    # страните — по ръба на решетката
    ръб = np.concatenate([idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]])
    for i, j in zip(ръб, np.roll(ръб, -1)):
        стени.append(np.array([[i, j, j + n], [i, j + n, i + n]]))
    mesh = trimesh.Trimesh(върхове, np.vstack(стени), process=True)
    if mesh.volume < 0:
        mesh.invert()
    плочка = _в_тяло(mesh)

    # рамката и крачето; логото — върху крачето отпред
    рамка_тяло = тяло(box(-рамка, -рамка, широко + рамка, високо + рамка).difference(box(0, 0, широко, високо)),
                      0, дебело + 0.6)
    рамка_тяло = рамка_тяло.rotate([90, 0, 0]).translate([0, дебело + 0.6, 0])  # от XY към XZ, отпред на y=0
    крак = тяло(box(-рамка, -14, широко + рамка, 12), 0, 3.0).translate([0, 0, -рамка - 3.0])
    части = лого()
    цяло = unary_union([части["къща"], части["надпис"]])
    към = _в_мм(цяло, 52.0, (широко / 2, -7.5))
    знак = unary_union([към(части["къща"]).difference(към(части["d"]).buffer(0.15)), към(части["надпис"])])
    надпис = тяло(знак, 0, 0.6).translate([0, 0, -рамка])
    return плочка + рамка_тяло + крак + надпис


# --- подложки ---------------------------------------------------------------------------------

D_ПОДЛОЖКА, H_ПОДЛОЖКА, ДЪЛБОКО = 95.0, 4.0, 0.8


def _чертеж(plan: Path, широко: float) -> Polygon:
    """Стените на плана, без вратите, в мм на подложката; поне 1 мм линия."""
    from core.geometry import wall_joined
    from core.schema import Project

    project = Project.model_validate_json(plan.read_text(encoding="utf-8"))
    стени = unary_union([wall_joined(project, w) for w in project.walls])
    по_id = {w.id: w for w in project.walls}
    врати = []
    for о in project.openings:
        w = по_id.get(о.wall_id)
        if w is None or о.kind == "window":
            continue
        дълж = math.dist(w.start, w.end)
        ux, uy = (w.end[0] - w.start[0]) / дълж, (w.end[1] - w.start[1]) / дълж
        a = (w.start[0] + ux * (о.offset_mm - о.width_mm / 2), w.start[1] + uy * (о.offset_mm - о.width_mm / 2))
        b = (w.start[0] + ux * (о.offset_mm + о.width_mm / 2), w.start[1] + uy * (о.offset_mm + о.width_mm / 2))
        врати.append(LineString([a, b]).buffer(w.thickness_mm / 2 + 20, cap_style=2))
    форма = стени.difference(unary_union(врати))
    x0, y0, x1, y1 = форма.bounds
    k = широко / (x1 - x0)
    форма = affine_transform(форма, [k, 0, 0, -k, -k * (x0 + x1) / 2, k * (y0 + y1) / 2])
    return форма.buffer(0.22, join_style=2)               # тънките стени — поне ~1 мм


def подложка_с_чертеж(plan: Path) -> Manifold:
    основа = тяло(Point(0, 0).buffer(D_ПОДЛОЖКА / 2, quad_segs=64), 0, H_ПОДЛОЖКА)
    план = affine_transform(_чертеж(plan, 60.0), [1, 0, 0, 1, 0, 9])
    части = лого()
    към = _в_мм(unary_union([части["къща"], части["надпис"]]), 40.0, (0, -27))
    знак = unary_union([към(части["къща"]).difference(към(части["d"]).buffer(0.15)), към(части["надпис"])])
    кръг = Point(0, 0).buffer(D_ПОДЛОЖКА / 2 - 3.5).difference(Point(0, 0).buffer(D_ПОДЛОЖКА / 2 - 4.5))
    гравюра = unary_union([план, знак, кръг])
    return основа - тяло(гравюра, H_ПОДЛОЖКА - ДЪЛБОКО, H_ПОДЛОЖКА + 1)


def подложка_със_знака() -> Manifold:
    основа = тяло(Point(0, 0).buffer(D_ПОДЛОЖКА / 2, quad_segs=64), 0, H_ПОДЛОЖКА)
    части = лого("dometria-mark.svg")
    към = _в_мм(части["къща"], 58.0)
    # къщичката е вдлъбната, буквата остава на нивото на подложката
    къща = към(части["къща"]).difference(към(части["d"]))
    кръг = Point(0, 0).buffer(D_ПОДЛОЖКА / 2 - 3.5).difference(Point(0, 0).buffer(D_ПОДЛОЖКА / 2 - 4.5))
    return основа - тяло(unary_union([къща, кръг]), H_ПОДЛОЖКА - ДЪЛБОКО, H_ПОДЛОЖКА + 1)


# --- стойката за телефон --------------------------------------------------------------------

def стойка(широко: float = 72.0, ъгъл: float = 65.0) -> Manifold:
    """Профилът (u навътре, v нагоре) изтеглен по ширината; прозорче-къщичка в
    облегалката и надписът отпред на ръбчето. Печата се легнала на основата."""
    посока = (math.cos(math.radians(ъгъл)), math.sin(math.radians(ъгъл)))
    нормала = (посока[1], -посока[0])                      # към гърба на облегалката
    дебело, дълго, слот, база = 6.0, 100.0, 13.0, 85.0
    a = (5 + слот, 4.0)
    b = (a[0] + нормала[0] * дебело, a[1] + нормала[1] * дебело)
    c = (b[0] + посока[0] * дълго, b[1] + посока[1] * дълго)
    d = (a[0] + посока[0] * дълго, a[1] + посока[1] * дълго)
    облегалка = Polygon([a, b, c, d])
    основа = box(0, 0, база, 5)
    ръбче = box(0, 0, 5, 14)
    # подпора зад облегалката — триъгълна рамка, не плътен клин
    горе = (b[0] + посока[0] * 50, b[1] + посока[1] * 50)
    клин = Polygon([b, горе, (горе[0] + 14, 0), (b[0], 0)])
    подпора = клин.difference(клин.buffer(-4.0, join_style=2))
    профил = unary_union([облегалка, основа, ръбче, подпора]).buffer(0.8, join_style=1).buffer(-0.8, join_style=1)
    профил = профил.intersection(box(0, 0, база, 200))     # дъното — равно
    # (u, v, w) → (x = w по ширината, y = u навътре, z = v нагоре)
    тяло_ = тяло(профил, 0, широко).transform([[0, 0, 1, 0], [1, 0, 0, 0], [0, 1, 0, 0]])

    # прозорче-къщичка в облегалката: „нагоре“ на къщичката — по облегалката
    знакът = лого("dometria-mark.svg")
    към = _в_мм(знакът["къща"], 30.0)
    център = (a[0] + посока[0] * 60 + нормала[0] * дебело / 2, a[1] + посока[1] * 60 + нормала[1] * дебело / 2)
    прозорче = тяло(към(знакът["къща"]), -10, 10).rotate([ъгъл, 0, 0]).translate([широко / 2, център[0], център[1]])
    тяло_ = тяло_ - прозорче

    # надписът — изпъкнал на предната страна на ръбчето (y = 0), чете се отпред
    п = лого()
    към_н = _в_мм(unary_union([п["къща"], п["надпис"]]), 50.0, (широко / 2, 7.5))
    знак = unary_union([към_н(п["къща"]).difference(към_н(п["d"]).buffer(0.15)), към_н(п["надпис"])])
    надпис = тяло(знак, 0, 0.8).transform([[1, 0, 0, 0], [0, 0, -1, 0.01], [0, 1, 0, 0]])  # (x, y, z) → (x, −z, y)
    return тяло_ + надпис


# --- мебели в миниатюра ------------------------------------------------------------------------

МИНИ = ("sofa", "armchair", "bed", "chair", "dining_table", "coffee_table", "nightstand")


def миниатюра(item, мащаб: float = 20.0) -> Manifold:
    """Моделът от каталога (glTF, метри, y нагоре) → мм на принтера, z нагоре, на пода."""
    сцена = trimesh.load(item.model_path)
    части = []
    for възел in сцена.graph.nodes_geometry:
        матрица, име = сцена.graph[възел]
        g = сцена.geometry[име]
        g = trimesh.Trimesh(g.vertices, g.faces, process=False)
        g.apply_transform(матрица)
        g.merge_vertices(merge_tex=True, merge_norm=True)
        if not g.is_watertight:
            continue                                     # отворени листа — не стават за печат
        if g.volume < 0:
            g.invert()
        g.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))   # y нагоре → z нагоре
        g.apply_scale(1000.0 / мащаб)
        части.append(_в_тяло(g))
    out = Manifold()
    for ч in части:
        out = out + ч
    lo, hi = out.bounding_box()[:3], out.bounding_box()[3:]
    return out.translate([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]])


def main(argv: list[str] | None = None) -> int:
    from core.catalogue import load

    parser = argparse.ArgumentParser(description="Още подаръци за 3D принтер")
    parser.add_argument("--plan", type=Path, default=ROOT / "samples" / "demo_apartment" / "plan.json")
    parser.add_argument("--render", type=Path, default=RENDERS / "style-classic.webp")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    файлове = [запиши(литофан(args.render), args.out / "litofan-dnevna.stl"),
               запиши(подложка_с_чертеж(args.plan), args.out / "podlozhka-chertezh.stl"),
               запиши(подложка_със_знака(), args.out / "podlozhka-znak.stl"),
               запиши(стойка(), args.out / "stoyka-telefon.stl")]
    catalogue = load()
    for вид in МИНИ:
        item = next((i for i in catalogue.by_category(вид, "modern") if i.confirmed and i.built), None) \
            or next((i for i in catalogue.by_category(вид, None) if i.confirmed and i.built), None)
        if item is None:
            continue
        мини = миниатюра(item)
        if мини.is_empty():                              # само отворени части (абажур, листа)
            continue
        файлове.append(запиши(мини, args.out / f"mini-{вид.replace('_', '-')}.stl"))
    for f in файлове:
        m = trimesh.load(f)
        print(f"  {f.name}: {m.extents[0]:.1f} × {m.extents[1]:.1f} × {m.extents[2]:.1f} мм, затворен={m.is_watertight}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
