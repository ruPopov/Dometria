"""Релсата със спотовете — пред акцентната стена, спотовете към нея."""
import json
import math
from pathlib import Path

import pytest

from core.build3d import cladding_footprints
from core.catalogue import load
from core.furnish import РЕЛСА_ОТ_СТЕНАТА_MM, furnish, kitchen_sills
from core.schema import Project

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


@pytest.fixture(scope="module")
def по_стил():
    проект = kitchen_sills(Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8"))))
    каталог = load()
    return проект, каталог, {стил: furnish(проект, каталог, стил) for стил in ("modern", "nordic", "classic")}


def _от_вид(каталог, мебели, вид):
    return [p for p in мебели if каталог.get(p.item_id).category == вид]


def test_релсата_е_пред_ламелите_спотовете_гледат_към_тях(по_стил):
    проект, каталог, стилове = по_стил
    облицовка = cladding_footprints(проект)["R2"]
    for стил in ("modern", "nordic"):
        релса = _от_вид(каталог, стилове[стил], "track")[0]
        assert релса.room_id == "R2"
        # успоредно на стената, на 70 см от лицето на ламелите
        assert релса.footprint.distance(облицовка) == pytest.approx(
            РЕЛСА_ОТ_СТЕНАТА_MM - каталог.get(релса.item_id).depth_mm / 2, abs=40)
        спотове = _от_вид(каталог, стилове[стил], "track_spot")
        assert len(спотове) == 3
        for спот in спотове:
            # лицето на спота (+y при 0°) гледа към стената
            ъгъл = math.radians(спот.rotation_deg)
            напред = (-math.sin(ъгъл), math.cos(ъгъл))
            към_стената = (облицовка.centroid.x - спот.centre_mm[0], облицовка.centroid.y - спот.centre_mm[1])
            assert напред[0] * към_стената[0] + напред[1] * към_стената[1] > 0
            # виси точно под релсата
            assert спот.elevation_mm + каталог.get(спот.item_id).height_mm == pytest.approx(релса.elevation_mm)


def test_класическият_е_без_релса(по_стил):
    _, каталог, стилове = по_стил
    assert not _от_вид(каталог, стилове["classic"], "track")
    assert not _от_вид(каталог, стилове["classic"], "track_spot")
