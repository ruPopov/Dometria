"""Тестове за безопасния запис в каталога."""

import json

import pytest

from core.catalogue import patch_item


@pytest.fixture
def catalogue_file(tmp_path):
    path = tmp_path / "catalogue.json"
    path.write_text(json.dumps({"items": [
        {"id": "a", "name": "първи", "note": "без продукт"},
        {"id": "b", "name": "втори"},
    ]}, ensure_ascii=False), encoding="utf-8")
    return path


def test_променя_само_своя_ред(catalogue_file):
    patch_item("a", {"name": "преименуван"}, path=catalogue_file)
    data = json.loads(catalogue_file.read_text(encoding="utf-8"))
    assert data["items"][0]["name"] == "преименуван"
    assert data["items"][1]["name"] == "втори", "чуждият ред не бива да се пипа"


def test_чуждите_промени_оцеляват(catalogue_file):
    """Регресия: двата инструмента пишеха целия файл от свой стар препис и
    вторият заличаваше работата на първия — така изчезнаха вече направените
    модели от снимки."""
    # първият инструмент записва своето
    patch_item("a", {"model": "generated:a"}, path=catalogue_file)
    # вторият е започнал преди това и не знае за модела, но пише само своето
    patch_item("a", {"product": {"shop": "JYSK"}}, path=catalogue_file)

    item = json.loads(catalogue_file.read_text(encoding="utf-8"))["items"][0]
    assert item["model"] == "generated:a", "моделът е изтрит от втория запис"
    assert item["product"]["shop"] == "JYSK"


def test_маха_посочените_полета(catalogue_file):
    patch_item("a", {"name": "x"}, remove=("note",), path=catalogue_file)
    assert "note" not in json.loads(catalogue_file.read_text(encoding="utf-8"))["items"][0]


def test_непознат_ред_дава_ясна_грешка(catalogue_file):
    with pytest.raises(KeyError, match="няма ред"):
        patch_item("няма-такъв", {"name": "x"}, path=catalogue_file)


def test_името_е_без_опашката_на_магазина():
    """Home Max слага в заглавието артикулен номер и реклама."""
    from tools.add_product import чисто_име

    assert чисто_име("Моноблок VERSO 07240317 на топ цена — Home Max") == "Моноблок VERSO"
    assert чисто_име("Горен шкаф TOTAL 40см бяло/дъб пучини") == "Горен шкаф TOTAL 40см бяло/дъб пучини"


def test_в_каталога_няма_рекламни_опашки():
    from core.catalogue import load

    for item in load().items:
        assert "на топ цена" not in item.name, item.id

