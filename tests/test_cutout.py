"""Изрязването на предмета за TRELLIS (core/ingest/cutout.py, /cutout в студиото)
и изборът на пакетния внос (tools/batch_trellis.py)."""
import collections
import json

import numpy as np
import pytest
from PIL import Image

from core.ingest import candidates, cutout, fal, record, web
from tools import batch_trellis as пакет


def _снимка(path, кутии):
    """Сив фон с тъмни правоъгълници — „предметите“."""
    a = np.full((200, 300, 3), 200, np.uint8)
    for x0, y0, x1, y1 in кутии:
        a[y0:y1, x0:x1] = (60, 70, 50)
    Image.fromarray(a).save(path)


def _маска_по_цвета(img):                                 # вместо модела — тъмното е предмет
    return np.asarray(img.convert("L")) < 128


def test_изрязва_само_очертаното(tmp_path, monkeypatch):
    monkeypatch.setattr(cutout, "_маска", _маска_по_цвета)
    _снимка(tmp_path / "s.jpg", [(30, 60, 120, 170), (200, 80, 260, 150)])     # кресло и масичка до него
    цяла = cutout.cut(tmp_path / "s.jpg", tmp_path / "all.png")
    assert цяла["size"][0] > 230                                                 # без очертаване — и двете
    само = cutout.cut(tmp_path / "s.jpg", tmp_path / "one.png", box=(0.05, 0.25, 0.45, 0.9))
    img = Image.open(tmp_path / "one.png")
    assert img.mode == "RGBA" and само["size"][0] < 120                        # само креслото, с малко поле
    alpha = np.asarray(img)[..., 3]
    assert alpha.max() == 255 and alpha[0, 0] == 0                             # прозрачен фон


@pytest.mark.parametrize("box", [(0.5, 0.5, 0.52, 0.52), (0.6, 0.2, 0.4, 0.8), (-0.1, 0, 0.5, 0.5)])
def test_лош_правоъгълник(tmp_path, monkeypatch, box):
    monkeypatch.setattr(cutout, "_маска", _маска_по_цвета)
    _снимка(tmp_path / "s.jpg", [(30, 60, 120, 170)])
    with pytest.raises(cutout.CutoutError):
        cutout.cut(tmp_path / "s.jpg", tmp_path / "x.png", box=box)


def test_празно_не_минава_за_предмет(tmp_path, monkeypatch):
    monkeypatch.setattr(cutout, "_маска", _маска_по_цвета)
    _снимка(tmp_path / "s.jpg", [])
    with pytest.raises(cutout.CutoutError):
        cutout.cut(tmp_path / "s.jpg", tmp_path / "x.png")


def test_студиото_изрязва_и_trellis_взима_изрязаната(tmp_path, monkeypatch):
    monkeypatch.setattr(cutout, "_маска", _маска_по_цвета)
    monkeypatch.setattr(record, "PRODUCTS", tmp_path)
    monkeypatch.setattr(web, "PRODUCTS", tmp_path)
    rec = record.ProductRecord(id="jysk_kreslo_abc123", source_url="https://jysk.bg/kreslo", name="Кресло")
    (tmp_path / rec.id / "source").mkdir(parents=True)
    _снимка(tmp_path / rec.id / "source" / "room.jpg", [(30, 60, 120, 170), (200, 80, 260, 150)])
    rec.images = [{"path": str(tmp_path / rec.id / "source" / "room.jpg"), "type": "lifestyle", "view": "primary"}]
    rec.save()
    assert candidates.trellis_inputs(rec, fal.SINGLE) == []                    # снимка в стая не става

    код, чернова = web.post(f"/api/products/{rec.id}/cutout",
                            json.dumps({"image": "source/room.jpg", "box": [0.05, 0.25, 0.45, 0.9]}).encode())
    assert код == 200 and чернова["file"].startswith("cut/draft-") and чернова["preview"].endswith(".png")
    assert web.post(f"/api/products/{rec.id}/cutout-save",
                    json.dumps({"file": чернова["file"], "view": "nowhere"}).encode())[0] == 400
    assert web.post(f"/api/products/{rec.id}/cutout-save",
                    json.dumps({"file": "source/room.jpg", "view": "front"}).encode())[0] == 400   # само чернова
    код, данни = web.post(f"/api/products/{rec.id}/cutout-save",
                          json.dumps({"file": чернова["file"], "view": "three_quarter"}).encode())
    assert код == 200 and данни["images"][0]["source"] == "cut"
    входове = candidates.trellis_inputs(record.ProductRecord.load(rec.id), fal.SINGLE)
    assert len(входове) == 1 and входове[0]["path"].startswith("cut/") and "draft" not in входове[0]["path"]
    assert web.post(f"/api/products/{rec.id}/cutout", json.dumps({"image": "../../etc/passwd"}).encode())[0] == 400


