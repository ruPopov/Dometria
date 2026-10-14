"""Завесите рамкират прозореца — дръпнати встрани, не спуснати пред него."""
import json
from pathlib import Path

import pytest
from shapely.geometry import Point

from core.catalogue import load
from core.furnish import ЗАСТЪП_MM, СЪБРАНА_ЗАВЕСА, furnish, kitchen_sills
from core.schema import Project

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


@pytest.fixture(scope="module")
def завеси():
    проект = kitchen_sills(Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8"))))
    каталог = load()
    return проект, [p for p in furnish(проект, каталог, "modern")
                    if каталог.get(p.item_id).category == "curtain"]


def test_по_две_крила_на_прозорец(завеси):
    проект, крила = завеси
    assert крила and all(p.scale_x == pytest.approx(СЪБРАНА_ЗАВЕСА) for p in крила)
    # дневната и спалнята — по две крила на всеки прозорец
    assert len(крила) >= 6


def test_средата_на_прозореца_е_открита(завеси):
    проект, крила = завеси
    from core.build3d import _point_along

    for стена in проект.walls:
        for о in проект.openings_of(стена.id):
            if о.kind != "window":
                continue
            среда = Point(_point_along(стена, о.offset_mm))
            for p in крила:
                # крилото е встрани: от средата на прозореца поне до ръба му
                # минус застъпа и половин крило
                assert p.footprint.distance(среда) > о.width_mm / 2 - ЗАСТЪП_MM - 320.0
