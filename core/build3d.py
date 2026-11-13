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
from shapely.geometry import LineString, Point, Polygon, box

from core.geometry import detect_rooms, outer_boundary, wall_joined, wall_lines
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
    """Всички стени като едно тяло, с изрязани отвори.

    Стените са продължени в ъглите и слети в едно тяло — така в ъглите
    няма дупка отвън, а на снадките няма две застъпени лица (трептят и се
    виждат като черта)."""
    solids = [_prism(wall_joined(project, wall), 0.0, project.wall_height(wall))
              for wall in project.walls]
    walls = trimesh.boolean.union(solids, engine="manifold") if len(solids) > 1 else solids[0]

    for wall in project.walls:
        height = project.wall_height(wall)
        for opening in project.openings_of(wall.id):
            cutter = _prism(
                opening_footprint(wall, opening, CUT_MARGIN_MM),
                opening.sill_mm,
                min(opening.top_mm, height),
            )
            walls = walls.difference(cutter, engine="manifold")

    walls.visual = trimesh.visual.TextureVisuals(material=MAT_WALL())
    return walls


def build_slab(project: Project) -> trimesh.Trimesh:
    """Подова плоча под целия апартамент."""
    slab = _prism(outer_boundary(project), -project.slab_mm, 0.0)
    slab.visual = trimesh.visual.TextureVisuals(material=MAT_SLAB())
    return slab


# Сухите стаи получават избраната настилка, мокрите и проходните — плочки.
МОКРИ = {"bath", "kitchen", "hall", "storage", "balcony"}


def build_room_floors(project: Project) -> dict[str, trimesh.Trimesh]:
    """Настилката на всяка стая: плоскост 3 мм над плочата, с UV в метри.

    Плочата е без UV — текстура върху нея не се рисува. Затова всяка стая
    има своя настилка, а огледът избира кое къде: паркет в дневната и
    спалнята, гранитогрес в банята, кухнята и антрето."""
    from core.furnish import room_kind

    out = {}
    for room in detect_rooms(project):
        върхове, лица = trimesh.creation.triangulate_polygon(room.polygon)
        mesh = trimesh.Trimesh(np.column_stack([върхове, np.full(len(върхове), 3.0)]),
                               лица, process=False)
        mesh.visual = trimesh.visual.TextureVisuals(
            uv=върхове / 1000.0, material=_material("Настилка", (0.72, 0.70, 0.67, 1.0), roughness=0.8))
        вид = room_kind(room.name)
        out[f"Настилка__{room.room_id}__{'мокра' if вид in МОКРИ else 'суха'}"] = mesh
    return out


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


# --- дограма и первази -----------------------------------------------------
#
# Отвор със стъкло в него не се чете като прозорец: окото търси рамката,
# делителите на крилата и дъската отдолу. Вратата — касата. А там, където
# стената среща пода, в истински апартамент има перваз. Размерите са
# обичайните за PVC дограма и МДФ каси, не от чертежа — чертежът дава
# само отворите.

РАМКА_MM = 60.0            # лице на рамката на прозореца
РАМКА_ДЪЛБОЧИНА_MM = 70.0  # профилът, колкото е дебел в стената
ДЕЛИТЕЛ_MM = 70.0
КРИЛО_ДО_MM = 950.0        # по-широк прозорец се дели на крила
ДЪСКА_MM = 20.0            # подпрозоречната дъска
ДЪСКА_НАВЪН_MM = 30.0      # колко излиза пред стената
КАСА_MM = 40.0
КАСА_НАВЪН_MM = 12.0       # касата покрива ръба на мазилката от двете страни
ПЕРВАЗ_В_MM = 60.0
ПЕРВАЗ_Д_MM = 12.0
ПРАГ_MM = 8.0
# ключ на 1,1 м до вратата, на 15 см от касата; контакт на 30 см от пода
КЛЮЧ_В_MM = 1100.0
КЛЮЧ_ОТ_КАСАТА_MM = 150.0
КОНТАКТ_В_MM = 300.0
ПЛАСТИНА_MM = (80.0, 80.0, 10.0)      # широчина, височина, дебелина

MAT_JOINERY = lambda: _material("Дограма", (0.93, 0.93, 0.92, 1.0), roughness=0.45)


def _по_стената(wall: Wall, от: float, до: float, дебелина: float,
                навън: float = 0.0, нормала=None) -> Polygon:
    """Правоъгълник в план от `от` до `до` мм по оста на стената, с дадена
    дебелина напречно, изместен с `навън` мм по `нормала`."""
    a, b = _point_along(wall, от), _point_along(wall, до)
    if навън and нормала is not None:
        a = (a[0] + нормала[0] * навън, a[1] + нормала[1] * навън)
        b = (b[0] + нормала[0] * навън, b[1] + нормала[1] * навън)
    return LineString([a, b]).buffer(дебелина / 2.0, cap_style="flat", join_style="mitre")


def _навътре(project: Project, wall: Wall, opening: Opening, стаи) -> tuple[float, float] | None:
    """Към коя страна на стената е жилището — не балконът и не навън."""
    from core.furnish import room_kind

    dx, dy = _direction(wall)
    център = _point_along(wall, opening.offset_mm)
    for нормала in ((-dy, dx), (dy, -dx)):
        проба = Point(център[0] + нормала[0] * (wall.thickness_mm / 2 + 200),
                      център[1] + нормала[1] * (wall.thickness_mm / 2 + 200))
        if any(стая.polygon.contains(проба) and room_kind(стая.name) != "balcony" for стая in стаи):
            return нормала
    return None


def _към_балкона(project: Project, wall: Wall, opening: Opening, стаи) -> bool:
    from core.furnish import room_kind

    следа = opening_footprint(wall, opening, 200.0)
    return any(room_kind(стая.name) == "balcony" and следа.intersects(стая.polygon) for стая in стаи)


def build_joinery(project: Project) -> trimesh.Trimesh | None:
    """Рамки и делители на прозорците, дъски под тях и каси на вратите."""
    стаи = detect_rooms(project)
    части: list[trimesh.Trimesh] = []
    for wall in project.walls:
        for o in project.openings_of(wall.id):
            ляво, дясно = o.offset_mm - o.width_mm / 2, o.offset_mm + o.width_mm / 2
            долу, горе = o.sill_mm, min(o.top_mm, project.wall_height(wall))
            if o.kind == "window" or (o.kind == "door" and _към_балкона(project, wall, o, стаи)):
                # PVC рамка в средата на стената, където е и стъклото
                д = РАМКА_ДЪЛБОЧИНА_MM
                части += [_prism(_по_стената(wall, ляво, ляво + РАМКА_MM, д), долу, горе),
                          _prism(_по_стената(wall, дясно - РАМКА_MM, дясно, д), долу, горе),
                          _prism(_по_стената(wall, ляво, дясно, д), горе - РАМКА_MM, горе)]
                if o.kind == "window":
                    части.append(_prism(_по_стената(wall, ляво, дясно, д), долу, долу + РАМКА_MM))
                    крила = max(1, math.ceil(o.width_mm / КРИЛО_ДО_MM))
                    for k in range(1, крила):
                        x = ляво + o.width_mm * k / крила
                        части.append(_prism(_по_стената(wall, x - ДЕЛИТЕЛ_MM / 2, x + ДЕЛИТЕЛ_MM / 2, д),
                                            долу, горе))
                    нормала = _навътре(project, wall, o, стаи)
                    if нормала is not None and долу > 0:
                        # от рамката до 3 см пред лицето на стената
                        от_оста = д / 2
                        до_лицето = wall.thickness_mm / 2 + ДЪСКА_НАВЪН_MM
                        дъска = _по_стената(wall, ляво - 40.0, дясно + 40.0, до_лицето - от_оста,
                                            навън=(от_оста + до_лицето) / 2, нормала=нормала)
                        части.append(_prism(дъска, долу - ДЪСКА_MM, долу))
            elif o.kind == "door":
                д = wall.thickness_mm + 2 * КАСА_НАВЪН_MM
                части += [_prism(_по_стената(wall, ляво, ляво + КАСА_MM, д), 0.0, горе),
                          _prism(_по_стената(wall, дясно - КАСА_MM, дясно, д), 0.0, горе),
                          _prism(_по_стената(wall, ляво, дясно, д), горе - КАСА_MM, горе),
                          # прагът: там, където настилките на две стаи се срещат
                          _prism(_по_стената(wall, ляво + КАСА_MM, дясно - КАСА_MM,
                                             wall.thickness_mm + 20.0), 0.0, ПРАГ_MM)]
    if not части:
        return None
    дограма = trimesh.util.concatenate(части)
    дограма.visual = trimesh.visual.TextureVisuals(material=MAT_JOINERY())
    return дограма


