"""2D геометрия на плана: стени, разпознаване на помещения, площи.

Целият модул работи в милиметри и не зависи от 3D библиотеки — затова е
бърз и се тества лесно.

Разпознаването на помещения е класическа задача от изчислителната
геометрия: осевите линии на стените образуват **планарен граф**; лицата
(faces) на този граф са помещенията. shapely прави нодирането и
polygonize, а ние изчистваме резултата и вадим дебелината на стените,
за да получим *светлата* площ.
"""

from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, unary_union

from core.schema import Project, Wall

MM2_PER_M2 = 1_000_000.0


def wall_rectangle(wall: Wall) -> Polygon:
    """Правоъгълникът на една стена — осевата линия, разширена на дебелината."""
    return LineString([wall.start, wall.end]).buffer(
        wall.thickness_mm / 2.0, cap_style="flat", join_style="mitre"
    )


def _край(project: Project, wall: Wall, точка) -> float:
    """Колко да се продължи стената отвъд точката, в която свършва.

    Правоъгълникът на стената спира на оста на съседната. В ъгъл (две
    стени под ъгъл, без продължение) така отвън остава незапълнено
    квадратче — дебелината на съседната наполовина. Продължава се с толкова;
    при продължение по същата линия или стена, която само опира (Т), не."""
    x, y = точка
    dx, dy = wall.end[0] - wall.start[0], wall.end[1] - wall.start[1]
    съседи = []
    for друга in project.walls:
        if друга is wall:
            continue
        if not any(abs(x - px) < 1.0 and abs(y - py) < 1.0 for px, py in (друга.start, друга.end)):
            continue
        ox, oy = друга.end[0] - друга.start[0], друга.end[1] - друга.start[1]
        if abs(dx * oy - dy * ox) < 1e-6 * (abs(dx) + abs(dy)) * (abs(ox) + abs(oy)):
            return 0.0          # продължава по същата линия
        съседи.append(друга.thickness_mm / 2.0)
    return min(съседи) if съседи else 0.0


def wall_joined(project: Project, wall: Wall) -> Polygon:
    """Правоъгълникът на стената, продължен в ъглите — за чертежа и 3D.

    Сляти, стените нямат дупка в ъгъла отвън. Площите на стаите се смятат
    от ``wall_rectangle`` (продължението пада извън стаите или в стена)."""
    line = LineString([wall.start, wall.end])
    дълж = line.length
    if дълж <= 0:
        return wall_rectangle(wall)
    ux, uy = (wall.end[0] - wall.start[0]) / дълж, (wall.end[1] - wall.start[1]) / дълж
    a, b = _край(project, wall, wall.start), _край(project, wall, wall.end)
    начало = (wall.start[0] - ux * a, wall.start[1] - uy * a)
    край = (wall.end[0] + ux * b, wall.end[1] + uy * b)
    return LineString([начало, край]).buffer(
        wall.thickness_mm / 2.0, cap_style="flat", join_style="mitre"
    )


def wall_solid(project: Project) -> Polygon:
    """Обединение на всички стени — плътната част на плана."""
    return unary_union([wall_rectangle(w) for w in project.walls])


def centerline_faces(project: Project) -> list[Polygon]:
    """Лицата на планарния граф от осевите линии на стените."""
    lines = [LineString([w.start, w.end]) for w in project.walls]
    noded = unary_union(lines)  # разрязва линиите във всяко пресичане
    return list(polygonize(noded))


def _largest_part(geom) -> Polygon | None:
    """Най-големият полигон от евентуален MultiPolygon; None при празна геометрия."""
    if geom.is_empty:
        return None
    if geom.geom_type == "Polygon":
        return geom
    parts = [g for g in geom.geoms if g.geom_type == "Polygon"]
    return max(parts, key=lambda p: p.area) if parts else None


@dataclass
class RoomGeometry:
    room_id: str
    name: str
    polygon: Polygon          # светлата площ (без стените)
    face: Polygon             # лицето по осеви линии
    area_m2: float
    perimeter_m: float
    stated_area_m2: float | None

    @property
    def area_error_pct(self) -> float | None:
        if not self.stated_area_m2:
            return None
        return (self.area_m2 - self.stated_area_m2) / self.stated_area_m2 * 100.0


def detect_rooms(project: Project) -> list[RoomGeometry]:
    """Свързва декларираните помещения с лицата на планарния граф.

    За всяко помещение търсим лицето, което съдържа неговия `marker`,
    после изваждаме плътната част на стените, за да получим светлата площ.
    """
    faces = centerline_faces(project)
    solid = wall_solid(project)

    result: list[RoomGeometry] = []
    for room in project.rooms:
        marker = Point(room.marker)
        face = next((f for f in faces if f.contains(marker)), None)
        if face is None:
            raise ValueError(
                f"маркерът на помещение {room.id!r} ({room.marker}) не попада в нито едно "
                "лице на плана — провери координатите или дали стените са затворени"
            )
        clear = _largest_part(face.difference(solid))
        if clear is None:
            raise ValueError(f"помещение {room.id!r} остава без светла площ — стените се припокриват")
        result.append(
            RoomGeometry(
                room_id=room.id,
                name=room.name,
                polygon=clear,
                face=face,
                area_m2=clear.area / MM2_PER_M2,
                perimeter_m=clear.length / 1000.0,
                stated_area_m2=room.stated_area_m2,
            )
        )
    return result


def outer_boundary(project: Project) -> Polygon:
    """Външният контур на апартамента (по външния ръб на стените, с
    плътните ъгли — без квадратчето, което правоъгълниците оставят)."""
    solid = unary_union([wall_joined(project, w) for w in project.walls])
    faces = centerline_faces(project)
    if not faces:
        raise ValueError("планът няма затворени контури — стените не се свързват")
    interior = unary_union(faces)
    return _largest_part(unary_union([solid, interior]))


def validate(project: Project) -> list[dict]:
    """Таблица за документацията: изчислена срещу изписана на чертежа площ."""
    rows = []
    for geom in detect_rooms(project):
        rows.append(
            {
                "помещение": geom.name,
                "изчислена m²": round(geom.area_m2, 2),
                "по чертеж m²": geom.stated_area_m2,
                "грешка %": None if geom.area_error_pct is None else round(geom.area_error_pct, 2),
                "периметър m": round(geom.perimeter_m, 2),
            }
        )
    return rows
