"""Каталогът в Dometria Studio (core/studio_catalogue.py): списък, редакция,
скриване, изтриване (с прибиране) и смяна на модела при одобрение."""
import json
from datetime import date

import pytest

from core import catalogue, studio_catalogue
from core.ingest import pipeline, record

РЕД = {
    "id": "armchair-proba", "name": "Кресло ПРОБА", "category": "armchair", "model": "photo:armchair-proba",
    "natural_mm": [700.0, 700.0, 800.0], "size_mm": [700.0, 700.0, 800.0], "size_from": "страница", "fit": "stretch",
    "styles": ["modern"],
    "product": {"shop": "JYSK", "url": "https://jysk.bg/kreslo-proba", "price": 100.0, "currency": "EUR",
                "checked_on": "2026-10-01", "match": "exact", "image": "https://cdn.jysk.com/1.jpg", "name": "Кресло ПРОБА"},
    "note": "проба",
}


@pytest.fixture
def каталог(tmp_path, monkeypatch):
    път = tmp_path / "catalogue.json"
    втори = {**РЕД, "id": "sofa-proba", "name": "Диван ПРОБА", "category": "sofa", "model": "photo:sofa-proba",
             "product": {**РЕД["product"], "url": "https://jysk.bg/divan-proba", "name": "Диван ПРОБА"}}
    път.write_text(json.dumps({"items": [РЕД, втори]}, ensure_ascii=False), encoding="utf-8")
    модели = tmp_path / "photo"
    модели.mkdir()
    for край in (".glb", ".lod1.glb", ".json"):
        (модели / f"armchair-proba{край}").write_bytes(b"{}" if край == ".json" else b"glTF-old")
    monkeypatch.setattr(catalogue, "CATALOGUE_PATH", път)
    monkeypatch.setitem(catalogue.SOURCES, "photo", модели)
    monkeypatch.setattr(studio_catalogue, "ПРИБРАНИ", tmp_path / "trash")
    monkeypatch.setattr(record, "PRODUCTS", tmp_path / "products")
    return път, модели


def редове(път):
    return {r["id"]: r for r in json.loads(път.read_text(encoding="utf-8"))["items"]}


def test_списъкът_показва_всичко_и_скритите(каталог):
    данни = studio_catalogue.listing()
    assert [i["id"] for i in данни["items"]] == ["armchair-proba", "sofa-proba"]
    кресло, диван = данни["items"]
    assert кресло["built"] and кресло["model_url"].startswith("/api/catalogue/armchair-proba/model?v=")
    assert not диван["built"] and диван["model_url"] is None
    assert кресло["category_name"] == "Кресло" and данни["shops"] == ["JYSK"] and "sofa" in данни["categories"]
    assert studio_catalogue.get("/api/catalogue/armchair-proba/model")[1] == каталог[1] / "armchair-proba.glb"
    assert studio_catalogue.get("/api/catalogue/sofa-proba/model")[0] == 404
    assert studio_catalogue.get("/api/catalogue/nyama-takav")[0] == 404
    assert studio_catalogue.get("/api/catalogue/../x")[0] == 404


def test_редакцията_сменя_само_подаденото(каталог):
    път, _ = каталог
    ред = studio_catalogue.edit("armchair-proba", {"name": "Кресло НОВО", "price": "129,90", "size_mm": [800, 700, 800],
                                                   "styles": ["nordic", "modern"], "category": "sofa", "rooms": ["kids"]})
    assert ред["name"] == "Кресло НОВО" and ред["price"] == 129.9 and ред["size_mm"] == [800, 700, 800]
    assert ред["size_from"] == "ръчно" and ред["styles"] == ["modern", "nordic"] and ред["category"] == "sofa"
    assert ред["checked_on"] == date.today().isoformat()            # новата цена е видяна днес
    запис = редове(път)
    assert запис["armchair-proba"]["product"]["name"] == "Кресло НОВО" and запис["armchair-proba"]["rooms"] == ["kids"]
    assert запис["armchair-proba"]["natural_mm"] == [700.0, 700.0, 800.0]       # моделът не е пипан
    assert запис["sofa-proba"] == {**РЕД, "id": "sofa-proba", "name": "Диван ПРОБА", "category": "sofa", "model": "photo:sofa-proba",
                                   "product": {**РЕД["product"], "url": "https://jysk.bg/divan-proba", "name": "Диван ПРОБА"}}
    # същите размери не стават „ръчно“
    assert studio_catalogue.edit("sofa-proba", {"size_mm": [700, 700, 800]})["size_from"] == "страница"


