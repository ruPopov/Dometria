

def test_back_angle_finds_the_backrest():
    """Облегалката трябва да легне на +Z, за да гледа предметът към -Z."""
    import math

    import numpy as np
    import trimesh

    from tools.photo_to_3d import back_angle

    # седалка + висока облегалка, вдигната отзад по оста X
    seat = trimesh.creation.box(extents=[0.5, 0.1, 0.5])
    back = trimesh.creation.box(extents=[0.1, 0.5, 0.5])
    back.apply_translation([0.2, 0.3, 0.0])
    chair = trimesh.util.concatenate([seat, back]).subdivide().subdivide()
    # завъртян косо, както го възстановява TripoSR от снимка под ъгъл
    chair.apply_transform(
        trimesh.transformations.rotation_matrix(math.radians(37), [0, 1, 0])
    )

    angle, strength = back_angle(chair)
    assert strength >= 0.12, "изразената облегалка трябва да се разпознае"
    # облегалката беше на +X (0°); въртене с +37° около Y смъква ъгъла с 37°
    assert abs(((angle + 37) + 180) % 360 - 180) < 12, angle

    # мрежата не бива да се променя от измерването
    assert chair.vertices.shape[0] > 0
    before = chair.bounds.copy()
    back_angle(chair)
    assert (chair.bounds == before).all(), "измерването не пипа мрежата"


def test_back_angle_is_weak_for_symmetric_pieces():
    """Кръгла масичка няма предна страна — не бива да се върти напосоки."""
    import trimesh

    from tools.photo_to_3d import back_angle

    table = trimesh.creation.cylinder(radius=0.4, height=0.45)
    table.apply_transform(
        trimesh.transformations.rotation_matrix(1.5708, [1, 0, 0])
    )
    _, strength = back_angle(table)
    assert strength < 0.12


def test_safe_url_encodes_spaces():
    from tools.photo_to_3d import safe_url

    assert safe_url("https://videnov.bg/a/Sima CAMERA 1.jpg?v=2") == (
        "https://videnov.bg/a/Sima%20CAMERA%201.jpg?v=2"
    )
    assert safe_url("https://cdn3.jysk.com/getimage/wd3.large/284055") == (
        "https://cdn3.jysk.com/getimage/wd3.large/284055"
    )
