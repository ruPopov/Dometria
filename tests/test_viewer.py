"""Статични проверки на viewer-а.

Тук не се пуска браузър. Проверява се само това, което може да се види от
изходния текст — но пази от дефекти, които вече са се случвали.
"""

import re
from pathlib import Path

VIEWER = Path(__file__).parent.parent / "viewer" / "viewer.html"


def source() -> str:
    return VIEWER.read_text(encoding="utf-8")


def test_скриването_през_hidden_наистина_скрива():
    """Регресия: бутонът "Отвори в магазина" оставаше на екрана.

    Собствено правило за ``display`` бие вградената стойност на ``[hidden]``.
    Бутонът има ``display:block``, затова ``linkEl.hidden = true`` не го
    скриваше и предмет без магазин показваше връзката на предишния избран.
    """
    assert re.search(r"\[hidden\]\s*\{\s*display:\s*none\s*!important", source()), \
        "липсва общото правило [hidden]{display:none !important}"


def test_винаги_има_накъде_да_се_отиде():
    """Предмет без избран продукт не бива да е задънена улица.

    Бутонът към магазина се крие, когато продукт няма — но на негово
    място стоят предложени магазини за търсене, подбрани по вида на
    предмета. Адресът на бутона се задава при всеки избор, за да не
    остава този на предишния предмет.
    """
    text = source()
    assert "linkEl.href = product.url" in text
    assert "linkEl.hidden = !product" in text
    assert "showShops(entry)" in text
    assert "entry.search" in text


def test_предметите_се_намират_по_името_от_плана():
    """Списъкът и тримерният изглед се свързват през едно и също име.

    Преди мебелите идваха от GLB файла и three.js орязваше двоеточията в
    имената им. Сега имената се задават направо, но връзката между реда в
    каталога и предмета в сцената пак минава през тях.
    """
    text = source()
    assert "p.name === entry.node" in text
    assert "row.dataset.node = entry.node" in text


def test_няма_забравена_диагностика():
    text = source()
    assert "DBG" not in text
    assert "console.log(" not in text, "диагностиката трябва да е console.warn/info"
