"""Възстановяване по снимки: конкретният гардероб, не „гардероб".

Снимките на магазина не са в репото, затова тук се рисува синтетичен
гардероб със същата конструкция като ODDER (три плъзгащи врати, огледална
ивица с две летви, три вдлъбнати дръжки, горна рамка и цокъл), сниман под
лека перспектива — и от него се очаква да се прочете и построи точно това."""
import json
import struct
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from core.ingest.categories import detect_category
from core.reconstruct.views import classify_all
from core.reconstruct.wardrobe import analyze_front, homography, wardrobe_params

REAL = (1790.0, 620.0, 2010.0)
BLENDER = Path(__file__).parent.parent / "vendor" / "blender" / "blender"
ДЪБ = (196, 158, 122)


def _гардероб(path: Path, perspective: float = 0.03, mirror_x=(0.36, 0.49)) -> None:
    """Гардероб отпред на бял фон: 1 px = 3 мм, после лек трапец."""
    W, H = 597, 670
    img = Image.new("RGB", (W, H), ДЪБ)
    d = ImageDraw.Draw(img)
    rng = np.random.default_rng(3)
    for x in range(0, W, 3):                                   # жилка
        tone = int(rng.integers(-14, 10))
        d.line([(x, 0), (x, H)], fill=tuple(c + tone for c in ДЪБ))
    d.rectangle([0, 0, W, 27], fill=(186, 150, 115))           # горна рамка 84 мм
    d.line([(0, 27), (W, 27)], fill=(120, 95, 70), width=2)
    d.rectangle([0, H - 32, W, H], fill=(186, 150, 115))       # цокъл 96 мм
    d.line([(0, H - 32), (W, H - 32)], fill=(215, 215, 215), width=2)
    x0, x1 = int(W * mirror_x[0]), int(W * mirror_x[1])
    y0, y1 = 42, H - 42
    step = (y1 - y0) / 3
    for k in range(3):                                         # три стъкла, две летви
        d.rectangle([x0, y0 + k * step + (2 if k else 0), x1, y0 + (k + 1) * step - (2 if k < 2 else 0)],
                    fill=(238, 240, 242))
    for hx in (0.03, 0.66, 0.97):                               # три вдлъбнати дръжки
        cx, cy = int(W * hx), int(H * 0.48)
        d.rectangle([cx - 6, cy - 17, cx + 6, cy + 17], fill=(20, 20, 20))
        d.rectangle([cx - 3, cy - 13, cx + 3, cy + 13], fill=(45, 45, 45))
    canvas = Image.new("RGB", (W + 120, H + 60), (255, 255, 255))
    dst = np.array([[60 + W * perspective, 30], [60 + W, 30 + H * perspective],
                    [60 + W, 30 + H - H * perspective], [60 + W * perspective, 30 + H]])
    src = np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], float)
    Hm = homography(src, dst)
    warped = img.transform(canvas.size, Image.PERSPECTIVE, tuple(Hm.flatten()[:8]), Image.BICUBIC,
                           fillcolor=(255, 255, 255))
    mask = Image.new("L", img.size, 255).transform(canvas.size, Image.PERSPECTIVE, tuple(Hm.flatten()[:8]))
    canvas.paste(warped, (0, 0), mask)
    canvas.save(path)


def _закачалки(path: Path) -> None:
    img = Image.new("RGB", (600, 600), (250, 250, 250))
    d = ImageDraw.Draw(img)
    for k in range(8):
        d.line([(60, 300 + k * 25), (300, 120 + k * 25), (540, 300 + k * 25), (60, 300 + k * 25)],
               fill=(15, 15, 15), width=5)
    img.save(path)


def _стая(path: Path) -> None:
    img = Image.new("RGB", (600, 600), (120, 110, 100))
    ImageDraw.Draw(img).rectangle([0, 400, 600, 600], fill=(170, 130, 90))
    ImageDraw.Draw(img).rectangle([150, 100, 450, 480], fill=ДЪБ)
    img.save(path)


@pytest.fixture
def снимки(tmp_path):
    пътища = {"front": tmp_path / "front.jpg", "front2": tmp_path / "front2.jpg",
              "hangers": tmp_path / "hangers.jpg", "room": tmp_path / "room.jpg"}
    _гардероб(пътища["front"], 0.03)
    _гардероб(пътища["front2"], 0.01, mirror_x=(0.31, 0.44))       # вратата е плъзната
    _закачалки(пътища["hangers"])
    _стая(пътища["room"])
    return пътища


