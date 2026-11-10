"""Функционалното подреждане: всяка стая е подредена за това, за което е.

Антрето е вход с проход до всяка врата, килерът — стелажи по стената,
кухнята — работна линия, банята — санитария с луфт, балконът — свободна
врата. Проверява се резултатът (`core.layout_check`) и отношенията, по
които човек познава стаята."""
import json
import math
from pathlib import Path

import pytest
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from core.catalogue import load
from core.furnish import (САНИТАРЕН_ЛУФТ_MM, RoomFurnisher, _openings_of, furnish, room_furnisher,
                          room_kind)
from core.geometry import detect_rooms
from core.layout_check import check, по_вид
from core.schema import Opening, Project, Room, Wall

ROOT = Path(__file__).parent.parent
ДЕМО = ROOT / "samples" / "demo_apartment" / "plan.json"
МАЛЪК = ROOT / "samples" / "demo" / "plan.json"
СТИЛОВЕ = ("modern", "nordic", "classic")


@pytest.fixture(scope="module")
def catalogue():
    return load()


@pytest.fixture(scope="module")
def project():
    return Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def обзаведено(project, catalogue):
    return {стил: furnish(project, catalogue, стил) for стил in СТИЛОВЕ}


def _стая(project, вид):
    return next(r for r in detect_rooms(project) if room_kind(r.name) == вид)


def _категория(catalogue, p):
    return catalogue.get(p.item_id).category


@pytest.mark.parametrize("име, вид", [
    ("Тоалетна", "toilet"), ("WC", "toilet"), ("Баня с тоалетна", "bath"),
    ("Трапезария", "dining"), ("Кухня с трапезария", "kitchen"), ("Перално помещение", "utility"),
])
def test_видовете_стаи(име, вид):
    assert room_kind(име) == вид


@pytest.mark.parametrize("план", [ДЕМО, МАЛЪК])
def test_подредбата_няма_проблеми(план, catalogue):
    """Нито през стена, нито пред врата, нито без проход — в трите стила."""
    project = Project.model_validate(json.loads(план.read_text(encoding="utf-8")))
    for стил in СТИЛОВЕ:
        проблеми = check(project, catalogue, furnish(project, catalogue, стил))
        assert not проблеми, (стил, по_вид(проблеми), [str(п) for п in проблеми[:5]])


def test_входът_е_до_входната_врата(project, catalogue, обзаведено):
    антре = _стая(project, "hall")
    вход = next(о for о in _openings_of(project, антре) if о.навън)
    for стил, placements in обзаведено.items():
        обувки = [p for p in placements if p.room_id == антре.room_id and _категория(catalogue, p) == "shoe_rack"]
        assert обувки, стил
        assert обувки[0].footprint.distance(Point(вход.в_стаята())) < 1800.0, стил


def test_пътеката_лежи_по_прохода(project, catalogue, обзаведено):
    антре = _стая(project, "hall")
    furnisher = room_furnisher(project, антре, catalogue, "modern")
    for стил, placements in обзаведено.items():
        пътека = next(p for p in placements if p.room_id == антре.room_id and _категория(catalogue, p) == "rug")
        # по оста на някой от пътищата между вратите
        assert min(път.distance(Point(пътека.centre_mm)) for път in furnisher.пътища) < 150.0, стил


def test_килерът_е_стелажи_по_стената(project, catalogue, обзаведено):
    килер = _стая(project, "storage")
    врата = next(о for о in _openings_of(project, килер) if о.вид != "window")
    for стил, placements in обзаведено.items():
        стелажи = [p for p in placements if p.room_id == килер.room_id and _категория(catalogue, p) == "cabinet"]
        assert len(стелажи) >= 2, стил
        # в редица: едно завъртане, центровете на една права
        assert len({round(p.rotation_deg) for p in стелажи}) == 1, стил
        assert LineString([стелажи[0].centre_mm, стелажи[-1].centre_mm]).length > 0
        # не на стената с вратата
        assert all(p.footprint.distance(Point(врата.център)) > 600 for p in стелажи), стил


