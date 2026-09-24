"""Тестове за 3D генератора и експорта към glTF."""

import json
from pathlib import Path

import pytest

from core.build3d import build_metadata, build_scene, build_walls, export
from core.schema import Project

PLAN = Path(__file__).parent.parent / "samples" / "demo" / "plan.json"


@pytest.fixture(scope="module")
def project() -> Project:
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


def test_стените_са_затворен_обем(project):
    walls = build_walls(project)
    assert walls.is_watertight, "мешът на стените има дупки — булевата операция е сгрешила"
    assert walls.volume > 0


def test_отворите_наистина_изрязват_материал(project):
    """Обемът със и без отвори трябва да се различава точно с обема на отворите."""
    with_openings = build_walls(project).volume

    solid = project.model_copy(deep=True)
    solid.openings = []
    without = build_walls(solid).volume

    removed = without - with_openings
    expected = sum(
        o.width_mm * o.height_mm * project.wall_by_id(o.wall_id).thickness_mm
        for o in project.openings
    )
    assert removed == pytest.approx(expected, rel=0.02)


def test_сцената_има_очакваните_слоеве(project):
    """Облицовката и летвите са отделни слоеве нарочно.

    Изнасят се винаги, а огледът ги показва или скрива според избраното
    покритие — иначе всяка смяна на акцентната стена щеше да иска нов
    файл.
    """
    names = set(build_scene(project).geometry)
    assert names == {"Стени", "Под", "Остъкляване", "Облицовка", "Ламели",
                     "Таван", "Окачен таван", "LED лента", "Ореол"}


def test_моделът_е_в_метри_и_Y_нагоре(project):
    """След трансформацията височината трябва да е по Y и в метри."""
    bounds = build_scene(project).bounds
    height = bounds[1][1] - bounds[0][1]
    # таванът е плоча от 30 мм над горния ръб на стените
    expected = (project.ceiling_mm + project.slab_mm + 30.0) / 1000.0
    assert height == pytest.approx(expected, rel=0.01)
    # апартаментът е ~8 м на ~7.5 м, не 8000
    assert 5 < bounds[1][0] - bounds[0][0] < 12


def test_метаданните_описват_всички_помещения(project):
    meta = build_metadata(project)
    assert len(meta["rooms"]) == len(project.rooms)
    assert meta["total_area_m2"] == pytest.approx(44.34, abs=0.05)
    for room in meta["rooms"]:
        assert room["label"][1] == pytest.approx(1.2)  # височина на етикета
        assert abs(room["area_error_pct"]) < 3.0


def test_експортът_дава_валиден_glb(project, tmp_path):
    paths = export(project, tmp_path)
    data = paths["glb"].read_bytes()
    assert data[:4] == b"glTF", "файлът не е двоичен glTF"
    assert len(data) > 2000
    meta = json.loads(paths["meta"].read_text(encoding="utf-8"))
    assert meta["name"] == project.name
