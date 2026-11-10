"""Кои стаи имат прозорец — в тези без прозорец лампите светят и денем."""
import json
from pathlib import Path

from core.build3d import build_metadata
from core.schema import Project

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


def test_банята_и_килерът_са_без_дневна_светлина():
    проект = Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8")))
    стаи = {r["name"]: r["daylight"] for r in build_metadata(проект, cameras=[])["rooms"]}
    assert стаи["Баня"] is False and стаи["Килер"] is False
    assert стаи["Спалня"] and стаи["Дневна"] and стаи["Кухня"]
