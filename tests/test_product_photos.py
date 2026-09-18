"""Събиране на всички снимки от страницата на продукта."""
from tools.product_photos import candidates

PAGE = "https://example.bg/mebeli/divan-florida"


def test_og_image_е_първи():
    """Той със сигурност е на продукта — останалите се проверяват после."""
    html = """
    <img src="/gallery/2.jpg">
    <meta property="og:image" content="https://cdn.example.bg/main.jpg">
    """
    found = candidates(html, PAGE)
    assert found[0] == "https://cdn.example.bg/main.jpg"


def test_взимат_се_и_отложените_адреси():
    """Галериите зареждат кадрите на място през data-src."""
    html = """
    <img data-src="/g/1.jpg"><img data-large_image="/g/2.jpg">
    <img data-zoom-image="/g/3.jpg"><img data-original="/g/4.jpg">
    """
    found = candidates(html, PAGE)
    assert [url.rsplit("/", 1)[-1] for url in found] == ["1.jpg", "2.jpg", "3.jpg", "4.jpg"]


def test_от_srcset_се_взима_най_големият():
    html = '<img srcset="/s/small.jpg 400w, /s/big.jpg 1200w" src="/s/small.jpg">'
    found = candidates(html, PAGE)
    assert "/s/big.jpg" in found[0]


def test_логата_и_иконите_се_прескачат():
    html = """
    <img src="/i/logo.svg"><img src="/i/icon-cart.png"><img src="/i/sprite.png">
    <img src="/i/payment-visa.png"><img src="/g/product.jpg">
    """
    found = candidates(html, PAGE)
    assert len(found) == 1 and found[0].endswith("product.jpg")


def test_относителните_адреси_стават_пълни():
    found = candidates('<img src="../g/1.jpg">', PAGE)
    assert found[0].startswith("https://example.bg/")


def test_вградените_картинки_не_се_свалят():
    assert candidates('<img src="data:image/png;base64,AAAA">', PAGE) == []


def test_повторенията_отпадат():
    html = '<img src="/g/1.jpg"><img data-src="/g/1.jpg"><img srcset="/g/1.jpg 800w">'
    assert len(candidates(html, PAGE)) == 1


def test_четат_се_и_адресите_от_json_ld():
    html = """
    <script type="application/ld+json">
    {"@type":"Product","image":["https://cdn.example.bg/a.jpg",
     "https://cdn.example.bg/b.jpg"]}
    </script>
    """
    found = candidates(html, PAGE)
    assert found == ["https://cdn.example.bg/a.jpg", "https://cdn.example.bg/b.jpg"]


def test_празната_страница_не_чупи():
    assert candidates("", PAGE) == []


# --- страницата на този продукт ли е -------------------------------------

from tools.product_photos import distinctive, page_is_for, page_title  # noqa: E402


def test_заглавието_се_взима_от_og_title_ако_го_има():
    html = ('<title>JYSK</title>'
            '<meta property="og:title" content="Регулируемо кресло BREDBJERG">')
    assert page_title(html) == "Регулируемо кресло BREDBJERG"


def test_иначе_се_взима_обикновеното_заглавие():
    assert page_title("<title>  Ваза\n TOMMY | JYSK </title>") == "Ваза TOMMY | JYSK"


def test_отличителни_са_латинските_и_цифровите_късове():
    assert distinctive("Ваза TOMMY Ø26xВ44 см сиво/кафяво")[0] == "TOMMY"
    assert "WGG244ZREU" in distinctive("Пералня BOSCH WGG244ZREU, 9 кг")


def test_без_латиница_се_гледат_по_дългите_български_думи():
    words = distinctive("Холна маса Сима")
    assert words and all(len(word) >= 5 for word in words)


def test_списъкът_се_отхвърля_а_продуктът_минава():
    """Страницата-списък има същите белези, но заглавието ѝ е на раздела.

    Точно оттам на реда за ваза TOMMY попадна рамкирана картина „LE BLEU".
    """
    name = "Ваза TOMMY Ø26xВ44 см сиво/кафяво"
    listing = "<title>Декоративни вази за всеки интериорен стил | JYSK</title>"
    product = "<title>Ваза TOMMY Ø26xВ44 см сиво/кафяво | JYSK</title>"
    assert not page_is_for(listing, name)
    assert page_is_for(product, name)


def test_без_отличителна_дума_не_пречим():
    assert page_is_for("<title>какво да е</title>", "маса")


# --- кеш ------------------------------------------------------------------

def test_кешът_пази_и_връща_кадрите(tmp_path, monkeypatch):
    """Магазините спират да отговарят при много заявки — eMAG върна празно."""
    from tools import product_photos as module

    monkeypatch.setattr(module, "CACHE", tmp_path)
    url = "https://example.bg/p/1"
    photos = [module.Photo(url + "/a.jpg", b"\x01\x02", 800, 600),
              module.Photo(url + "/b.jpg", b"\x03", 900, 700)]

    assert module.cached(url) is None
    module.remember(url, photos, "Диван ФЛОРИДА")
    back, title = module.cached(url)

    assert [photo.url for photo in back] == [photo.url for photo in photos]
    assert back[0].data == b"\x01\x02"
    assert (back[0].width, back[0].height) == (800, 600)
    assert title == "Диван ФЛОРИДА", "заглавието трябва да оцелее в кеша"


def test_повреденият_кеш_не_чупи(tmp_path, monkeypatch):
    from tools import product_photos as module

    monkeypatch.setattr(module, "CACHE", tmp_path)
    url = "https://example.bg/p/2"
    folder = module.cache_dir(url)
    folder.mkdir(parents=True)
    (folder / "index.json").write_text("{това не е json", encoding="utf-8")
    assert module.cached(url) is None


def test_различните_адреси_имат_различни_папки(tmp_path, monkeypatch):
    from tools import product_photos as module

    monkeypatch.setattr(module, "CACHE", tmp_path)
    assert module.cache_dir("https://a.bg/1") != module.cache_dir("https://a.bg/2")


def test_заглавието_се_разкодира():
    """mömax изписва кирилицата като HTML знаци и добри продукти отпадаха."""
    html = "<title>&#x0422;&#x0420;&#x0418;&#x041C;&#x0415;&#x0421;&#x0422;&#x0415;&#x041D;</title>"
    assert page_title(html) == "ТРИМЕСТЕН"


def test_размерът_не_е_отличителна_дума():
    """Заради „60x90" отпадаше картина, чието заглавие иначе съвпада."""
    words = distinctive("Декоративна картина Еврофирана 6021 Лотос 8 златен, 60x90 см")
    assert "60x90" not in words
    assert "Декоративна" in words
    assert page_is_for("<title>Декоративна картина, Eurofirany, Lotos8</title>",
                       "Декоративна картина Еврофирана 6021 Лотос 8, 60x90 см")
