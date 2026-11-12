"""Нормализира външен 3D модел за Dometria — пуска се в Blender без екран.

    blender --background --python blender/normalize.py -- \\
        --in model.glb --out product.glb --lod1 product.lod1.glb --lod2 product.lod2.glb \\
        --width 2200 --depth 950 --height 820 --category sofa

Стъпките (в този ред):

 1. внос (glb/gltf/obj/fbx/stl) в празна сцена;
 2. всички трансформации се прилагат, парчетата се сливат в едно тяло;
 3. оста нагоре: glTF идва с Y нагоре и вносът го обръща в Z; за OBJ/STL
    без обявена ос се пита ``--up``; ``--turn`` завърта около вертикалата,
    когато генераторът изнася с лице в друга посока (Tripo: +X → у нас −Z);
 4. ориентация: по-дългата хоризонтална страна е ширината (X) — освен при
    легло, където е дълбочината; при разминаване се завърта на 90°;
 5. висящите парчета се махат: несвързани острови под 0.5 % от върховете
    и под 5 % от диагонала — шум от реконструкцията;
 6. сливане на съвпадащи върхове и нормали навън;
 7. мащаб по трите оси до **истинските** размери (те са източникът на
    истина, геометрията — не);
 8. началото — в центъра на отпечатъка, на пода (Z = 0);
 9. материали: повторенията се сливат, текстурите — до 1024 px;
10. таван на стените (``--max-faces``): по-тежък модел се опростява — разгъвката
    и текстурата му остават; модел без разгъвка получава такава (Smart UV), за
    да може по-късно да носи текстура;
11. нормалите: гладко до 35° между стените, над това ръбът остава остър —
    генераторите често дават или изцяло гладък, или изцяло ръбест модел;
12. LOD1 (35 %) и LOD2 (12 %) с опростяване, ако моделът е тежък;
13. износ в GLB.

Тялото остава едно: слят модел от генератор не се дели надеждно на „възглавници“
и „подлакътници“ — отделните парчета само се броят (``parts`` в доклада).

Накрая се печата ред ``NORMALIZE_REPORT {...}`` — габаритът преди и след,
множителите, махнатото — за доклада на вноса.
"""
from __future__ import annotations

import argparse
import json
import math
import sys

import bpy

М = 0.001


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--lod1", default="")
    p.add_argument("--lod2", default="")
    p.add_argument("--width", type=float, required=True)
    p.add_argument("--depth", type=float, required=True)
    p.add_argument("--height", type=float, required=True)
    p.add_argument("--category", default="")
    p.add_argument("--up", default="", choices=["", "Y", "Z"])
    p.add_argument("--turn", type=int, default=0, choices=[0, 90, 180, 270])
    p.add_argument("--max-texture", type=int, default=1024)
    p.add_argument("--lod-from", type=int, default=3000)
    p.add_argument("--max-faces", type=int, default=60000)
    return p.parse_args(argv)


def _внос(path: str, up: str) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    low = path.lower()
    if low.endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
    elif low.endswith(".obj"):
        bpy.ops.wm.obj_import(filepath=path, up_axis="Y" if up == "Y" else "Z",
                              forward_axis="NEGATIVE_Z" if up == "Y" else "Y")
    elif low.endswith(".fbx"):
        bpy.ops.import_scene.fbx(filepath=path)
    elif low.endswith(".stl"):
        bpy.ops.wm.stl_import(filepath=path)
    else:
        raise SystemExit(f"непознат формат: {path}")


def _едно_тяло():
    мрежи = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not мрежи:
        raise SystemExit("във файла няма мрежа")
    for o in bpy.context.scene.objects:
        o.select_set(o.type == "MESH")
    bpy.context.view_layer.objects.active = мрежи[0]
    # родителите (празни възли от glTF) носят мащаб — първо се откачват
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    if len(мрежи) > 1:
        bpy.ops.object.join()
    for o in list(bpy.context.scene.objects):
        if o.type != "MESH":
            bpy.data.objects.remove(o, do_unlink=True)
    return bpy.context.view_layer.objects.active


