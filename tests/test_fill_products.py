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