def _пластина(wall: Wall, по_оста: float, нормала, височина: float) -> trimesh.Trimesh:
    """Ключ или контакт: пластина върху лицето на стената."""
    ш, в, д = ПЛАСТИНА_MM
    отстояние = wall.thickness_mm / 2 + д / 2
    return _prism(_по_стената(wall, по_оста - ш / 2, по_оста + ш / 2, д,
                              навън=отстояние, нормала=нормала),
                  височина - в / 2, височина + в / 2)


def build_switches(project: Project) -> trimesh.Trimesh | None:
    """Ключовете до вратите и по един контакт в стая.

    Ключът е от страната на стаята, до касата, откъдето има стена — не в
    ъгъла и не върху друг отвор. Контактът е на стената срещу вратата. И
    двете са дребни, но стена без нито един ключ издава, че стаята е
    модел, а не жилище."""
    from shapely.ops import unary_union

    from core.furnish import room_kind

    стаи = detect_rooms(project)
    отвори = unary_union([opening_footprint(w, o, 80.0) for w in project.walls
                          for o in project.openings_of(w.id)])
    части: list[trimesh.Trimesh] = []
    for wall in project.walls:
        dx, dy = _direction(wall)
        for o in project.openings_of(wall.id):
            if o.kind == "window":
                continue
            for нормала in ((-dy, dx), (dy, -dx)):
                проба = Point(*_point_along(wall, o.offset_mm))
                проба = Point(проба.x + нормала[0] * (wall.thickness_mm / 2 + 300),
                              проба.y + нормала[1] * (wall.thickness_mm / 2 + 300))
                стая = next((с for с in стаи if с.polygon.contains(проба)), None)
                if стая is None or room_kind(стая.name) == "balcony":
                    continue
                for знак in (1, -1):
                    по_оста = o.offset_mm + знак * (o.width_mm / 2 + КЛЮЧ_ОТ_КАСАТА_MM + ПЛАСТИНА_MM[0] / 2)
                    if not 150.0 < по_оста < wall.length_mm - 150.0:
                        continue
                    точка = Point(*_point_along(wall, по_оста))
                    лице = Point(точка.x + нормала[0] * (wall.thickness_mm / 2 + 20),
                                 точка.y + нормала[1] * (wall.thickness_mm / 2 + 20))
                    if not стая.polygon.contains(лице) or отвори.contains(лице):
                        continue
                    части.append(_пластина(wall, по_оста, нормала, КЛЮЧ_В_MM))
                    break
    # контакт: по средата на най-дългата стена без отвор във всяка стая
    for стая in стаи:
        if room_kind(стая.name) == "balcony":
            continue
        най = None
        for wall in project.walls:
            dx, dy = _direction(wall)
            for нормала in ((-dy, dx), (dy, -dx)):
                по_оста = wall.length_mm / 2
                точка = Point(*_point_along(wall, по_оста))
                лице = Point(точка.x + нормала[0] * (wall.thickness_mm / 2 + 20),
                             точка.y + нормала[1] * (wall.thickness_mm / 2 + 20))
                if not стая.polygon.contains(лице) or отвори.distance(лице) < 300.0:
                    continue
                if най is None or wall.length_mm > най[0].length_mm:
                    най = (wall, по_оста, нормала)
        if най:
            части.append(_пластина(най[0], най[1], най[2], КОНТАКТ_В_MM))
    if not части:
        return None
    ключове = trimesh.util.concatenate(части)
    ключове.visual = trimesh.visual.TextureVisuals(material=MAT_JOINERY())
    return ключове


def build_skirting(project: Project) -> trimesh.Trimesh | None:
    """Первазът по стените на всяка стая, прекъснат на вратите."""
    from shapely.ops import unary_union

    from core.furnish import room_kind

    врати = [opening_footprint(w, o, 300.0) for w in project.walls
             for o in project.openings_of(w.id) if o.kind != "window"]
    сянка = unary_union(врати) if врати else None
    части = []
    for стая in detect_rooms(project):
        # балконът е без перваз; банята е облицована с плочки до тавана
        if room_kind(стая.name) in ("balcony",) + ОБЛИЦОВАНИ:
            continue
        пръстен = стая.polygon.difference(стая.polygon.buffer(-ПЕРВАЗ_Д_MM, join_style="mitre"))
        if сянка is not None:
            пръстен = пръстен.difference(сянка)
        for парче in getattr(пръстен, "geoms", [пръстен]):
            if парче.is_empty or парче.area < 1.0:
                continue
            части.append(_prism(парче, 3.0, 3.0 + ПЕРВАЗ_В_MM))
    if not части:
        return None
    первази = trimesh.util.concatenate(части)
    первази.visual = trimesh.visual.TextureVisuals(material=MAT_JOINERY())
    return первази


# --- плочки в банята ----------------------------------------------------------
#
# Банята е облицована до тавана: плочките са слой върху лицето на стената,
# 6 мм навътре, без вратите и прозорците. UV е в метри — u по стената, v
# нагоре — за да лежи фугата хоризонтално и плочата да е в истински размер.
# Коя плочка е, решава огледът по стила (`data/materials.json` → bath).

ОБЛИЦОВАНИ = ("bath",)
ПЛОЧКИ_MM = 6.0


def _лице_на_стената(начало, край, навътре, височина: float, дупки) -> trimesh.Trimesh | None:
    """Плоскост по една стена на стаята: (u, v) правоъгълник без дупките,
    вдигнат в 3D, лицето навътре, UV в метри."""
    from shapely.geometry import box

    дължина = math.dist(начало, край)
    лист = box(0.0, 0.0, дължина, височина)
    for u0, u1, v0, v1 in дупки:
        лист = лист.difference(box(u0, v0, u1, v1))
    if лист.is_empty or лист.area < 1.0:
        return None
    ux, uy = (край[0] - начало[0]) / дължина, (край[1] - начало[1]) / дължина
    части = []
    for парче in getattr(лист, "geoms", [лист]):
        върхове, лица = trimesh.creation.triangulate_polygon(парче)
        xyz = np.column_stack([
            начало[0] + ux * върхове[:, 0] + навътре[0] * ПЛОЧКИ_MM,
            начало[1] + uy * върхове[:, 0] + навътре[1] * ПЛОЧКИ_MM,
            върхове[:, 1]])
        mesh = trimesh.Trimesh(xyz, лица, process=False)
        # лицето — към стаята
        if len(mesh.faces) and np.dot(mesh.face_normals[0][:2], навътре) < 0:
            mesh.faces = mesh.faces[:, ::-1]
        mesh.visual = trimesh.visual.TextureVisuals(uv=върхове / 1000.0)
        части.append(mesh)
    return trimesh.util.concatenate(части) if части else None