def _завърти(обект, градуси: float) -> None:
    """Около вертикалата — направо върху геометрията. glTF вносът оставя обекта с
    въртене по кватерниони и тогава rotation_euler не прави нищо (така по-рано
    „завъртян на 90°“ не въртеше, а мащабът по осите разтягаше модела)."""
    from mathutils import Matrix

    обект.data.transform(Matrix.Rotation(math.radians(градуси), 4, "Z"))
    обект.data.update()


def _габарит(обект):
    xs = [v.co.x for v in обект.data.vertices]
    ys = [v.co.y for v in обект.data.vertices]
    zs = [v.co.z for v in обект.data.vertices]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _размер(обект):
    lo, hi = _габарит(обект)
    return [(hi[i] - lo[i]) / М for i in range(3)]


def _махни_висящите(обект) -> tuple[int, int]:
    """Връща (махнатите висящи парчета, останалите отделни парчета)."""
    import bmesh

    bm = bmesh.new()
    bm.from_mesh(обект.data)
    # Първо шевовете: вносът на glTF разцепва мрежата по шевовете на текстурата
    # и всяко парче от разгъвката излиза отделен „остров“. Без това сливане тук
    # малките парчета от самия предмет минаваха за висящи и се трият — оставаха
    # дупки, през които прозира тъмната вътрешност (черните петна по TRELLIS).
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.1 * М)
    bm.verts.ensure_lookup_table()
    видени, острови = set(), []
    for v in bm.verts:
        if v.index in видени:
            continue
        стек, остров = [v], []
        видени.add(v.index)
        while стек:
            x = стек.pop()
            остров.append(x)
            for e in x.link_edges:
                y = e.other_vert(x)
                if y.index not in видени:
                    видени.add(y.index)
                    стек.append(y)
        острови.append(остров)
    lo, hi = _габарит(обект)
    диагонал = math.dist(lo, hi) or 1.0
    всички = len(bm.verts)
    махнати = 0
    за_махане = []
    for остров in острови:
        if len(острови) == 1:
            break
        xs = [v.co for v in остров]
        d = math.dist((min(c.x for c in xs), min(c.y for c in xs), min(c.z for c in xs)),
                      (max(c.x for c in xs), max(c.y for c in xs), max(c.z for c in xs)))
        if len(остров) < 0.005 * всички and d < 0.05 * диагонал:
            за_махане += остров
            махнати += 1
    if за_махане:
        bmesh.ops.delete(bm, geom=list(set(за_махане)), context="VERTS")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(обект.data)
    bm.free()
    return махнати, len(острови) - махнати


