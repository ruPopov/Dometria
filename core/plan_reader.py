"""Превръща суровия план (пиксели) в метричен ``Project`` (милиметри).

Това е мостът между разпознаването и геометрията. Тук не се говори с
никакъв модел — влиза ``RawPlan``, излиза ``Project``. Затова цялата
стъпка се тества офлайн и детерминистично.

Координатното начало се избира в **долния ляв ъгъл** на габарита на
стените, за да излязат всички координати положителни и да съвпаднат с
ориентацията на чертежа (Y нагоре).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

from core.calibrate import Calibration, Measurement, calibrate, calibrate_from_area
from core.geometry import outer_boundary
from core.rawplan import RawOpening, RawPlan, RawWall
from core.schema import Opening, Project, Room, Wall

# Размери по подразбиране, когато чертежът мълчи (mm).
DEFAULTS = {
    "door":    {"height": 2100, "sill": 0},
    "passage": {"height": 2100, "sill": 0},
    "window":  {"height": 1500, "sill": 800},
}
DEFAULT_THICKNESS = {True: 250.0, False: 120.0}  # външна / вътрешна
DEFAULT_CEILING_MM = 2700.0


@dataclass
class ReadResult:
    project: Project
    calibration: Calibration
    warnings: list[str]
    # пикселът на чертежа, който е (0, 0) в милиметри — за да се покаже планът
    # върху самия чертеж (проверката от човека, core/review.py)
    origin_px: tuple[float, float] = (0.0, 0.0)


def _bounds(raw: RawPlan) -> tuple[float, float, float, float]:
    xs = [p.x for w in raw.walls for p in (w.start_px, w.end_px)]
    ys = [p.y for w in raw.walls for p in (w.start_px, w.end_px)]
    return min(xs), min(ys), max(xs), max(ys)


def _offset_along_wall(wall: Wall, point_mm: tuple[float, float]) -> float:
    """Проекция на точка върху осевата линия, мерена от началото на стената.

    Центърът на отвора, върнат от модела, рядко лежи точно върху осевата
    линия — затова се проектира, а не се взима разстоянието директно.
    """
    (x1, y1), (x2, y2) = wall.start, wall.end
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    projection = ((point_mm[0] - x1) * dx + (point_mm[1] - y1) * dy) / length
    return min(max(projection, 0.0), length)


def _pixel_length(raw_wall: RawWall) -> float:
    start, end = raw_wall.start_px, raw_wall.end_px
    return math.hypot(end.x - start.x, end.y - start.y)


def read_plan(raw: RawPlan, known_area_m2: float | None = None) -> ReadResult:
    """Калибрира мащаба и превежда целия план в милиметри."""
    from core.topology import straighten

    warnings: list[str] = []
    raw, _ = straighten(raw)                 # чертеж на ръка — почти правите стени са прави

    # --- 1. мащаб -------------------------------------------------------
    measurements = [
        Measurement(m.start_px.as_tuple(), m.end_px.as_tuple(), m.stated_mm, m.label)
        for m in raw.measurements
    ]
    if measurements:
        calibration = calibrate(measurements)
        if calibration.rejected:
            warnings.append(
                f"изхвърлени {len(calibration.rejected)} размера като несъвместими с останалите: "
                + ", ".join(m.label or f"{m.stated_mm:.0f}" for m in calibration.rejected)
            )
        if calibration.rms_error_pct > 3.0:
            warnings.append(
                f"размерите на чертежа се разминават помежду си ({calibration.rms_error_pct:.1f} %) "
                "— мащабът е несигурен"
            )
    elif known_area_m2 is not None:
        warnings.append("няма четими размерни вериги — мащабът е от въведената квадратура")
        calibration = _calibrate_by_area(raw, known_area_m2)
    else:
        raise ValueError(
            "чертежът няма нито размерни вериги, нито е подадена известна площ — "
            "мащабът не може да бъде определен"
        )

    # --- 2. координатно начало ------------------------------------------
    min_x, _, _, max_y = _bounds(raw)
    origin = (min_x, max_y)
    to_mm = lambda p: calibration.to_mm(p, origin)

    # --- 3. стени --------------------------------------------------------
    walls = _walls_in_mm(raw, to_mm, warnings)
    if not walls:
        raise ValueError("не е разпозната нито една стена")

    by_id = {w.id: w for w in walls}

    # --- 4. отвори -------------------------------------------------------
    openings: list[Opening] = []
    for raw_opening in raw.openings:
        wall = by_id.get(raw_opening.wall_id)
        if wall is None:
            warnings.append(
                f"отвор {raw_opening.id} сочи към несъществуваща стена {raw_opening.wall_id} — пропуснат"
            )
            continue
        defaults = DEFAULTS[raw_opening.kind]
        start_mm = to_mm(raw_opening.start_px.as_tuple())
        end_mm = to_mm(raw_opening.end_px.as_tuple())
        centre_mm = ((start_mm[0] + end_mm[0]) / 2, (start_mm[1] + end_mm[1]) / 2)

        # Ширината се измерва по стената, а не по въздушната линия между
        # краищата: моделът рядко ги поставя точно върху осевата линия.
        measured = abs(
            _offset_along_wall(wall, end_mm) - _offset_along_wall(wall, start_mm)
        )
        width = raw_opening.width_mm or _measured_width(raw_opening, measured, warnings)
        openings.append(
            Opening(
                id=raw_opening.id,
                kind=raw_opening.kind,
                wall_id=wall.id,
                offset_mm=_offset_along_wall(wall, centre_mm),
                width_mm=width,
                height_mm=raw_opening.height_mm or defaults["height"],
                sill_mm=raw_opening.sill_mm if raw_opening.sill_mm is not None else defaults["sill"],
            )
        )

    # --- 5. помещения ----------------------------------------------------
    rooms = [
        Room(
            id=raw_room.id,
            name=raw_room.name,
            marker=to_mm(raw_room.marker_px.as_tuple()),
            stated_area_m2=raw_room.stated_area_m2 or _area_from_size(raw_room.stated_size_m),
        )
        for raw_room in raw.rooms
    ]
    if not rooms:
        warnings.append("не е разпознато нито едно помещение — няма да има площи и етикети")

    if raw.ceiling_mm is None:
        warnings.append(f"височината на тавана не е указана — приета е {DEFAULT_CEILING_MM:.0f} mm")

    project = Project(
        name=f"План по чертеж ({len(rooms)} помещения)",
        ceiling_mm=raw.ceiling_mm or DEFAULT_CEILING_MM,
        walls=walls,
        openings=openings,
        rooms=rooms,
    )
    # затворен план: висящите краища на стените се свързват; стая извън стените
    # (тераса само с парапет) се прескача — вместо да провали целия план
    from core.topology import close_gaps, drop_outside_rooms

    project, бележки = close_gaps(project)
    warnings += бележки
    if project.rooms:
        project, извън = drop_outside_rooms(project)
        if not project.rooms:
            raise ValueError("нито едно помещение не попада вътре в стените — контурът на плана не се затваря")
        warnings += извън
    if raw.notes:
        warnings.append(f"бележки от разпознаването: {raw.notes}")

    return ReadResult(project=project, calibration=calibration, warnings=warnings, origin_px=origin)


MIN_OPENING_MM = 300.0


def _area_from_size(size_m: list[float]) -> float | None:
    """„6,5 × 4,5 м" → 29,25 m² (по осите, със стените — проверката е груба)."""
    if len(size_m) == 2 and all(0.5 <= v <= 40 for v in size_m):
        return round(size_m[0] * size_m[1], 2)
    return None


