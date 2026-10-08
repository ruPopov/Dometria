"""Модел без вид: предметът е описан като сглобка от части и построен
точно в габарита. Видът не участва — нито във въпроса към Gemini, нито в
строежа. Gemini е подставен; Blender е истинският."""
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from core.ingest.record import Dimensions, ProductRecord
from core.reconstruct.assembly import AssemblyReconstructor, default_spec, normalize
from core.reconstruct.assembly_spec import AssemblySpec

FIX = Path(__file__).parent / "fixtures" / "ingest"
BLENDER = Path(__file__).parent.parent / "vendor" / "blender" / "blender"
SIZE = (2000.0, 900.0, 850.0)


def описание() -> dict:
    return json.loads((FIX / "sofa_assembly.json").read_text(encoding="utf-8"))


class Gemini:
    """Подставен: първо описанието е без крака; съдията го поправя."""

    def __init__(self, fail=False):
        self.fail, self.calls, self.texts = fail, [], []

    def ask(self, parts, schema, temperature=0.0):
        self.calls.append(schema.__name__)
        self.texts.extend(p for p in parts if isinstance(p, str))
        if self.fail:
            raise RuntimeError("няма ключ")
        пълно = описание()
        if schema.__name__ == "ViewLabels":
            return json.dumps({"labels": [{"index": 0, "view": "front", "whole": True}]})
        if schema.__name__ == "AssemblySpec":
            без_крака = dict(пълно, parts=[p for p in пълно["parts"] if not p["name"].startswith("крак")])
            return json.dumps(без_крака)
        първи = self.calls.count("AssemblyJudgement") == 1
        return json.dumps({"score": 0.55 if първи else 0.93, "differences": [
            {"aspect": "крака", "reference": "4 дървени крака", "generated": "няма" if първи else "4",
             "severity": "major" if първи else "minor"}], "corrected": пълно if първи else None})


@pytest.fixture
def record(tmp_path):
    img = Image.new("RGB", (800, 400), (255, 255, 255))
    ImageDraw.Draw(img).rectangle([20, 60, 780, 330], fill=(138, 143, 150))
    img.save(tmp_path / "front.jpg")
    # видът нарочно е грешен — не бива да има значение
    return ProductRecord(id="test_sofa", source_url="https://shop.example/s", name="ALBA 3-местен",
                         category="mirror", images=[{"path": str(tmp_path / "front.jpg")}],
                         dimensions=Dimensions(width_mm=SIZE[0], depth_mm=SIZE[1], height_mm=SIZE[2],
                                               verified=True, confidence=0.95))


def test_описанието_се_вписва_в_габарита():
    spec = AssemblySpec.model_validate(описание())
    for p in spec.parts:                       # описано в половин мащаб
        p.x_mm, p.y_mm, p.z_mm, p.w_mm, p.d_mm, p.h_mm = (v / 2 for v in (p.x_mm, p.y_mm, p.z_mm, p.w_mm, p.d_mm, p.h_mm))
    s = normalize(spec, SIZE)
    assert s._fit["scale"][0] == pytest.approx(2.0, rel=0.01) and not s._fit["ok"]
    assert min(p.z_mm for p in s.parts) == pytest.approx(0, abs=1e-6)
    assert max(p.x_mm + p.w_mm / 2 for p in s.parts) == pytest.approx(SIZE[0], abs=1.0)
    assert normalize(AssemblySpec.model_validate(описание()), SIZE)._fit["ok"]


def test_без_описание_остава_само_габаритът():
    s, как = default_spec(SIZE)
    assert len(s.parts) == 1 and s.confidence <= 0.1 and "габарит" in как


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_сглобката_се_строи_без_вид(record, tmp_path):
    g = Gemini()
    r = AssemblyReconstructor(provider=g, cache_dir=tmp_path / "cache", only="assembly").reconstruct(
        record, tmp_path / "model")
    assert g.calls[:2] == ["ViewLabels", "AssemblySpec"] and g.calls.count("AssemblyJudgement") == 2
    assert not any("\"вид\"" in t for t in g.texts)            # видът не се казва на Gemini
    assert len(r.params["parts"]) == 12                        # поправката на съдията (краката) е взета
    import trimesh

    mesh = trimesh.load(r.glb, process=False).to_geometry()
    ext = (mesh.bounds[1] - mesh.bounds[0]) * 1000
    assert np.allclose([ext[0], ext[2], ext[1]], SIZE, atol=1.0)
    assert abs(mesh.bounds[0][1]) < 1e-3
    assert any(c.what == "описанието пасва на размерите" and c.ok for c in r.checks)
    assert any(c.what == "съдия: същият продукт" and c.ok for c in r.checks)
    assert any("само справка" in n for n in r.notes)


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_без_gemini_е_нужен_преглед(record, tmp_path):
    r = AssemblyReconstructor(provider=Gemini(fail=True), cache_dir=tmp_path / "cache").reconstruct(
        record, tmp_path / "model")
    assert r.review_required and r.confidences["overall"] < 0.75
    assert any("само габаритът" in n for n in r.notes)


