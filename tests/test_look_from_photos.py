"""Прочетеното по снимките (tools/look_from_photos.py) и как генераторът го ползва — без Gemini."""
import json

from tools.look_from_photos import Вид
from tools import make_furniture as mf


def test_описанието_от_снимките_минава_схемата_и_стига_до_строителя(tmp_path, monkeypatch):
    вид = Вид.model_validate({
        "photos": [{"index": 0, "kind": "product_plain"}, {"index": 1, "kind": "room"}],
        "body_colour": "#d8c4ab", "body_material": "wood", "frame_colour": "#ffffff",
        "base": "metal_frame_x_brace", "drawers": 0, "confidence": 0.9})
    assert вид.drawer_place == "none" and вид.grid_cols == 0
    # белият се спира на 0,9 — като белите от името, не по-ярък от тях
    assert mf._rgb("#ffffff") == (0.9, 0.9, 0.9)
    assert mf._rgb("#d8c4ab") == (216 / 255, 196 / 255, 171 / 255) and mf._rgb("червен") is None
    assert mf.ОСНОВА_КЪМ_СТЪПВА[вид.base] == "metal"
    monkeypatch.setattr(mf, "MODELS", tmp_path)
    class Ред:
        id = "desk-proba"
    assert mf.прочетен_вид(Ред) is None
    (tmp_path / "desk-proba.look.json").write_text(json.dumps(вид.model_dump()), encoding="utf-8")
    assert mf.прочетен_вид(Ред)["base"] == "metal_frame_x_brace"
