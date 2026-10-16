"""Още подаръци за 3D принтер, всичките с марката (виж и tools/make_print_models.py).

* **Литофан** — дневната от огледа като тънка плочка: срещу светлината
  тъмното е дебело, светлото — тънко, и се вижда картината. Стои на крачето
  си, с логото отпред; печата се изправен, както е.
* **Подложки за чаши** — с чертежа на примерния апартамент и със знака,
  гравирани (чашата стои на равното).
* **Лампа-къщичка** — четирите стени са литофани на четири стаи от огледа,
  фронтонът на покрива е с изрязано „d“, отдолу — LED свещичка Ø38 мм.
  Три части, без подпори: стените (изправени), покривът (легнал на скат),
  основата.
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

def плочка(картинка: Path, широко: float, високо: float | None = None, стъпка: float = 0.3,
           тънко: float = 0.8, дебело: float = 3.0) -> tuple[Manifold, float]:
    """Картината като релеф, изправена (x — ширината, z — височината): отпред
    (y = 0) е равно, релефът е отзад, тъмното е дебело. С `високо` картината
    се изрязва от средата до тази пропорция."""
    img = ImageOps.autocontrast(Image.open(картинка).convert("L"), cutoff=1)
    if високо is not None:
        искано = широко / високо
        if img.width / img.height > искано:                 # по-широка — режем отстрани
            w = round(img.height * искано)
            img = img.crop(((img.width - w) // 2, 0, (img.width - w) // 2 + w, img.height))
        else:
            h = round(img.width / искано)
            img = img.crop((0, (img.height - h) // 2, img.width, (img.height - h) // 2 + h))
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
    return _в_тяло(mesh), високо


def литофан(картинка: Path, широко: float = 100.0, стъпка: float = 0.3,
            тънко: float = 0.8, дебело: float = 3.0, рамка: float = 3.0) -> Manifold:
    """Плочката с картината на крачето си: отпред (−y) е равно, релефът е отзад."""
    картина, високо = плочка(картинка, широко, None, стъпка, тънко, дебело)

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
    return картина + рамка_тяло + крак + надпис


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
    форма = affine_transform(форма, [k, 0, 0, k, -k * (x0 + x1) / 2, -k * (y0 + y1) / 2])   # както в огледа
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


# --- лампата-къщичка ------------------------------------------------------------------------

# Стените: всяка — стая от огледа; гледано отвън, по часовниковата стрелка
СТАИ = ("style-classic", "room-kitchen", "room-bedroom", "room-bath")
ШИРОКО, ВИСОКО, РАМКА, СТЕНА = 80.0, 62.0, 4.0, 3.4     # външно, височина, рамка, дебелина
СКАТ = 40.0                                               # наклон на покрива
СВЕЩ = 39.5                                               # гнездо за LED свещичка Ø38


def _стена(картинка: Path) -> Manifold:
    """Една стена: литофанът в рамка, x 0..ШИРОКО, z 0..ВИСОКО, отвън y = 0."""
    w, h = ШИРОКО - 2 * РАМКА, ВИСОКО - 2 * РАМКА
    картина, _ = плочка(картинка, w, h, тънко=0.8, дебело=СТЕНА - 0.4)
    рамка = тяло(box(0, 0, ШИРОКО, ВИСОКО).difference(box(РАМКА, РАМКА, ШИРОКО - РАМКА, ВИСОКО - РАМКА)), 0, СТЕНА)
    рамка = рамка.rotate([90, 0, 0]).translate([0, СТЕНА, 0])             # от XY към XZ, отвън y = 0
    return рамка + картина.translate([РАМКА, 0, РАМКА])


def лампа_стени(картинки: list[Path]) -> Manifold:
    """Четирите стени в кутия; всяка се чете отвън, без огледално."""
    out = Manifold()
    for k, картинка in enumerate(картинки[:4]):
        стена = _стена(картинка).rotate([0, 0, 90 * k])
        отместване = [(0, 0), (ШИРОКО, 0), (ШИРОКО, ШИРОКО), (0, ШИРОКО)][k]
        out = out + стена.translate([отместване[0], отместване[1], 0])
    return out


def _d_шаблон(високо: float, център) -> Polygon:
    """Буквата „d“ за изрязване — с мостче до окото, иначе то пада."""
    части = лого("dometria-mark.svg")
    d = _в_мм(части["d"], 1.0)(части["d"])
    x0, y0, x1, y1 = d.bounds
    k = високо / (y1 - y0)
    d = affine_transform(d, [k, 0, 0, k, център[0] - k * (x0 + x1) / 2, център[1] - k * (y0 + y1) / 2])
    if isinstance(d, Polygon) and d.interiors:
        око = Polygon(max(d.interiors, key=lambda r: Polygon(r).area))
        cx, cy = око.centroid.x, око.centroid.y
        d = d.difference(box(d.bounds[0] - 1, cy - 0.6, cx, cy + 0.6))   # мостчето — наляво
    return d


def лампа_покрив(за_печат: bool = True) -> Manifold:
    """Двускатният покрив: стрехата излиза отстрани, фронтонът отпред е с
    изрязано „d“ (свети), отдолу — ръбче, което влиза в стените. Изнесен е
    легнал на единия скат — така се печата без подпори."""
    стреха = 3.0
    дебело = 2.4
    половин = ШИРОКО / 2 + стреха
    горе = половин * math.tan(math.radians(СКАТ))
    външен = Polygon([(-стреха, 0), (ШИРОКО + стреха, 0), (ШИРОКО / 2, горе)])
    вътрешен = Polygon([(-стреха + дебело / math.sin(math.radians(СКАТ)), 0),
                        (ШИРОКО + стреха - дебело / math.sin(math.radians(СКАТ)), 0),
                        (ШИРОКО / 2, горе - дебело / math.cos(math.radians(СКАТ)))])
    # профилът в равнината XZ, изтеглен по y (от фронтона отпред към задния)
    в_xz = [[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0]]                    # (u, v, w) → (u, w, v)
    обвивка = тяло(външен.difference(вътрешен), 0, ШИРОКО).transform(в_xz)
    фронтон = тяло(вътрешен.difference(_d_шаблон(14.0, (ШИРОКО / 2, горе * 0.36))), 0, дебело).transform(в_xz)
    заден = тяло(вътрешен, 0, дебело).transform(в_xz).translate([0, ШИРОКО - дебело, 0])
    вътре = ШИРОКО - 2 * СТЕНА - 0.6                     # ръбчето влиза в стените с 0,3 мм хлабина
    # ръбчето стига 4 мм над стрехата — там се слива със скатовете
    ръбче = тяло(box(0, 0, вътре, вътре).difference(box(1.6, 1.6, вътре - 1.6, вътре - 1.6)), -3.0, 4.0)
    ръбче = ръбче.translate([СТЕНА + 0.3, СТЕНА + 0.3, 0])
    покрив = обвивка + фронтон + заден + ръбче
    if not за_печат:
        return покрив
    # за печата — легнал на левия скат: външната му страна надолу, другият скат е на 80°
    покрив = покрив.rotate([0, СКАТ - 180, 0])
    return покрив.translate([0, 0, -покрив.bounding_box()[2]])


def лампа_основа() -> Manifold:
    """Основата: гнездо за свещичката, рамка, която влиза в стените, и надписът отпред."""
    напред = 15.0
    плоча = box(-6, -напред, ШИРОКО + 6, ШИРОКО + 6).buffer(-3, join_style=2).buffer(3, join_style=1)
    основа = тяло(плоча, 0, 4.0)
    вътре = ШИРОКО - 2 * СТЕНА - 0.6
    рамка = тяло(box(0, 0, вътре, вътре).difference(box(2, 2, вътре - 2, вътре - 2)), 3.99, 7.0)
    основа = основа + рамка.translate([СТЕНА + 0.3, СТЕНА + 0.3, 0])
    гнездо = тяло(Point(ШИРОКО / 2, ШИРОКО / 2).buffer(СВЕЩ / 2, quad_segs=48), 2.5, 4.1)
    основа = основа - гнездо
    п = лого()
    към = _в_мм(unary_union([п["къща"], п["надпис"]]), 56.0, (ШИРОКО / 2, -напред / 2))
    знак = unary_union([към(п["къща"]).difference(към(п["d"]).buffer(0.15)), към(п["надпис"])])
    return основа + тяло(знак, 3.99, 4.8)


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
               запиши(лампа_стени([RENDERS / f"{и}.webp" for и in СТАИ]), args.out / "lampa-steni.stl"),
               запиши(лампа_покрив(), args.out / "lampa-pokriv.stl"),
               запиши(лампа_основа(), args.out / "lampa-osnova.stl")]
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