@pytest.mark.parametrize("полета", [{"price": "-5"}, {"price": "евтино"}, {"category": "nyama_takav"}, {"styles": ["barok"]},
                                    {"url": "javascript:alert(1)"}, {"image": "http://x/1.jpg"}, {"size_mm": [0, 10, 10]},
                                    {"size_mm": [10, 10]}, {"name": "x"}, {"currency": "USD"}, {"fit": "kak-da-e"}, {"shop": ""}, {}])
def test_лошите_стойности_се_отказват(каталог, полета):
    път, _ = каталог
    преди = път.read_text(encoding="utf-8")
    код, отговор = studio_catalogue.post("/api/catalogue/armchair-proba/edit", json.dumps({"fields": полета}).encode())
    assert код == 400 and отговор["error"]
    assert път.read_text(encoding="utf-8") == преди


def test_скритият_не_влиза_в_обзавеждането(каталог):
    път, _ = каталог
    assert studio_catalogue.hide("armchair-proba", True)["hidden"] is True
    item = catalogue.load(път).get("armchair-proba")
    assert item.hidden and not item.confirmed and item.built
    assert studio_catalogue.hide("armchair-proba", False)["confirmed"] is True
    assert "hidden" not in редове(път)["armchair-proba"]


def test_изтритото_се_прибира(каталог, tmp_path):
    път, модели = каталог
    код, отговор = studio_catalogue.post("/api/catalogue/armchair-proba/delete", b"{}", кой="shef@primer.bg")
    assert код == 200 and list(редове(път)) == ["sofa-proba"]
    assert not list(модели.glob("armchair-proba*"))
    папка = next((tmp_path / "trash").iterdir())
    assert {f.name for f in папка.iterdir()} == {"armchair-proba.glb", "armchair-proba.lod1.glb", "armchair-proba.json", "row.json", "why.txt"}
    assert json.loads((папка / "row.json").read_text(encoding="utf-8"))["name"] == "Кресло ПРОБА"
    assert studio_catalogue.post("/api/catalogue/armchair-proba/delete", b"{}")[0] == 404


def test_новият_модел_сменя_стария_при_одобрение(каталог, tmp_path):
    път, модели = каталог
    папка = tmp_path / "products" / "jysk_kreslo_abc123"
    папка.mkdir(parents=True)
    (папка / "model.glb").write_bytes(b"glTF-new")
    rec = record.ProductRecord(
        id="jysk_kreslo_abc123", source_url="https://jysk.bg/kreslo-proba", name="Кресло ПРОБА", store="JYSK",
        category="armchair", price=100.0, currency="EUR", status="VALIDATED", replaces="armchair-proba",
        dimensions=record.Dimensions(width_mm=720, depth_mm=710, height_mm=810, verified=True, source="user"),
        model=record.ModelInfo(path=str(папка / "model.glb"), final_mm=[720.0, 710.0, 810.0], method="trellis_multi",
                               provider="fal", builder="trellis", model_confidence=0.8))
    rec.save()
    готов = pipeline.approve(rec.id, ["nordic"], catalogue_path=път, models_dir=модели)
    assert готов.status == "APPROVED" and готов.catalogue_id == "armchair-proba"
    ред = редове(път)["armchair-proba"]
    assert len(редове(път)) == 2                                     # сменен, не добавен втори път
    assert ред["natural_mm"] == [720.0, 710.0, 810.0] and ред["size_mm"] == [720.0, 710.0, 810.0] and ред["size_from"] == "ръчно"
    assert ред["styles"] == ["nordic"] and ред["product"] == РЕД["product"] and ред["name"] == "Кресло ПРОБА"
    assert (модели / "armchair-proba.glb").read_bytes() == b"glTF-new"
    assert not (модели / "armchair-proba.lod1.glb").exists()         # старият опростен модел не остава при новия
    assert json.loads((модели / "armchair-proba.json").read_text(encoding="utf-8"))["method"] == "trellis_multi"
    стар = next((tmp_path / "trash").iterdir())
    assert (стар / "armchair-proba.glb").read_bytes() == b"glTF-old"


def test_записът_от_вноса_се_трие(каталог, tmp_path, monkeypatch):
    from core.ingest import web

    monkeypatch.setattr(web, "PRODUCTS", tmp_path / "products")
    rec = record.ProductRecord(id="jysk_proba_abc123", source_url="https://jysk.bg/proba", name="Проба")
    rec.save()
    assert web.post(f"/api/products/{rec.id}/delete", b"{}")[0] == 200
    assert not (tmp_path / "products" / rec.id).exists()
    assert web.post(f"/api/products/{rec.id}/delete", b"{}")[0] == 404
    assert web.post("/api/products/../delete", b"{}")[0] == 404
