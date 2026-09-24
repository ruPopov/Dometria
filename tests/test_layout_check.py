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