def test_видът_е_по_първата_дума():
    assert detect_category("Гардероб ODDER 179x201 с огледало цвят див натурален дъб")[0] == "wardrobe"
    assert detect_category("Огледало с LED осветление Crystal Stripe")[0] == "mirror"
    assert detect_category("Тоалетка MALLING с огледало и 5 чекмеджета")[0] == "desk"
    assert detect_category("Oгледало STUDSTRUP 80x180 черно")[0] == "mirror"          # латинско „O"


def test_изгледите_се_различават(снимки):
    kinds = {Path(v.path).stem: v.kind for v in classify_all([str(p) for p in снимки.values()], REAL)}
    assert kinds["front"] == "front" and kinds["front2"] == "front"
    assert kinds["hangers"] == "accessory"        # друг предмет — не се мери
    assert kinds["room"] == "context"


def test_анализът_чете_конструкцията(снимки):
    fa = analyze_front(str(снимки["front"]), REAL)
    assert len(fa.handles) == 3
    assert len(fa.mirrors) == 1 and len(fa.mirrors[0]["panes"]) == 3
    w = fa.mirrors[0]["x1"] - fa.mirrors[0]["x0"]
    assert abs(w - 0.13 * REAL[0]) < 0.2 * 0.13 * REAL[0]        # перспективата е изправена
    assert abs(fa.top_mm.value - 84) < 25 and abs(fa.plinth_mm.value - 96) < 25
    assert abs(np.median([h["y"] for h in fa.handles]) - REAL[2] * 0.52) < 60


def test_параметрите_от_двата_изгледа(снимки):
    vs = [analyze_front(str(снимки[k]), REAL) for k in ("front", "front2")]
    p = wardrobe_params(vs, REAL, "Гардероб TEST с огледало", "")
    assert p["doors"] == 3 and p["door_type"] == "sliding" and p["mirror"] and p["mirror_panes"] == 3
    assert p["mirror_door"] == 1 and p["handle_count"] == 3
    assert Path(p["evidence"]["primary_view"]["value"]).name == "front2.jpg"     # по-правият
    # поправка от човека печели и се отбелязва
    p2 = wardrobe_params(vs, REAL, "", "", {"doors": 2, "mirror_panes": 1})
    assert p2["doors"] == 2 and p2["evidence"]["doors"]["source"] == "човек" and p2["mirror_panes"] == 1


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_възстановеният_гардероб(снимки, tmp_path):
    from core.ingest.record import Dimensions, ProductRecord
    from core.reconstruct.reconstructor import WardrobeReconstructor

    rec = ProductRecord(id="test_garderob", source_url="https://shop.example/g", name="Гардероб TEST с огледало",
                        category="wardrobe",
                        dimensions=Dimensions(width_mm=REAL[0], depth_mm=REAL[1], height_mm=REAL[2],
                                              verified=True, confidence=0.99),
                        images=[{"path": str(p)} for p in снимки.values()])
    r = WardrobeReconstructor().reconstruct(rec, tmp_path / "model")
    неуспешни = [(c.what, c.reference, c.generated) for c in r.checks if not c.ok]
    assert not неуспешни, неуспешни
    assert not r.review_required and r.confidences["overall"] > 0.8

    import trimesh

    scene = trimesh.load(r.glb, process=False)
    mesh = scene.to_geometry()
    ext = (mesh.bounds[1] - mesh.bounds[0]) * 1000
    assert np.allclose([ext[0], ext[2], ext[1]], REAL, atol=1.0)          # габаритът ±1 мм
    assert abs(mesh.bounds[0][1]) < 1e-3                                  # на пода
    # не кутия: вратите, стъклата и дръжките са отделни тела
    assert len(mesh.split(only_watertight=False)) >= 3 + 3 + 3 + 5
    # огледалото е огледало, вратите — с отвесна жилка
    data = r.glb.read_bytes()
    gltf = json.loads(data[20:20 + struct.unpack("<I", data[12:16])[0]])
    видове = [(m.get("extras") or {}) for m in gltf["materials"]]
    assert any(e.get("archi") == "огледало" for e in видове)
    assert any(e.get("archi") == "дърво" and e.get("archi_grain") == "vertical" for e in видове)
    assert r.lod1 is not None and r.lod1.exists()