def build_bath_tiles(project: Project) -> dict[str, trimesh.Trimesh]:
    """Плочките по стените на всяка баня: „Плочки__<стая>"."""
    from core.furnish import _openings_of, room_kind, wall_segments

    out = {}
    for стая in detect_rooms(project):
        if room_kind(стая.name) not in ОБЛИЦОВАНИ:
            continue
        отвори = _openings_of(project, стая)
        части = []
        for начало, край in wall_lines(стая):              # плочки — само по истински стени
            дължина = math.dist(начало, край)
            if дължина < 1.0:
                continue
            ux, uy = (край[0] - начало[0]) / дължина, (край[1] - начало[1]) / дължина
            навътре = next((n for n in ((-uy, ux), (uy, -ux))
                            if стая.polygon.contains(Point((начало[0] + край[0]) / 2 + n[0] * 50,
                                                           (начало[1] + край[1]) / 2 + n[1] * 50))), None)
            if навътре is None:
                continue
            стена = LineString([начало, край])
            дупки = []
            for о in отвори:
                if стена.distance(Point(о.център)) > о.лице + 30.0:
                    continue
                c = (о.център[0] - начало[0]) * ux + (о.център[1] - начало[1]) * uy
                дупки.append((c - о.широчина / 2, c + о.широчина / 2, о.долу, о.горе))
            лице = _лице_на_стената(начало, край, навътре, project.ceiling_mm, дупки)
            if лице is not None:
                части.append(лице)
        if части:
            mesh = trimesh.util.concatenate(части)
            mesh.visual = trimesh.visual.TextureVisuals(
                uv=np.vstack([ч.visual.uv for ч in части]),
                material=_material("Плочки", (0.9, 0.89, 0.87, 1.0), roughness=0.35))
            out[f"Плочки__{стая.room_id}"] = mesh
    return out


def bath_tile_area_m2(project: Project) -> dict[str, dict[str, float]]:
    """Площта за плочки на всяка баня: стени (без отворите) и под."""
    out = {}
    for име, mesh in build_bath_tiles(project).items():
        стая = next(r for r in detect_rooms(project) if r.room_id == име.split("__")[1])
        out[стая.room_id] = {"walls": round(float(mesh.area) / 1e6, 2), "floor": round(стая.area_m2, 2)}
    return out


# --- облицовка на акцентната стена ---------------------------------------
#
# Това, което прави хола от снимката „дизайн", а не подредени мебели, е
# едната стена: ламели по цялата ѝ височина. Такъв слой не е боя и не е
# предмет — той е **облицовка**, продава се на квадратен метър и се лепи
# върху готовата стена. Затова тук не се пипат стените: слага се тънка
# плоскост върху лицето на избраната стена, а върху нея — летвите.
#
# Геометрията се изнася винаги. Кое покритие е избрано решава огледът:
# скрива и двата слоя за „боя", показва само плоскостта за плочи и
# показва и летвите за ламперия.

ОБЛИЦОВКА_MM = 18.0      # дебелина на самата плоскост
ЛЕТВА_MM = 22.0          # дебелина на летвата над нея
# като акустичните ламелни панели: летва 27 мм, фуга 15 мм към филца — дървото
# е две трети от стената, а не райе половин на половин
ЛЕТВА_ШИР_MM = 27.0      # широчина на летвата
ЛЕТВА_СТЪПКА_MM = 42.0   # от ос до ос
НАЙ_КЪСА_MM = 1600.0     # по-къса стена не става за акцент


def _отвори_в_план(project: Project) -> list[Polygon]:
    """Стъпките на всички отвори в план — за да не се облицова прозорец."""
    следи = []
    for wall in project.walls:
        for opening in project.openings_of(wall.id):
            следи.append(opening_footprint(wall, opening, CUT_MARGIN_MM))
    return следи


# Акцентната стена е за стаите, в които се живее. На балкона тя стърчи от
# фасадата, в килера никой не я гледа, а в кухнята и банята дървените
# ламели заставаха точно зад плота и мивката — там стената е за пръски.
БЕЗ_ОБЛИЦОВКА = {"balcony", "storage", "kitchen", "bath"}


# Ламелите не отиват на най-дългата стена, а там, където ги слага
# проектантът. В спалнята — зад таблата на леглото: плътна стена без врата,
# с място за леглото и двете нощни шкафчета и с дълбочина за леглото пред
# нея. В дневната — медийната стена зад телевизора: онази, пред която
# стаята е най-дълбока, защото оттам гледа диванът. Мебелировачът после
# слага леглото и телевизора точно пред облицовката (`bed_wall`,
# `media_wall`). Дневната с кухня и антрето — както досега, по дължина.
ЛЕГЛО_С_ШКАФЧЕТА_MM = 2700.0   # 160 см легло, две шкафчета и луфт
ЛЕГЛО_НАВЪТРЕ_MM = 2800.0      # леглото и проход пред него
МЕДИЙНА_MM = 2400.0            # телевизор с шкаф и стена около тях
МЕДИЙНА_НАВЪТРЕ_MM = 3000.0    # колкото трябва до дивана отсреща


def _дълбочина_пред(polygon: Polygon, точка, навътре) -> float:
    """Колко има от точката на стената до срещуположната — по нормалата."""
    начало = (точка[0] + навътре[0] * 5.0, точка[1] + навътре[1] * 5.0)
    край = (точка[0] + навътре[0] * 30000.0, точка[1] + навътре[1] * 30000.0)
    пресечено = LineString([начало, край]).intersection(polygon)
    if пресечено.is_empty:
        return 0.0
    парчета = list(getattr(пресечено, "geoms", [пресечено]))
    return min(парчета, key=lambda p: p.distance(Point(начало))).length


def _оценка_за_акцент(вид: str, дължина: float, дълбоко: float, с_врата: bool) -> tuple:
    """Колкото по-голяма, толкова по-вероятно проектантът да облицова тук."""
    if вид == "bedroom":
        годно = дължина >= ЛЕГЛО_С_ШКАФЧЕТА_MM and дълбоко >= ЛЕГЛО_НАВЪТРЕ_MM
        return (годно, not с_врата, дължина)
    if вид == "living":
        годно = дължина >= МЕДИЙНА_MM and дълбоко >= МЕДИЙНА_НАВЪТРЕ_MM
        return (годно, round(дълбоко, -2), дължина)
    return (True, дължина)


def проектен_участък(project: Project, room):
    """Отсечката, която поема облицовката — стената, която проектантът
    би облицовал (`_оценка_за_акцент`), а при равни — най-дългата.

    Изискването „стена без никакъв отвор" отпадаше точно там, където
    облицовката е най-нужна: в дневната всяка стена има прозорец или
    врата. А ламелите и в действителност не минават през прозорец — те
    тръгват от ъгъла и свършват до него.

    Затова от всяка стена се изваждат следите на отворите и се гледат
    останалите парчета. Връща (център, посока, навътре, дължина) в
    милиметри, или ``None``.
    """
    from shapely.ops import unary_union

    from core.furnish import кухня_в_дневната, room_kind, wall_segments

    вид = room_kind(room.name)
    if вид in БЕЗ_ОБЛИЦОВКА:
        return None
    if кухня_в_дневната(room.name):
        вид = "other"            # кухненската редица първа взима стена

    отвори = _отвори_в_план(project)
    сянка = unary_union(отвори) if отвори else None
    врати = [opening_footprint(wall, opening, CUT_MARGIN_MM)
             for wall in project.walls for opening in project.openings_of(wall.id)
             if opening.kind != "window"]
    най_добро, най_оценка = None, None
    for segment in wall_segments(room.polygon, room.open_edges):
        линия = LineString([segment.start, segment.end])
        с_врата = any(линия.distance(врата) < 30.0 for врата in врати)
        останало = линия.difference(сянка) if сянка is not None else линия
        парчета = ([останало] if останало.geom_type == "LineString"
                   else list(getattr(останало, "geoms", [])))
        for парче in парчета:
            if парче.is_empty or парче.length < НАЙ_КЪСА_MM:
                continue
            (x1, y1), (x2, y2) = парче.coords[0], парче.coords[-1]
            център = ((x1 + x2) / 2, (y1 + y2) / 2)
            оценка = _оценка_за_акцент(вид, парче.length,
                                       _дълбочина_пред(room.polygon, център, segment.inward), с_врата)
            if най_оценка is None or оценка > най_оценка:
                посока = ((x2 - x1) / парче.length, (y2 - y1) / парче.length)
                най_добро, най_оценка = (център, посока, segment.inward, парче.length), оценка
    return най_добро


