"""Какво се записва по реда след проверка на страницата."""
import pytest

from core.catalogue import Item
from tools.check_products import changes_for
from tools.verify import Check


def диван(**changes) -> Item:
    row = {
        "id": "sofa-falslev", "name": "Диван FALSLEV триместен сив",
        "category": "sofa", "model": "photo:sofa-falslev",
        "natural_mm": [1807.0, 818.0, 710.0], "fit": "uniform",
        "product": {"shop": "JYSK", "url": "https://jysk.bg/p/falslev",
                    "price": 999.0, "currency": "BGN", "match": "similar",
                    "checked_on": "2026-09-14"},
    }
    row.update(changes)
    return Item.model_validate(row)


ТОЧЕН = Check("exact", "продукт с обявени цена и размери",
               title="Диван FALSLEV триместен сив | JYSK", price=899.0,
               currency="BGN", size_mm=(2160.0, 840.0, 780.0),
               image="https://jysk.bg/img/falslev.jpg")


def test_точният_ред_получава_размерите_на_продукта():
    changes = changes_for(диван(), ТОЧЕН)
    assert changes["size_mm"] == [2160.0, 840.0, 780.0]
    assert changes["product"]["match"] == "exact"
    assert changes["product"]["price"] == 899.0


def test_опашката_на_заглавието_се_реже():
    assert changes_for(диван(), ТОЧЕН)["product"]["name"] == "Диван FALSLEV триместен сив"


def test_подобният_не_получава_размери():
    """Размерите не са потвърдени — предметът остава голям колкото модела."""
    подобен = Check("similar", "без обявени размери", title="Диван FALSLEV",
                    price=899.0, currency="BGN")
    changes = changes_for(диван(), подобен)
    assert "size_mm" not in changes
    assert changes["product"]["match"] == "similar"


def test_мъртвият_се_отбелязва_но_адресът_остава():
    """Магазините връщат продукти — адресът се пази за следваща проверка."""
    changes = changes_for(диван(), Check(None, "страницата я няма (404)"))
    assert changes["product"]["match"] == "dead"
    assert changes["product"]["url"] == "https://jysk.bg/p/falslev"


def test_мъртвият_не_си_губи_старата_цена():
    """Нищо ново не сме научили за цената — само че връзката не работи."""
    assert changes_for(диван(), Check(None, "няма я"))["product"]["price"] == 999.0


def test_датата_на_проверката_се_обновява():
    from datetime import date
    changes = changes_for(диван(), ТОЧЕН)
    assert changes["product"]["checked_on"] == date.today().isoformat()


def test_непрочетеният_ред_не_се_пипа():
    """eMAG отговаря с 511 на автоматично четене. Не сме видели
    страницата — значи не знаем нищо ново за продукта."""
    непрочетен = Check(None, "магазинът не дава да се прочете (511)", reachable=False)
    assert not непрочетен.reachable
    assert непрочетен.grade is None


@pytest.mark.parametrize("match,confirmed", [
    ("exact", True), ("similar", True), ("dead", False),
])
def test_потвърденият_ред_влиза_в_апартамента(match, confirmed):
    item = диван(product={"shop": "JYSK", "url": "https://jysk.bg/p/falslev",
                          "price": 999.0, "match": match})
    assert item.confirmed is confirmed


def test_ред_без_цена_не_е_потвърден():
    item = диван(product={"shop": "JYSK", "url": "https://jysk.bg/p/falslev",
                          "match": "exact"})
    assert not item.confirmed
