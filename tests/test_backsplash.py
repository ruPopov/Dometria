"""Гърбът на кухнята: плочката между плота и горните шкафове."""
import json
from pathlib import Path

import pytest
from shapely.geometry import LineString

from core.build3d import гръб_за_огледа, гръб_на_плота, opening_footprint
from core.catalogue import load
from core.furnish import furnish, kitchen_sills
from core.materials import backsplash_for_viewer, load as load_materials
from core.schema import Project

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


@pytest.fixture(scope="module")
def демо():
    проект = kitchen_sills(Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8"))))
    каталог = load()
    return проект, каталог, furnish(проект, каталог, "modern")


def test_гърбът_е_от_плота_до_горните_шкафове(демо):
    проект, каталог, мебели = демо
    участъци = гръб_на_плота(проект, каталог, мебели)
    assert участъци
    плот = max(p.elevation_mm + каталог.get(p.item_id).height_mm * p.scale_z for p in мебели
               if каталог.get(p.item_id).category in ("kitchen_run", "stove"))
    горни = min(p.elevation_mm for p in мебели if каталог.get(p.item_id).category == "kitchen_upper")
    for у in участъци:
        assert у["bottom"] == pytest.approx(плот, abs=1.0)
        assert у["top"] == pytest.approx(горни, abs=1.0)
        assert 2000.0 < LineString([у["a"], у["b"]]).length < 4000.0


def test_гърбът_не_минава_през_прозорец(демо):
    проект, каталог, мебели = демо
    for у in гръб_на_плота(проект, каталог, мебели):
        линия = LineString([у["a"], у["b"]])
        for стена in проект.walls:
            for о in проект.openings_of(стена.id):
                if о.sill_mm < у["top"] and о.top_mm > у["bottom"]:
                    assert далеч_от(линия, opening_footprint(стена, о, 60.0))


def далеч_от(линия, следа) -> bool:
    return линия.intersection(следа.buffer(-5.0)).length < 1.0


def test_зад_хладилника_няма_гръб(демо):
    проект, каталог, мебели = демо
    хладилник = next(p for p in мебели if каталог.get(p.item_id).category == "fridge")
    for у in гръб_на_плота(проект, каталог, мебели):
        assert LineString([у["a"], у["b"]]).distance(хладилник.footprint.centroid) > 250.0


def test_гърбът_има_плочка_и_цена_по_стила(демо):
    проект, каталог, мебели = демо
    участъци = гръб_за_огледа(гръб_на_плота(проект, каталог, мебели))
    for стил in ("modern", "nordic", "classic"):
        гръб = backsplash_for_viewer(load_materials(), участъци, стил)
        assert гръб["tile"]["product"]["total"] > 0
        assert 1.0 < гръб["area_m2"] < 3.0
    # в огледа Z е −y
    assert участъци[0]["a"][1] < 0
