"""Изправяне на мрежа от възстановяване: наклон, оси, посока."""
import math

import numpy as np
import pytest
import trimesh

from core.mesh_fix import (back_side, biggest_part, extents_mm, face_outward,
                           faces_camera, level, simplify, stand_up, tilt_deg,
                           top_normal, turn_to_front)


def table(tilt_deg_value: float = 0.0, axis=(1, 0, 0)) -> trimesh.Trimesh:
    """Маса с плот и корпус, по желание наклонена."""
    top = trimesh.creation.box(extents=[1.0, 0.05, 0.6])
    top.apply_translation([0, 0.4, 0])
    body = trimesh.creation.box(extents=[0.9, 0.4, 0.5])
    body.apply_translation([0, 0.2, 0])
    mesh = trimesh.util.concatenate([top, body]).subdivide()
    if tilt_deg_value:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(
            math.radians(tilt_deg_value), list(axis)))
    return mesh


def chair(back_at_deg: float = 0.0) -> trimesh.Trimesh:
    """Стол със седалка и висока облегалка, по желание завъртян."""
    seat = trimesh.creation.box(extents=[0.5, 0.1, 0.5])
    back = trimesh.creation.box(extents=[0.1, 0.5, 0.5])
    back.apply_translation([0.2, 0.3, 0.0])
    mesh = trimesh.util.concatenate([seat, back]).subdivide().subdivide()
    if back_at_deg:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(
            math.radians(-back_at_deg), [0, 1, 0]))
    return mesh


# --- наклон ---------------------------------------------------------------

@pytest.mark.parametrize("angle", [4.0, 9.0, 14.0, 21.0])
def test_наклонът_се_мери_и_изправя(angle):
    """Наклоненият плот беше това, което се виждаше като „крив" предмет."""
    mesh = table(angle)
    assert tilt_deg(mesh) == pytest.approx(angle, abs=0.6)

    mesh, fixed = level(mesh)
    assert fixed == pytest.approx(angle, abs=0.6)
    assert tilt_deg(mesh) < 0.5, "след изправянето плотът е хоризонтален"


def test_изправянето_не_мени_посоката():
    """Върти се около хоризонтална ос, тоест лицето остава накъдето беше."""
    mesh = chair(90.0)
    before = back_side(mesh)[0]
    mesh.apply_transform(trimesh.transformations.rotation_matrix(
        math.radians(11), [1, 0, 0]))
    mesh, _ = level(mesh)
    assert back_side(mesh)[0] == pytest.approx(before, abs=8.0)


def test_правият_плот_не_се_пипа():
    mesh = table()
    _, fixed = level(mesh)
    assert fixed == 0.0


def test_без_равен_плот_няма_какво_да_се_изправя():
    """Кълбо: няма хоризонтална повърхност, мярката трябва да мълчи."""
    ball = trimesh.creation.icosphere(subdivisions=3)
    assert top_normal(ball) is not None or tilt_deg(ball) == 0.0
    _, fixed = level(ball)
    assert fixed == pytest.approx(0.0, abs=1.0)


# --- оси и посока ---------------------------------------------------------

def test_изправянето_слага_оста_на_обектива_по_Z():
    """TripoSR връща Z нагоре, а оста на обектива се пада по X.

    Двата четвърт оборота са безопасни: габаритният куб остава точен.
    """
    mesh = trimesh.creation.box(extents=[0.3, 0.7, 1.1])   # X, Y, Z преди
    before = sorted(mesh.bounds[1] - mesh.bounds[0])
    mesh = stand_up(mesh)
    after = sorted(mesh.bounds[1] - mesh.bounds[0])
    assert after == pytest.approx(before), "четвърт оборот не надува габарита"
    # височината (беше по Z) сега е по Y
    size = mesh.bounds[1] - mesh.bounds[0]
    assert size[1] == pytest.approx(1.1, abs=1e-6)


def test_гърбът_се_намира_и_силата_личи():
    strong = back_side(chair())
    assert strong[1] > 0.12, "изразената облегалка дава силен сигнал"
    assert abs(strong[0]) < 12, "облегалката е на +X, тоест 0°"

    ball = trimesh.creation.icosphere(subdivisions=3)
    assert back_side(ball)[1] < 0.12, "симетричното тяло няма гръб"


def test_обръщането_е_само_на_180_градуса():
    """Габаритът трябва да остане точен — заради това счупи първият опит."""
    mesh = chair(-90.0)            # гръб към -Z, тоест с лице към камерата
    before = (mesh.bounds[1] - mesh.bounds[0]).copy()

    mesh, turned = turn_to_front(mesh)
    after = mesh.bounds[1] - mesh.bounds[0]
    assert turned, "трябваше да се обърне"
    assert after == pytest.approx(before, abs=1e-6), "габаритът се е раздул"
    assert faces_camera(mesh), "след обръщането лицето е към -Z"


def test_вече_обърнатият_не_се_пипа():
    mesh = chair(90.0)             # гръб към +Z
    _, turned = turn_to_front(mesh)
    assert not turned


def test_симетричният_предмет_се_смята_за_обърнат_правилно():
    ball = trimesh.creation.icosphere(subdivisions=3)
    _, turned = turn_to_front(ball)
    assert not turned


# --- останалите стъпки ----------------------------------------------------

def test_обратната_навивка_се_оправя():
    mesh = trimesh.creation.box(extents=[1, 1, 1])
    mesh.invert()
    assert mesh.volume < 0
    assert face_outward(mesh).volume > 0


def test_остава_най_голямото_парче():
    big = trimesh.creation.box(extents=[1, 1, 1]).subdivide()
    small = trimesh.creation.box(extents=[0.1, 0.1, 0.1])
    small.apply_translation([5, 0, 0])
    together = trimesh.util.concatenate([big, small])
    assert len(biggest_part(together).faces) == len(big.faces)


def test_опростяването_пази_цветовете():
    mesh = trimesh.creation.icosphere(subdivisions=5)
    mesh.visual.vertex_colors = np.tile([200, 40, 40, 255], (len(mesh.vertices), 1))
    smaller, before = simplify(mesh, target=500)
    assert before > len(smaller.faces)
    assert len(smaller.visual.vertex_colors) == len(smaller.vertices)
    assert smaller.visual.vertex_colors[:, 0].mean() > 150, "цветът е изгубен"


def test_дребната_мрежа_не_се_опростява():
    mesh = trimesh.creation.box()
    smaller, before = simplify(mesh, target=24_000)
    assert before == len(smaller.faces)


def test_габаритът_се_мащабира_по_обявената_височина():
    """Възстановяването е без мащаб; височината идва от магазина."""
    mesh = trimesh.creation.box(extents=[0.4, 0.8, 0.2])
    width, depth, height = extents_mm(mesh, 800.0)
    assert height == 800.0
    assert width == pytest.approx(400.0, abs=1.0)
    assert depth == pytest.approx(200.0, abs=1.0)
