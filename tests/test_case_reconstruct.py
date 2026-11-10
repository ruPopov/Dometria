"""Корпусна мебел по описание: не шаблон по вида, а каквото е описано —
нива, редове, клетки, дръжки — точно в габарита, сравнено със снимката.
Gemini е подставен; Blender е истинският."""
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from core.ingest.record import Dimensions, ProductRecord
from core.reconstruct.case import CaseReconstructor, default_spec, normalize
from core.reconstruct.case_spec import CaseSpec

FIX = Path(__file__).parent / "fixtures" / "ingest"
BLENDER = Path(__file__).parent.parent / "vendor" / "blender" / "blender"
SIZE = (1320.0, 430.0, 1990.0)
PARTS = [{"label": "Бюфет", "width": 1320.0, "depth": 430.0, "height": 880.0},
         {"label": "Надстройка", "width": 1320.0, "depth": 360.0, "height": 1110.0}]


class Gemini:
    """Подставен: описанието от файла; съдията първо е недоволен и поправя
    основата (крака вместо цокъл), после е доволен."""

    def __init__(self, scores=(0.6, 0.92), fail=False):
        self.spec = json.loads((FIX / "markskel_spec.json").read_text(encoding="utf-8"))
        self.scores, self.fail, self.calls = list(scores), fail, []

    def ask(self, parts, schema, temperature=0.0):
        self.calls.append(schema.__name__)
        if self.fail:
            raise RuntimeError("няма ключ")
        if schema.__name__ == "CaseSpec":
            return json.dumps(self.spec)
        score = self.scores.pop(0) if self.scores else 0.95
        поправено = dict(self.spec, base="legs", base_height_mm=120, leg_style="tapered") if score < 0.85 else None
        return json.dumps({"score": score, "differences": [
            {"aspect": "основа", "reference": "крака", "generated": "цокъл",
             "severity": "major" if score < 0.85 else "minor"}], "corrected": поправено})


@pytest.fixture
def record(tmp_path):
    img = Image.new("RGB", (420, 640), (255, 255, 255))
    ImageDraw.Draw(img).rectangle([20, 10, 400, 630], fill=(205, 192, 172), outline=(90, 80, 70), width=3)
    img.save(tmp_path / "front.jpg")
    return ProductRecord(id="test_byufet", source_url="https://shop.example/b", name="Бюфет + надстройка TEST",
                         category="cabinet", images=[{"path": str(tmp_path / "front.jpg")}],
                         dimensions=Dimensions(width_mm=SIZE[0], depth_mm=SIZE[1], height_mm=SIZE[2],
                                               verified=True, confidence=0.95, parts=PARTS))


def test_частите_на_комплекта_бият_числата_на_gemini():
    spec = CaseSpec.model_validate(json.loads((FIX / "markskel_spec.json").read_text(encoding="utf-8")))
    spec.tiers[1].height_mm = 999
    s = normalize(spec, SIZE, PARTS)
    assert s.tiers[1].height_mm == 1110 and s.tiers[1].depth_mm == 360
    assert s.tiers[0].height_mm == 880 - s.base_height_mm
    for t in s.tiers:
        for r in t.rows:
            assert abs(sum(c.width_frac for c in r.cells) - 1) < 1e-9


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_описаното_се_строи_и_поправя(record, tmp_path):
    g = Gemini()
    r = CaseReconstructor(provider=g, cache_dir=tmp_path / "cache").reconstruct(record, tmp_path / "model")
    assert g.calls[0] == "CaseSpec" and g.calls.count("Judgement") == 2     # поправка → нов строеж
    assert r.params["base"] == "legs"                                     # поправката на съдията е взета
    import trimesh

    mesh = trimesh.load(r.glb, process=False).to_geometry()
    ext = (mesh.bounds[1] - mesh.bounds[0]) * 1000
    assert np.allclose([ext[0], ext[2], ext[1]], SIZE, atol=1.0)        # с дръжките — в габарита
    assert abs(mesh.bounds[0][1]) < 1e-3
    # не кутия: стъклени врати, чекмеджета, рафтове, дръжки — отделни тела
    assert len(mesh.split(only_watertight=False)) > 40
    assert any(c.what == "съдия: същият продукт" and c.ok for c in r.checks)
    assert r.confidences["structure"] >= 0.9


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_без_gemini_е_нужен_преглед(record, tmp_path):
    r = CaseReconstructor(provider=Gemini(fail=True), cache_dir=tmp_path / "cache").reconstruct(
        record, tmp_path / "model")
    assert r.review_required and r.confidences["overall"] < 0.75
    assert any("грубо описание по вида" in n for n in r.notes)
    assert r.params["subtype"].endswith("_generic")


def test_грубото_описание_е_само_за_да_има_какво_да_се_види():
    s = default_spec("cabinet", SIZE)
    assert s.confidence <= 0.3 and len(s.tiers) == 1
