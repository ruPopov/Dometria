"""Нормализирането на външен модел в Blender: грешен мащаб, завъртян,
с висящ шум и отместен → точно в истинските размери, на пода, в центъра,
без шума, с LOD. И поправката на габарита без повторен износ."""
from pathlib import Path

import numpy as np
import pytest
import trimesh

from core.ingest.normalize import measure_glb, normalize_external, rescale_glb

BLENDER = Path(__file__).parent.parent / "vendor" / "blender" / "blender"
REAL = (2200.0, 950.0, 820.0)          # ширина, дълбочина, височина


def _лош_модел(path: Path) -> None:
    """„Реконструиран" диван: 3 м дълъг по Z (завъртян), висок 1.4 м,
    отместен встрани и с малко висящо парче до него."""
    тяло = trimesh.creation.box((1.2, 1.4, 3.0))          # glTF: X, Y нагоре, Z
    тяло = trimesh.util.concatenate([тяло, trimesh.creation.box((1.0, 0.5, 2.8)).apply_translation((0.2, -0.2, 0))])
    for _ in range(4):                 # плътна мрежа, както от реконструкция
        тяло = тяло.subdivide()
    тяло.apply_translation((5.0, 2.0, -1.0))
    прашинка = trimesh.creation.box((0.02, 0.02, 0.02)).apply_translation((5.9, 3.1, 0.6))
    trimesh.Scene([тяло, прашинка]).export(path)


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_външният_модел_влиза_в_истинските_размери(tmp_path):
    src, out = tmp_path / "raw.glb", tmp_path / "product.glb"
    _лош_модел(src)
    отчет = normalize_external(src, out, REAL, "sofa")
    assert отчет["rotated"], "дългата страна трябва да стане ширина"
    assert отчет["removed_parts"] >= 1, "висящото парче се маха"
    m = measure_glb(out)
    assert np.allclose(m["size_mm"], REAL, atol=2.0), m
    assert abs(m["floor_mm"]) < 1.0 and max(abs(v) for v in m["centre_xz_mm"]) < 1.0
    assert all(abs(k - 1) > 0.01 for k in отчет["scale"])      # мащабът е приложен


def test_поправката_пази_материалите(tmp_path):
    """rescale_glb слага скала на нов корен — extras и материалите остават."""
    src = Path(__file__).parent.parent / "assets" / "photo" / "bathtub-svobodnostoyashta-vana-c.glb"
    if not src.exists():
        pytest.skip("няма модела на ваната")
    out = tmp_path / "scaled.glb"
    отчет = rescale_glb(src, (1900.0, 850.0, 600.0), out)
    assert np.allclose(отчет["final_mm"], (1900.0, 850.0, 600.0), atol=1.0)
    assert abs(отчет["floor_mm"]) < 0.5
    import json, struct
    def материали(p):
        d = p.read_bytes(); n = struct.unpack("<I", d[12:16])[0]
        return json.loads(d[20:20 + n]).get("materials")
    assert материали(out) == материали(src)


def _разцепен_по_шевовете(path: Path) -> int:
    """Затворена кутия, чиято разгъвка е на много малки парчета: всяка стена с
    свои върхове и свое място в текстурата — както ги изнасят TRELLIS и Tripo.
    Вносът в Blender я разцепва по шевовете на стотици „острови“. Връща стените."""
    from PIL import Image

    кутия = trimesh.creation.box((2.0, 0.9, 0.8))
    for _ in range(5):                 # стени под 5 % от диагонала — като при реконструкция
        кутия = кутия.subdivide()
    върхове = кутия.vertices[кутия.faces].reshape(-1, 3)        # всяка стена — свои три върха
    стени = np.arange(len(върхове)).reshape(-1, 3)
    n = len(стени)
    страна = int(np.ceil(np.sqrt(n)))
    uv = np.zeros((len(върхове), 2))
    for i in range(n):                                          # всяка стена — отделно квадратче
        x0, y0 = (i % страна) / страна, (i // страна) / страна
        uv[стени[i]] = [(x0, y0), (x0 + 0.8 / страна, y0), (x0, y0 + 0.8 / страна)]
    вид = trimesh.visual.TextureVisuals(uv=uv, image=Image.new("RGB", (64, 64), (230, 225, 215)))
    trimesh.Trimesh(върхове, стени, visual=вид, process=False).export(path)
    return n


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_шевовете_на_текстурата_не_са_висящи_парчета(tmp_path):
    """Регресия (11.11.2026): малките парчета от разгъвката минаваха за висящ
    шум и се триеха — по дивана от TRELLIS оставаха дупки (391 парчета), през
    които прозираше тъмната вътрешност като черни петна."""
    src, out = tmp_path / "raw.glb", tmp_path / "product.glb"
    стени = _разцепен_по_шевовете(src)
    отчет = normalize_external(src, out, REAL, "sofa")
    assert отчет["removed_parts"] == 0, отчет
    assert отчет["faces"] == стени
    готов = trimesh.load(out, force="mesh", process=False)
    готов.merge_vertices(merge_tex=True, merge_norm=True)
    assert готов.is_watertight, "без дупки"



@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_сянката_на_пода_се_маха(tmp_path):
    """Регресия (12.11.2026): сянката от снимката ставаше плоча под масата (JEGIND,
    HALSKOV). Плочата извън отпечатъка се маха, краката остават, размерите — истинските."""
    плот = trimesh.creation.box((1.0, 0.04, 0.6)).apply_translation((0, 0.43, 0))
    крака = [trimesh.creation.box((0.04, 0.42, 0.04)).apply_translation((x, 0.21, z))
             for x in (-0.45, 0.45) for z in (-0.25, 0.25)]
    сянка = trimesh.creation.box((1.8, 0.004, 1.2)).apply_translation((0.3, 0.002, 0.2))   # по-широка, встрани
    trimesh.util.concatenate([плот, *крака, сянка]).export(tmp_path / "raw.glb")
    истински = (1000.0, 600.0, 450.0)
    отчет = normalize_external(tmp_path / "raw.glb", tmp_path / "out.glb", истински, "coffee_table")
    assert any("сянката" in n for n in отчет.get("notes", [])), отчет
    готов = trimesh.load(tmp_path / "out.glb", force="mesh", process=False)
    m = measure_glb(tmp_path / "out.glb")
    assert np.allclose(m["size_mm"], истински, atol=3.0), m       # без плочата — масата е колкото е
    ниски = готов.vertices[готов.vertices[:, 1] < 0.01]
    assert len(ниски) and np.ptp(ниски[:, 0]) < 1.0                # долу са само краката, не плоча 1,8 м
