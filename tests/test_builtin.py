"""Вградената техника: фурната в шкафа за фурна, котлоните в плота над нея."""
import json
import math
from pathlib import Path

import pytest
from shapely.geometry import Point

from core.catalogue import load
from core.decor import decorate
from core.furnish import RoomFurnisher, furnish, kitchen_sills
from core.schema import Project

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


@pytest.fixture(scope="module")
def кухни():
    проект = kitchen_sills(Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8"))))
    каталог = load()
    return проект, каталог, {стил: furnish(проект, каталог, стил) for стил in ("modern", "nordic", "classic")}


@pytest.mark.parametrize("стил", ["modern", "nordic", "classic"])
def test_фурната_е_в_шкафа_котлоните_в_плота(кухни, стил):
    проект, каталог, по_стил = кухни
    мебели = [p for p in по_стил[стил] if p.room_id == "R3"]
    вид = lambda p: каталог.get(p.item_id)
    assert not [p for p in мебели if вид(p).category == "stove"], "печка до вградена техника"
    шкаф = next(p for p in мебели if вид(p).category == "kitchen_run" and RoomFurnisher._роля(вид(p)) == "фурна")
    фурна = next(p for p in мебели if вид(p).category == "oven")
    котлони = next(p for p in мебели if вид(p).category == "hob")
    абсорбатор = next(p for p in мебели if вид(p).category == "hood")
    горе = шкаф.elevation_mm + вид(шкаф).height_mm
    assert шкаф.footprint.contains(Point(фурна.centre_mm))
    assert фурна.elevation_mm + вид(фурна).height_mm < горе                       # под плота
    assert котлони.elevation_mm + вид(котлони).height_mm == pytest.approx(горе + 4.0)  # стъклото върху плота
    assert math.dist(котлони.centre_mm, абсорбатор.centre_mm) < 250                # абсорбаторът — над тях
    # класическата — с ретро фурната в месинг, другите — с черно стъкло
    assert ("ретро" in вид(фурна).name) == (стил == "classic")
    # декорът не стои върху котлоните
    декор = decorate(проект, по_стил[стил], каталог, стил)
    assert not any(d.room_id == "R3" and котлони.footprint.contains(Point(d.centre_mm)) for d in декор)
