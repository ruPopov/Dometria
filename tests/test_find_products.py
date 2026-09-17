"""Тестове за проверката, която прави tools.find_products.

Мрежа не се пипа: проверява се само разсъждението — разбор на отговора,
съвпадение на цена и име в текста на страницата, и от кого е магазинът.
"""

import pytest

from tools.find_products import (DOMAIN_NAMES, is_product_page, name_on_page,
                                 page_image, parse_rows, price_on_page, shop_of)


def test_разбор_на_редовете():
    text = """Ето какво намерих след търсенето:

    Диван FALSLEV триместен сив | JYSK | 250.00 | BGN
    * Килим LINGON 140x200 | JYSK | 27,50 | EUR
    нещо, което не е ред
    Маса | магазин | без цена | BGN
    """
    rows = parse_rows(text)
    assert len(rows) == 2
    assert rows[0] == ("Диван FALSLEV триместен сив", "JYSK", 250.0, "BGN")
    assert rows[1][2] == pytest.approx(27.50)


def test_празен_отговор_не_дава_нищо():
    assert parse_rows("НЯМА") == []
    assert parse_rows("") == []


@pytest.mark.parametrize("html,expected", [
    ("<span>цена: 250.00 лв.</span>", True),
    ("<span>цена: 250,00 лв.</span>", True),
    ("<b>250</b> лв.", True),
    ("<span>цена: 1 250,00</span>", False),
    ("нищо подобно", False),
])
def test_цената_се_разпознава_в_различни_изписвания(html, expected):
    assert price_on_page(250.0, html) is expected


def test_голямата_цена_с_интервал_за_хилядите():
    assert price_on_page(1250.0, "<span>1 250,00 лв.</span>")
    assert price_on_page(1250.0, "<span>1,250.00</span>")


def test_името_трябва_да_е_на_същата_страница():
    """Регресия: предложение "ÖKENSAND · ИКЕА" се потвърди срещу страница
    на JYSK само защото числото случайно съвпадна."""
    page = "<div>Лампион KRISTOF стомана 54,99</div>"
    assert name_on_page("Лампион KRISTOF Ø35xВ145см стомана", page)
    assert not name_on_page("ÖKENSAND лампион", page)


def test_размерите_не_доказват_нищо():
    """Регресия: „Килим STORRAPP 140x200" се потвърди срещу чужда страница,
    защото „140x200" мина за отличителна дума. Размерите ги има на всяка
    страница от категорията."""
    page = "<div>Килим Class Multi 140/200 см натурал</div>"
    assert not name_on_page("Килим STORRAPP 140x200 бежов", page)
    assert name_on_page("Килим Class Multi 140x200", page)


def test_общите_думи_не_доказват_нищо():
    """Само "лампа" или "маса" ги има на всяка страница от категорията."""
    assert not name_on_page("лампа маса стол", "<p>лампа маса стол</p>")


def test_обикновените_думи_се_искат_една_до_друга():
    """Регресия: килим „Class Multi" на Виденов се потвърди срещу Praktiker,
    защото „class" и „multi" се срещат поотделно в кода на всяка страница."""
    scattered = '<div class="multi-col"><p>килим</p><span>class</span></div>'
    together = "<h1>Килим 140/200 см Class Multi натурал</h1>"
    assert not name_on_page("Килим 140/200 см Class Multi", scattered)
    assert name_on_page("Килим 140/200 см Class Multi", together)


def test_кодът_на_страницата_не_се_брои():
    html = '<script>var product = {"name":"STRANDMON"}</script><h1>Друго кресло</h1>'
    assert not name_on_page("STRANDMON кресло", html)


def test_магазинът_идва_от_адреса_не_от_модела():
    assert shop_of("https://www.jysk.bg/nesto/p/1") == "JYSK"
    assert shop_of("https://ikea.bg/products/x") == "ИКЕА"
    assert shop_of("https://nepoznat-magazin.bg/x") == "nepoznat-magazin.bg"


def test_познатите_домейни_са_без_www():
    for host in DOMAIN_NAMES:
        assert not host.startswith("www.")


def test_разпознава_страница_на_продукт():
    """Списъкът също съдържа цената и името — но води до двайсет мебели."""
    product = '<meta property="og:type" content="product"><h1>Килим MOGOP</h1>'
    schema = '<script type="application/ld+json">{"@type":"Product","name":"x"}</script>'
    listing = '<meta property="og:type" content="website"><h1>Килими</h1>'

    assert is_product_page(product)
    assert is_product_page(schema)
    assert not is_product_page(listing)


def test_снимката_се_взима_от_обявената_от_магазина():
    html = ('<meta property="og:image" content="/media/kilim.jpg">'
            '<img src="/banner.png">')
    assert page_image(html, "https://jysk.bg/p/123") == "https://jysk.bg/media/kilim.jpg"


def test_вградените_снимки_не_стават():
    assert page_image('<meta property="og:image" content="data:image/png;base64,AAA">',
                      "https://jysk.bg/p/1") is None


def test_без_снимка_не_гърми():
    assert page_image("<html><body>нищо</body></html>", "https://jysk.bg/p/1") is None


def test_адресът_на_снимката_се_чисти_от_невидими_знаци():
    """Някои магазини разливат адреса на няколко реда в кода на страницата."""
    from tools.find_products import page_image

    html = '<meta property="og:image" content="https://shop.bg/media/\n   kilim.jpg">'
    assert page_image(html, "https://shop.bg/p/1") == "https://shop.bg/media/kilim.jpg"
