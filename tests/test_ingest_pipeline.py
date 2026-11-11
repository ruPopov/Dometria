"""Вносът от край до край: адрес → запис → модел в истинските размери →
проверка → одобрение от човек → ред в каталога. Страницата е синтетична
(`fixtures/ingest/sofa.html`), продуктите и каталогът — във временна папка."""
import json
import shutil
from pathlib import Path

import pytest

from core.catalogue import CATALOGUE_PATH, load
from core.ingest import pipeline, record, web
from core.ingest import extract as extract_mod
from core.ingest.fetch import Page

FIX = Path(__file__).parent / "fixtures" / "ingest"
URL = "https://shop.example/p/alba"
BLENDER = Path(__file__).parent.parent / "vendor" / "blender" / "blender"


@pytest.fixture
def тихо(monkeypatch, tmp_path):
    """Продуктите във временна папка; страницата — от файла, без мрежа."""
    monkeypatch.setattr(record, "PRODUCTS", tmp_path / "products")

    def страница(url, use_cache=True):
        if url == URL:
            return Page(url, (FIX / "sofa.html").read_text(encoding="utf-8"))
        return Page(url, status="gone:404")

    monkeypatch.setattr(extract_mod, "fetch_page", страница)
    monkeypatch.setattr(extract_mod, "render_page", lambda url, use_cache=True: Page(url, status="error:тест"))
    return tmp_path


def test_анализът_записва_продукта(тихо):
    rec = pipeline.analyze(URL, download=False)
    assert rec.status == "EXTRACTED"
    assert rec.name == "Диван ALBA 3-местен светлосив" and rec.category == "sofa"
    assert rec.price == 899.0 and rec.currency == "EUR" and rec.price_source == "json_ld"
    assert rec.dimensions.size == (2200.0, 950.0, 820.0) and rec.dimensions_verified
    assert [e.status for e in rec.history] == ["DISCOVERED", "EXTRACTED"]
    saved = json.loads((rec.folder / "product.json").read_text(encoding="utf-8"))
    assert saved["dimensions_verified"] is True and saved["source_url"] == URL
    assert [h["id"] for h in pipeline.history()] == [rec.id]


def test_неуспехът_не_срива_и_дава_полета(тихо):
    rec = pipeline.analyze("https://shop.example/missing", download=False)
    assert rec.status == "FAILED" and rec.error.startswith("Продуктът не може да се извлече автоматично")
    rec = pipeline.edit(rec.id, {"name": "Стол TEST", "category": "chair", "price": "45",
                                 "width_mm": 450, "depth_mm": 520, "height_mm": 820})
    assert rec.status == "EXTRACTED" and rec.dimensions_verified
    assert rec.dimensions.source == "user" and rec.price_source == "user"


def test_ръчни_размери_без_ос_не_са_потвърдени(тихо):
    rec = pipeline.analyze("https://shop.example/missing", download=False)
    rec = pipeline.edit(rec.id, {"name": "Маса", "width_mm": 800})
    assert not rec.dimensions_verified and rec.dimensions.missing == ["depth", "height"]
    with pytest.raises(ValueError):
        pipeline.generate(rec.id)
    with pytest.raises(ValueError):
        pipeline.edit(rec.id, {"height_mm": 90000})


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_от_адрес_до_каталога(тихо):
    rec = pipeline.analyze(URL, download=False)
    rec = pipeline.generate(rec.id)
    assert rec.status == "VALIDATED", rec.error
    m, v = rec.model, rec.validation
    assert m.provider == "blender_procedural" and m.kind == "procedural_representation"
    # истинските размери са източникът на истина
    assert all(abs(a - b) <= 2.0 for a, b in zip(m.final_mm, rec.dimensions.size))
    assert v.dimension_accuracy > 0.99 and not [w for w in v.geometry_warnings if "габарит" in w]
    assert set(v.previews) == {"front", "side", "three_quarter"}
    assert all(Path(p).exists() for p in v.previews.values())
    assert v.silhouette_score is None        # няма снимка на равен фон — не се измисля
    assert 0 < m.model_confidence <= 0.8

    # временен каталог — истинският не се пипа
    каталог = тихо / "catalogue.json"
    shutil.copy2(CATALOGUE_PATH, каталог)
    модели = тихо / "models"
    модели.mkdir()
    with pytest.raises(ValueError):
        pipeline.approve(rec.id, [], catalogue_path=каталог, models_dir=модели)
    rec = pipeline.approve(rec.id, ["modern"], catalogue_path=каталог, models_dir=модели)
    assert rec.status == "APPROVED" and rec.catalogue_id
    item = load(каталог).get(rec.catalogue_id)
    assert item.category == "sofa" and item.confirmed and item.size_mm == (2200.0, 950.0, 820.0)
    assert item.product.price == 899.0 and item.product.url == URL and item.size_from == "страница"
    assert (модели / f"{rec.catalogue_id}.glb").exists()
    assert len(load(каталог).items) == len(load().items) + 1


def test_одобрението_пази_правилата(тихо):
    rec = pipeline.analyze(URL, download=False)
    with pytest.raises(ValueError, match="проверен"):
        pipeline.approve(rec.id, ["modern"])          # без модел
    rec.status, rec.model = "VALIDATED", record.ModelInfo(model_confidence=0.4, path="x.glb", final_mm=[1, 1, 1])
    rec.save()
    with pytest.raises(ValueError, match="увереност"):
        pipeline.approve(rec.id, ["modern"])
    rec.price = None
    rec.save()
    with pytest.raises(ValueError, match="цена"):
        pipeline.approve(rec.id, ["modern"], accept_low_confidence=True)


