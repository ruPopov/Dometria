"""Плоските модели се строят по обявените размери, не се възстановяват."""
import numpy as np
import pytest
import trimesh

from core.panel import THICKNESS_MM, build, panel_for, texture_with_edge


def photo(width=60, height=90, colour=(40, 90, 160)):
    image = np.zeros((height, width, 3), np.uint8)
    image[:, :] = colour
    return image, np.ones((height, width), bool)


def test_размерите_са_точни_до_милиметър():
    """Щом магазинът пише 200×140 см, моделът е точно толкова."""
    image, mask = photo()
    mesh = build(panel_for("wall_art", 600, 900), image, mask)
    width, height, depth = mesh.bounds[1] - mesh.bounds[0]
    assert width == pytest.approx(0.6, abs=1e-6)
    assert height == pytest.approx(0.9, abs=1e-6)
    assert depth == pytest.approx(THICKNESS_MM["wall_art"] / 1000, abs=1e-6)


def test_килимът_ляга_на_пода():
    image, mask = photo()
    mesh = build(panel_for("rug", 2000, 1400), image, mask)
    width, height, depth = mesh.bounds[1] - mesh.bounds[0]
    assert height == pytest.approx(THICKNESS_MM["rug"] / 1000, abs=1e-6)
    assert (width, depth) == pytest.approx((2.0, 1.4), abs=1e-6)


def test_предметът_стъпва_на_пода():
    image, mask = photo()
    mesh = build(panel_for("tv", 1240, 720), image, mask)
    assert mesh.bounds[0][1] == pytest.approx(0.0, abs=1e-9)


def test_габаритът_пасва_точно():
    """Върховете са по осите — затова такъв модел не застава накриво."""
    image, mask = photo()
    mesh = build(panel_for("mirror", 600, 800), image, mask)
    assert len(mesh.vertices) == 8
    assert mesh.volume == pytest.approx(0.6 * 0.8 * THICKNESS_MM["mirror"] / 1000, rel=1e-6)


def test_снимката_влиза_като_текстура():
    image, mask = photo()
    mesh = build(panel_for("wall_art", 600, 900), image, mask)
    assert mesh.visual.kind == "texture"
    assert mesh.visual.uv is not None and len(mesh.visual.uv) == 8


def test_кантът_взима_средния_цвят_на_предмета():
    """Кантът не се вижда на снимката — вместо да се опъва лицето."""
    image, mask = photo(colour=(200, 40, 40))
    texture, share = texture_with_edge(image, mask)
    assert 0.9 < share < 1.0
    bottom = np.asarray(texture)[-1]
    assert bottom[:, 0].mean() > 150 and bottom[:, 1].mean() < 90


def test_дебелината_зависи_от_вида():
    assert THICKNESS_MM["rug"] < THICKNESS_MM["wall_art"] < THICKNESS_MM["tv"]
    assert panel_for("непознат вид", 100, 100).thickness_mm > 0