def test_кухнята_е_работна_линия(project, catalogue, обзаведено):
    """Прочетено от хладилника: хладилник → плот → мивка → плот → котлони."""
    кухня = _стая(project, "kitchen")
    for стил, placements in обзаведено.items():
        редица = [p for p in placements if p.room_id == кухня.room_id
                  and _категория(catalogue, p) in ("kitchen_run", "stove", "fridge")]
        хладилник = next(p for p in редица if _категория(catalogue, p) == "fridge")
        ред = sorted(редица, key=lambda p: math.dist(p.centre_mm, хладилник.centre_mm))
        роли = []
        for p in ред:
            кат = _категория(catalogue, p)
            if кат == "kitchen_run":
                роля = RoomFurnisher._роля(catalogue.get(p.item_id))
                # шкафът за фурна е мястото на котлоните — вградени в плота му
                кат = {"мивка": "мивка", "фурна": "stove"}.get(роля, "плот")
            роли.append(кат)
        assert роли[0] == "fridge" and роли[1] == "плот" and роли[2] == "мивка", (стил, роли)
        assert роли.index("stove") > роли.index("мивка") + 1, (стил, роли)
        assert роли[-1] == "плот", "до котлоните — плот, не стена"


def test_банята_е_функционална(project, catalogue, обзаведено):
    """Walk-in душ вместо кабина; умивалникът с огледало точно над него и
    смесител на плота; санитарията с луфт; в душа нищо друго."""
    from core.bathroom import ЛУФТ_MM

    баня = _стая(project, "bath")
    врата = next(о for о in _openings_of(project, баня) if о.вид != "window")
    for стил, placements in обзаведено.items():
        тук = [p for p in placements if p.room_id == баня.room_id]
        по_вид = {}
        for p in тук:
            по_вид.setdefault(_категория(catalogue, p), []).append(p)
        assert "shower" not in по_вид, (стил, "малката кабина е махната")
        for нужно in ("shower_screen", "shower_set", "toilet", "vanity", "mirror", "basin_faucet"):
            assert нужно in по_вид, (стил, нужно)
        стъкло = по_вид["shower_screen"][0]
        assert стъкло.зона is not None and стъкло.зона.area >= 0.8e6, стил
        # душът — далеч от вратата
        assert стъкло.зона.distance(Point(врата.център)) > 1000, стил
        # огледало и смесител над всеки умивалник
        for ум in по_вид["vanity"]:
            assert any(math.dist(m.centre_mm, ум.centre_mm) < 250 and m.elevation_mm > ум.elevation_mm
                       for m in по_вид["mirror"]), стил
            assert any(ум.footprint.contains(Point(f.centre_mm)) for f in по_вид["basin_faucet"]), стил
        # санитарията — с луфт; зоната на душа — празна
        for а in по_вид["vanity"] + по_вид["toilet"] + по_вид.get("bathtub", []):
            assert а.footprint.distance(стъкло.зона) >= ЛУФТ_MM - 1, стил
        assert по_вид["toilet"][0].footprint.distance(
            unary_union([v.footprint for v in по_вид["vanity"]])) >= ЛУФТ_MM - 1, стил


def test_планът_на_банята_обяснява_ваната(project, catalogue):
    """Ваната се оценява, не се налага: планът казва защо е или не е."""
    furnisher = room_furnisher(project, _стая(project, "bath"), catalogue, "modern")
    furnisher.bathroom_plan(project.ceiling_mm)
    план = furnisher.bath_plan
    assert план is not None
    assert any(б.startswith("вана:") for б in план.notes)
    assert any(б.startswith("проход:") for б in план.notes)
    assert {"душ", "умивалник", "тоалетна", "проход"} <= set(план.zones)