def _лежаща_плоча(център, посока, навътре, отстояние: float,
                  дебелина: float, широчина: float) -> Polygon:
    """Правоъгълник в план: по посока, изместен на `отстояние` навътре."""
    ос = (център[0] + навътре[0] * отстояние, център[1] + навътре[1] * отстояние)
    половин = широчина / 2
    краища = [(ос[0] - посока[0] * половин, ос[1] - посока[1] * половин),
              (ос[0] + посока[0] * половин, ос[1] + посока[1] * половин)]
    return LineString(краища).buffer(дебелина / 2, cap_style="flat",
                                     join_style="mitre")


def build_cladding(project: Project) -> tuple:
    """Плоскостта и летвите по акцентния участък на всяка стая.

    Връща двете мрежи: (облицовка, ламели), или (None, None) — стая без
    достатъчно дълъг чист участък няма къде да ги сложи.
    """
    плоскости, летви = [], []
    for room in detect_rooms(project):
        участък = проектен_участък(project, room)
        if участък is None:
            continue
        център, посока, навътре, дължина = участък
        height = project.ceiling_mm
        широко = дължина - 60.0

        плоскости.append(_prism(
            _лежаща_плоча(център, посока, навътре, ОБЛИЦОВКА_MM / 2,
                          ОБЛИЦОВКА_MM, широко),
            0.0, height))

        брой = max(2, int(широко // ЛЕТВА_СТЪПКА_MM))
        стъпка = широко / брой
        за_летва = ОБЛИЦОВКА_MM + ЛЕТВА_MM / 2
        for номер in range(брой + 1):
            дял = номер * стъпка - широко / 2
            изместен = (център[0] + посока[0] * дял, център[1] + посока[1] * дял)
            летви.append(_prism(
                _лежаща_плоча(изместен, посока, навътре, за_летва,
                              ЛЕТВА_MM, ЛЕТВА_ШИР_MM),
                0.0, height))

    if not плоскости:
        return None, None
    облицовка = trimesh.util.concatenate(плоскости)
    облицовка.visual = trimesh.visual.TextureVisuals(material=MAT_WALL())
    ламели = trimesh.util.concatenate(летви)
    ламели.visual = trimesh.visual.TextureVisuals(material=MAT_WALL())
    return облицовка, ламели


# --- гърбът на кухнята -------------------------------------------------------
#
# Между плота и горните шкафове стената е за пръски — затова в проектите
# там винаги има плочка, обикновено същата като в банята (мрамор с гланц
# или сатен). Гърбът зависи от мебелите: върви зад долните модули и
# печката, от горния ръб на плота до дъното на горните шкафове (без тях —
# 60 см), и не минава през прозорец или врата. Хладилникът е висок — зад
# него няма гръб.
ГРЪБ_ЗАД = {"kitchen_run", "stove"}
ГРЪБ_БЕЗ_ГОРНИ_MM = 600.0
ГРЪБ_ПРОЦЕП_MM = 120.0        # по-малка пролука между модулите се запълва
ГРЪБ_ОТ_СТЕНАТА_MM = 4.0      # плочката е върху мазилката


def гръб_на_плота(project: Project, catalogue, placements) -> list[dict]:
    """Участъците на гърба: [{room, a, b, inward, bottom, top}] в мм, в плана.

    `a` и `b` са по лицето на стената (с ГРЪБ_ОТ_СТЕНАТА_MM навътре), `bottom`
    и `top` — височини от пода."""
    from core.furnish import wall_segments

    стаи = {r.room_id: r for r in detect_rooms(project)}
    по_стена: dict[tuple, dict] = {}
    for p in placements:
        item = catalogue.get(p.item_id)
        if item is None or item.category not in ГРЪБ_ЗАД or p.room_id not in стаи:
            continue
        стая = стаи[p.room_id]
        ъгъл = math.radians(p.rotation_deg)
        напред = (-math.sin(ъгъл), math.cos(ъгъл))
        дясно = (math.cos(ъгъл), math.sin(ъгъл))
        гръб = (p.centre_mm[0] - напред[0] * item.depth_mm / 2, p.centre_mm[1] - напред[1] * item.depth_mm / 2)
        стена = min((s for s in wall_segments(стая.polygon, стая.open_edges)
                     if s.inward[0] * напред[0] + s.inward[1] * напред[1] > 0.95),
                    key=lambda s: LineString([s.start, s.end]).distance(Point(гръб)), default=None)
        if стена is None or LineString([стена.start, стена.end]).distance(Point(гръб)) > 200.0:
            continue                      # модулът не е до стена — островът няма гръб
        краища = sorted(стена.project((гръб[0] + дясно[0] * знак * item.width_mm / 2,
                                       гръб[1] + дясно[1] * знак * item.width_mm / 2)) for знак in (-1, 1))
        ключ = (p.room_id, tuple(round(v) for v in стена.start), tuple(round(v) for v in стена.end))
        ред = по_стена.setdefault(ключ, {"стена": стена, "room": p.room_id, "парчета": [], "плот": 0.0})
        ред["парчета"].append((max(0.0, краища[0]), min(стена.length, краища[1])))
        ред["плот"] = max(ред["плот"], p.elevation_mm + item.height_mm * p.scale_z)

    out = []
    for ред in по_стена.values():
        стена = ред["стена"]
        линия = LineString([стена.start, стена.end])
        долу = ред["плот"]
        горни = [p.elevation_mm for p in placements
                 if p.room_id == ред["room"] and catalogue.get(p.item_id) is not None
                 and catalogue.get(p.item_id).category == "kitchen_upper"
                 and p.footprint is not None and p.footprint.distance(линия) < 200.0]
        горе = min(горни) if горни else долу + ГРЪБ_БЕЗ_ГОРНИ_MM
        горе = min(горе, project.ceiling_mm)
        if горе - долу < 150.0:
            continue
        # пролуките между модулите — запълнени; отворите — изрязани
        слети = []
        for от, до in sorted(ред["парчета"]):
            if слети and от - слети[-1][1] < ГРЪБ_ПРОЦЕП_MM:
                слети[-1][1] = max(слети[-1][1], до)
            else:
                слети.append([от, до])
        дупки = []
        for wall in project.walls:
            for o in project.openings_of(wall.id):
                if o.sill_mm >= горе or min(o.top_mm, project.wall_height(wall)) <= долу:
                    continue
                следа = opening_footprint(wall, o, CUT_MARGIN_MM)
                if следа.distance(линия) > 30.0:
                    continue
                точки = [стена.project(c) for c in следа.exterior.coords]
                дупки.append((min(точки) - 20.0, max(точки) + 20.0))
        for от, до in слети:
            парчета = [(от, до)]
            for д_от, д_до in дупки:
                парчета = [q for a, b in парчета
                           for q in ((a, min(b, д_от)), (max(a, д_до), b)) if q[1] - q[0] > 1.0]
            for a, b in парчета:
                if b - a < 150.0:
                    continue
                out.append({"room": ред["room"],
                            "a": стена.at(a, ГРЪБ_ОТ_СТЕНАТА_MM), "b": стена.at(b, ГРЪБ_ОТ_СТЕНАТА_MM),
                            "inward": стена.inward, "bottom": долу, "top": горе})
    return out


def гръб_за_огледа(участъци: list[dict]) -> list[dict]:
    """Същите участъци в координатите на glTF (метри, Y нагоре, Z = −y)."""
    return [{"room": у["room"],
             "a": [у["a"][0] / 1000.0, -у["a"][1] / 1000.0],
             "b": [у["b"][0] / 1000.0, -у["b"][1] / 1000.0],
             "inward": [у["inward"][0], -у["inward"][1]],
             "bottom": у["bottom"] / 1000.0, "top": у["top"] / 1000.0} for у in участъци]


def cladding_footprints(project: Project) -> dict[str, Polygon]:
    """Отпечатъкът на облицовката (плоскост + летви) във всяка стая.

    Разполагането го ползва като мебел: нищо не влиза в ламелите, а
    окачените неща стоят пред тях. Геометрията е същата като на
    `build_cladding`, за да не се разминат двете.
    """
    дебелина = ОБЛИЦОВКА_MM + ЛЕТВА_MM
    out = {}
    for room in detect_rooms(project):
        участък = проектен_участък(project, room)
        if участък is None:
            continue
        център, посока, навътре, дължина = участък
        out[room.room_id] = _лежаща_плоча(център, посока, навътре,
                                          дебелина / 2, дебелина, дължина - 60.0)
    return out


def cladding_area_m2(project: Project) -> float:
    """Колко квадрата облицовка иска апартаментът — за сметката."""
    общо = 0.0
    for room in detect_rooms(project):
        участък = проектен_участък(project, room)
        if участък is not None:
            общо += (участък[3] - 60.0) * project.ceiling_mm / 1e6
    return round(общо, 2)


ПЕРВАЗ_MM = 100.0       # вътрешният перваз на борда, на който лежи лентата
ПЕРВАЗ_ДЕБЕЛИНА_MM = 40.0
ЛЕНТА_ШИР_MM = 12.0
ТОПЛО = np.array([255, 196, 120])  # цветът на ореола от лента 2800 K


def _ореол(поле: Polygon, ширина: float, z: float) -> trimesh.Trimesh:
    """Светлото петно по тавана над нишата — от ръба навътре избледнява.

    Лентата свети нагоре и огрява ивица от тавана до себе си. Огледът не
    може да го изчисли без много скъпи сенки, затова ивицата се носи
    готова: върховете по ръба са топли, вътрешните са черни, а огледът я
    рисува с добавяне — черното не добавя нищо.
    """
    вътрешно = поле.buffer(-ширина, join_style="mitre")
    пръстен = поле.difference(вътрешно) if not вътрешно.is_empty else поле
    върхове, лица = trimesh.creation.triangulate_polygon(пръстен)
    ръб = поле.exterior
    from shapely import distance, points

    разстояние = distance(ръб, points(върхове))
    сила = np.clip(1.0 - разстояние / ширина, 0.0, 1.0) ** 1.6
    mesh = trimesh.Trimesh(np.column_stack([върхове, np.full(len(върхове), z)]),
                           лица[:, ::-1], process=False)
    цветове = np.column_stack([np.outer(сила, ТОПЛО), np.full(len(върхове), 255)])
    mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=цветове.astype(np.uint8))
    return mesh


def _ореол_навън(остров: Polygon, ширина: float, z: float) -> trimesh.Trimesh:
    """Светлото по тавана около плаващия остров — от ръба му навън избледнява.

    Лентата е на горния ръб на острова и свети нагоре и навън: огрява
    ивица от тавана около него. Като `_ореол`, но в обратната посока."""
    from shapely import distance, points

    пръстен = остров.buffer(ширина, join_style="mitre").difference(остров)
    върхове, лица = trimesh.creation.triangulate_polygon(пръстен)
    разстояние = distance(остров.exterior, points(върхове))
    # по-бавно от нишата: островът закрива от погледа най-светлата ивица до себе си
    сила = np.clip(1.0 - разстояние / ширина, 0.0, 1.0) ** 1.2
    mesh = trimesh.Trimesh(np.column_stack([върхове, np.full(len(върхове), z)]),
                           лица[:, ::-1], process=False)
    цветове = np.column_stack([np.outer(сила, ТОПЛО), np.full(len(върхове), 255)])
    mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=цветове.astype(np.uint8))
    return mesh


