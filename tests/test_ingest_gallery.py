"""Галерията и спецификациите от страницата на магазина: всички снимки в най-големия
размер с изгледа, който магазинът обявява, цялата таблица и числата от нея, вариантите.
Страницата е синтетична, по строежа на JYSK; мрежа няма."""
import html as htmllib
import json

import pytest
from PIL import Image

from core.ingest import extract as extract_mod
from core.ingest import images as images_mod
from core.ingest import pipeline, record
from core.ingest.extract import extractor_for
from core.ingest.features import features, for_model, spec_table
from core.ingest.fetch import Page
from core.ingest.gallery import jysk_gallery, view_from_label
from core.ingest.images import _declared_size, _key, _largest_of_srcset, download_images

URL = "https://jysk.bg/dnevna/kresla/kreslo-proba-siv"
КАДРИ = [("cut out front right", "cutout", 11), ("environment single product", "environment", 12),
         ("detail #1", "detail", 13), ("cut out side", "cutout", 14), ("cut out front", "cutout", 15),
         ("cut out back", "cutout", 16)]


def _страница() -> str:
    кадри = [{"sizes": {f"wd3.{s}": f"https://cdn4.jysk.com/getimage/wd3.{s}/{n}" for s in ("small", "medium", "large")}
              | {"image_group": група}, "type": вид, "groupName": група, "url": f"https://cdn4.jysk.com/getimage/wd3.medium/{n}"}
             for вид, група, n in КАДРИ]
    свойства = htmllib.escape(json.dumps({"content": {}, "images_sorted": кадри, "images_360": []}), quote=True)
    ld = {"@context": "https://schema.org", "@type": "ProductGroup", "name": "PROBA", "brand": "JYSK",
          "hasVariant": [
              {"@type": "Product", "name": "Кресло PROBA сив текстил/цвят дъб", "sku": "111", "color": "Сив",
               "description": "Текстил. Крака от масивен дъб. Ш66 x В84 x Дълб.68 см",
               "image": ["https://cdn4.jysk.com/getimage/wd3.medium/11"],
               "offers": {"@type": "Offer", "price": "129", "priceCurrency": "EUR", "url": URL}},
              {"@type": "Product", "name": "PROBA", "sku": "222", "color": "Бежов",
               "image": ["https://cdn4.jysk.com/getimage/wd3.small/99"],
               "offers": {"@type": "Offer", "price": "139", "priceCurrency": "EUR", "url": "https://jysk.bg/x"}}]}
    редове = [("Тип", "Кресло"), ("Материал", "Шперплат, Полиестер"), ("Материал", "Крак : Масивен дъб"),
              ("Крака", "Масивен дъб"), ("Цвят", "Сив, Натурален дъб"), ("Вид текстил", "Плоско тъкана материя"),
              ("Размер след монтаж", "Ширина: 66 см, Височина: 84 см, Дълбочина: 68 см"),
              ("Височина на седалката", "45"), ("Дълбочина на седалката", "45"), ("Тегло", "9 кг")]
    таблица = "".join(f'<tr><th scope="row">{а}</th><td class="value">{б}</td></tr>' for а, б in редове)
    return (f"<html><head><title>Кресло PROBA сив текстил/цвят дъб | JYSK</title>"
            f'<script type="application/ld+json">{json.dumps(ld)}</script></head><body>'
            f"<h1>PROBA Кресло PROBA сив текстил/цвят дъб</h1>"
            f'<div data-jysk-react-properties="{свойства}"></div>'
            f'<img src="https://cdn4.jysk.com/getimage/wd3.medium/11" class="w3-product-image">'
            f"<table>{таблица}</table></body></html>")


def test_изгледът_от_етикета_на_магазина():
    assert view_from_label("cut out front right") == ("three_quarter", "right")
    assert view_from_label("cut-out-front") == ("front", "")
    assert view_from_label("cut out side") == ("side", "")
    assert view_from_label("cut out back") == ("back", "")
    assert view_from_label("detail #2") == ("detail", "")
    assert view_from_label("environment single product") == ("context", "")
    assert view_from_label("frontpage banner") == ("", "") and view_from_label("") == ("", "")