def _махни_сянката(обект) -> int:
    """Сянката на пода от снимката: TRELLIS я прави плоча под предмета и около него.
    Махат се стените изцяло в долните 2 % от височината, които
    **гледат нагоре** (горната страна на плочата под масата — дъното на шкафа и
    капачките на краката гледат надолу и остават), или са **извън** отпечатъка
    (ръбът на плочата встрани). Вика се след мащаба, с пода на z = 0."""
    import bmesh
    from mathutils.geometry import convex_hull_2d

    bm = bmesh.new()
    bm.from_mesh(обект.data)
    zs = [v.co.z for v in bm.verts]
    if not zs:
        bm.free()
        return 0
    дъно, връх = min(zs), max(zs)
    пояс = дъно + 0.02 * (връх - дъно)
    горе = [(v.co.x, v.co.y) for v in bm.verts if v.co.z > пояс]
    if len(горе) < 10:
        bm.free()
        return 0
    обвивка = [горе[i] for i in convex_hull_2d(горе)]
    cx = sum(x for x, _ in обвивка) / len(обвивка)
    cy = sum(y for _, y in обвивка) / len(обвивка)
    обвивка = [(cx + (x - cx) * 1.01, cy + (y - cy) * 1.01) for x, y in обвивка]

    def вътре(x, y) -> bool:
        в = False
        for (x1, y1), (x2, y2) in zip(обвивка, обвивка[1:] + обвивка[:1]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                в = not в
        return в

    за_махане = []
    for f in bm.faces:
        if all(v.co.z <= пояс for v in f.verts):
            c = f.calc_center_median()
            if f.normal.z > 0.8 or not вътре(c.x, c.y):        # гледа нагоре (горната страна на плочата) или е встрани
                за_махане.append(f)
    if за_махане:
        bmesh.ops.delete(bm, geom=за_махане, context="FACES")
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    # плочата като отделно парче: почти плоско (под 3 % от височината), на пода и не
    # самият предмет — материалът на TRELLIS е двустранен и тя личи и отгоре
    bm.faces.ensure_lookup_table()
    видени, острови = set(), []
    for f in bm.faces:
        if f.index in видени:
            continue
        стек, остров = [f], []
        видени.add(f.index)
        while стек:
            x = стек.pop()
            остров.append(x)
            for e in x.edges:
                for y in e.link_faces:
                    if y.index not in видени:
                        видени.add(y.index)
                        стек.append(y)
        острови.append(остров)
    if len(острови) > 1:
        най_голям = max(острови, key=len)
        плочи = []
        for остров in острови:
            if остров is най_голям:
                continue
            zs = [v.co.z for f in остров for v in f.verts]
            if max(zs) - min(zs) < 0.03 * (връх - дъно) and min(zs) <= пояс:
                плочи += остров
        if плочи:
            bmesh.ops.delete(bm, geom=плочи, context="FACES")
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
            за_махане += плочи
    if за_махане:
        bm.to_mesh(обект.data)
    bm.free()
    return len(за_махане)


def _опрости_до(обект, най_много: int) -> int:
    """Стените (триъгълници) — най-много толкова. Връща новия им брой."""
    стени = sum(len(p.vertices) - 2 for p in обект.data.polygons)
    if най_много <= 0 or стени <= най_много:
        return стени
    for o in bpy.context.scene.objects:
        o.select_set(o is обект)
    bpy.context.view_layer.objects.active = обект
    mod = обект.modifiers.new("таван", "DECIMATE")
    mod.ratio = най_много / стени
    bpy.ops.object.modifier_apply(modifier=mod.name)
    return sum(len(p.vertices) - 2 for p in обект.data.polygons)


def _разгъни(обект) -> bool:
    """Разгъвка за модел без такава. Връща дали е направена."""
    if обект.data.uv_layers:
        return False
    for o in bpy.context.scene.objects:
        o.select_set(o is обект)
    bpy.context.view_layer.objects.active = обект
    обект.data.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.002)
    bpy.ops.object.mode_set(mode="OBJECT")
    return True


def _нормали(обект) -> None:
    for o in bpy.context.scene.objects:
        o.select_set(o is обект)
    bpy.context.view_layer.objects.active = обект
    if обект.data.has_custom_normals:
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(35.0), keep_sharp_edges=True)


def _материали(обект, max_px: int) -> int:
    по_име = {}
    for i, slot in enumerate(обект.material_slots):
        m = slot.material
        if m is None:
            continue
        ключ = m.name.split(".")[0]
        if ключ in по_име:
            slot.material = по_име[ключ]
        else:
            по_име[ключ] = m
    for img in bpy.data.images:
        if img.size[0] > max_px or img.size[1] > max_px:
            k = max_px / max(img.size)
            img.scale(max(1, int(img.size[0] * k)), max(1, int(img.size[1] * k)))
    return len(по_име)


def _изнеси(path: str) -> None:
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=False,
                              export_apply=True, export_yup=True, export_extras=True)