# летвите под острова — като на стената: 27 мм през 42 мм, по дългата страна
ТАВАН_ЛЕТВА_MM = (27.0, 18.0, 42.0)


def _ламели_под(остров: Polygon, z_дъно: float):
    """Дъбовите летви под острова: успоредни на дългата му страна,
    отрязани от контура му; отгоре — тъмният филц."""
    import math

    from shapely import affinity

    кутия = остров.minimum_rotated_rectangle
    ъгли = list(кутия.exterior.coords)[:4]
    дълга = max(((ъгли[i], ъгли[(i + 1) % 4]) for i in range(4)), key=lambda s: math.dist(*s))
    ъгъл = math.degrees(math.atan2(дълга[1][1] - дълга[0][1], дълга[1][0] - дълга[0][0]))
    център = остров.centroid
    изправен = affinity.rotate(остров, -ъгъл, origin=център)
    x0, y0, x1, y1 = изправен.bounds
    ширина, дебелина, стъпка = ТАВАН_ЛЕТВА_MM
    летви = []
    y = y0 + стъпка / 2
    while y < y1:
        ивица = box(x0, y - ширина / 2, x1, y + ширина / 2).intersection(изправен.buffer(-10.0))
        for парче in ([ивица] if ивица.geom_type == "Polygon" else list(getattr(ивица, "geoms", []))):
            if парче.area > 1000.0:
                летви.append(_prism(affinity.rotate(парче, ъгъл, origin=център), z_дъно - дебелина, z_дъно))
        y += стъпка
    филц = _prism(остров.buffer(-8.0, join_style="mitre"), z_дъно - 2.0, z_дъно)
    return летви, филц


