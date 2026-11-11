"""Текстурата от снимките (`core.reconstruct.texture`) — върху измислена кутия с
известни цветове: всяка стена има свой цвят, „снимките“ са изгледи на същата
кутия от известни камери. Без Blender, без мрежа, без външни услуги."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pytest
from PIL import Image

from core.reconstruct import texture
from core.reconstruct.carve import Camera

SIZE = (400.0, 300.0, 500.0)
ЦВЕТОВЕ = {"front": (0.85, 0.20, 0.20), "back": (0.20, 0.70, 0.25), "left": (0.20, 0.30, 0.85),
           "right": (0.90, 0.80, 0.15), "top": (0.60, 0.25, 0.70), "bottom": (0.15, 0.65, 0.70)}
РЕД = list(ЦВЕТОВЕ)                      # клетките на разгъвката: 3 × 2


@dataclass
class Изглед:
    kind: str
    mask: np.ndarray
    path: str
    camera: Camera


def кутия() -> texture.Body:
    W, D, H = SIZE
    стени = {"front": ([0, D, 0], [W, D, 0], [W, D, H], [0, D, H], [0, 1, 0]),
             "back": ([W, 0, 0], [0, 0, 0], [0, 0, H], [W, 0, H], [0, -1, 0]),
             "left": ([0, 0, 0], [0, D, 0], [0, D, H], [0, 0, H], [-1, 0, 0]),
             "right": ([W, D, 0], [W, 0, 0], [W, 0, H], [W, D, H], [1, 0, 0]),
             "top": ([0, D, H], [W, D, H], [W, 0, H], [0, 0, H], [0, 0, 1]),
             "bottom": ([0, 0, 0], [W, 0, 0], [W, D, 0], [0, D, 0], [0, 0, -1])}
    v, n, uv, f = [], [], [], []
    for i, име in enumerate(РЕД):
        a, b, c, d, нормала = стени[име]
        u0, v0 = (i % 3) / 3 + 0.02, (i // 3) / 2 + 0.02
        u1, v1 = (i % 3 + 1) / 3 - 0.02, (i // 3 + 1) / 2 - 0.02
        k = len(v)
        v += [a, b, c, d]
        n += [нормала] * 4
        uv += [[u0, v1], [u1, v1], [u1, v0], [u0, v0]]
        f += [[k, k + 1, k + 2], [k, k + 2, k + 3]]
    return texture.Body(np.array(v, np.float32), np.array(f), np.array(n, np.float32), np.array(uv, np.float32),
                        np.zeros(len(f), np.int64), {0: np.array([0.5, 0.5, 0.5]), -1: np.array([0.8, 0.8, 0.8])})


def истинска_текстура(px: int = 300) -> np.ndarray:
    t = np.zeros((px, px, 3), np.float32)
    for i, име in enumerate(РЕД):
        t[(i // 3) * px // 2:(i // 3 + 1) * px // 2, (i % 3) * px // 3:(i % 3 + 1) * px // 3] = ЦВЕТОВЕ[име]
    return t


def изглед(tmp_path, kind: str, azimuth: float, elevation: float = 8.0) -> Изглед:
    cam = Camera(azimuth, elevation, 3000.0, 0.6, 240.0, 250.0)
    картина, силует = texture.render(кутия(), cam, (500, 480), SIZE, истинска_текстура())
    path = tmp_path / f"{kind}.png"
    Image.fromarray((картина * 255 + 0.5).astype(np.uint8)).save(path)
    return Изглед(kind, силует, str(path), cam)


def цвят_на(image: Image.Image, име: str) -> np.ndarray:
    """Средният цвят в средата на клетката на стената."""
    a = np.asarray(image, np.float32) / 255
    px = a.shape[0]
    i = РЕД.index(име)
    r0, c0 = (i // 3) * px // 2, (i % 3) * px // 3
    return a[r0 + px // 8:r0 + px // 2 - px // 8, c0 + px // 12:c0 + px // 3 - px // 12].reshape(-1, 3).mean(0)


def test_видимите_стени_взимат_цвета_от_снимките(tmp_path):
    views = [изглед(tmp_path, "front", 0.0), изглед(tmp_path, "side", -90.0), изглед(tmp_path, "back", 180.0)]
    image, доклад = texture.bake(кутия(), views, SIZE, px=384)
    for име in ("front", "left", "back"):
        assert np.abs(цвят_на(image, име) - ЦВЕТОВЕ[име]).max() < 0.04, име
    assert доклад["views"] == ["front", "side", "back"]
    assert доклад["seen"] + доклад["mirrored"] + доклад["filled"] == pytest.approx(1.0, abs=0.002)
    # дясната страна, горе и долу никой не ги е снимал: запълнени са, не са черни
    assert доклад["filled"] > 0.3
    assert цвят_на(image, "right").max() > 0.3


def test_огледалният_продукт_взима_невидяната_страна_от_огледалото(tmp_path):
    views = [изглед(tmp_path, "front", 0.0), изглед(tmp_path, "side", -90.0)]
    без, д0 = texture.bake(кутия(), views, SIZE, mirror=False, px=384)
    със, д1 = texture.bake(кутия(), views, SIZE, mirror=True, px=384)
    # камерата отляво вижда лявата страна; с огледалото дясната получава нейния цвят
    assert np.abs(цвят_на(със, "right") - ЦВЕТОВЕ["left"]).max() < 0.04
    assert np.abs(цвят_на(без, "right") - ЦВЕТОВЕ["left"]).max() > 0.2
    assert д1["mirrored"] > 0.1 and д0["mirrored"] == 0.0
    assert д1["filled"] < д0["filled"]


def test_закритото_не_взима_цвета_на_това_пред_него(tmp_path):
    """Гърбът е точно зад лицето в кадъра отпред — не бива да стане червен."""
    views = [изглед(tmp_path, "front", 0.0), изглед(tmp_path, "side", -90.0)]
    image, _ = texture.bake(кутия(), views, SIZE, px=384)
    assert np.abs(цвят_на(image, "back") - ЦВЕТОВЕ["front"]).max() > 0.2


def test_сравнението_със_снимката_е_по_добро_с_текстура(tmp_path):
    views = [изглед(tmp_path, "front", 0.0), изглед(tmp_path, "side", -90.0), изглед(tmp_path, "back", 180.0)]
    body = кутия()
    image, _ = texture.bake(body, views, SIZE, px=384)
    ред = texture.compare(body, views, SIZE, np.asarray(image, np.float32) / 255, tmp_path / "previews")
    for kind in ("front", "side", "back"):
        assert ред[kind]["textured"] < 4.0 < ред[kind]["flat"]
        assert (tmp_path / "previews" / f"texture_{kind}.png").exists()


def test_честната_проверка_пече_без_изгледа(tmp_path):
    views = [изглед(tmp_path, "front", 0.0), изглед(tmp_path, "three_quarter", -35.0, 14.0),
             изглед(tmp_path, "side", -90.0)]
    out = texture.held_out(кутия(), views, SIZE, px=256)
    assert set(out) == {"front", "three_quarter", "side"}
    # под ъгъл се виждат лицето и лявата страна — и двете ги има в другите два изгледа
    assert out["three_quarter"] < 12.0
    # лицето без снимката отпред се познава само от снимката под ъгъл — пак е червено
    assert out["front"] < 12.0


def test_без_разгъвка_се_отказва():
    body = кутия()
    body.uv = None
    with pytest.raises(ValueError):
        texture.bake(body, [], SIZE)


def _glb(tmp_path):
    import trimesh

    from core.reconstruct.hull import to_gltf

    b = кутия()
    mesh = trimesh.Trimesh(b.vertices.astype(float), b.faces, process=False)
    mesh = to_gltf(mesh, SIZE)
    uv = b.uv.astype(float).copy()
    uv[:, 1] = 1.0 - uv[:, 1]                       # trimesh пази началото долу вляво; glTF — горе вляво
    mesh.visual = trimesh.visual.TextureVisuals(
        uv=uv, material=trimesh.visual.material.PBRMaterial(name="плат-м", baseColorFactor=[0.2, 0.4, 0.6, 1.0],
                                                             roughnessFactor=0.9, metallicFactor=0.0))
    path = tmp_path / "product.glb"
    path.write_bytes(trimesh.exchange.gltf.export_glb(trimesh.Scene([mesh])))
    return path


def test_glb_се_чете_в_мм_на_продукта_и_текстурата_се_вгражда(tmp_path):
    import trimesh

    glb = _glb(tmp_path)
    js, двоично = texture.read_glb(glb)
    body = texture.body_of(js, двоично, SIZE)
    assert body.uv is not None and len(body.faces) == 12
    assert np.allclose(body.vertices.min(0), 0.0, atol=0.01)
    assert np.allclose(body.vertices.max(0), SIZE, atol=0.01)
    # нормалите сочат навън
    среди = body.vertices[body.faces].mean(1) - np.array(SIZE) / 2
    assert ((среди * body.normals[body.faces].mean(1)).sum(1) > 0).all()
    assert np.allclose(body.uv, кутия().uv, atol=1e-4)

    views = [изглед(tmp_path, "front", 0.0), изглед(tmp_path, "side", -90.0), изглед(tmp_path, "back", 180.0)]
    преди = trimesh.load(glb, force="mesh", process=False).bounds.copy()
    доклад = texture.apply(glb, views, SIZE, previews=tmp_path / "previews", px=256)
    assert доклад["materials"] == 1 and доклад["bytes"] > 500
    assert доклад["delta_e"]["front"]["textured"] < доклад["delta_e"]["front"]["flat"]

    js, двоично = texture.read_glb(glb)
    m = js["materials"][0]
    assert m["pbrMetallicRoughness"]["baseColorFactor"][:3] == [1.0, 1.0, 1.0]
    assert m["pbrMetallicRoughness"]["baseColorTexture"]["index"] == len(js["textures"]) - 1
    assert m["extras"]["archi_photo"] == 1
    assert m["extras"]["archi_flat"] == pytest.approx([0.2, 0.4, 0.6], abs=1e-3)
    # едноцветният вид на материала се помни и след вграждането
    assert texture.body_of(js, двоично, SIZE).colours[0] == pytest.approx(texture._srgb([0.2, 0.4, 0.6]), abs=1e-3)
    образ = js["images"][js["textures"][-1]["source"]]
    изглед_ = js["bufferViews"][образ["bufferView"]]
    assert bytes(двоично[изглед_["byteOffset"]:изглед_["byteOffset"] + 2]) == b"\xff\xd8"       # JPEG
    assert js["buffers"][0]["byteLength"] == len(двоично)
    # геометрията не е пипната: габаритът е същият, а trimesh чете текстурата
    зареден = trimesh.load(glb, force="mesh", process=False)
    assert np.allclose(зареден.bounds, преди)
    assert зареден.visual.material.baseColorTexture is not None


def test_прегледът_рисува_модела_с_цветовете_на_текстурата(tmp_path):
    from tools.render_views import face_colours, load_mesh

    glb = _glb(tmp_path)
    views = [изглед(tmp_path, "front", 0.0), изглед(tmp_path, "side", -90.0), изглед(tmp_path, "back", 180.0)]
    texture.apply(glb, views, SIZE, px=256)
    цветове = face_colours(load_mesh(glb)) / 255.0
    # не е бял (цветът на материала с текстура), а шарен — както снимките
    assert цветове.std(axis=0).max() > 0.15


def test_частите_се_броят_по_геометрията_не_по_разгъвката(tmp_path):
    """Кутията е едно тяло, макар върховете ѝ да са удвоени по шевовете на
    разгъвката — и броенето не копира текстурата за всяко „парче“."""
    from core.ingest.normalize import measure_glb

    glb = _glb(tmp_path)
    views = [изглед(tmp_path, "front", 0.0), изглед(tmp_path, "side", -90.0)]
    texture.apply(glb, views, SIZE, px=256)
    m = measure_glb(glb)
    assert m["parts"] == 1
    assert m["size_mm"] == [400.0, 300.0, 500.0] and m["floor_mm"] == 0.0
