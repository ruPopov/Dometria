"""Тестове за 3D генератора и експорта към glTF."""

import json
from pathlib import Path

import pytest

from core.geometry import detect_rooms
import trimesh
from shapely.geometry import Point

from core.build3d import МОКРИ, build_metadata, build_scene, build_walls, export
from core.schema import Project

PLAN = Path(__file__).parent.parent / "samples" / "demo" / "plan.json"

# Слоевете на обвивката освен настилките на стаите — огледът ги намира по име.
ОБВИВКА = {"Стени", "Под", "Остъкляване", "Облицовка", "Ламели", "Дограма", "Первази",
           "Ключове", "Таван", "Окачен таван", "LED лента", "Ореол",
           # плаващият таван (с и без ламели) и LED линиите — огледът показва по варианта
           "Остров", "Остров лента", "Остров ореол", "Остров ламели", "Остров филц", "LED линии"}


@pytest.fixture(scope="module")
def project() -> Project:
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


def test_стените_са_затворен_обем(project):
    walls = build_walls(project)
    assert walls.is_watertight, "мешът на стените има дупки — булевата операция е сгрешила"
    assert walls.volume > 0


def test_външните_ъгли_са_плътни(project):
    """Правоъгълниците на стените свършват на оста на съседната — отвън в
    ъгъла оставаше празно квадратче. Сега стените са продължени и слети."""
    from core.geometry import outer_boundary

    walls = build_walls(project)
    външни = [w for w in project.walls if w.thickness_mm >= 200]
    ъгли = {w.start for w in външни} & {w.end for w in външни}
    assert ъгли
    xs = [c for w in project.walls for c in (w.start[0], w.end[0])]
    ys = [c for w in project.walls for c in (w.start[1], w.end[1])]
    for x, y in ъгли:
        if x not in (min(xs), max(xs)) or y not in (min(ys), max(ys)):
            continue                     # само ъглите на правоъгълника отвън
        dx = -100.0 if x == min(xs) else 100.0
        dy = -100.0 if y == min(ys) else 100.0
        кубче = trimesh.creation.box([50.0, 50.0, 50.0])
        кубче.apply_translation([x + dx, y + dy, 1000.0])
        assert walls.intersection(кубче, engine="manifold").volume == pytest.approx(50.0 ** 3), (x, y)
        assert outer_boundary(project).contains(Point(x + dx, y + dy)), (x, y)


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
    по_стаи = {n for n in names if n.startswith(("Настилка__", "Плочки__"))}
    assert names - по_стаи == ОБВИВКА


def test_банята_е_облицована_с_плочки(project):
    """Плочките са слой по стените на банята до тавана, без вратата, с UV в
    метри — огледът слага плочката на стила в истински размер."""
    from core.build3d import bath_tile_area_m2, build_bath_tiles
    from core.furnish import room_kind

    плочки = build_bath_tiles(project)
    бани = [r for r in detect_rooms(project) if room_kind(r.name) == "bath"]
    assert {f"Плочки__{r.room_id}" for r in бани} == set(плочки)
    for r in бани:
        mesh = плочки[f"Плочки__{r.room_id}"]
        assert mesh.visual.uv.shape == (len(mesh.vertices), 2)
        площ = bath_tile_area_m2(project)[r.room_id]
        до_тавана = r.perimeter_m * project.ceiling_mm / 1000.0
        assert 0.8 * до_тавана < площ["walls"] < до_тавана


def test_всяка_стая_има_своя_настилка(project):
    """Плочата няма UV и текстура по нея не се рисува: всяка стая има
    своя настилка с UV в метри, а огледът по името ѝ знае мокра ли е."""
    from core.furnish import room_kind
    from core.geometry import detect_rooms

    names = {n for n in build_scene(project).geometry if n.startswith("Настилка__")}
    очаквани = {f"Настилка__{r.room_id}__{'мокра' if room_kind(r.name) in МОКРИ else 'суха'}"
                for r in detect_rooms(project)}
    assert names == очаквани
    assert any(n.endswith("__мокра") for n in names) and any(n.endswith("__суха") for n in names)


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
