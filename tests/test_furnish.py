"""Тестове за каталога, обзавеждането и вкарването на мебелите в модела."""

import json
import struct
from pathlib import Path

import pytest

from core.build3d import (FURNITURE_PREFIX, RESERVED_IN_THREE, build_furniture,
                          export, furniture_metadata)
from core.catalogue import load as load_catalogue
from core.furnish import _footprint, furnish, room_kind
from core.geometry import detect_rooms
from core.schema import Project

PLAN = Path(__file__).parent.parent / "samples" / "demo" / "plan.json"
FLAT = {"rug"}


@pytest.fixture(scope="module")
def project() -> Project:
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def catalogue():
    return load_catalogue()


@pytest.fixture(scope="module")
def placements(project, catalogue):
    return furnish(project, catalogue)


# --- каталог -------------------------------------------------------------

def test_всеки_ред_има_свой_3D_модел(catalogue):
    assert catalogue.missing_models() == []


def test_цените_не_са_измислени(catalogue):
    """Ред без проверена цена трябва да го казва, а не да показва число."""
    for item in catalogue.items:
        if item.product is None:
            assert item.note, f"{item.id} няма нито продукт, нито обяснение"
        elif item.product.price is None:
            assert item.product.price_label == "провери в магазина"
        else:
            assert item.product.checked_on is not None, f"{item.id} има цена без дата"


def test_връзките_са_истински_адреси(catalogue):
    for item in catalogue.items:
        if item.product:
            assert item.product.url.startswith("https://")


# --- разпознаване на помещения -------------------------------------------

@pytest.mark.parametrize("name,expected", [
    ("Дневна", "living"), ("хол", "living"),
    ("Спалня", "bedroom"), ("Детска стая", "bedroom"),
    ("Кухня", "kitchen"), ("Антре", "hall"),
    ("Санузел", "bath"), ("Баня с тоалетна", "bath"),
    ("Килер", "other"),
])
def test_типът_помещение_се_познава_по_името(name, expected):
    assert room_kind(name) == expected


# --- разполагане ---------------------------------------------------------

def test_всички_помещения_получават_мебели(project, placements):
    rooms = {room.room_id for room in detect_rooms(project)}
    assert {p.room_id for p in placements} == rooms


def test_нищо_не_излиза_извън_помещението(project, catalogue, placements):
    rooms = {room.room_id: room for room in detect_rooms(project)}
    for placement in placements:
        item = catalogue.get(placement.item_id)
        footprint = _footprint(item, placement.centre_mm, placement.rotation_deg)
        room = rooms[placement.room_id]
        assert room.polygon.buffer(2).contains(footprint), \
            f"{item.name} стърчи извън {room.name}"


def test_мебелите_не_се_застъпват(catalogue, placements):
    standing = [
        (catalogue.get(p.item_id), p) for p in placements
        if p.elevation_mm == 0 and catalogue.get(p.item_id).category not in FLAT
    ]
    for index, (item_a, a) in enumerate(standing):
        for item_b, b in standing[index + 1:]:
            if a.room_id != b.room_id:
                continue
            overlap = (_footprint(item_a, a.centre_mm, a.rotation_deg)
                       .intersection(_footprint(item_b, b.centre_mm, b.rotation_deg)).area)
            assert overlap < 100, f"{item_a.name} се застъпва с {item_b.name}"


def test_пред_вратите_остава_място(project, catalogue, placements):
    """Иначе апартаментът изглежда добре, но не се минава през него."""
    import math
    for opening in project.openings:
        if opening.kind == "window":
            continue
        wall = project.wall_by_id(opening.wall_id)
        (x1, y1), (x2, y2) = wall.start, wall.end
        length = wall.length_mm
        centre = (x1 + (x2 - x1) / length * opening.offset_mm,
                  y1 + (y2 - y1) / length * opening.offset_mm)
        for placement in placements:
            if placement.elevation_mm > 0:
                continue
            item = catalogue.get(placement.item_id)
            if item.category in FLAT:
                continue
            distance = math.dist(centre, placement.centre_mm)
            assert distance > 700, f"{item.name} е на {distance:.0f} mm от отвор {opening.id}"


def test_таванните_тела_висят_на_тавана(project, catalogue, placements):
    lamps = [p for p in placements if catalogue.get(p.item_id).category == "ceiling_lamp"]
    assert lamps
    for lamp in lamps:
        item = catalogue.get(lamp.item_id)
        assert lamp.elevation_mm + item.height_mm == pytest.approx(project.ceiling_mm)


# --- 3D ------------------------------------------------------------------

def test_моделите_приемат_размерите_на_истинския_продукт(catalogue, placements):
    pieces = build_furniture(catalogue, placements)
    assert len(pieces) == len(placements)
    for name, mesh in pieces.items():
        item = catalogue.get(name.split("__", 2)[2])
        width, depth, height = mesh.extents
        if placement_is_rotated := abs(mesh.extents[0] - item.width_mm) > 1:
            width, depth = depth, width   # завъртян на 90°
        assert width == pytest.approx(item.width_mm, rel=0.01)
        assert depth == pytest.approx(item.depth_mm, rel=0.01)
        assert height == pytest.approx(item.height_mm, rel=0.01)


def test_имената_на_възлите_оцеляват_в_three_js(catalogue, placements):
    """Регресия: three.js прекарва имената през sanitizeNodeName, който маха
    ':', '.', '/', '[', ']' и заменя интервалите. С двоеточие в името
    viewer-ът не разпознаваше нито една мебел и щракането мълчеше."""
    for name in build_furniture(catalogue, placements):
        assert not (set(name) & set(RESERVED_IN_THREE)), f"{name!r} ще бъде орязано"
        assert " " not in name
        assert name.startswith(FURNITURE_PREFIX)


def test_метаданните_сочат_към_същите_възли(project, catalogue, placements, tmp_path):
    export(project, tmp_path, catalogue, placements)

    data = (tmp_path / "apartment-shell.glb").read_bytes()
    length = struct.unpack("<I", data[12:16])[0]
    gltf = json.loads(data[20:20 + length])
    in_model = {n.get("name") for n in gltf["nodes"] if n.get("name", "").startswith(FURNITURE_PREFIX)}

    meta = json.loads((tmp_path / "model.json").read_text(encoding="utf-8"))
    in_meta = {entry["node"] for entry in meta["furniture"]}

    assert in_model == in_meta, "щракането ще мълчи — имената не съвпадат"
    assert meta["furniture_total"]["total_items"] == len(placements)


def test_сборът_на_цените_е_по_валути(catalogue, placements, tmp_path):
    export(project=Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8"))),
           out_dir=tmp_path, catalogue=catalogue, placements=placements)
    meta = json.loads((tmp_path / "model.json").read_text(encoding="utf-8"))
    totals = meta["furniture_total"]
    assert totals["unpriced_items"] + sum(
        1 for p in placements
        if (item := catalogue.get(p.item_id)).product and item.product.price is not None
    ) == len(placements)
