"""Картините: истински продукти, нарисувани по вид, окачени като в проект."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from shapely.geometry import Point

from core.catalogue import Art, load
from core.furnish import КАРТИНА_ЛУФТ_MM, КАРТИНА_ОТ_ПРОЗОРЕЦ_MM, furnish, kitchen_sills
from core.schema import Project
from tools.make_furniture import вариант_за

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


def test_палитрата_е_от_истински_цветове():
    Art(genre="brush", palette=["#ffffff", "#000000", "#808080"])
    with pytest.raises(ValidationError):
        Art(genre="brush", palette=["бяло", "#000000", "#808080"])
    with pytest.raises(ValidationError):
        Art(genre="кубизъм", palette=["#ffffff", "#000000", "#808080"])


def test_картините_имат_продукт_и_рисунка():
    каталог = load()
    картини = [i for i in каталог.items if i.category == "wall_art" and i.art is not None]
    assert len(картини) >= 8
    for i in картини:
        assert i.confirmed and i.product.url.startswith("https://bauhaus.bg/")
        # Blender получава жанра, палитрата, рамката и броя
        жанр, палитра, рамка, брой = вариант_за(i, None).split("|")
        assert жанр == i.art.genre and палитра.split(",") == i.art.palette
        assert int(брой) == i.art.pieces and рамка in ("frame", "canvas")


@pytest.fixture(scope="module")
def окачени():
    проект = kitchen_sills(Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8"))))
    каталог = load()
    return проект, каталог, {стил: furnish(проект, каталог, стил) for стил in ("modern", "nordic", "classic")}


def test_картината_виси_сама_и_всяка_стая_има_своя(окачени):
    _, каталог, по_стил = окачени
    for стил, мебели in по_стил.items():
        картини = [p for p in мебели if каталог.get(p.item_id).category == "wall_art"
                   and каталог.get(p.item_id).art is not None]
        assert картини, стил
        # една и съща картина не се повтаря в апартамента
        assert len({p.item_id for p in картини}) == len(картини), стил


def test_картините_дишат_и_не_са_до_прозореца(окачени):
    проект, каталог, по_стил = окачени
    from core.build3d import opening_footprint

    прозорци = [opening_footprint(w, о, 60.0) for w in проект.walls
                for о in проект.openings_of(w.id) if о.kind == "window"]
    for мебели in по_стил.values():
        картини = [p for p in мебели if каталог.get(p.item_id).category == "wall_art"]
        for a in картини:
            assert all(a is b or a.room_id != b.room_id
                       or a.footprint.distance(b.footprint) >= КАРТИНА_ЛУФТ_MM - 1 for b in картини)
            assert all(a.footprint.distance(п) >= КАРТИНА_ОТ_ПРОЗОРЕЦ_MM - 120 for п in прозорци)
            # и не зад завеса
            for p in мебели:
                if каталог.get(p.item_id).category == "curtain":
                    assert a.footprint.distance(p.footprint) >= 150.0 - 1
