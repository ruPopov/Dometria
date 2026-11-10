"""Намиране на продукти през търсенето на магазините, без ИИ."""
import pytest

from tools.find_pages import (declared_price, links, looks_specific, relates,
                              single_product)

BASE = "https://shop.bg/search?text=легло"


def test_вадят_се_само_връзките_към_продукти():
    html = """
    <a href="/cart">Кошница</a><a href="/login">Вход</a>
    <a href="/product/leglo-nora">Легло Нора</a>
    <a href="/pd/ABC123/">Легло Рая</a>
    <a href="/search?q=легло&page=2">Още</a>
    """
    found = links(html, BASE)
    assert found == ["https://shop.bg/product/leglo-nora", "https://shop.bg/pd/ABC123/"]


def test_повторените_връзки_отпадат():
    html = '<a href="/product/a">1</a><a href="/product/a#цена">2</a>'
    assert len(links(html, BASE)) == 1


def test_разделът_се_отличава_по_броя_обявени_продукти():
    """Мерено: страницата на кресло обявява един продукт, „Дивани под
    450 €" при Виденов — четиридесет."""
    assert single_product('{"@type":"Product","name":"Кресло"}')
    assert not single_product('{"@type":"Product"}' * 40)


@pytest.mark.parametrize("title,ok", [
    ("Рамка за двойно легло, Homcom, стомана, 160x200 см", True),
    ("Легло Нора 160/200", True),
    ("Дивани", False),
    ("Вази", False),
    ("Килими", False),
])
def test_заглавието_издава_дали_е_конкретна_вещ(title, ok):
    assert looks_specific(title) is ok


def test_намереното_трябва_да_е_от_търсения_вид():
    """Praktiker връщаше един и същ винтоверт за всяко търсене."""
    assert relates("Рамка за двойно легло Homcom", "двойно легло")
    assert relates("Килими за баня, 60x90", "килим")          # членувана форма
    assert not relates("АКУМУЛАТОРЕН УДАРЕН ВИНТОВЕРТ DEWALT", "тоалетна чиния")


def test_цената_идва_от_обявеното_от_магазина():
    """Иначе излиза 1.00 лв. от вноска или от броя мнения."""
    assert declared_price('{"price": "110.80", "priceCurrency": "EUR"}') == (110.80, "EUR")
    assert declared_price('<meta itemprop="price" content="249.99">')[0] == 249.99
    assert declared_price('<meta property="product:price:amount" content="19,90">')[0] == 19.90


def test_без_обявена_цена_няма_цена():
    assert declared_price("<p>обади се за цена</p>") == (None, "")
    assert declared_price('{"price": "0.00"}') == (None, "")


@pytest.mark.parametrize("title,ok", [
    ("Холна маса KALUGA – МДФ гланц и метал", True),
    ("ХОЛНА ГАРНИТУРА НОЕЛ С ЛЯВ ПОДЛАКЪТНИК", False),   # една дума не стига
    ("Маса трапезна разтегателна", False),
])
def test_една_съвпаднала_дума_не_стига(title, ok):
    """На „холна маса" се върна холна гарнитура: прилагателното е общо,
    съществителното казва коя е вещта."""
    assert relates(title, "холна маса") is ok


def test_търсене_от_една_дума_си_остава_с_една():
    assert relates("Гардероб БИЛУНД 3 врати", "гардероб")