def test_галерията_на_jysk_е_в_най_големия_размер_и_с_изгледите():
    кадри = jysk_gallery(_страница())
    assert [g.view for g in кадри] == ["front", "side", "three_quarter", "back", "detail", "context"]
    assert all("/wd3.large/" in g.url for g in кадри)
    assert next(g for g in кадри if g.view == "three_quarter").facing == "right"
    assert jysk_gallery("<html>нищо</html>") == []


def test_размерът_в_адреса_с_дума():
    голям, среден = "https://cdn4.jysk.com/getimage/wd3.large/256443", "https://cdn4.jysk.com/getimage/wd3.medium/256443"
    assert _key(голям) == _key(среден) and _declared_size(голям) > _declared_size(среден)
    assert _largest_of_srcset("a.jpg 400w, b.jpg 1600w, c.jpg 800w") == "b.jpg"
    assert _largest_of_srcset("a.jpg 1x, b.jpg 2x") == "b.jpg"


def test_таблицата_и_числата_от_нея():
    specs = spec_table(_страница())
    assert specs["Височина на седалката"] == "45" and specs["Крака"] == "Масивен дъб"
    assert specs["Материал"] == "Шперплат, Полиестер | Крак : Масивен дъб"          # повторен етикет
    f = features(specs)
    assert f["seat_height_mm"] == 450.0 and f["seat_depth_mm"] == 450.0
    assert f["parts"]["legs"] == "Масивен дъб" and f["parts"]["upholstery"] == "Плоско тъкана материя"
    assert f["colours"] == ["Сив", "Натурален дъб"]
    assert "armrest_height_mm" not in f                                             # необявеното не се измисля
    assert for_model(f)["височина на седалката от пода, мм"] == 450.0
    assert features({"Височина на седалката": "450 мм"})["seat_height_mm"] == 450.0
    assert features({}) == {}


def test_четецът_взима_галерията_описанието_и_вариантите():
    p = extractor_for(URL).extract(Page(URL, _страница()))
    assert p.name == "Кресло PROBA сив текстил/цвят дъб"
    assert p.description.startswith("Текстил. Крака от масивен дъб")                 # от варианта, не от групата
    assert [u.rsplit("/", 1)[-1] for u, _ in p.image_urls] == ["15", "14", "11", "16", "13", "12"]
    assert p.image_hints[p.image_urls[0][0]]["view_hint"] == "front"
    assert not any(u.endswith("/99") for u, _ in p.image_urls)                       # снимката на другия вариант
    assert [(v["colour"], v["current"]) for v in p.variants] == [("Сив", True), ("Бежов", False)]
    assert p.features["seat_height_mm"] == 450.0 and p.dimensions.width == 660.0


