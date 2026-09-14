"""Тестове за 2D геометрията и разпознаването на помещения."""

import json
from pathlib import Path

import pytest
from shapely.geometry import Point

from core.geometry import detect_rooms, outer_boundary, validate, wall_solid
from core.schema import Project

PLAN = Path(__file__).parent.parent / "samples" / "demo" / "plan.json"

# Ръчно пресметнати светли площи за демо-плана (m²).
# Пример: Дневна = (5000 - 250/2 - 120/2) x (4000 - 250/2 - 120/2) = 4815 x 3815
EXPECTED_AREAS = {"Дневна": 18.37, "Кухня": 15.75, "Антре": 5.11, "Санузел": 5.11}


@pytest.fixture(scope="module")
def project() -> Project:
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


def test_всички_помещения_са_намерени(project):
    rooms = detect_rooms(project)
    assert len(rooms) == len(project.rooms)
    assert {r.name for r in rooms} == set(EXPECTED_AREAS)


def test_площите_съвпадат_с_ръчната_сметка(project):
    for room in detect_rooms(project):
        assert room.area_m2 == pytest.approx(EXPECTED_AREAS[room.name], abs=0.01)


def test_грешката_спрямо_чертежа_е_под_3_процента(project):
    """Основната метрика за точност в документацията."""
    errors = [abs(r["грешка %"]) for r in validate(project) if r["грешка %"] is not None]
    assert errors, "няма нито едно помещение с изписана на чертежа площ"
    assert max(errors) < 3.0
    assert sum(errors) / len(errors) < 1.0


def test_помещенията_не_се_застъпват(project):
    rooms = detect_rooms(project)
    for i, a in enumerate(rooms):
        for b in rooms[i + 1:]:
            assert a.polygon.intersection(b.polygon).area < 1.0, f"{a.name} се застъпва с {b.name}"


def test_помещенията_не_влизат_в_стените(project):
    solid = wall_solid(project)
    for room in detect_rooms(project):
        # допуска се микроскопично застъпване от числената точност на buffer
        assert room.polygon.intersection(solid).area < 100.0


def test_сборът_от_стаи_и_стени_покрива_външния_контур(project):
    outer = outer_boundary(project).area
    inner = sum(r.polygon.area for r in detect_rooms(project))
    walls = wall_solid(project).area
    assert inner + walls == pytest.approx(outer, rel=0.02)


def test_маркер_извън_плана_дава_ясна_грешка(project):
    broken = project.model_copy(deep=True)
    broken.rooms[0].marker = (-9999.0, -9999.0)
    with pytest.raises(ValueError, match="не попада в нито едно лице"):
        detect_rooms(broken)


def test_отвор_към_несъществуваща_стена_се_отхвърля(project):
    data = json.loads(PLAN.read_text(encoding="utf-8"))
    data["openings"][0]["wall_id"] = "НЯМА_ТАКАВА"
    with pytest.raises(ValueError, match="несъществуваща стена"):
        Project.model_validate(data)


def test_маркерите_са_вътре_в_намерените_полигони(project):
    by_id = {r.id: r for r in project.rooms}
    for geom in detect_rooms(project):
        assert geom.face.contains(Point(by_id[geom.room_id].marker))
