"""Стаи, които чертежът не разделя — нищо „до стената" не отива във въздуха.

Случай от живия сайт: Gemini не прочете стената между антрето и
дневната, двете станаха едно лице. Лицето се дели между стаите, за да не
се брои площта два пъти — но делителната линия НЕ е стена. Акцентната
облицовка (ламелите) търсеше „най-дългия свободен участък от контура на
стаята" и застана точно на тази линия — по диагонал пред входа.

Пазят се три неща:
* делителната линия е права по оста, не диагонал;
* стаята знае коя част от контура ѝ не е стена (``open_edges``);
* всичко, което се слага до стена (облицовка, мебел с гръб, окачено,
  плочки), минава през истинските стени (``wall_lines``)."""
import pytest

from core.build3d import cladding_footprints, проектен_участък
from core.furnish import wall_segments
from core.geometry import detect_rooms, shared_faces, wall_lines, wall_solid
from core.schema import Project


def отворен_план() -> Project:
    """6 × 4 м; вътрешната стена спира по средата — антрето и дневната
    са едно лице. Маркерите им са по диагонал един спрямо друг."""
    return Project.model_validate({
        "name": "незатворен",
        "walls": [
            {"id": "W1", "start": [0, 4000], "end": [6000, 4000], "thickness_mm": 250, "exterior": True},
            {"id": "W2", "start": [6000, 4000], "end": [6000, 0], "thickness_mm": 250, "exterior": True},
            {"id": "W3", "start": [6000, 0], "end": [0, 0], "thickness_mm": 250, "exterior": True},
            {"id": "W4", "start": [0, 0], "end": [0, 4000], "thickness_mm": 250, "exterior": True},
            {"id": "W5", "start": [3500, 4000], "end": [3500, 2200], "thickness_mm": 120},   # спира — не затваря
        ],
        "rooms": [{"id": "R1", "name": "Дневна", "marker": [1500, 1200]},
                  {"id": "R2", "name": "Антре", "marker": [4800, 3000]}],
    })


def test_делителната_линия_е_права_и_не_е_стена():
    проект = отворен_план()
    assert shared_faces(проект) == [["Дневна", "Антре"]]
    стаи = detect_rooms(проект)
    for стая in стаи:
        coords = list(стая.polygon.exterior.coords)
        for (x1, y1), (x2, y2) in zip(coords, coords[1:]):
            assert abs(x1 - x2) < 1 or abs(y1 - y2) < 1, f"{стая.name}: диагонален ръб {(x1, y1)}→{(x2, y2)}"
        assert стая.open_edges is not None and стая.open_edges.length > 1000
    assert 20 < sum(s.area_m2 for s in стаи) < 24              # площта не е броена два пъти


def test_нищо_не_стои_на_делителната_линия():
    проект = отворен_план()
    стени = wall_solid(проект)
    for стая in detect_rooms(проект):
        for начало, край in wall_lines(стая):                   # истинските стени — до стена
            assert стени.distance(__import__("shapely.geometry", fromlist=["Point"]).Point(
                (начало[0] + край[0]) / 2, (начало[1] + край[1]) / 2)) < 30
        for сегмент in wall_segments(стая.polygon, стая.open_edges):
            средата = __import__("shapely.geometry", fromlist=["Point"]).Point(сегмент.midpoint)
            assert стени.distance(средата) < 30, f"{стая.name}: сегмент във въздуха {сегмент}"
        участък = проектен_участък(проект, стая)
        if участък is not None:
            (cx, cy), (ux, uy), _, _ = участък
            assert abs(ux) < 0.01 or abs(uy) < 0.01               # облицовката — по оста, не по диагонал
    for отпечатък in cladding_footprints(проект).values():
        assert отпечатък.distance(стени) < 30                     # ламелите опират в стена


def test_затворен_план_не_се_променя():
    """Без незатворени стаи контурът е изцяло стена — както досега."""
    проект = отворен_план()
    проект.walls[-1] = проект.walls[-1].model_copy(update={"end": (3500, 0)})
    for стая in detect_rooms(проект):
        assert стая.open_edges is None
        assert len(wall_lines(стая)) == len(стая.polygon.exterior.coords) - 1