def test_пакетът_избира_разнообразно_и_прескача_разделите():
    адреси = ["https://jysk.bg/dnevna/kresla/kreslo-alfa-bezhov-tekstil",
              "https://jysk.bg/dnevna/kresla/kreslo-alfa-siv-tekstil",              # същият модел, друг цвят
              "https://jysk.bg/dnevna/kresla/kreslo-beta-bezhov-tekstil",
              "https://jysk.bg/dnevna/kresla/kreslo-gama-zeleno-kadife/cvyat-db",   # цветът — след наклонена черта
              "https://jysk.bg/spalnya/legla/detski-legla",                         # раздел, не продукт
              "https://jysk.bg/spalnya/legla/leglo-delta-140x200-byalo",
              "https://jysk.bg/domashni-potrebi/osvetlenie/baterii/baterii-eddie-aa-10-br",
              "https://jysk.bg/domashni-potrebi/osvetlenie/lampi/nastolna-lampa-eta-o20-cherna",
              "https://jysk.bg/dnevna/kresla/kreslo-beta-bezhov-tekstil-old"]
    избрани = пакет.избери(адреси, {"https://jysk.bg/dnevna/kresla/kreslo-beta-bezhov-tekstil-old"}, 200)
    имена = [x[0].rsplit("/", 1)[-1] if "cvyat" not in x[0] else x[0].split("/")[-2] for x in избрани]
    assert sum("alfa" in и for и in имена) == 1                                # без разновидности
    assert any("gama" in и for и in имена) and any("delta" in и for и in имена)
    assert not any("detski-legla" in x[0] or "baterii" in x[0] for x in избрани)
    assert any(x[2] == "осветление" for x in избрани)


def test_стилът_по_името_и_изравнен():
    брой = collections.Counter({"nordic": 0, "modern": 0, "classic": 0})
    assert пакет.стил("Маса натурален дъб", брой) == "nordic"
    assert пакет.стил("Стол черен метал", брой) == "modern"
    assert пакет.стил("Кресло тъмнозелено кадифе", брой) == "classic"
    брой = collections.Counter({"nordic": 20, "modern": 2, "classic": 3})
    assert пакет.стил("Маса натурален дъб", брой) != "nordic"                   # твърде напред — изравнява
    assert пакет.стил("Табуретка", collections.Counter({"nordic": 5, "modern": 1, "classic": 3})) == "modern"



def test_бял_предмет_на_почти_бял_фон_отива_потъмнен_на_бяло(tmp_path):
    """Регресия (12.11.2026): белият скрин KORUP на фон 245 излизаше с черна текстура —
    TRELLIS прелива над 255. Към него отива предметът ×GAIN на чисто бял фон."""
    import base64
    import io

    a = np.full((600, 500, 3), 245, np.uint8)
    a[100:520, 120:380] = 252                                  # бял скрин
    a[100:520, 370:380] = 205                                  # сянката по ръба му
    Image.fromarray(a).save(tmp_path / "korup.jpg")
    uri = fal.image_data_uri(tmp_path / "korup.jpg")
    img = np.asarray(Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1]))).convert("RGB")).astype(int)
    assert (img[:5, :5] >= 250).all()                           # фонът — чисто бял
    средата = img[img.shape[0] // 2, img.shape[1] // 2]
    assert (abs(средата - 252 * fal.GAIN) <= 6).all()           # предметът — потъмнен, не 252
    assert img.shape[0] == img.shape[1]                          # квадратно платно


def test_текстурата_се_изсветлява_обратно(tmp_path):
    import trimesh

    вид = trimesh.visual.TextureVisuals(uv=np.random.default_rng(1).random((8, 2)),
                                        image=Image.new("RGB", (64, 64), (150, 120, 90)))
    trimesh.Trimesh(trimesh.creation.box().vertices, trimesh.creation.box().faces, visual=вид,
                    process=False).export(tmp_path / "raw.glb")
    преди = trimesh.load(tmp_path / "raw.glb", force="mesh", process=False)
    assert fal.brighten_glb(tmp_path / "raw.glb")
    след = trimesh.load(tmp_path / "raw.glb", force="mesh", process=False)
    цвят = np.asarray(след.visual.material.baseColorTexture.convert("RGB"))[0, 0]
    assert list(цвят) == [round(min(255, v / fal.GAIN)) for v in (150, 120, 90)]
    assert np.allclose(преди.vertices, след.vertices) and len(преди.faces) == len(след.faces)
