"""Осветлението, таванът и кухнята — сметнати, а не на око.

Тестовете пазят онова, което беше грешно в демо апартамента: антрето със
343 lx при норма 100–200, банята, която от две луни скачаше направо на
шест, горният шкаф, поставен на пода в реда с долните, и кухня от четири
шкафа за мивка.
"""
import json
from pathlib import Path

import numpy as np
import pytest

from core.catalogue import load
from core.ceiling import ниши, сметка, за_огледа
from core.furnish import furnish, RoomFurnisher
from core.lighting import Източник, Стая, _пряка, доклад, под_шкафовете
from core.schema import Project

ДЕМО = Path(__file__).parent.parent / "samples" / "demo" / "plan.json"
СТИЛОВЕ = ["modern", "nordic", "classic"]


@pytest.fixture(scope="module")
def project():
    return Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def catalogue():
    return load()


@pytest.fixture(scope="module")
def подредби(project, catalogue):
    return {стил: furnish(project, catalogue, стил) for стил in СТИЛОВЕ}


# --- сметката ---------------------------------------------------------------

def test_обратният_квадрат():
    """Два пъти по-далече — четири пъти по-тъмно, точно под тялото."""
    X, Y = np.array([[0.0]]), np.array([[0.0]])
    близо = _пряка([Източник(0, 0, 1750, 1000, "всички")], X, Y, 750)[0, 0]
    далече = _пряка([Източник(0, 0, 2750, 1000, "всички")], X, Y, 750)[0, 0]
    assert близо / далече == pytest.approx(4.0, rel=1e-6)


def test_кутия_по_пътя_засенчва():
    """Горният шкаф пречи на луната в тавана, но не и на лентата под него."""
    from shapely.geometry import box

    X, Y = np.array([[0.0]]), np.array([[0.0]])
    шкаф = [(box(-300, -300, 300, 300), 1420.0, 2140.0)]
    луна = [Източник(0, 0, 2680, 850, "надолу")]
    лента = [Източник(0, 0, 1420, 144, "надолу")]
    assert _пряка(луна, X, Y, 820, шкаф)[0, 0] == 0.0
    assert _пряка(лента, X, Y, 820, шкаф)[0, 0] > 0.0


def test_присъдата_следва_нормата():
    норма = {"min": 100, "max": 200, "u0": 0.4}
    def стая(лукс, u0=0.9):
        return Стая("x", "hall", 5, лукс, лукс * u0, u0, норма)
    assert стая(80).присъда == "тъмно"
    assert стая(150).присъда == "добре"
    assert стая(250).присъда == "ярко"
    assert стая(350).присъда == "прекалено"
    assert стая(150, u0=0.2).присъда == "петна"


# --- демо апартаментът -------------------------------------------------------

@pytest.mark.parametrize("style", СТИЛОВЕ)
@pytest.mark.parametrize("таван", ["plain", "cove"])
def test_всяка_стая_е_в_нормата(project, catalogue, подредби, style, таван):
    for стая in доклад(project, catalogue, подредби[style], таван=таван):
        assert стая.присъда == "добре", (
            f"{стая.име}: {стая.мерено:.0f} lx при норма "
            f"{стая.норма['min']}–{стая.норма['max']}")


@pytest.mark.parametrize("style", СТИЛОВЕ)
def test_банята_не_скача_на_шест_луни(project, catalogue, подредби, style):
    """2,8 × 1,8 м баня: две луни не стигат, но три стигат — не шест.

    Броят в по-голямата стая държи равномерността (разстояние до 0,75 от
    тавана), затова тук се пази само случаят, в който сгъстяването на
    твърди стъпки прескачаше."""
    луни = [p for p in подредби[style]
            if p.room_id == "R4" and catalogue.get(p.item_id).category == "downlight"]
    assert 2 <= len(луни) <= 4


