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


def test_късчетата_отпадат_но_краката_остават():
    """Дотук се пазеше само най-голямото тяло и холната маса излизаше
    плот, който лежи на пода — краката ѝ са отделни части."""
    from core.mesh_fix import solid_parts

    плот = trimesh.creation.box(extents=[1.0, 0.05, 0.6])
    плот.apply_translation([0, 0.4, 0])
    крака = []
    for x, z in [(-0.45, -0.25), (0.45, -0.25), (-0.45, 0.25), (0.45, 0.25)]:
        крак = trimesh.creation.box(extents=[0.05, 0.4, 0.05]).subdivide()
        крак.apply_translation([x, 0.2, z])
        крака.append(крак)
    боклук = trimesh.creation.box(extents=[0.01, 0.01, 0.01])
    боклук.apply_translation([5, 0, 0])

    цяло = trimesh.util.concatenate([плот.subdivide().subdivide(), *крака, боклук])
    изчистено = solid_parts(цяло)

    # краката остават: предметът пази височината си
    assert изчистено.bounds[0][1] < 0.05, "краката са изчезнали"
    # боклукът отпада: предметът не се разпростира до x=5
    assert изчистено.bounds[1][0] < 1.0, "късчето е останало"


# --- изправяне по осите: кадърът вече няма нужда да е фронтален ---------

def завъртян(angle_deg: float) -> trimesh.Trimesh:
    """Шкаф 120×40, завъртян около отвесната ос."""
    mesh = trimesh.creation.box(extents=[1.2, 0.8, 0.4])
    mesh.apply_transform(trimesh.transformations.rotation_matrix(
        np.radians(angle_deg), [0, 1, 0], mesh.centroid))
    return mesh


@pytest.mark.parametrize("angle", [12.0, 30.0, 45.0, 67.0, 80.0])
def test_изправянето_връща_стегнат_габарит(angle):
    """Завъртян шкаф има подут габаритен куб; изправен — верния."""
    from core.mesh_fix import square_up

    mesh, turned = завъртян(angle), None
    подут = mesh.bounds[1] - mesh.bounds[0]
    mesh, turned = square_up(mesh)
    стегнат = mesh.bounds[1] - mesh.bounds[0]

    assert подут[0] * подут[2] > стегнат[0] * стегнат[2]
    assert sorted([round(стегнат[0], 2), round(стегнат[2], 2)]) == [0.4, 1.2]


def test_вече_изправеното_не_се_пипа():
    from core.mesh_fix import square_up

    mesh, angle = square_up(завъртян(0.0))
    assert angle == 0.0


def test_широката_страна_ляга_по_x():
    """Tripo връща широчината по Z; апартаментът я иска по X."""
    from core.mesh_fix import lay_width_along_x

    mesh = trimesh.creation.box(extents=[0.4, 0.8, 1.2])
    mesh, turned = lay_width_along_x(mesh, stated_mm=(1200.0, 400.0, 800.0))
    assert turned and round((mesh.bounds[1] - mesh.bounds[0])[0], 2) == 1.2


def test_обявената_дълбочина_може_да_е_по_голяма_от_широчината():
    """Легло: ширина 160, дължина 200 — дългата страна е дълбочината."""
    from core.mesh_fix import lay_width_along_x

    mesh = trimesh.creation.box(extents=[2.0, 0.5, 1.6])
    mesh, turned = lay_width_along_x(mesh, stated_mm=(1600.0, 2000.0, 500.0))
    size = mesh.bounds[1] - mesh.bounds[0]
    assert turned and round(size[0], 2) == 1.6 and round(size[2], 2) == 2.0


def test_вече_подредената_мрежа_не_се_върти():
    from core.mesh_fix import lay_width_along_x

    mesh = trimesh.creation.box(extents=[1.2, 0.8, 0.4])
    _, turned = lay_width_along_x(mesh, stated_mm=(1200.0, 400.0, 800.0))
    assert not turned
