"""Всеки предмет в апартамента да го има в някой магазин."""
import pytest

from tools.fill_products import SHOP_NAMES, product_from
from tools.find_pages import Found


def found(**changes) -> Found:
    values = dict(shop="emag", url="https://www.emag.bg/divan-florida",
                  title="vidaXL Триместен диван, Екологична кожа, черен | eMAG.bg",
                  price=232.52, currency="EUR", dims_mm=None)
    values.update(changes)
    return Found(**values)


def test_редът_носи_само_проверени_данни():
    product = product_from(found())
    assert product["price"] == 232.52
    assert product["currency"] == "EUR"
    assert product["url"].startswith("https://")
    assert product["shop"] == "eMAG"


def test_името_на_магазина_се_изписва_както_го_знаем():
    assert product_from(found(shop="jysk"))["shop"] == "JYSK"
    assert product_from(found(shop="непознат"))["shop"] == "непознат"


def test_опашката_на_заглавието_се_реже():
    """Магазините слепват името си след чертата."""
    assert product_from(found())["name"] == "vidaXL Триместен диван, Екологична кожа, черен"


def test_връзката_е_обявена_като_подобен_а_не_избран():
    """Продуктът е намерен по вида, не е избран нарочно за този ред."""
    assert product_from(found())["match"] == "similar"


def test_датата_на_проверката_се_записва():
    assert product_from(found())["checked_on"]


@pytest.mark.parametrize("shop_id", sorted(SHOP_NAMES))
def test_всеки_познат_магазин_има_име(shop_id):
    assert SHOP_NAMES[shop_id].strip()


# --- никой магазин да не носи каталога сам ------------------------------

from collections import Counter                                    # noqa: E402

from core.shops import Shops                                       # noqa: E402
from tools.fill_products import host, shop_order, taken_from       # noqa: E402

МАГАЗИНИ = Shops.model_validate({
    "shops": [
        {"id": "emag", "name": "eMAG", "search": "https://www.emag.bg/search/{q}",
         "covers": ["furniture"]},
        {"id": "jysk", "name": "JYSK", "search": "https://jysk.bg/search?q={q}",
         "covers": ["furniture"]},
        {"id": "moemax", "name": "mömax", "search": "https://moemax.bg/?q={q}",
         "covers": ["furniture"]},
    ],
    "terms": {"sofa": {"q": "триместен диван", "group": "furniture"}},
})
ДИВАН = МАГАЗИНИ.terms["sofa"]


def test_адресът_е_по_надежден_от_името():
    """В каталога един и същ магазин се е писал и „Aiko", и „Айко"."""
    assert host("https://www.emag.bg/nesto/pd/X/") == "emag.bg"
    assert host("https://emag.bg/nesto") == "emag.bg"


def test_най_слабо_застъпеният_магазин_е_пръв():
    взети = Counter({"emag.bg": 59, "jysk.bg": 7})
    assert [s.id for s in shop_order(МАГАЗИНИ, ДИВАН, взети, 0)] == \
        ["moemax", "jysk", "emag"]


def test_при_равен_брой_се_пази_редът_във_файла():
    assert [s.id for s in shop_order(МАГАЗИНИ, ДИВАН, Counter(), 0)] == \
        ["emag", "jysk", "moemax"]


def test_таванът_изважда_претоварения_магазин():
    взети = Counter({"emag.bg": 59, "jysk.bg": 7})
    оставащи = [s.id for s in shop_order(МАГАЗИНИ, ДИВАН, взети, 20)]
    assert "emag" not in оставащи and оставащи == ["moemax", "jysk"]


def test_броят_се_вади_от_самия_каталог():
    """Брои се по адрес на магазина, а не по име: в каталога един и същ
    магазин се е писал и „Aiko", и „Айко"."""
    from types import SimpleNamespace

    from core.catalogue import Catalogue

    редове = [
        SimpleNamespace(product=SimpleNamespace(url="https://www.emag.bg/x/pd/A/")),
        SimpleNamespace(product=SimpleNamespace(url="https://emag.bg/y")),
        SimpleNamespace(product=SimpleNamespace(url="https://jysk.bg/z")),
        SimpleNamespace(product=None),
    ]
    взети = taken_from(Catalogue.model_construct(items=редове))
    assert взети == Counter({"emag.bg": 2, "jysk.bg": 1})
    assert all("/" not in адрес for адрес in взети)


def test_един_продукт_не_отива_на_два_реда():
    """Трите стила получаваха един и същ продукт, защото търсенето връща
    едно и също първо попадение."""
    from types import SimpleNamespace

    from tools.find_pages import Found

    хит = Found(shop="jysk", url="https://jysk.bg/p/x", title="Нощно шкафче NORA",
                price=99.0, currency="BGN", dims_mm=None)
    извикани = []

    def фалшиво_търсене(term, shop, want=3):
        извикани.append(shop.id)
        return [хит]

    import tools.fill_products as модул
    старо = модул.search
    модул.search = фалшиво_търсене
    try:
        ред = SimpleNamespace(id="night-modern", category="sofa")
        used = set()
        assert модул.fill(ред, МАГАЗИНИ, 1, False, Counter(), 0, used)
        assert хит.url in used
        # вторият ред не бива да вземе същия адрес
        втори = SimpleNamespace(id="night-classic", category="sofa")
        assert not модул.fill(втори, МАГАЗИНИ, 1, False, Counter(), 0, used)
    finally:
        модул.search = старо


def test_магазинът_от_който_излизаме_не_е_цел():
    """Нулирането на брояча му го правеше „най-слабо застъпен" и подмяната
    връщаше продукта в същия магазин."""
    взети = Counter({"emag.bg": 59})
    без_емаг = [s.id for s in shop_order(МАГАЗИНИ, ДИВАН, взети, 0, {"emag.bg"})]
    assert "emag" not in без_емаг and без_емаг == ["jysk", "moemax"]


def test_размерите_от_името_влизат_в_реда():
    """eMAG не дава да се чете страницата, но пише размерите в името —
    „Шкаф за телевизор Irim Dafni, 138x32x41 см"."""
    from core.dims import dims_from_name

    assert dims_from_name("Шкаф за телевизор Irim Dafni, 138x32x41 см") == \
        (1380.0, 320.0, 410.0)