def main() -> None:
    a = _args()
    _внос(a.src, a.up)
    обект = _едно_тяло()
    суров = _размер(обект)
    бележки = []
    if a.turn:
        # +X на генератора → +Y в Blender = −Z в glTF (накъдето гледат всички модели)
        _завърти(обект, a.turn)
        бележки.append(f"завъртян на {a.turn}° около вертикалата (посоката на лицето от генератора)")
    преди = _размер(обект)

    # ориентация: дългата хоризонтална страна е ширината (при легло — дълбочината)
    ширина_е_по_дълга = a.width >= a.depth
    x_е_по_дълга = преди[0] >= преди[1]
    различни = abs(a.width - a.depth) > 0.15 * max(a.width, a.depth) and \
        abs(преди[0] - преди[1]) > 0.15 * max(преди[0], преди[1])
    завъртян = False
    if различни and ширина_е_по_дълга != x_е_по_дълга:
        _завърти(обект, 90)
        завъртян = True
        бележки.append("завъртян на 90° — дългата страна към ширината")

    махнати, парчета = _махни_висящите(обект)
    if махнати:
        бележки.append(f"махнати {махнати} висящи парчета")
    сред = _размер(обект)

    # мащаб по трите оси до истинските размери
    множители = [a.width / сред[0], a.depth / сред[1], a.height / сред[2]]
    обект.scale = множители
    bpy.ops.object.transform_apply(scale=True)
    # началото — в центъра на отпечатъка, на пода
    lo, hi = _габарит(обект)
    обект.location = (-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])
    bpy.ops.object.transform_apply(location=True)
    сянка = _махни_сянката(обект)
    if сянка:
        бележки.append(f"махната сянката на пода от снимката ({сянка} стени извън отпечатъка)")
        lo, hi = _габарит(обект)                       # без плочата отпечатъкът е по-малък — пак до размерите
        сега = _размер(обект)
        обект.scale = [a.width / сега[0], a.depth / сега[1], a.height / сега[2]]
        bpy.ops.object.transform_apply(scale=True)
        lo, hi = _габарит(обект)
        обект.location = (-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])
        bpy.ops.object.transform_apply(location=True)
    материали = _материали(обект, a.max_texture)
    сурови_стени = sum(len(p.vertices) - 2 for p in обект.data.polygons)
    лица = _опрости_до(обект, a.max_faces)
    if лица < сурови_стени:
        бележки.append(f"опростен от {сурови_стени} до {лица} стени")
    разгънат = _разгъни(обект)
    if разгънат:
        бележки.append("без разгъвка от генератора — направена е (Smart UV)")
    _нормали(обект)
    _изнеси(a.out)

    lods = {}
    for път, дял in ((a.lod1, 0.35), (a.lod2, 0.12)):
        if not път or лица < a.lod_from:
            continue
        копие = обект.copy()
        копие.data = обект.data.copy()
        bpy.context.collection.objects.link(копие)
        mod = копие.modifiers.new("lod", "DECIMATE")
        mod.ratio = дял
        for o in bpy.context.scene.objects:
            o.select_set(o is копие)
        bpy.context.view_layer.objects.active = копие
        bpy.ops.object.modifier_apply(modifier=mod.name)
        # опростяването изтрива тънки краища (ръб, крачета) и габаритът се свива с
        # милиметри — опростеният модел пак до размера на основния
        цел, сега = _размер(обект), _размер(копие)
        if all(сега):
            копие.scale = [ц / с for ц, с in zip(цел, сега)]
            bpy.ops.object.transform_apply(scale=True)
            lo, hi = _габарит(копие)
            копие.location = (-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2])
            bpy.ops.object.transform_apply(location=True)
        обект.hide_set(True)
        bpy.ops.export_scene.gltf(filepath=път, export_format="GLB", use_selection=True, export_yup=True,
                                  export_extras=True)
        lods[път] = len(копие.data.polygons)
        bpy.data.objects.remove(копие, do_unlink=True)
        обект.hide_set(False)

    отчет = {"generated_mm": [round(v, 1) for v in суров], "before_scale_mm": [round(v, 1) for v in сред],
             "turn": a.turn,
             "final_mm": [round(v, 1) for v in _размер(обект)], "scale": [round(k, 4) for k in множители],
             "rotated": завъртян, "removed_parts": махнати, "parts": парчета, "faces": лица,
             "raw_faces": сурови_стени, "uv_made": разгънат, "materials": материали,
             "lods": lods, "notes": бележки}
    print("NORMALIZE_REPORT " + json.dumps(отчет, ensure_ascii=False))


if __name__ == "__main__":
    main()
