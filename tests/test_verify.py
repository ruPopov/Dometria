"""Проверката, която решава дали редът наистина сочи към този продукт."""
import pytest

from core.catalogue import Item
from tools.verify import inspect_page, shape_agrees, width_agrees

URL = "https://shop.bg/product/divan-falslev"

HEAD = """
<meta property="og:type" content="product">
<meta property="og:image" content="https://shop.bg/img/falslev.jpg">
<title>Диван FALSLEV триместен сив текстил | Магазин</title>
"""
PRICE = '<script type="application/ld+json">{"@type":"Offer","price":"899.00","priceCurrency":"BGN"}</script>'
SIZES = """
<table><tr><td>Ширина</td><td>200 см</td></tr>
<tr><td>Дълбочина</td><td>90 см</td></tr>
<tr><td>Височина</td><td>85 см</td></tr></table>
"""


def диван(**changes) -> Item:
    row = {
        "id": "sofa-falslev", "name": "Диван FALSLEV триместен сив",
        "category": "sofa", "model": "photo:sofa-falslev",
        "natural_mm": [1807.0, 818.0, 710.0], "fit": "uniform",
    }
    row.update(changes)
    return Item.model_validate(row)


def test_страница_с_цена_и_размери_е_точна():
    check = inspect_page(HEAD + PRICE + SIZES, URL, диван())
    assert check.grade == "exact"
    assert check.size_mm == (2000.0, 900.0, 850.0)
    assert check.price == 899.0 and check.currency == "BGN"
    assert check.image == "https://shop.bg/img/falslev.jpg"


def test_без_обявени_размери_остава_подобен():
    check = inspect_page(HEAD + PRICE, URL, диван())
    assert check.grade == "similar"
    assert check.size_mm is None
    assert check.price == 899.0


@pytest.mark.parametrize("html,why", [
    ("", "не се отваря"),
    ("<title>Диван FALSLEV триместен сив</title>" + PRICE, "не е страница"),
    (HEAD + SIZES, "цена"),
])
def test_мъртвото_и_непродуктовото_отпада(html, why):
    check = inspect_page(html, URL, диван())
    assert check.grade is None and not check.alive
    assert why in check.reason


def test_разделът_отпада_по_броя_обявени_продукти():
    """„Дивани под 450 €" обявява четиридесет продукта, не един."""
    раздел = HEAD + PRICE + '{"@type":"Product"}' * 40
    assert inspect_page(раздел, URL, диван()).grade is None


def test_свързаните_продукти_не_правят_страницата_раздел():
    """JYSK обявява шест продукта на страницата на дивана, защото показва
    и свързаните с него. Прагът за търсене е два — тук не важи."""
    със_свързани = HEAD + PRICE + SIZES + '{"@type":"Product"}' * 5
    assert inspect_page(със_свързани, URL, диван()).grade == "exact"


def test_страница_на_друг_продукт_отпада():
    друг = ('<meta property="og:type" content="product">'
            '<title>Диван MALMO двуместен бежов текстил</title>' + PRICE)
    check = inspect_page(друг, URL, диван())
    assert check.grade is None and "друг продукт" in check.reason


def test_размерите_на_кашона_не_правят_реда_точен():
    """Обявени 60x40x20 не са диван — редът остава подобен, не отпада."""
    кашон = HEAD + PRICE + """
    <table><tr><td>Ширина</td><td>60 см</td></tr>
    <tr><td>Дълбочина</td><td>40 см</td></tr>
    <tr><td>Височина</td><td>20 см</td></tr></table>"""
    check = inspect_page(кашон, URL, диван())
    assert check.grade == "similar" and "не пасват" in check.reason


def test_пропорциите_се_сравняват_а_не_числата():
    assert shape_agrees((2000, 900, 850), (1807, 818, 710))
    assert not shape_agrees((2000, 200, 1800), (1807, 818, 710))


def test_схематичните_модели_нямат_мащаб_за_сравнение():
    """Разтегнатият (`stretch`) модел няма собствен мащаб — сравнение на
    ширина с него няма; при `uniform` има."""
    assert not width_agrees((600, 400, 200), диван())
    assert width_agrees((600, 400, 200), диван(fit="stretch", model="photo:toilet"))


def test_ред_без_продукт_не_се_проверява():
    from tools.verify import check
    assert check(диван()).grade is None


def test_размери_от_описанието_правят_реда_точен():
    """Home Max пише размерите само в описанието: „Размери: 79.5х65х36 см".

    Числата са на магазина — редът е точен, а огледът казва, че са от
    описанието, където осите не са назовани."""
    тоалетна = диван(id="toilet-verso", name="Моноблок VERSO", category="toilet",
                     natural_mm=[360.0, 780.0, 795.0], fit="stretch",
                     size_mm=[360.0, 650.0, 795.0])
    страница = HEAD + PRICE + "<p>Размери: 79.5х65х36 см</p>"
    check = inspect_page(страница.replace("Диван FALSLEV триместен сив текстил", "Моноблок VERSO"),
                         URL, тоалетна)
    assert check.grade == "exact"
    assert check.size_from == "описание"
    assert check.size_mm is None          # записаните размери не се пипат


def test_без_никакви_обявени_размери_остава_подобен():
    ред = диван(size_mm=[1500.0, 700.0, 700.0])
    check = inspect_page(HEAD + PRICE, URL, ред)
    assert check.grade == "similar"
    assert check.size_from == "оценка"