@pytest.fixture
def тихо(monkeypatch, tmp_path):
    monkeypatch.setattr(record, "PRODUCTS", tmp_path / "products")
    monkeypatch.setattr(extract_mod, "fetch_page", lambda url, use_cache=True: Page(url, _страница()))
    monkeypatch.setattr(extract_mod, "render_page", lambda url, use_cache=True: Page(url, status="error:тест"))
    monkeypatch.setattr(images_mod, "IMAGE_DELAY_S", 0)

    def снимка(url, *a, **k):
        import io

        номер = int(url.rsplit("/", 1)[-1])
        img = Image.new("RGB", (800, 1000), (245, 245, 245))
        # различен предмет на всеки кадър (иначе отпечатъкът ги слива): шарка от
        # квадрати по битовете на номера; със „сянка“ долу — по ъглите фонът не е
        # равен, но магазинът казва, че кадърът е изрязан
        for бит in range(16):
            if (номер * 2654435761 >> бит) & 1:
                x, y = 100 + (бит % 4) * 150, 100 + (бит // 4) * 190
                img.paste((40, 60, 70), (x, y, x + 140, y + 180))
        img.paste((200, 200, 200), (0, 950, 800, 1000))
        buf = io.BytesIO()
        img.save(buf, "JPEG")
        return buf.getvalue()

    monkeypatch.setattr(images_mod, "fetch", снимка)
    return tmp_path


def test_записът_пази_изгледите_и_спецификациите(тихо):
    rec = pipeline.analyze(URL, use_gemini=False)
    assert rec.status == "EXTRACTED" and len(rec.images) == 6
    изгледи = {i["view_hint"]: i for i in rec.images}
    assert set(изгледи) == {"front", "side", "three_quarter", "back", "detail", "context"}
    assert all(изгледи[k]["type"] == "product" for k in ("front", "side", "three_quarter", "back"))
    assert изгледи["context"]["type"] == "lifestyle" and изгледи["front"]["view"] == "primary"
    assert изгледи["three_quarter"]["facing"] == "right" and изгледи["front"]["width"] == 800
    assert rec.features["seat_height_mm"] == 450.0 and rec.specs["Крака"] == "Масивен дъб"
    assert len(rec.variants) == 2
    saved = json.loads((rec.folder / "product.json").read_text(encoding="utf-8"))
    assert saved["features"]["seat_depth_mm"] == 450.0


def test_refresh_чете_наново_без_да_пипа_поправките(тихо):
    rec = pipeline.analyze(URL, download=False, use_gemini=False)
    rec = pipeline.edit(rec.id, {"name": "Моето кресло", "width_mm": 700, "depth_mm": 680, "height_mm": 840})
    стар = rec.folder / "source" / "99-stara.jpg"
    стар.parent.mkdir(parents=True, exist_ok=True)
    стар.write_bytes(b"x")
    rec = pipeline.refresh(rec.id)
    assert rec.name == "Моето кресло" and rec.dimensions.width_mm == 700 and rec.dimensions.source == "user"
    assert len(rec.images) == 6 and not стар.exists()                                 # старите файлове са махнати
    assert all((rec.folder / "source").glob("*.jpg")) and rec.features["seat_height_mm"] == 450.0
    assert "прочетена наново" in rec.history[-1].note


def test_стар_запис_се_чете_наново_преди_строежа(тихо, monkeypatch):
    """Запис отпреди галерията (без page_read_at) на магазин, който обявява изгледите:
    `generate` първо чете страницата наново — веднъж."""
    rec = pipeline.analyze(URL, download=False, use_gemini=False)
    rec.page_read_at, rec.specs, rec.features, rec.images = "", {}, {}, []
    rec.save()
    строени = []
    monkeypatch.setattr(pipeline, "_reconstruct", lambda r, как: строени.append(r) or r)
    pipeline.generate(rec.id)
    [видян] = строени
    assert len(видян.images) == 6 and видян.features["seat_height_mm"] == 450.0 and видян.page_read_at
    четения = []
    monkeypatch.setattr(pipeline, "refresh", lambda *a, **k: четения.append(a))
    pipeline.generate(rec.id)
    assert not четения                                                      # втори път не се чете
    assert not pipeline._има_галерия("https://shop.example/p/1") and pipeline._има_галерия(URL)


def test_студиото_чете_наново_и_показва_спецификациите(тихо, monkeypatch):
    from core.ingest import web

    monkeypatch.setattr(web, "PRODUCTS", record.PRODUCTS)
    rec = pipeline.analyze(URL, download=False, use_gemini=False)
    код, отговор = web.post(f"/api/products/{rec.id}/refresh", b"{}")
    assert код == 200 and len(отговор["images"]) == 6
    assert отговор["features_text"]["височина на седалката от пода, мм"] == 450.0
    assert отговор["images"][0]["view_hint"] == "front" and отговор["images"][0]["url"].startswith("/api/products/")