# --- обвивка по силуетите -----------------------------------------------------------

def _извито_кресло(tmp_path):
    """Синтетично кресло: отпред — правоъгълник; отстрани — облегалка и
    седалка с примка отдолу (дупка); лицето гледа надясно."""
    from PIL import ImageDraw

    отпред = Image.new("RGB", (540, 800), (245, 245, 245))
    ImageDraw.Draw(отпред).rectangle([60, 40, 480, 760], fill=(110, 95, 85))
    отстрани = Image.new("RGB", (900, 800), (245, 245, 245))
    d = ImageDraw.Draw(отстрани)
    d.polygon([(60, 40), (160, 40), (260, 420), (200, 760), (100, 760), (160, 420)], fill=(110, 95, 85))  # облегалка
    d.rectangle([200, 380, 840, 470], fill=(110, 95, 85))            # седалка
    d.rectangle([740, 470, 840, 760], fill=(110, 95, 85))            # предната примка надолу
    d.rectangle([380, 680, 840, 760], fill=(110, 95, 85))            # и назад по пода
    отпред.save(tmp_path / "front.png")
    отстрани.save(tmp_path / "side.png")
    return (540.0, 790.0, 800.0)


def test_обвивката_пази_профила_и_дупката(tmp_path):
    from core.reconstruct.hull import silhouette, visual_hull

    size = _извито_кресло(tmp_path)
    mesh = visual_hull(size, silhouette(tmp_path / "front.png", "front"), silhouette(tmp_path / "side.png", "side"))
    lo, hi = mesh.bounds
    assert np.allclose(hi - lo, size, atol=0.03 * max(size))
    # примката е дупка: под седалката, между облегалката и предния край — празно
    from core.reconstruct.hull import occupancy

    обем, стъпки = occupancy(size, silhouette(tmp_path / "front.png", "front"), silhouette(tmp_path / "side.png", "side"))
    at = lambda x, y, z: обем[int(x / стъпки[0]), int(y / стъпки[1]), int(z / стъпки[2])]
    assert at(270, 520, 200) < 0.5                 # под седалката — дупка
    assert at(270, 760, 200) > 0.5                 # предният край на примката — плътен
    assert at(270, 500, 410) > 0.5                 # седалката


def test_посоката_се_решава_по_снимката_под_ъгъл(tmp_path):
    from core.reconstruct.hull import choose_facing, silhouette, to_gltf, visual_hull
    from core.reconstruct.views import load_rgb, mask_with_holes
    from tools.render_views import render

    size = _извито_кресло(tmp_path)
    front, side = silhouette(tmp_path / "front.png", "front"), silhouette(tmp_path / "side.png", "side")
    истинско = to_gltf(visual_hull(size, front, side), size)          # лицето — надясно на снимката
    render(истинско, 148.0, size=500, elevation_deg=14.0).save(tmp_path / "34.png")
    маска = mask_with_holes(load_rgb(tmp_path / "34.png", 420))
    assert choose_facing(size, side, маска, front)[0] == "right"
    assert choose_facing(size, side[:, ::-1], маска, front)[0] == "left"     # снимката обърната — и отговорът


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_сглобката_и_силуетите_се_състезават(record, tmp_path):
    """По подразбиране — и обвивка: снимката отпред × профилът на сглобката
    отстрани; печели по-високата оценка, другият остава в бележките."""
    r = AssemblyReconstructor(provider=Gemini(), cache_dir=tmp_path / "cache").reconstruct(record, tmp_path / "model")
    избор = next(c for c in r.checks if c.what == "избран кандидат")
    assert "сглобка" in избор.reference and "силуети" in избор.reference
    assert r.params["candidate"] in ("сглобка", "силуети")
    import trimesh

    mesh = trimesh.load(r.glb, process=False).to_geometry()
    ext = (mesh.bounds[1] - mesh.bounds[0]) * 1000
    assert np.allclose([ext[0], ext[2], ext[1]], SIZE, atol=1.0)
