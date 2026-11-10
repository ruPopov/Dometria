"""Кръгов тест: метричен план → пиксели → обратно в метричен план.

Демо-планът е известната истина. Превръщаме го в пиксели така, както би
изглеждал разпознат от чертеж, пускаме го през ``read_plan`` и проверяваме
дали се възстановява. Ако този тест мине, значи калибрирането и
преобразуването на координати са верни — независимо от модела.
"""

import json
import math
from pathlib import Path

import pytest

from core.geometry import detect_rooms
from core.plan_reader import read_plan
from core.rawplan import Px, RawMeasurement, RawOpening, RawPlan, RawRoom, RawWall
from core.schema import Project

PLAN = Path(__file__).parent.parent / "samples" / "demo" / "plan.json"
SCALE = 12.5          # mm на пиксел
ORIGIN = (60.0, 700.0)  # къде пада точката (0,0) на плана върху изображението


@pytest.fixture(scope="module")
def truth() -> Project:
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


def to_px(point_mm):
    """Милиметри → пиксели (Y се обръща, защото в изображенията расте надолу)."""
    return Px(x=ORIGIN[0] + point_mm[0] / SCALE, y=ORIGIN[1] - point_mm[1] / SCALE)


def point_along(wall, distance):
    (x1, y1), (x2, y2) = wall.start, wall.end
    length = wall.length_mm
    return (x1 + (x2 - x1) * distance / length, y1 + (y2 - y1) * distance / length)


@pytest.fixture(scope="module")
def raw(truth: Project) -> RawPlan:
    """Демо-планът, пресметнат в пиксели — имитира отговора на модела."""
    measurements = [
        RawMeasurement(
            start_px=to_px(w.start), end_px=to_px(w.end),
            stated_mm=w.length_mm, label=f"{w.length_mm:.0f}",
        )
        for w in truth.walls if w.exterior
    ]
    return RawPlan(
        measurements=measurements,
        walls=[
            RawWall(id=w.id, start_px=to_px(w.start), end_px=to_px(w.end),
                    thickness_mm=w.thickness_mm, exterior=w.exterior)
            for w in truth.walls
        ],
        openings=[
            RawOpening(
                id=o.id, kind=o.kind, wall_id=o.wall_id,
                start_px=to_px(point_along(truth.wall_by_id(o.wall_id),
                                           o.offset_mm - o.width_mm / 2)),
                end_px=to_px(point_along(truth.wall_by_id(o.wall_id),
                                         o.offset_mm + o.width_mm / 2)),
                height_mm=o.height_mm, sill_mm=o.sill_mm,
            )
            for o in truth.openings
        ],
        rooms=[
            RawRoom(id=r.id, name=r.name, marker_px=to_px(r.marker),
                    stated_area_m2=r.stated_area_m2)
            for r in truth.rooms
        ],
        ceiling_mm=truth.ceiling_mm,
    )


def test_мащабът_се_възстановява_точно(raw):
    assert read_plan(raw).calibration.mm_per_px == pytest.approx(SCALE, rel=1e-9)


def test_дължините_на_стените_се_възстановяват(truth, raw):
    got = {w.id: w.length_mm for w in read_plan(raw).project.walls}
    for wall in truth.walls:
        assert got[wall.id] == pytest.approx(wall.length_mm, rel=1e-6)


def test_площите_се_възстановяват(truth, raw):
    expected = {r.name: r.area_m2 for r in detect_rooms(truth)}
    for room in detect_rooms(read_plan(raw).project):
        assert room.area_m2 == pytest.approx(expected[room.name], abs=0.01)


def test_отворите_запазват_мястото_си_по_стената(truth, raw):
    got = {o.id: o for o in read_plan(raw).project.openings}
    for opening in truth.openings:
        assert got[opening.id].offset_mm == pytest.approx(opening.offset_mm, abs=1.0)
        assert got[opening.id].width_mm == pytest.approx(opening.width_mm, abs=1.0)


def test_координатите_излизат_положителни(raw):
    """Началото се избира долу вляво, за да няма отрицателни координати."""
    for wall in read_plan(raw).project.walls:
        for x, y in (wall.start, wall.end):
            assert x >= -1.0 and y >= -1.0


def test_ширината_се_измерва_от_чертежа_когато_не_е_изписана(truth, raw):
    """Отворите тук нямат width_mm — стойността трябва да дойде от геометрията."""
    assert all(o.width_mm is None for o in raw.openings)
    got = {o.id: o.width_mm for o in read_plan(raw).project.openings}
    for opening in truth.openings:
        assert got[opening.id] == pytest.approx(opening.width_mm, abs=1.0)


def test_липсващи_размери_дават_разбираемите_подразбирания(raw):
    stripped = raw.model_copy(deep=True)
    for opening in stripped.openings:
        opening.height_mm = None
        opening.sill_mm = None
    for wall in stripped.walls:
        wall.thickness_mm = None
    stripped.ceiling_mm = None

    result = read_plan(stripped)
    windows = [o for o in result.project.openings if o.kind == "window"]
    doors = [o for o in result.project.openings if o.kind == "door"]

    assert all(o.sill_mm == 800 and o.height_mm == 1500 for o in windows)
    assert all(o.sill_mm == 0 and o.height_mm == 2100 for o in doors)
    assert result.project.ceiling_mm == 2700
    outer = [w for w in result.project.walls if w.exterior]
    assert all(w.thickness_mm == 250 for w in outer)
    assert any("тавана" in w for w in result.warnings)


def test_сгрешен_размер_не_разваля_мащаба(raw):
    broken = raw.model_copy(deep=True)
    broken.measurements[0] = broken.measurements[0].model_copy(
        update={"stated_mm": broken.measurements[0].stated_mm * 1.6, "label": "сбъркан"}
    )
    result = read_plan(broken)
    assert result.calibration.mm_per_px == pytest.approx(SCALE, rel=1e-6)
    assert any("изхвърлени" in w for w in result.warnings)


def test_без_размери_но_с_известна_площ(raw):
    no_dims = raw.model_copy(deep=True)
    no_dims.measurements = []
    result = read_plan(no_dims, known_area_m2=53.4375)  # площта на външния контур (с плътните ъгли)
    assert result.calibration.method == "from_area"
    # уточняващите итерации свеждат грешката до хилядни от процента
    assert result.calibration.mm_per_px == pytest.approx(SCALE, rel=1e-4)
    assert any("квадратура" in w for w in result.warnings)


def test_без_нищо_дава_ясна_грешка(raw):
    empty = raw.model_copy(deep=True)
    empty.measurements = []
    with pytest.raises(ValueError, match="мащабът не може да бъде определен"):
        read_plan(empty)


def test_отвор_към_несъществуваща_стена_се_пропуска_с_предупреждение(raw):
    broken = raw.model_copy(deep=True)
    broken.openings[0] = broken.openings[0].model_copy(update={"wall_id": "НЯМА"})
    result = read_plan(broken)
    assert len(result.project.openings) == len(raw.openings) - 1
    assert any("несъществуваща стена" in w for w in result.warnings)
