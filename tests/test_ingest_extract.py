"""Четецът на страница: JSON-LD (група с варианти, оферта, снимки,
пътека), таблица, метаданни — и честно „не знам" за липсващото."""
from pathlib import Path

from core.ingest.categories import detect_category
from core.ingest.extract import GenericExtractor, extractor_for, store_name
from core.ingest.fetch import Page
from core.ingest.images import collect_urls
from core.ingest.materials import normalize_material

FIX = Path(__file__).parent / "fixtures" / "ingest"


def _page(name: str, url: str = "https://shop.example/p/alba") -> Page:
    return Page(url, (FIX / name).read_text(encoding="utf-8"))


def test_всичко_от_json_ld():
    p = GenericExtractor().extract(_page("sofa.html"))
    assert p.ok and p.name == "Диван ALBA 3-местен светлосив"
    assert (p.price, p.currency, p.availability) == (899.0, "EUR", "InStock")
    assert p.brand == "Примерна марка" and p.sku == "ALBA-3" and p.gtin == "3800000000017"
    assert p.category == "sofa" and p.category_source == "name"
    assert p.breadcrumbs == ["Начало", "Дивани"]
    assert p.dimensions.size == (2200.0, 950.0, 820.0) and p.dimensions.verified
    assert {m["material_name"] for m in p.materials} >= {"fabric", "oak"}
    assert p.colour["name"].startswith("светлосив")
    assert p.sources["price"] == "json_ld"


def test_снимките_без_лога_и_без_повторения():
    p = GenericExtractor().extract(_page("sofa.html"))
    urls = [u for u, _ in p.image_urls]
    assert urls[0] == "https://shop.example/img/alba-1200.jpg"
    assert "https://shop.example/img/alba-side-1200.jpg" in urls
    assert not any("logo" in u for u in urls)


def test_без_продукт_не_се_измисля():
    p = GenericExtractor().extract(Page("https://shop.example/", "<html><body><p>Здравей</p></body></html>"))
    assert not p.ok and p.status == "no_product"


def test_празни_полета_остават_празни():
    html = "<html><head><title>Маса за хранене NORD</title></head><body><h1>Маса за хранене NORD</h1></body></html>"
    p = GenericExtractor().extract(Page("https://shop.example/nord", html))
    assert p.ok and p.category == "dining_table"
    assert p.price is None and "цената не е намерена" in p.warnings
    assert p.dimensions.size is None and not p.dimensions.verified


def test_видът_по_думите():
    for име, вид in (("Шкаф с умивалник Исла 60", "vanity"), ("Pendant lamp GLOW", "ceiling_lamp"),
                     ("Нощно шкафче KORUP", "nightstand"), ("Outdoor chair SAND", "chair"),
                     ("Свободностояща вана Kairo", "bathtub"), ("Маса за кафе TRAPPEDAL", "coffee_table"),
                     ("Гардероб BILLUND", "wardrobe"), ("Bed frame OSLO 160", "bed")):
        assert detect_category(име)[0] == вид, име


def test_материалът_се_нормализира():
    m = normalize_material("Oak veneer", "product_specifications")
    assert m[0] == {"material_type": "wood", "material_name": "oak", "finish": "veneer",
                    "source": "product_specifications"}
    assert normalize_material("цвят бордо", "x") == []


def test_адаптерите_са_само_разлики():
    assert type(extractor_for("https://jysk.bg/x")).__name__ == "JyskAdapter"
    assert type(extractor_for("https://unknown.example/x")).__name__ == "GenericExtractor"
    assert extractor_for("https://jysk.bg/x").clean_name("Диван X | JYSK") == "Диван X"
    assert store_name("https://www.bauhaus.bg/p/1") == "Bauhaus"


def test_най_големият_вариант_на_снимката():
    html = ('<img src="https://s.example/a/640/640/pic.jpg">'
            '<img src="https://s.example/a/1600/1600/pic.jpg">')
    assert collect_urls(html, "https://s.example/", []) == [("https://s.example/a/1600/1600/pic.jpg", "gallery")]


def test_свалянето_отсява_малките_и_повторенията(tmp_path, monkeypatch):
    """Миниатюра, същият кадър в друг размер и снимка в стая: остават
    packshot-ът (основен) и стаята; изрязаният силует е PNG с прозрачност."""
    from PIL import Image, ImageDraw

    from core.ingest import images
    from core.ingest.images import cut_out, download_images

    # истинското сваляне чете само адреси в интернет (core/netguard.py) — тук снимките са файлове
    monkeypatch.setattr(images, "fetch", lambda url, *a, **k: Path(url.removeprefix("file://")).read_bytes())

    def packshot(size):
        img = Image.new("RGB", (size, size), (250, 250, 250))
        ImageDraw.Draw(img).rectangle([size * 0.15, size * 0.4, size * 0.85, size * 0.8], fill=(90, 90, 95))
        return img

    packshot(1200).save(tmp_path / "big.jpg")
    packshot(900).save(tmp_path / "same.jpg")
    packshot(200).save(tmp_path / "thumb.jpg")
    стая = Image.new("RGB", (1000, 700), (120, 90, 60))
    ImageDraw.Draw(стая).rectangle([0, 500, 1000, 700], fill=(60, 50, 40))
    стая.save(tmp_path / "room.jpg")
    refs = [(f"file://{tmp_path / n}", "gallery") for n in ("big.jpg", "same.jpg", "thumb.jpg", "room.jpg")]
    out = download_images(refs, tmp_path / "source")
    assert [Path(o.image_url).name for o in out] == ["big.jpg", "room.jpg"]
    assert out[0].type == "product" and out[0].view == "primary" and out[1].type == "lifestyle"
    изрязан = cut_out(out[0], tmp_path / "processed")
    with Image.open(изрязан) as img:
        assert img.mode == "RGBA"
        w, h = img.size
        assert abs(w / h - (0.7 / 0.4)) < 0.15          # пропорциите на продукта, не на кадъра
    assert cut_out(out[1], tmp_path / "processed") == ""
