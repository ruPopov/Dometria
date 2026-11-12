"""Бюджетът (core/budget.py): обзавеждане в сумата и варианти за сравнение."""
from pathlib import Path

import pytest

from core.budget import НЕОБХОДИМО, вмести, варианти, опори, ранг, сметка, суми_за_сравнение
from core.catalogue import load
from core.furnish import furnish
from core.schema import Project

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def демо():
    project = Project.model_validate_json((ROOT / "samples" / "demo_apartment" / "plan.json").read_text())
    catalogue = load()
    return project, catalogue, furnish(project, catalogue, "modern", цени="евтино")


def test_сумите_за_сравнение_са_кръгли_и_по_ред():
    суми = суми_за_сравнение(5550.75, 8035.57)
    assert суми[0] >= 5550.75 and суми[-1] >= 8035.57 and all(с % 500 == 0 for с in суми)
    assert суми_за_сравнение(6000, 6100) == [6000, 6500]


def test_вмества_се_в_сумата_без_да_маха_необходимото(демо):
    project, catalogue, пълно = демо
    необходимо = [p for p in пълно if ранг(catalogue, p) == НЕОБХОДИМО]
    # сумата — по средата между необходимото и пълното; с твърдо „−1500“ тестът
    # зависеше от цените в каталога (с евтините мебели от JYSK излишното е под 1500 €)
    сума = (сметка(catalogue, необходимо) + сметка(catalogue, пълно)) / 2
    assert сметка(catalogue, пълно) > сума
    вместено = вмести(catalogue, пълно, сума)
    assert сметка(catalogue, вместено) <= сума
    assert all(p in вместено for p in необходимо)
    # нищо не виси без опората си
    опора = опори(catalogue, пълно)
    тук = set(map(id, вместено))
    for i, j in опора.items():
        if id(пълно[i]) in тук:
            assert id(пълно[j]) in тук, catalogue.get(пълно[i].item_id).category


def test_под_необходимото_остава_само_то(демо):
    project, catalogue, пълно = демо
    вместено = вмести(catalogue, пълно, 0)
    assert all(ранг(catalogue, p) == НЕОБХОДИМО for p in вместено)
    assert {catalogue.get(p.item_id).category for p in вместено} >= {"bed", "sofa", "toilet", "fridge"}


def test_вариантите(демо):
    project, catalogue, _ = демо
    избран, всички, граници = варианти(project, catalogue, "modern", 1000.0)
    assert not избран.побира and abs(избран.общо - граници["min_eur"]) < 0.01   # не стига — само необходимото
    assert избран in всички and граници["min_eur"] < граници["max_eur"]
    суми = [в.сума for в in всички]
    assert суми == sorted(суми)
    # еднакви мебели — един вариант
    assert len({frozenset(id(p) for p in в.placements) for в in всички}) == len(всички)
