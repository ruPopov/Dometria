"""Чертежът на плана за сайта е от същия plan.json като 3D модела."""
import json
from pathlib import Path

import pytest

from core.geometry import detect_rooms
from core.schema import Project
from tools.plan_svg import svg, вериги

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "samples" / "demo_apartment" / "plan.json"


@pytest.fixture(scope="module")
def project():
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


@pytest.mark.parametrize("файл, акцент", [
    ("demo-plan.svg", None),
    ("demo-plan-dims.svg", "размери"),
])
def test_чертежите_на_сайта_са_от_плана(project, файл, акцент):
    """Качените чертежи са точно това, което дава plan.json сега —
    сменя ли се планът, тестът казва, че чертежът трябва да се пусне наново."""
    assert (ROOT / "web" / "assets" / файл).read_text(encoding="utf-8") == svg(project, акцент)


def test_стаите_и_площите_са_на_чертежа(project):
    текст = svg(project)
    for стая in detect_rooms(project):
        площ = f"{стая.polygon.area / 1e6:.1f}".replace(".", ",")
        assert площ in текст, площ


def test_веригите_се_сумират_до_общия_размер(project):
    текст = svg(project)
    for страна, точки in вериги(project).items():
        assert len(точки) >= 3, страна
        for a, b in zip(точки, точки[1:]):
            assert b > a
        общо = f"{(точки[-1] - точки[0]) / 1000:.2f}".replace(".", ",") + " m"
        assert общо in текст, (страна, общо)


def test_акцентът_оцветява_само_размерите(project):
    assert "#d9480f" not in svg(project)
    assert "#d9480f" in svg(project, "размери")


def test_чертежът_е_валиден_svg(project):
    import xml.etree.ElementTree as ET

    корен = ET.fromstring(svg(project))
    assert корен.tag.endswith("svg")
    x, y, w, h = map(float, корен.get("viewBox").split())
    # сайтът резервира мястото по 1580×1130 — пропорцията трябва да съвпада
    assert abs(w / h - 1580 / 1130) < 0.005
