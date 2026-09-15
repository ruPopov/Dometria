"""Тестове за настилките и цената им."""

import json
import re
from pathlib import Path

import pytest

from core.materials import load, for_viewer

ROOT = Path(__file__).parent.parent
TEXTURES = ROOT / "viewer" / "textures.js"


@pytest.fixture(scope="module")
def materials():
    return load()


def test_цените_не_са_измислени(materials):
    """Настилка без проверен продукт се показва, но без число."""
    for floor in materials.floors:
        if floor.product is None:
            assert floor.note, f"{floor.id} няма нито продукт, нито обяснение"
        else:
            assert floor.product.price_per_m2 > 0
            assert floor.product.checked_on is not None, f"{floor.id} има цена без дата"
            assert floor.product.url.startswith("https://")


def test_цената_се_умножава_по_площта(materials):
    floor = materials.get("parquet")
    assert floor.cost(44.34) == pytest.approx(floor.product.price_per_m2 * 44.34, abs=0.01)
    assert materials.get("terrazzo").cost(44.34) is None


def test_описанието_за_viewer_а_носи_сметката(materials):
    rows = for_viewer(materials, 44.34)
    assert len(rows) == len(materials.floors)
    for row in rows:
        if row["product"]:
            product = row["product"]
            assert product["total"] == pytest.approx(product["price_per_m2"] * 44.34, abs=0.01)
            assert product["symbol"] in ("лв.", "€")
        else:
            assert row["note"]


def test_всяка_настилка_има_нарисуван_вид():
    """Ако id-то липсва в textures.js, изборът няма да променя нищо на екрана."""
    painters = set(re.findall(r"\{id: '([a-z]+)'", TEXTURES.read_text(encoding="utf-8")))
    declared = {floor["id"] for floor in json.loads(
        (ROOT / "data" / "materials.json").read_text(encoding="utf-8"))["floors"]}
    assert declared <= painters, f"без рисувач: {declared - painters}"


def test_непозната_настилка_дава_ясна_грешка(materials):
    with pytest.raises(KeyError, match="няма настилка"):
        materials.get("мрамор")