def _measured_width(raw_opening: RawOpening, measured_mm: float, warnings: list[str]) -> float:
    """Ширина, измерена от чертежа, когато не е изписана като число."""
    if measured_mm >= MIN_OPENING_MM:
        return measured_mm
    warnings.append(
        f"отвор {raw_opening.id} излезе само {measured_mm:.0f} mm широк — приета е 900 mm"
    )
    return 900.0


def _walls_in_mm(raw: RawPlan, to_mm, warnings: list[str]) -> list[Wall]:
    """Стените, преведени в милиметри с подадената функция за координати."""
    walls: list[Wall] = []
    for raw_wall in raw.walls:
        if _pixel_length(raw_wall) <= 0:
            warnings.append(f"стена {raw_wall.id} е с нулева дължина и е пропусната")
            continue
        walls.append(
            Wall(
                id=raw_wall.id,
                start=to_mm(raw_wall.start_px.as_tuple()),
                end=to_mm(raw_wall.end_px.as_tuple()),
                thickness_mm=raw_wall.thickness_mm or DEFAULT_THICKNESS[raw_wall.exterior],
                exterior=raw_wall.exterior,
            )
        )
    return walls


def _footprint_px(raw: RawPlan) -> float:
    """Площта на отпечатъка в пиксели, по осевите линии на стените.

    Габаритният правоъгълник не става: при Г-образен апартамент той е
    чувствително по-голям от самия апартамент и мащабът излиза сгрешен.
    """
    segments = [LineString([w.start_px.as_tuple(), w.end_px.as_tuple()]) for w in raw.walls]
    faces = list(polygonize(unary_union(segments)))
    if faces:
        return unary_union(faces).area
    min_x, min_y, max_x, max_y = _bounds(raw)
    return (max_x - min_x) * (max_y - min_y)


def _calibrate_by_area(raw: RawPlan, known_area_m2: float, iterations: int = 3) -> Calibration:
    """Мащаб от обявената застроена площ (по външен контур).

    Първата оценка е от отпечатъка по осеви линии. Тя е системно занижена,
    защото външният контур включва и половин дебелина стена околовръст, а
    дебелината е в милиметри и не се мащабира. Затова следват няколко
    уточнения: строим контура с текущия мащаб, сравняваме площта му с
    обявената и коригираме с корен от отношението.
    """
    calibration = calibrate_from_area(_footprint_px(raw), known_area_m2)
    _, _, _, max_y = _bounds(raw)
    origin = (_bounds(raw)[0], max_y)

    for _ in range(iterations):
        walls = _walls_in_mm(raw, lambda p: calibration.to_mm(p, origin), [])
        if not walls:
            break
        area_m2 = outer_boundary(Project(name="tmp", walls=walls)).area / 1_000_000.0
        if area_m2 <= 0:
            break
        calibration = Calibration(
            mm_per_px=calibration.mm_per_px * math.sqrt(known_area_m2 / area_m2),
            method="from_area",
        )
    return calibration
