

def test_align_front_turns_back_to_plus_z():
    """Облегалката трябва да легне на +Z, за да гледа предметът към -Z."""
    import math

    import numpy as np
    import trimesh

    from tools.photo_to_3d import align_front

    # седалка + висока облегалка, вдигната отзад по оста X
    seat = trimesh.creation.box(extents=[0.5, 0.1, 0.5])
    back = trimesh.creation.box(extents=[0.1, 0.5, 0.5])
    back.apply_translation([0.2, 0.3, 0.0])
    chair = trimesh.util.concatenate([seat, back]).subdivide().subdivide()
    # завъртян косо, както го възстановява TripoSR от снимка под ъгъл
    chair.apply_transform(
        trimesh.transformations.rotation_matrix(math.radians(37), [0, 1, 0])
    )

    turned, angle = align_front(chair.copy())
    assert angle is not None, "изразената облегалка трябва да се разпознае"

    low, high = turned.bounds
    centres = turned.triangles_center
    areas = turned.area_faces
    top = centres[:, 1] > low[1] + 0.55 * (high[1] - low[1])
    weight = areas[top] / areas[top].sum()
    centre = (low + high) / 2
    dx = (centres[top, 0] * weight).sum() - centre[0]
    dz = (centres[top, 2] * weight).sum() - centre[2]
    assert dz > 0, "гърбът е на +Z"
    assert abs(dx) < abs(dz) / 4, "гърбът гледа по оста, не косо"


def test_align_front_leaves_symmetric_pieces_alone():
    """Кръгла масичка няма предна страна — не бива да се върти напосоки."""
    import trimesh

    from tools.photo_to_3d import align_front

    table = trimesh.creation.cylinder(radius=0.4, height=0.45)
    table.apply_transform(
        trimesh.transformations.rotation_matrix(1.5708, [1, 0, 0])
    )
    _, angle = align_front(table)
    assert angle is None


def test_safe_url_encodes_spaces():
    from tools.photo_to_3d import safe_url

    assert safe_url("https://videnov.bg/a/Sima CAMERA 1.jpg?v=2") == (
        "https://videnov.bg/a/Sima%20CAMERA%201.jpg?v=2"
    )
    assert safe_url("https://cdn3.jysk.com/getimage/wd3.large/284055") == (
        "https://cdn3.jysk.com/getimage/wd3.large/284055"
    )