def build_ceiling(project: Project) -> dict[str, trimesh.Trimesh]:
    """Таванът и окаченият борд с лентата.

    * „Таван" — плочата над целия апартамент; огледът я показва само
      при разходка, отгоре пречи;
    * „Окачен таван" — бордът по периметъра, спуснат с ``drop_mm``, с
      тънък перваз навътре, на който лежи лентата;
    * „LED лента" — самата лента, огледът я пали нощем;
    * „Ореол" — светлото петно по тавана над нея.
    """
    from core.ceiling import ниши

    таван = project.ceiling_mm
    out = {}
    плоча = _prism(outer_boundary(project), таван, таван + 30.0)
    плоча.visual = trimesh.visual.TextureVisuals(material=_material("Таван", (0.93, 0.92, 0.90, 1.0)))
    out["Таван"] = плоча

    бордове, ленти, ореоли = [], [], []
    for ниша in ниши(project, "cove").values():
        низ = таван - ниша.спускане_mm
        куфар = ниша.поле.buffer(ПЕРВАЗ_MM, join_style="mitre")
        # куфарът стига до тавана; первазът е нисък и остава отворен отгоре
        бордове.append(_prism(ниша.борд.difference(куфар).buffer(0), низ, таван))
        бордове.append(_prism(куфар.difference(ниша.поле), низ, низ + ПЕРВАЗ_ДЕБЕЛИНА_MM))
        по_средата = ниша.поле.buffer(ПЕРВАЗ_MM / 2, join_style="mitre")
        лента = по_средата.difference(по_средата.buffer(-ЛЕНТА_ШИР_MM, join_style="mitre"))
        ленти.append(_prism(лента, низ + ПЕРВАЗ_ДЕБЕЛИНА_MM, низ + ПЕРВАЗ_ДЕБЕЛИНА_MM + 6.0))
        ореоли.append(_ореол(ниша.поле, ниша.ореол_mm, таван - 1.0))

    if бордове:
        борд = trimesh.util.concatenate(бордове)
        борд.visual = trimesh.visual.TextureVisuals(material=_material("Гипсокартон", (0.95, 0.94, 0.92, 1.0)))
        out["Окачен таван"] = борд
        лента = trimesh.util.concatenate(ленти)
        лента.visual = trimesh.visual.TextureVisuals(material=_material("свети-лента", (1.0, 0.86, 0.66, 1.0)))
        out["LED лента"] = лента
        out["Ореол"] = trimesh.util.concatenate(ореоли)

    # плаващият таван: острови под тавана, лента по горния им ръб, ореол
    # около тях; при „с ламели“ — дъб отдолу (огледът показва по варианта)
    острови, острови_ленти, острови_ореоли, летви, филцове = [], [], [], [], []
    for ниша in ниши(project, "floating").values():
        дъно = таван - ниша.спускане_mm
        горе = дъно + ниша.дебелина_mm
        острови.append(_prism(ниша.борд, дъно, горе))
        ръб = ниша.борд.buffer(-30.0, join_style="mitre")
        острови_ленти.append(_prism(ниша.борд.difference(ръб), горе, горе + 6.0))
        острови_ореоли.append(_ореол_навън(ниша.борд, ниша.ореол_mm, таван - 1.0))
        л, ф = _ламели_под(ниша.борд, дъно)
        летви += л
        филцове.append(ф)
    if острови:
        остров = trimesh.util.concatenate(острови)
        остров.visual = trimesh.visual.TextureVisuals(material=_material("Гипсокартон", (0.95, 0.94, 0.92, 1.0)))
        out["Остров"] = остров
        лента = trimesh.util.concatenate(острови_ленти)
        лента.visual = trimesh.visual.TextureVisuals(material=_material("свети-лента", (1.0, 0.86, 0.66, 1.0)))
        out["Остров лента"] = лента
        out["Остров ореол"] = trimesh.util.concatenate(острови_ореоли)
        ламели = trimesh.util.concatenate(летви)
        ламели.visual = trimesh.visual.TextureVisuals(material=_material("Ламели таван", (0.60, 0.46, 0.31, 1.0)))
        out["Остров ламели"] = ламели
        филц = trimesh.util.concatenate(филцове)
        филц.visual = trimesh.visual.TextureVisuals(material=_material("Филц таван", (0.12, 0.115, 0.11, 1.0)))
        out["Остров филц"] = филц

    # LED линиите: тесни светещи профили, вградени в тавана
    профили = []
    for ниша in ниши(project, "lines").values():
        for линия in ниша.линии:
            профили.append(_prism(линия.buffer(16.0, cap_style="flat"), таван - 4.0, таван - 1.0))
    if профили:
        линии = trimesh.util.concatenate(профили)
        линии.visual = trimesh.visual.TextureVisuals(material=_material("свети-лента", (1.0, 0.92, 0.80, 1.0)))
        out["LED линии"] = линии
    return out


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

    дограма = build_joinery(project)
    if дограма is not None:
        scene.add_geometry(дограма, geom_name="Дограма", node_name="Дограма")
    первази = build_skirting(project)
    if первази is not None:
        scene.add_geometry(первази, geom_name="Первази", node_name="Первази")
    ключове = build_switches(project)
    if ключове is not None:
        scene.add_geometry(ключове, geom_name="Ключове", node_name="Ключове")

    облицовка, ламели = build_cladding(project)
    if облицовка is not None:
        scene.add_geometry(облицовка, geom_name="Облицовка", node_name="Облицовка")
        scene.add_geometry(ламели, geom_name="Ламели", node_name="Ламели")

    for име, mesh in build_ceiling(project).items():
        scene.add_geometry(mesh, geom_name=име, node_name=име)
    for име, mesh in build_room_floors(project).items():
        scene.add_geometry(mesh, geom_name=име, node_name=име)
    for име, mesh in build_bath_tiles(project).items():
        scene.add_geometry(mesh, geom_name=име, node_name=име)

    scene.apply_transform(_to_gltf_frame())
    return scene


# Стаите, които имат своя камера — за снимка на интериора.
СНИМАНИ = ("living", "kitchen", "bedroom", "bath", "balcony")
ОЧИ_MM = 1600.0          # фотографът — на нивото на очите, камерата в хоризонтал
ОТ_ЪГЪЛА_MM = 450.0

# Обективът — хоризонтален ъгъл, както го казват фотографите (24–28 мм):
# в стая над 12 м² — 60°, в малка — до 70°. По-широко изкривява мебелите
# по краищата на кадъра.
ОБЕКТИВ_ГОЛЯМА = 60.0
ОБЕКТИВ_МАЛКА = 70.0
МАЛКА_СТАЯ_M2 = 12.0
# Камерата стои в хоризонтал — отвесните линии остават отвесни — а кадърът
# е изместен надолу (shift обектив): така влиза подът с мебелите, не таванът.
ИЗМЕСТВАНЕ = -0.3       # част от половината височина на кадъра

# Мебел по-близо от това пред обектива закрива половин кадър (фотьойлът
# пред дневната); по-нататък вече е част от стаята. Коридорът на погледа
# е колкото рамото на човек от двете страни на линията към целта.
СВОБОДНО_ПРЕД_ОБЕКТИВА_MM = 1200.0
БЛИЗО_В_КАДЪРА_MM = 1800.0
ЗАПУШВА_MM = 1300.0
СТЪПКА_ПО_СТЕНАТА_MM = 800.0     # кандидати и между ъглите
ПОЛЕ_ПРЕД_ОБЕКТИВА_MM = 350.0
ОТ_ВРАТАТА_MM = 600.0


def _в_кадъра(p, посока: float, ъгъл: float, точка) -> bool:
    """Дали точката е в хоризонталния ъгъл на обектива, гледащ по `посока`."""
    dx, dy = точка[0] - p[0], точка[1] - p[1]
    if math.hypot(dx, dy) < 800.0:
        return False
    разлика = (math.atan2(dy, dx) - посока + math.pi) % (2 * math.pi) - math.pi
    return abs(разлика) <= math.radians(ъгъл) / 2 * 0.92


# С гръб към обектива не се снима: облегалката на дивана или таблата на
# леглото запълват кадъра, а предметът се вижда отзад.
С_ЛИЦЕ = {"sofa", "armchair", "bed", "tv_stand", "sideboard", "cabinet", "desk", "dresser",
          "wardrobe", "kitchen_run", "bookcase"}


