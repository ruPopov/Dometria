"""Тестове за търсенето по магазини."""

import urllib.parse

import pytest

from core.catalogue import load as load_catalogue
from core.shops import load as load_shops


@pytest.fixture(scope="module")
def shops():
    return load_shops()


def test_всяка_категория_в_каталога_има_къде_да_се_търси(shops):
    """Иначе за част от предметите пак няма накъде да се отиде."""
    categories = {item.category for item in load_catalogue().items}
    missing = categories - set(shops.terms)
    assert not missing, f"без дума за търсене: {sorted(missing)}"


def test_всяка_категория_попада_поне_в_един_магазин(shops):
    for category in shops.terms:
        assert shops.for_category(category), f"{category} не се предлага никъде"


def test_кирилицата_се_кодира(shops):
    """Некодирана кирилица връща 400 от сървърите на магазините."""
    for link in shops.for_category("sofa"):
        assert " " not in link["url"]
        assert all(ord(ch) < 128 for ch in link["url"]), link["url"]
        assert link["url"].startswith("https://")


def test_думата_за_търсене_се_възстановява(shops):
    link = shops.for_category("fridge")[0]
    assert urllib.parse.unquote(link["url"]).endswith(link["query"])


def test_видът_стока_отива_в_правилния_магазин(shops):
    def names(category):
        return {link["shop"] for link in shops.for_category(category)}

    assert "Технополис" in names("fridge")
    assert "Технополис" not in names("sofa"), "мебелите не се търсят в магазин за техника"
    assert names("toilet") & {"Praktiker", "Home Max"}
    assert "Мебели Виденов" in names("wardrobe")


def test_непозната_категория_не_гърми(shops):
    assert shops.for_category("космически_кораб") == []
