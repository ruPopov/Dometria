"""Телевизорите са построени в Blender (tools/make_tv.py), не от снимки."""
import json
from pathlib import Path

import trimesh

from core.catalogue import load

ROOT = Path(__file__).parent.parent


def test_телевизорите_са_леки_и_построени_в_blender():
    видени = 0
    for item in load().items:
        if item.category != "tv" or item.hidden or not item.built:
            continue
        видени += 1
        сведения = json.loads((ROOT / "assets" / "photo" / f"{item.id}.json").read_text(encoding="utf-8"))
        assert сведения["builder"] == "television", item.id
        меш = trimesh.load(item.model_path, force="mesh", process=False)
        assert len(меш.faces) < 3000, item.id                      # панел и две крачета, не мрежа от снимка
        assert not item.lod1_path.exists(), item.id
        ш, в = меш.extents[0] * 1000, меш.extents[1] * 1000          # glTF: Y нагоре
        assert abs(ш - item.width_mm) <= 8 and abs(в - item.height_mm) <= 8, (item.id, ш, в)
    assert видени >= 5
