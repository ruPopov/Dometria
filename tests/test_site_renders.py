"""Кадрите „Как работи“ на сайта и онова в огледа, което личи по тях.

Кадрите бяха 900×620 и на екрана се разтягаха — ръбовете на стените излизаха
на стъпала. Сега се снимат три пъти по-големи и се смаляват до 1800×1240
(`?capture=1&only=…&scale=3&set=…`, после Lanczos). При заснемането излязоха
две грешки в огледа: плочките на банята не се срязваха със стените и
сянката под модела не личеше (лампите в стаите без прозорец засенчваха
цялата земя)."""
import re
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
RENDERS = ROOT / "web" / "assets" / "renders"
СТЪПКИ = ("step-walls", "step-furnished", "step-checks", "step-final")


@pytest.mark.parametrize("име", СТЪПКИ)
def test_кадърът_е_с_двойна_разделителна_способност(име):
    assert Image.open(RENDERS / f"{име}.webp").size == (1800, 1240)


def test_страниците_обявяват_истинския_размер():
    for страница in ("index.html", "3d-ot-chertezh.html"):
        текст = (ROOT / "web" / страница).read_text(encoding="utf-8")
        for м in re.finditer(r'<img[^>]*renders/(step-[a-z]+)\.webp[^>]*>', текст):
            assert 'width="1800" height="1240"' in м.group(0), (страница, м.group(1))


def test_плочките_на_банята_се_срязват_със_стените():
    текст = (ROOT / "viewer" / "viewer.html").read_text(encoding="utf-8")
    тяло = текст[текст.index("function setCut(height){"):]
    тяло = тяло[:тяло.index("\n}\n")]
    assert "parts.bathTiles" in тяло


def test_сянката_под_модела_е_само_от_слънцето():
    текст = (ROOT / "viewer" / "world.js").read_text(encoding="utf-8")
    assert "sunShadowOnly(\n" in текст or "sunShadowOnly(" in текст
    маска = текст[текст.index("const SUN_SHADOW_MASK"):текст.index("function sunShadowOnly")]
    assert "NUM_DIR_LIGHT_SHADOWS" in маска
    assert "NUM_SPOT_LIGHT_SHADOWS" not in маска and "NUM_POINT_LIGHT_SHADOWS" not in маска