def _композиция(p, посока: float, ъгъл: float, стая, мебели, прозорци, лица=()) -> float:
    """Колко добър е кадърът: какво влиза в него и дали нещо го запушва.

    Мебелите тежат по площта си (до 3 м² всяка — леглото не бива да
    изяде всичко), прозорците — по 1,5: светлината прави снимката. По-
    далечната точка вижда повече от стаята. Мебел точно пред обектива или
    стена между камерата и предмета — наказание."""
    вътре = стая.polygon.buffer(20)
    оценка = 0.0
    for f in мебели:
        ц = (f.centroid.x, f.centroid.y)
        if _в_кадъра(p, посока, ъгъл, ц) and вътре.contains(LineString([p, ц])):
            оценка += min(f.area / 1e6, 3.0)
            # мебел на ръка разстояние пред обектива е гръб или облегалка,
            # която запушва половин кадър
            близо = f.distance(Point(p))
            if близо < БЛИЗО_В_КАДЪРА_MM:
                оценка -= 6.0 * (БЛИЗО_В_КАДЪРА_MM - близо) / 1000.0
            if близо < ЗАПУШВА_MM:
                оценка -= 100.0          # не се снима — освен ако друго няма
    for център, напред, площ in лица:
        if not _в_кадъра(p, посока, ъгъл, център):
            continue
        към_камерата = (p[0] - център[0], p[1] - център[1])
        разстояние = math.hypot(*към_камерата) or 1.0
        if (напред[0] * към_камерата[0] + напред[1] * към_камерата[1]) / разстояние < -0.25:
            оценка -= 2.0 * min(площ / 1e6, 2.0)
    for ц in прозорци:
        if _в_кадъра(p, посока, ъгъл, ц):
            оценка += 1.5
    лъч = LineString([p, (p[0] + math.cos(посока) * 3000, p[1] + math.sin(посока) * 3000)])
    поле = лъч.buffer(ПОЛЕ_ПРЕД_ОБЕКТИВА_MM)
    близо = min((f.distance(Point(p)) for f in мебели if f.intersects(поле)), default=float("inf"))
    if близо < СВОБОДНО_ПРЕД_ОБЕКТИВА_MM:
        оценка -= 4.0
    return оценка


def стайни_камери(project: Project, мебели: list | None = None,
                  catalogue=None) -> list[dict]:
    """Камерите на фотограф: по една за всяка основна стая и общ план на дневната.

    Интериор се снима от ъгъла или от вратата, в хоризонтал, на нивото на
    очите. Кандидатите са ъглите на стаята и местата точно зад вратите; за
    всеки се пробват няколко посоки около средата на мебелите и печели
    най-добрата композиция (`_композиция`). Дневната получава и втори кадър
    — общия план („hero"): най-добрият от друг ъгъл, по-широк.

    Без обзавеждане — от вратата към средата на стаята. Точките са в
    координатите на glTF (метри, Y нагоре); `hfov` е хоризонталният ъгъл
    на обектива в градуси, `shift` — изместването на кадъра надолу."""
    from core.furnish import FLAT, room_kind

    # вътрешните врати — от тях се влиза в стаята; към балкона не се влиза
    врати = [(wall, o) for wall in project.walls for o in project.openings_of(wall.id)
             if o.kind != "window" and not wall.exterior]
    отвори = [(wall, o) for wall in project.walls for o in project.openings_of(wall.id)]
    out = []
    for room in detect_rooms(project):
        вид = room_kind(room.name)
        if вид not in СНИМАНИ:
            continue
        отстъп = ОТ_ЪГЪЛА_MM if вид != "balcony" else 300.0
        вътре = room.polygon.buffer(-отстъп, join_style="mitre")
        if вътре.is_empty or вътре.geom_type != "Polygon":
            continue
        ъгли = [tuple(p) for p in list(вътре.exterior.coords)[:-1]]
        по_стената = [(т.x, т.y) for т in (вътре.exterior.interpolate(d)
                      for d in range(0, int(вътре.exterior.length), int(СТЪПКА_ПО_СТЕНАТА_MM)))]
        до_вратата = [opening_footprint(w, o, 200.0) for w, o in врати
                      if opening_footprint(w, o, 200.0).intersects(room.polygon.buffer(50))]
        зад_вратата = []
        for w, o in врати:
            отвор = opening_footprint(w, o, 200.0)
            if not отвор.intersects(room.polygon.buffer(50)):
                continue
            (x0, y0), (x1, y1) = w.start, w.end
            дължина = math.hypot(x1 - x0, y1 - y0)
            ux, uy = (x1 - x0) / дължина, (y1 - y0) / дължина
            cx, cy = x0 + ux * o.offset_mm, y0 + uy * o.offset_mm
            for знак in (1, -1):
                точка = Point(cx - uy * знак * ОТ_ВРАТАТА_MM, cy + ux * знак * ОТ_ВРАТАТА_MM)
                if вътре.contains(точка):
                    зад_вратата.append((точка.x, точка.y))
        прозорци = []
        for w, o in отвори:
            if o.kind == "window" or w.exterior:
                отвор = opening_footprint(w, o, 0.0)
                if отвор.intersects(room.polygon.buffer(200)):
                    прозорци.append((отвор.centroid.x, отвор.centroid.y))

        c = room.polygon.centroid
        на_пода, лица = [], []
        if мебели and catalogue is not None:
            for pl in мебели:
                if pl.room_id != room.room_id or pl.elevation_mm != 0.0:
                    continue
                категория = catalogue.get(pl.item_id).category
                if категория in FLAT:
                    continue
                на_пода.append(pl.footprint)
                if категория in С_ЛИЦЕ:
                    ъ = math.radians(pl.rotation_deg)     # 0 — лицето към +Y
                    лица.append((pl.centre_mm, (-math.sin(ъ), math.cos(ъ)), pl.footprint.area))
        ъгъл = ОБЕКТИВ_ГОЛЯМА if room.polygon.area / 1e6 >= МАЛКА_СТАЯ_M2 else ОБЕКТИВ_МАЛКА
        if на_пода:
            площ = sum(f.area for f in на_пода)
            c = Point(sum(f.centroid.x * f.area for f in на_пода) / площ,
                      sum(f.centroid.y * f.area for f in на_пода) / площ)
        кандидати = [p for p in ъгли + по_стената + зад_вратата
                     if not any(f.buffer(250).contains(Point(p)) for f in на_пода)] or ъгли
        if not на_пода and до_вратата and not зад_вратата:
            кандидати = [min(ъгли, key=lambda p: min(Point(p).distance(v) for v in до_вратата))]

        кадри = []
        for p in кандидати:
            към = math.atan2(c.y - p[1], c.x - p[0])
            for завъртане in (-20, -10, 0, 10, 20):
                посока = към + math.radians(завъртане)
                оценка = _композиция(p, посока, ъгъл, room, на_пода, прозорци, лица)
                оценка += Point(p).distance(c) / 1000.0 * 0.5
                оценка -= abs(завъртане) * 0.01       # при равни — право към мебелите
                кадри.append((оценка, p, посока))
        кадри.sort(key=lambda k: -k[0])

        def камера(ид, име, вид_, кадър, обектив):
            _, p, посока = кадър
            далеч = max(Point(p).distance(c), 2500.0)
            return {
                "id": ид, "name": име, "kind": вид_, "room": room.room_id,
                "position": [p[0] / 1000.0, ОЧИ_MM / 1000.0, -p[1] / 1000.0],
                "target": [(p[0] + math.cos(посока) * далеч) / 1000.0, ОЧИ_MM / 1000.0,
                           -(p[1] + math.sin(посока) * далеч) / 1000.0],
                "hfov": обектив, "shift": ИЗМЕСТВАНЕ,
            }

        if вид == "living":
            # общият план — най-добрият кадър, малко по-широк; вторият кадър
            # на дневната е от друго място (поне 2,5 м) и в друга посока
            out.insert(0, камера("hero", room.name + " — общ план", "hero", кадри[0],
                                 min(ъгъл + 6.0, ОБЕКТИВ_МАЛКА)))
            друг = next((k for k in кадри[1:]
                         if Point(k[1]).distance(Point(кадри[0][1])) > 2500.0
                         and abs((k[2] - кадри[0][2] + math.pi) % (2 * math.pi) - math.pi) > math.radians(45)),
                        кадри[1] if len(кадри) > 1 else кадри[0])
            out.append(камера(room.room_id, room.name, вид, друг, ъгъл))
        else:
            out.append(камера(room.room_id, room.name, вид, кадри[0], ъгъл))
    return out


# Стилът, с който апартаментът се отваря и по който се нагласят камерите.
ОСНОВЕН_СТИЛ = "modern"


def основен_стил(styles) -> str:
    """Модерният, ако го има — иначе първият построен."""
    return ОСНОВЕН_СТИЛ if ОСНОВЕН_СТИЛ in styles else next(iter(styles))


