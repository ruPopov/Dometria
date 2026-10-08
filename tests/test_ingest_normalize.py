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