@pytest.mark.parametrize("style", СТИЛОВЕ)
def test_кухнята_се_мери_по_плота(project, catalogue, подредби, style):
    кухня = next(с for с in доклад(project, catalogue, подредби[style]) if с.вид == "kitchen")
    assert кухня.плот is not None
    assert кухня.плот >= кухня.норма["min"]
    assert any(и.име.startswith("LED лента под") for и in кухня.източници)


# --- кухнята ----------------------------------------------------------------

@pytest.mark.parametrize("style", СТИЛОВЕ)
def test_кухнята_е_комплект(catalogue, подредби, style):
    долни = [catalogue.get(p.item_id) for p in подредби[style]
             if catalogue.get(p.item_id).category == "kitchen_run"]
    # малка кухня: по-добре хладилникът в реда, отколкото още един шкаф
    assert len(долни) >= 3
    уреди = {catalogue.get(p.item_id).category for p in подредби[style]}
    assert {"fridge", "hood"} <= уреди
    # котлоните — печка или вграден плот над фурна
    assert "stove" in уреди or {"hob", "oven"} <= уреди
    # шкафът за мивка — по името или по ролята (Parma: „с две врати“)
    мивки = [i for i in долни if RoomFurnisher._роля(i) == "мивка"]
    assert len(мивки) == 1, "една мивка, не четири"
    assert any("чекмедж" in i.name.lower() for i in долни)


@pytest.mark.parametrize("style", СТИЛОВЕ)
def test_горните_шкафове_висят_над_плота(catalogue, подредби, style):
    горни = [p for p in подредби[style]
             if catalogue.get(p.item_id).category == "kitchen_upper"]
    долни = [p for p in подредби[style]
             if catalogue.get(p.item_id).category == "kitchen_run"]
    assert горни, "кухня без горни шкафове"
    for p in горни:
        assert p.elevation_mm == pytest.approx(1420.0)
        assert any(p.footprint.intersects(d.footprint) for d in долни)


def test_горният_шкаф_не_е_долен(catalogue):
    """„Горен шкаф" в името значи окачен — никога в реда на пода."""
    for item in catalogue.items:
        if "горен шкаф" in item.name.lower():
            assert item.category == "kitchen_upper", item.id


def test_лентата_под_шкафовете_има_цена(catalogue, подредби):
    сметката = под_шкафовете(catalogue, подредби["modern"])
    assert сметката["strip_m"] > 0
    assert сметката["total_eur"] > 0
    assert all(ред["url"] for ред in сметката["lines"])


# --- таванът ----------------------------------------------------------------

def test_нишата_е_в_дневната_и_антрето(project):
    от_стаите = ниши(project, "cove")
    assert set(от_стаите) == {"R1", "R3"}
    for ниша in от_стаите.values():
        assert ниша.лента_m > 2.0
        assert ниша.борд.area > 0


def test_гладкият_таван_не_струва_нищо(project):
    assert сметка(project, "plain")["total_eur"] == 0.0
    окачен = сметка(project, "cove")
    assert окачен["total_eur"] > 0
    assert окачен["band_m2"] > 0
    assert {ред["name"] for ред in окачен["lines"]} >= {
        "LED лента Optonica 2835 60 SMD/м 2900K IP54 5 м"}


def test_лентата_добавя_светлина(project, catalogue, подредби):
    гладък = {с.име: с.средна for с in доклад(project, catalogue, подредби["modern"])}
    окачен = {с.име: с.средна for с in доклад(project, catalogue, подредби["modern"], таван="cove")}
    assert окачен["Дневна"] > гладък["Дневна"]
    assert окачен["Кухня"] == pytest.approx(гладък["Кухня"])


def test_вариантите_стигат_до_огледа(project):
    варианти = {в["id"]: в for в in за_огледа(project)}
    assert set(варианти) == {"plain", "cove", "floating", "floating_wood", "lines"}
    assert варианти["cove"]["rooms"] == ["R1", "R3"]
    # островите стигат до огледа с контура си — там луните се свалят
    for вид in ("floating", "floating_wood"):
        assert варианти[вид]["islands"] and варианти[вид]["drop_m"] > 0
        assert варианти[вид]["total_eur"] > 0
    assert варианти["floating_wood"]["total_eur"] > варианти["floating"]["total_eur"]   # и ламелите
    assert варианти["lines"]["rooms"]