def test_страницата_вижда_само_папката_на_продукта(тихо):
    rec = pipeline.analyze(URL, download=False)
    код, данни = web.get(f"/api/ingest/{rec.id}")
    assert код == 200 and данни["dimensions_verified"] is True
    assert web.get(f"/api/ingest/{rec.id}/file/../../etc/passwd")[0] == 404
    assert web.get(f"/api/ingest/{rec.id}/file/product.json")[0] == 404
    assert web.post("/api/ingest/analyze", b'{"url": "ftp://x"}')[0] == 400
    код, отговор = web.post(f"/api/ingest/{rec.id}/approve", b'{"styles": ["modern"]}')
    assert код == 400 and "проверен" in отговор["error"]


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_същият_продукт_не_влиза_два_пъти(тихо):
    rec = pipeline.analyze(URL, download=False)
    rec = pipeline.generate(rec.id)
    каталог = тихо / "catalogue.json"
    shutil.copy2(CATALOGUE_PATH, каталог)
    модели = тихо / "models"
    модели.mkdir()
    rec = pipeline.approve(rec.id, ["modern"], catalogue_path=каталог, models_dir=модели)
    мерки = json.loads((модели / f"{rec.catalogue_id}.json").read_text(encoding="utf-8"))
    assert мерки["faces_minus_z"] is True and мерки["builder"]
    rec.status = "VALIDATED"
    rec.save()
    with pytest.raises(ValueError, match="вече е в каталога"):
        pipeline.approve(rec.id, ["modern"], catalogue_path=каталог, models_dir=модели)


@pytest.fixture
def видове(monkeypatch, tmp_path):
    from core import catalogue

    monkeypatch.setattr(catalogue, "CATEGORIES_PATH", tmp_path / "categories.json")
    return tmp_path / "categories.json"


def test_видът_се_избира_при_одобрението(тихо, видове):
    rec = pipeline.analyze(URL, download=False)
    rec.category = None
    rec.save()
    with pytest.raises(ValueError, match="избери вида"):
        pipeline.choose_category(rec, None)
    with pytest.raises(ValueError, match="дай му име"):
        pipeline.choose_category(rec, "buffet_hutch")
    assert pipeline.choose_category(rec, "sofa") == ("sofa", False)
    assert pipeline.choose_category(rec, "buffet_hutch", "Бюфет с надстройка") == ("buffet_hutch", True)
    from core.catalogue import all_categories
    from core.site import category_name

    assert "buffet_hutch" in all_categories() and category_name("buffet_hutch") == "Бюфет с надстройка"
    with pytest.raises(ValueError, match="латински"):
        pipeline.choose_category(rec, "Бюфет", "Бюфет")


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_без_вид_се_строи_сглобка(тихо, monkeypatch):
    """Без вид и без снимки: сглобка по текста; без Gemini — само габаритът
    и „нужен преглед“. Истинският Gemini не се пита в тестовете."""
    from core.ingest import product_type

    class Няма:
        def ask(self, *a, **k):
            raise RuntimeError("няма ключ")

    monkeypatch.setattr(product_type, "_providers", lambda: [("няма", Няма())])
    from providers.base import Cache

    monkeypatch.setattr(Cache, "get", lambda self, key: None)           # не от кеша
    monkeypatch.setattr(Cache, "put", lambda self, key, value: None)
    rec = pipeline.analyze(URL, download=False)
    rec.category = None
    rec.save()
    rec = pipeline.generate(rec.id)
    assert rec.status == "VALIDATED", rec.error
    assert rec.model.builder == "assembly" and rec.validation.review_required
    assert any("само габаритът" in n for n in rec.model.notes)
    with pytest.raises(ValueError, match="непознат начин"):
        pipeline.generate(rec.id, method="магия")


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_нов_вид_при_одобрението(тихо, видове):
    rec = pipeline.analyze(URL, download=False)
    rec = pipeline.generate(rec.id)
    каталог = тихо / "catalogue.json"
    shutil.copy2(CATALOGUE_PATH, каталог)
    модели = тихо / "models"
    модели.mkdir()
    rec = pipeline.approve(rec.id, ["modern"], catalogue_path=каталог, models_dir=модели,
                           category="daybed", category_name="Кушетка")
    item = load(каталог).get(rec.catalogue_id)
    assert item.category == "daybed" and rec.catalogue_id.startswith("daybed-")
    assert rec.category_source == "user" and "нов вид" in rec.history[-1].note


def test_кутия_без_описание_става_модел_по_вида(тихо, monkeypatch):
    """Без Gemini и без изгледи за ваене сглобката е кутия с габарита; при известен
    вид се строи по вида — диван, не кутия — със същите размери."""
    from core.ingest.record import ModelInfo

    rec = pipeline.analyze(URL, download=False)

    def кутия(rec, възстановяване):
        rec.model = ModelInfo(builder="assembly", params={"summary": "само габаритът — без описание"})
        rec.mark("VALIDATED", "кутия")
        rec.save()
        return rec

    monkeypatch.setattr(pipeline, "_reconstruct", кутия)
    rec = pipeline.generate(rec.id, method="assembly")
    assert rec.status == "VALIDATED" and rec.error == ""
    assert rec.model.builder != "assembly" and rec.model.method == "procedural"
    assert rec.model.final_mm == [2200.0, 950.0, 820.0]
    assert any("по вида" in w for w in rec.warnings)
    # изричният избор на човека („само сглобка“) не се подменя
    rec = pipeline.generate(rec.id, method="assembly_only")
    assert rec.model.builder == "assembly"
