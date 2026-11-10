"""Подредбата не бива да се връща към грешките, заради които е писана.

Всеки вид тук е намерен в истинската подредба на демо апартамента:
картини в ламелите, огледало върху вратата на банята, завеса през
телевизионния шкаф, картини „над масата", които висят във въздуха.
"""
import json
from pathlib import Path

import pytest

from core.catalogue import load
from core.furnish import furnish
from core.layout_check import check
from core.schema import Project

ДЕМО = Path(__file__).parent.parent / "samples" / "demo" / "plan.json"


@pytest.fixture(scope="module")
def project():
    return Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def catalogue():
    return load()


@pytest.mark.parametrize("style", ["modern", "nordic", "classic"])
def test_подредбата_е_чиста(project, catalogue, style):
    placements = furnish(project, catalogue, style)
    проблеми = check(project, catalogue, placements)
    assert not проблеми, "\n".join(str(п) for п in проблеми)


@pytest.mark.parametrize("style", ["modern", "nordic", "classic"])
def test_завесата_над_мебел_е_скъсена(project, catalogue, style):
    """Завеса с мебел под нея стига до перваза, не до пода."""
    placements = furnish(project, catalogue, style)
    for p in placements:
        if catalogue.get(p.item_id).category != "curtain":
            continue
        под = [q for q in placements
               if q.elevation_mm == 0 and q is not p
               and catalogue.get(q.item_id).category not in {"rug", "curtain"}
               and p.footprint.intersection(q.footprint).area > 100]
        if под:
            assert p.elevation_mm > 0 and p.scale_z < 1.0


def test_проверката_хваща_картина_върху_прозорец(project, catalogue):
    """Самата проверка трябва да вижда грешките — иначе нулата не значи нищо."""
    from core.furnish import Placement, _footprint

    картина = next(i for i in catalogue.items if i.category == "wall_art")
    # в средата на прозореца P1 на стена W1, от вътрешната страна
    centre = (2500.0, 125.0 + картина.depth_mm / 2 + 10)
    p = Placement(картина.id, "R1", "modern", centre, 0.0, 1400.0,
                  _footprint(картина, centre, 0.0))
    видове = {п.вид for п in check(project, catalogue, [p])}
    assert "върху_отвор" in видове


# --- видовете, които проверката не виждаше ------------------------------------

def _сложи(catalogue, категория, стая, centre, rotation=0.0, elevation=0.0, име=None):
    from core.furnish import Placement, _footprint

    item = next(i for i in catalogue.items if i.category == категория
                and (име is None or име in i.name))
    return Placement(item.id, стая, "modern", centre, rotation, elevation,
                     _footprint(item, centre, rotation))


def _видове(project, catalogue, *placements):
    return {п.вид for п in check(project, catalogue, list(placements))}


def test_мебел_през_стената(project, catalogue):
    """Диванът е наполовина в южната стена на дневната."""
    диван = _сложи(catalogue, "sofa", "R1", (2500.0, 150.0))
    assert "в_стената" in _видове(project, catalogue, диван)


def test_мебел_пред_врата(project, catalogue):
    """Шкаф точно пред входната врата D1 (стена W2, x = 8000, y = 3000)."""
    шкаф = _сложи(catalogue, "shoe_rack", "R3", (7650.0, 3000.0), rotation=90.0)
    assert "пред_врата" in _видове(project, catalogue, шкаф)


def test_висока_мебел_пред_прозорец(project, catalogue):
    """Гардероб пред прозореца P1 (перваз 80 см) го затваря."""
    гардероб = _сложи(catalogue, "wardrobe", "R1", (2500.0, 450.0))
    assert "пред_прозорец" in _видове(project, catalogue, гардероб)


def test_ниска_мебел_под_перваза_е_наред(project, catalogue):
    ниска = next(i for i in catalogue.items if i.category == "tv_stand" and i.height_mm < 780)
    from core.furnish import Placement, _footprint

    c = (2500.0, 125.0 + 25.0 + ниска.depth_mm / 2)
    p = Placement(ниска.id, "R1", "modern", c, 0.0, 0.0, _footprint(ниска, c, 0.0))
    assert "пред_прозорец" not in _видове(project, catalogue, p)


def test_умивалник_над_тоалетната(project, catalogue):
    """Точно това беше в банята: умивалникът висеше над казанчето.

    Вертикално двете се разминават с 13 мм и проверката за застъпване го
    пропускаше — но под окачения умивалник трябва да има свободен под."""
    тоалетна = _сложи(catalogue, "toilet", "R4", (5666.0, 1590.0), rotation=-180.0)
    мивка = _сложи(catalogue, "sink", "R4", (5919.0, 1770.0), rotation=-180.0,
                   elevation=782.5, име="Vitoria")
    assert "под_мивката" in _видове(project, catalogue, тоалетна, мивка)


def test_мебел_във_въздуха(project, catalogue):
    """Диван на половин метър над пода и ваза, която не стои на нищо."""
    диван = _сложи(catalogue, "sofa", "R1", (2500.0, 2000.0), elevation=500.0)
    ваза = _сложи(catalogue, "vase", "R1", (1500.0, 2000.0), elevation=600.0)
    видове = [п.вид for п in check(project, catalogue, [диван, ваза])]
    assert видове.count("във_въздуха") == 2


def test_полилей_не_виси_от_тавана(project, catalogue):
    полилей = _сложи(catalogue, "ceiling_lamp", "R1", (2500.0, 2000.0), elevation=1200.0)
    assert "във_въздуха" in _видове(project, catalogue, полилей)


def test_над_тавана(project, catalogue):
    огледало = _сложи(catalogue, "mirror", "R3", (5731.0, 2085.0), elevation=2000.0,
                      име="STUDSTRUP")
    assert "над_тавана" in _видове(project, catalogue, огледало)


def test_ваза_върху_шкаф_е_наред(project, catalogue):
    шкаф = _сложи(catalogue, "cabinet", "R1", (2500.0, 2000.0))
    височина = catalogue.get(шкаф.item_id).height_mm
    ваза = _сложи(catalogue, "vase", "R1", (2500.0, 2000.0), elevation=височина)
    assert "във_въздуха" not in _видове(project, catalogue, шкаф, ваза)


def test_гардероб_до_леглото(project, catalogue):
    """Гардероб, опрян в края на леглото — вратите му не се отварят."""
    легло = _сложи(catalogue, "bed", "R1", (2000.0, 2500.0), rotation=-180.0)
    дълбочина = catalogue.get(легло.item_id).depth_mm
    гардероб = _сложи(catalogue, "wardrobe", "R1", (2000.0, 2500.0 - дълбочина / 2 - 500.0))
    assert "без_място" in _видове(project, catalogue, легло, гардероб)
