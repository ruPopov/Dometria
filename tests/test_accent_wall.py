"""Акцентната стена е там, където я слага проектантът: зад леглото и зад
телевизора — не на най-дългата стена встрани."""
import json
from pathlib import Path

import pytest
from shapely.geometry import LineString, Point

from core.build3d import cladding_footprints, opening_footprint, проектен_участък
from core.catalogue import load
from core.furnish import furnish, room_kind, wall_segments
from core.geometry import detect_rooms
from core.schema import Project

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


@pytest.fixture(scope="module")
def демо():
    проект = Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8")))
    каталог = load()
    return проект, каталог, furnish(проект, каталог, "modern")


def _в(стая, мебели, каталог, категория):
    return next(p for p in мебели if каталог.get(p.item_id).category == категория
                and стая.polygon.contains(Point(p.centre_mm)))


def test_ламелите_са_зад_леглото(демо):
    проект, каталог, мебели = демо
    облицовки = cladding_footprints(проект)
    спалня = next(с for с in detect_rooms(проект) if room_kind(с.name) == "bedroom")
    легло = _в(спалня, мебели, каталог, "bed")
    assert облицовки[спалня.room_id].distance(легло.footprint) < 100.0
    # и по средата им — таблата не е избутана в ъгъла
    център, посока, _, _ = проектен_участък(проект, спалня)
    встрани = abs((легло.centre_mm[0] - център[0]) * посока[0] + (легло.centre_mm[1] - център[1]) * посока[1])
    assert встрани < 150.0


def test_медийната_стена_е_облицована(демо):
    проект, каталог, мебели = демо
    облицовки = cladding_footprints(проект)
    дневна = next(с for с in detect_rooms(проект) if room_kind(с.name) == "living")
    шкаф = _в(дневна, мебели, каталог, "tv_stand")
    assert облицовки[дневна.room_id].distance(шкаф.footprint) < 100.0


def test_спалнята_не_облицова_стената_с_вратата(демо):
    """Северната стена на спалнята е по-дълга, но в нея е вратата — таблата
    на леглото не застава до вратата, значи и ламелите не."""
    проект, _, _ = демо
    спалня = next(с for с in detect_rooms(проект) if room_kind(с.name) == "bedroom")
    център, _, навътре, дължина = проектен_участък(проект, спалня)
    стена = next(s for s in wall_segments(спалня.polygon, спалня.open_edges)
                 if LineString([s.start, s.end]).distance(Point(център)) < 1.0)
    врати = [opening_footprint(w, о, 60.0) for w in проект.walls
             for о in проект.openings_of(w.id) if о.kind != "window"]
    assert дължина >= 2700.0
    assert all(LineString([стена.start, стена.end]).distance(в) > 30.0 for в in врати)
