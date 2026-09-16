"""Тестове за проверката, която прави tools.find_products.

Мрежа не се пипа: проверява се само разсъждението — разбор на отговора,
съвпадение на цена и име в текста на страницата, и от кого е магазинът.
"""

import pytest

from tools.find_products import (DOMAIN_NAMES, name_on_page, parse_rows,
                                 price_on_page, shop_of)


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


def test_общите_думи_не_доказват_нищо():
    """Само "лампа" или "маса" ги има на всяка страница от категорията."""
    assert not name_on_page("лампа маса стол", "<p>лампа маса стол</p>")


def test_магазинът_идва_от_адреса_не_от_модела():
    assert shop_of("https://www.jysk.bg/nesto/p/1") == "JYSK"
    assert shop_of("https://ikea.bg/products/x") == "ИКЕА"
    assert shop_of("https://nepoznat-magazin.bg/x") == "nepoznat-magazin.bg"


def test_познатите_домейни_са_без_www():
    for host in DOMAIN_NAMES:
        assert not host.startswith("www.")
