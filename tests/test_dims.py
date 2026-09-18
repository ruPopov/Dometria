"""Размерите, които магазинът пише в името на продукта."""
import pytest

from core.dims import dims_from_name


@pytest.mark.parametrize("name,expected", [
    ("Килим MOGOP 140x200 см натурал", (1400.0, 2000.0)),
    ("Декоративна картина 60x90 см", (600.0, 900.0)),
    ("ХОЛНА МАСА РАВЕН 80/80/42 СМ", (800.0, 800.0, 420.0)),
    ("ТВ шкаф 120х40х50 см", (1200.0, 400.0, 500.0)),      # кирилско х
    ("Барбарон SNEKKERSTEN 60x90x60 сив", (600.0, 900.0, 600.0)),
    ("Плот 60*90 см", (600.0, 900.0)),
])
def test_разчитат_се_обичайните_записи(name, expected):
    assert dims_from_name(name) == expected


def test_предните_букви_не_пречат():
    """Магазините пишат Ø за диаметър и В за височина."""
    assert dims_from_name("Ваза TOMMY Ø26xВ44 см сиво/кафяво") == (260.0, 440.0)


@pytest.mark.parametrize("name,expected", [
    ("Легло 160x200 см", (1600.0, 2000.0)),
    ("Легло 1600x2000 мм", (1600.0, 2000.0)),
    ("Плот 1,2x0,6 м", (1200.0, 600.0)),
])
def test_мерната_единица_се_чете_от_името(name, expected):
    assert dims_from_name(name) == expected


@pytest.mark.parametrize("name", [
    "Телевизор TCL 55C6KS 4K Ultra HD",     # 55 инча не е размер на кутия
    "Регулируемо кресло BREDBJERG бежов текстил",
    "",
    "Шкаф с 3 чекмеджета",
])
def test_без_размери_връща_нищо(name):
    assert dims_from_name(name) is None


def test_нулите_не_минават():
    assert dims_from_name("Рафт 0x50 см") is None