def test_малка_баня_остава_с_кабина():
    """Баня 2,8 × 1,8 м: walk-in не се побира с умивалник и проход — не се
    вкарва насила, а става кабина."""
    walls = [
        Wall(id="A", start=(0, 0), end=(2800, 0), thickness_mm=200, exterior=True),
        Wall(id="B", start=(2800, 0), end=(2800, 1800), thickness_mm=200, exterior=True),
        Wall(id="C", start=(2800, 1800), end=(0, 1800), thickness_mm=200, exterior=True),
        Wall(id="D", start=(0, 1800), end=(0, 0), thickness_mm=200, exterior=True),
        Wall(id="E", start=(0, 1800), end=(0, 3500), thickness_mm=200, exterior=True),
        Wall(id="F", start=(0, 3500), end=(2800, 3500), thickness_mm=200, exterior=True),
        Wall(id="G", start=(2800, 3500), end=(2800, 1800), thickness_mm=200, exterior=True),
    ]
    openings = [Opening(id="O1", kind="door", wall_id="C", offset_mm=2300, width_mm=700, height_mm=2050),
                Opening(id="O2", kind="door", wall_id="F", offset_mm=1400, width_mm=900, height_mm=2050)]
    rooms = [Room(id="R1", name="Баня", marker=(1400, 900)), Room(id="R2", name="Антре", marker=(1400, 2600))]
    project = Project(name="малка баня", walls=walls, openings=openings, rooms=rooms)
    catalogue = load()
    placements = furnish(project, catalogue, "modern")
    тук = {catalogue.get(p.item_id).category for p in placements if p.room_id == "R1"}
    assert "toilet" in тук
    assert "shower_screen" not in тук and "bathtub" not in тук
    проблеми = [п for п in check(project, catalogue, placements) if п.стая == "Баня"]
    assert not проблеми, [str(п) for п in проблеми]


def test_балконската_врата_е_свободна(project, catalogue, обзаведено):
    балкон = _стая(project, "balcony")
    врата = next(о for о in _openings_of(project, балкон) if о.вид != "window")
    for стил, placements in обзаведено.items():
        for p in placements:
            if p.room_id == балкон.room_id:
                assert p.footprint.distance(Point(врата.в_стаята())) > 500, стил


def test_самостоятелна_тоалетна():
    """Малка тоалетна до антре: чинията с простор, мивката на 20 см от нея,
    огледало над мивката."""
    walls = [
        Wall(id="A", start=(0, 0), end=(3000, 0), thickness_mm=200, exterior=True),
        Wall(id="B", start=(3000, 0), end=(3000, 1800), thickness_mm=200, exterior=True),
        Wall(id="C", start=(3000, 1800), end=(0, 1800), thickness_mm=200, exterior=True),
        Wall(id="D", start=(0, 1800), end=(0, 0), thickness_mm=200, exterior=True),
        Wall(id="E", start=(1300, 0), end=(1300, 1800), thickness_mm=100),
    ]
    openings = [Opening(id="O1", kind="door", wall_id="E", offset_mm=1300, width_mm=700, height_mm=2050),
                Opening(id="O2", kind="door", wall_id="A", offset_mm=2200, width_mm=900, height_mm=2050)]
    rooms = [Room(id="R1", name="Тоалетна", marker=(650, 900)), Room(id="R2", name="Антре", marker=(2200, 900))]
    project = Project(name="тоалетна", walls=walls, openings=openings, rooms=rooms)
    catalogue = load()
    placements = furnish(project, catalogue, "modern")
    тук = {catalogue.get(p.item_id).category: p for p in placements if p.room_id == "R1"}
    assert "toilet" in тук
    if "sink" in тук:
        assert тук["sink"].footprint.distance(тук["toilet"].footprint) >= САНИТАРЕН_ЛУФТ_MM - 1
    проблеми = [п for п in check(project, catalogue, placements) if п.стая == "Тоалетна"]
    assert not проблеми, [str(п) for п in проблеми]
