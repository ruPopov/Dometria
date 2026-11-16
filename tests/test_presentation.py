"""Визуализацията: камерите на фотограф и режимът „Визуализация" в огледа.

Камерите се смятат от плана и обзавеждането (`core.build3d.стайни_камери`),
затова се проверяват тук, без браузър: къде стоят, накъде гледат и какъв
обектив имат. За огледа — статични проверки на изходния текст, както в
test_viewer.py.
"""
import json
import math
from pathlib import Path

import pytest
from shapely.geometry import LineString, Point

from core.build3d import ЗАПУШВА_MM, ОЧИ_MM, основен_стил, стайни_камери
from core.catalogue import load
from core.furnish import FLAT, furnish, room_kind
from core.geometry import detect_rooms
from core.schema import Project
from tests.viewer_code import viewer_code

ROOT = Path(__file__).parent.parent
PLAN = ROOT / "samples" / "demo_apartment" / "plan.json"
VIEWER = ROOT / "viewer"


@pytest.fixture(scope="module")
def project():
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def catalogue():
    return load()


@pytest.fixture(scope="module")
def placements(project, catalogue):
    return furnish(project, catalogue, основен_стил(["modern", "nordic", "classic"]))


@pytest.fixture(scope="module")
def cameras(project, placements, catalogue):
    return стайни_камери(project, placements, catalogue)


def _план(точка):
    """glTF (x, y, z) в метри → план (x, y) в мм."""
    return (точка[0] * 1000.0, -точка[2] * 1000.0)


def test_камерите_на_визуализацията_ги_има(cameras):
    видове = [c["kind"] for c in cameras]
    for вид in ("hero", "living", "kitchen", "bedroom", "bath", "balcony"):
        assert видове.count(вид) == 1, вид
    assert видове[0] == "hero", "общият план е първият кадър"


def test_камерата_е_на_нивото_на_очите_и_в_хоризонтал(cameras):
    for c in cameras:
        assert 1.55 <= c["position"][1] <= 1.70, c["id"]
        assert c["position"][1] == pytest.approx(ОЧИ_MM / 1000.0)
        # хоризонтал: отвесните линии остават отвесни; кадърът е изместен надолу
        assert c["target"][1] == pytest.approx(c["position"][1])
        assert -0.5 < c["shift"] < 0.0


def test_обективът_не_е_свръхшироък(cameras):
    for c in cameras:
        assert 55.0 <= c["hfov"] <= 72.0, (c["id"], c["hfov"])


def test_камерата_стои_в_стаята_си_и_гледа_навътре(project, cameras):
    стаи = {r.room_id: r for r in detect_rooms(project)}
    for c in cameras:
        стая = стаи[c["room"]]
        p, t = _план(c["position"]), _план(c["target"])
        assert стая.polygon.contains(Point(p)), c["id"]
        # на метър пред обектива още е в стаята — не гледа в стената
        d = math.hypot(t[0] - p[0], t[1] - p[1])
        напред = (p[0] + (t[0] - p[0]) / d * 1000.0, p[1] + (t[1] - p[1]) / d * 1000.0)
        assert стая.polygon.contains(Point(напред)), c["id"]


def test_нищо_не_запушва_обектива(project, catalogue, placements, cameras):
    """Мебел на ръка разстояние в кадъра е облегалка, която закрива стаята."""
    for c in cameras:
        p, t = _план(c["position"]), _план(c["target"])
        посока = math.atan2(t[1] - p[1], t[0] - p[0])
        for pl in placements:
            if pl.room_id != c["room"] or pl.elevation_mm != 0.0:
                continue
            if catalogue.get(pl.item_id).category in FLAT:
                continue
            ц = pl.footprint.centroid
            ъгъл = (math.atan2(ц.y - p[1], ц.x - p[0]) - посока + math.pi) % (2 * math.pi) - math.pi
            if abs(ъгъл) <= math.radians(c["hfov"]) / 2 * 0.92:
                assert pl.footprint.distance(Point(p)) >= ЗАПУШВА_MM - 1, (c["id"], pl.item_id)


def test_общият_план_вижда_дивана_и_прозорците(project, catalogue, placements, cameras):
    hero = next(c for c in cameras if c["kind"] == "hero")
    p, t = _план(hero["position"]), _план(hero["target"])
    посока = math.atan2(t[1] - p[1], t[0] - p[0])

    def в_кадъра(точка):
        ъгъл = (math.atan2(точка[1] - p[1], точка[0] - p[0]) - посока + math.pi) % (2 * math.pi) - math.pi
        return abs(ъгъл) <= math.radians(hero["hfov"]) / 2

    видими = {catalogue.get(pl.item_id).category for pl in placements
              if pl.room_id == hero["room"] and в_кадъра((pl.centre_mm[0], pl.centre_mm[1]))}
    assert {"sofa", "dining_table"} <= видими, видими
    прозорци = [o for w in project.walls for o in project.openings_of(w.id) if o.kind == "window"
                and LineString([w.start, w.end]).distance(
                    next(r for r in detect_rooms(project) if r.room_id == hero["room"]).polygon) < 300]
    assert прозорци


def test_без_обзавеждане_камерите_пак_ги_има(project):
    камери = стайни_камери(project)
    assert {c["kind"] for c in камери} >= {"living", "kitchen", "bedroom", "bath"}
    for c in камери:
        assert room_kind(next(r.name for r in detect_rooms(project) if r.room_id == c["room"])) in (
            c["kind"], "living")


# --- огледът ------------------------------------------------------------------

def _огледът() -> str:
    return viewer_code()


def test_режимите_редактиране_и_визуализация():
    текст = _огледът()
    assert 'data-present="0"' in текст and ">Редактиране<" in текст
    assert 'data-present="1"' in текст and ">Визуализация<" in текст
    # минималният интерфейс: изход, ден/нощ, камери със стрелки
    for ид in ("pvExit", "pvPrev", "pvNext", "pvCams"):
        assert f'id="{ид}"' in текст, ид
    assert "PARAMS.get('present') === '1'" in текст
    # във визуализацията техническото се скрива
    assert "body.present header" in текст and "body.present #labels" in текст


def test_прелитане_а_не_телепортиране():
    текст = _огледът()
    assert "WALK_FLY_SECONDS" in текст and "stepWalkFly" in текст
    assert "TIME_SECONDS" in текст and "changeTime(" in текст
    # стилът се сменя без презареждане и с преливане
    assert "crossfade(650)" in текст


def test_кадърът_е_коригиран_като_снимка():
    текст = _огледът()
    assert "THREE.NeutralToneMapping" in текст
    ao = (VIEWER / "ao.js").read_text(encoding="utf-8")
    for част in ("BRIGHT_FRAG", "vignette", "saturation", "contrast"):
        assert част in ao, част
    # NaN от срязаната стена не бива да се размазва в петна
    assert "isnan" in ao


def test_светът_и_пробите_са_без_външни_файлове():
    for файл in ("world.js", "probes.js"):
        текст = (VIEWER / файл).read_text(encoding="utf-8")
        assert not any(разш in текст for разш in (".hdr", ".exr", ".jpg", ".png", ".glb")), файл
    assert "import {World} from './world.js'" in _огледът()
    assert "import {Probes} from './probes.js'" in _огледът()


def test_сенките_на_прозорците_и_лампите_не_се_събират():
    """Всички заедно надхвърлят текстурите на видеокартата и апартаментът
    изчезва — на залез лампите светят без сенки."""
    текст = _огледът()
    assert "lampShadowsOff" in текст
    assert "windowLights.visible && lampGroup.visible" in текст