def прозорци(project: Project) -> list[dict]:
    """Откъдето влиза дневната светлина: прозорците и вратата към балкона.

    За огледа — там на всеки отвор застава мека светлина отвън, която
    стените засенчват. Координатите са на glTF (метри, Y нагоре), а
    `inward` сочи към жилището."""
    стаи = detect_rooms(project)
    out = []
    for wall in project.walls:
        for o in project.openings_of(wall.id):
            if not (o.kind == "window" or (o.kind == "door" and _към_балкона(project, wall, o, стаи))):
                continue
            нормала = _навътре(project, wall, o, стаи)
            if нормала is None:
                continue
            x, y = _point_along(wall, o.offset_mm)
            горе = min(o.top_mm, project.wall_height(wall))
            out.append({
                "id": o.id, "kind": o.kind,
                "center": [x / 1000.0, (o.sill_mm + горе) / 2000.0, -y / 1000.0],
                "inward": [нормала[0], 0.0, -нормала[1]],
                "width": o.width_mm / 1000.0, "height": (горе - o.sill_mm) / 1000.0,
            })
    return out


def build_metadata(project: Project, cameras: list | None = None) -> dict:
    """Придружаващ JSON за viewer-а: етикети на стаите, площи, габарити."""
    rooms = []
    # стаите без прозорец (банята, килерът) — там и денем светят лампите
    прозоречни = [opening_footprint(wall, o, CUT_MARGIN_MM) for wall in project.walls
                  for o in project.openings_of(wall.id) if o.kind == "window"]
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
                "daylight": any(f.distance(geom.polygon) < 50.0 for f in прозоречни),
            }
        )

    bounds = outer_boundary(project).bounds  # minx, miny, maxx, maxy в mm
    return {
        "cameras": cameras if cameras is not None else стайни_камери(project),
        "windows": прозорци(project),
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
           floors: list | None = None, walls: list | None = None,
           cameras: list | None = None) -> dict[str, Path]:
    """Записва обвивката и метаданните.

    ``styles`` е речник {име на стил: списък от редове за viewer-а},
    ``floors`` — настилките с цените им за площта на този апартамент,
    ``walls`` — облицовките за акцентните участъци, по същия начин.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    glb_path = out_dir / "apartment-shell.glb"
    meta_path = out_dir / "model.json"

    glb_path.write_bytes(build_scene(project).export(file_type="glb"))

    metadata = build_metadata(project, cameras)
    if styles:
        metadata["styles"] = styles
        metadata["default_style"] = основен_стил(styles)
    if floors:
        metadata["floors"] = floors
    if walls:
        metadata["walls"] = walls
    metadata["cladding_area_m2"] = cladding_area_m2(project)
    from core.ceiling import за_огледа

    metadata["ceilings"] = за_огледа(project)
    from core.lighting import данни as светлина

    metadata["electricity"] = светлина().get("electricity")   # началните цена и часове за оценката в огледа
    площи = bath_tile_area_m2(project)
    if площи:
        from core.materials import bath_for_viewer, load as load_materials

        metadata["bath"] = bath_for_viewer(load_materials(), площи,
                                           list(styles) if styles else ["modern", "nordic", "classic"])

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

# Накъде гледа моделът в собствения си файл. Строителите в Blender
# слагат лицето по −Z — „напред" в three.js, — затова поправка не трябва.
# Мерките до всеки модел го записват (`faces_minus_z`), а тестът го пази.
FACING_DEG = {"photo": 0.0}


def credit_for(item) -> str:
    """Откъде идва моделът — надписът в картата на продукта."""
    try:
        мерки = json.loads(
            item.model_path.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        мерки = {}
    if мерки.get("builder"):
        return "построен по размерите на магазина (Blender)"
    return "3D модел без записани мерки"


# Добавен от гледащия предмет (каталогът в огледа): на каква височина стъпва
# по подразбиране — окачените на стената не стоят на пода. „ceiling“ — под
# тавана; огледът знае колко е висок.
ВИСОЧИНА_НА_ДОБАВЕН_M = {"wall_art": 1.25, "mirror": 1.1, "sconce": 1.6, "kitchen_upper": 1.42, "hood": 1.5,
                         "towel_rail": 0.5, "shower_set": 0.95, "sink": 0.65, "tv": 0.5,
                         "air_conditioner": 2.05, "water_heater": 1.1, "microwave": 0.9, "coffee_machine": 0.9,
                         "ceiling_lamp": "ceiling", "downlight": "ceiling",
                         "track": "ceiling", "track_spot": "ceiling"}


def added_entry(item) -> dict:
    """Предмет от каталога за добавяне в огледа: същият ред като от
    обзавеждането, но без място — огледът го слага в избраната стая.
    Моделите са в `assets/` на проекта (`/models/…`), не в папката на плана."""
    from types import SimpleNamespace

    място = SimpleNamespace(centre_mm=(0.0, 0.0), rotation_deg=0.0, elevation_mm=0.0, scale_z=1.0)
    entry = placement_entry(0, място, item, "")
    for key in ("model_url", "lod1_url"):
        if entry.get(key):
            entry[key] = "/models/" + entry[key].removeprefix("assets/")
    entry["mount"] = ВИСОЧИНА_НА_ДОБАВЕН_M.get(item.category, 0.0)
    return entry


def node_name(index: int, item_id: str) -> str:
    return f"{FURNITURE_PREFIX}{index:02d}{FURNITURE_SEPARATOR}{item_id}"


# вид → (наклон назад в градуси, колко потъва в мм)
ОБЛЕГНАТИ = {"cushion": (13.0, 30.0), "throw": (0.0, 12.0)}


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
        # опростеният модел за отдалеч, ако моделът е тежък (tools/make_furniture)
        "lod1_url": item.lod1_url,
        "position": [
            placement.centre_mm[0] / 1000.0,
            placement.elevation_mm / 1000.0,
            -placement.centre_mm[1] / 1000.0,
        ],
        "yaw_deg": round((yaw + 180) % 360 - 180, 3),
        # мекото не стои като кутия: възглавницата е облегната назад и
        # потъва в седалката, одеялото — в плата под него
        "lean_deg": ОБЛЕГНАТИ.get(item.category, (0.0, 0.0))[0],
        "sink_mm": ОБЛЕГНАТИ.get(item.category, (0.0, 0.0))[1],
        # поправката само за източника, без разположението — нужна е на
        # проверочната страница, за да показва модела както го слага планът
        "facing_deg": FACING_DEG[item.source] + item.model_yaw_deg,
        # Каталогът пази мащаба като (ширина, дълбочина, височина), а glTF е
        # с Y нагоре — тук се пренарежда в (x, y, z). Дотук височината и
        # дълбочината бяха разменени; при коефициенти около 1 не личеше,
        # но скъсената завеса щеше да излезе скъсена по дълбочина.
        "scale": [round(item.scale[0] * getattr(placement, "scale_x", 1.0), 6),
                  round(item.scale[2] * getattr(placement, "scale_z", 1.0), 6),
                  round(item.scale[1], 6)],
        "size_mm": [round(value) for value in item.target_mm],
        # чии са размерите: на обявените от магазина, или на модела. Панелът
        # го казва, за да не минава габаритът на модела за габарит на стоката
        "size_from": "продукт" if item.size_mm else "модел",
        # по-точно: таблица на магазина, описание, име или оценка
        "size_source": item.size_from,
        "footprint_mm": [round(value) for value in item.footprint_mm],
        "note": item.note,
        "tint": item.tint,
        "approximate": item.approximate,
        "credit": credit_for(item),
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
            # вторият път към вещта: търсене в Google по името от страницата
            "google_url": item.google_url,
            "name": product.name,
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