# --- вътрешна последователност на модела --------------------------------------

def test_двойно_повече_лумена_двойно_повече_лукса(project):
    """Моделът е линеен по потока — иначе някъде има скрита константа."""
    from core.geometry import detect_rooms
    from core.lighting import осветеност

    стая = detect_rooms(project)[0]
    един = [Източник(2500, 2000, 2680, 850, "надолу")]
    два = [Източник(2500, 2000, 2680, 1700, "надолу")]
    E1, *_ = осветеност(стая, един, project.ceiling_mm)
    E2, *_ = осветеност(стая, два, project.ceiling_mm)
    assert np.nanmax(np.abs(E2 - 2 * E1)) < 1e-6


def test_лентата_в_нишата_стига_само_отразена(project):
    """Лентата свети нагоре: добавя едно и също число навсякъде по пода."""
    from core.geometry import detect_rooms
    from core.lighting import осветеност

    стая = detect_rooms(project)[0]
    луна = [Източник(2500, 2000, 2680, 850, "надолу")]
    с_лента = луна + [Източник(2500, 2000, 2580, 3000, "нагоре")]
    E1, *_ = осветеност(стая, луна, project.ceiling_mm)
    E2, *_ = осветеност(стая, с_лента, project.ceiling_mm)
    разлика = (E2 - E1)[~np.isnan(E1)]
    assert np.ptp(разлика) < 1e-6 and разлика.min() > 0


def test_потокът_на_лентата_е_по_метрите(project):
    from core.lighting import данни, лента_в_ниша
    from core.geometry import detect_rooms

    настройки = данни()
    дневна = next(r for r in detect_rooms(project) if r.room_id == "R1")
    лента = лента_в_ниша(project, дневна, настройки)
    метри = ниши(project, "cove")["R1"].лента_m
    assert лента.поток == pytest.approx(настройки["cove_strip"]["lumens_per_m"] * метри)


@pytest.mark.parametrize("style", СТИЛОВЕ)
def test_лентата_е_под_предния_ръб(project, catalogue, подредби, style):
    """Под горния шкаф лентата е отпред — към стаята, не към стената.

    Посоката беше обърната: лентата се смяташе до задния ръб. Стената,
    на която виси шкафът, се намира по геометрията — страната на стаята,
    успоредна на шкафа и най-близо до него; така проверката не зависи от
    това на коя стена е кухнята."""
    import math

    from shapely.geometry import LineString, Point

    from core.geometry import detect_rooms
    from core.lighting import _предният_ръб

    стаи = {r.room_id: r for r in detect_rooms(project)}
    проверени = 0
    for p in подредби[style]:
        item = catalogue.get(p.item_id)
        if item.category != "kitchen_upper":
            continue
        x, y = _предният_ръб(p, item)
        c = p.footprint.centroid
        ос = math.radians(p.rotation_deg)
        по_шкафа = (math.cos(ос), math.sin(ос))           # по широчината му
        контур = list(стаи[p.room_id].polygon.exterior.coords)
        успоредни = []
        for a, b in zip(контур, контур[1:]):
            дължина = math.dist(a, b)
            if дължина < 1.0:
                continue
            посока = ((b[0] - a[0]) / дължина, (b[1] - a[1]) / дължина)
            if abs(посока[0] * по_шкафа[0] + посока[1] * по_шкафа[1]) > 0.99:
                успоредни.append(LineString([a, b]))
        стена = min(успоредни, key=lambda л: л.distance(c))
        assert стена.distance(Point(x, y)) > стена.distance(c) + 50.0, "лентата е към стената"
        проверени += 1
    assert проверени, "в демото има горни шкафове"
