"""Мощност, светлинен поток и ефективност (core/lighting.py, 08.11.2026).

Ватовете са консумацията, лумените — светлината, луксовете — осветеността;
луксовете се смятат от лумените и не бива да зависят от ватовете. Мощността е
само от спецификации; където я няма, е неизвестна, не нула."""
import json
import re
from pathlib import Path

import pytest

from core import lighting
from core.catalogue import load
from core.furnish import furnish
from core.lighting import (Източник, данни, доклад, крушка_за, мощност_на, мощност_на_стаята, обобщение,
                           осветеност, тела)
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
def стаи(project, catalogue):
    """Докладът за всеки стил и таван — като речниците, които отиват в огледа."""
    out = {}
    for стил in СТИЛОВЕ:
        подредба = furnish(project, catalogue, стил)
        for таван in ("plain", "cove", "lines"):
            out[(стил, таван)] = [с.като_речник() for с in доклад(project, catalogue, подредба, таван=таван)]
    return out


def лампа(**kw):
    """Истинска лампа от каталога, със сменени само данните за светлината."""
    основа = next(i for i in load().items if i.category == kw.get("category", "ceiling_lamp"))
    return основа.model_copy(update={"name": "Лампа за проба", "lumens": None, "watts": None, "kelvin": None,
                                     "socket": None, "role": None, **kw})


# ------------------------------------------------------------------ откъде е мощността

def test_крушките_имат_истинската_си_мощност():
    """Всяка крушка в data/lighting.json има ватове — същите като в името на продукта."""
    настройки = данни()
    for група in ("bulbs", "bulbs_decorative"):
        for цокъл, к in настройки[група].items():
            if not isinstance(к, dict):
                continue
            assert к.get("watts", 0) > 0, (група, цокъл)
            if к.get("typical"):
                assert "типична" in к["name"] and "note" in к, цокъл       # без продукт — казано е
            else:
                assert re.search(rf"\b{str(к['watts']).rstrip('0').rstrip('.').replace('.', ',')}\s*W", к["name"]), (група, цокъл, к["name"])
                assert к.get("url"), (група, цокъл)


def test_обявената_мощност_е_от_магазина():
    w, откъде = мощност_на(лампа(lumens=4800, watts=40, kelvin=3000), данни())
    assert (w, откъде) == (40, "обявена от магазина")


def test_лампа_с_цокъл_се_брои_с_крушките_не_с_максимума():
    """„1xG9 10W“ е най-голямата позволена крушка — консумацията е на крушката, която слагаме."""
    настройки = данни()
    w, откъде = мощност_на(лампа(name="Аплик Layla 1xG9 10W", category="sconce", socket="G9", watts=10), настройки)
    assert w == настройки["bulbs"]["G9"]["watts"] and "типична" in откъде
    # полилей с шест крушки — шест меки крушки
    item = лампа(name="Пендел Thetis 6хЕ27", socket="E27")
    крушка, брой, цокъл = крушка_за(item, настройки)
    assert брой == 6 and крушка is настройки["bulbs_decorative"]["E27"]
    assert мощност_на(item, настройки)[0] == pytest.approx(6 * крушка["watts"])
    assert lighting.поток_на(item, настройки)[0] == pytest.approx(6 * крушка["lumens"])


def test_липсваща_мощност_не_е_нула():
    w, откъде = мощност_на(лампа(lumens=900), данни())
    assert w is None and откъде == "не е обявена"
    assert мощност_на(лампа(category="sconce"), {**данни(), "default_socket": {}})[0] is None


def test_поток_от_ватовете_е_отбелязан_като_оценка():
    item = лампа(category="sconce", watts=9, kelvin=3000)
    поток, откъде, _ = lighting.поток_на(item, данни())
    assert поток == 9 * данни()["integrated_lm_per_w"] and откъде.startswith("оценка")
    [ред] = тела([Източник(0, 0, 2000, поток, "всички", откъде, item.name, 3000, 9.0, "обявена от магазина",
                           оценен=True, тяло=item.name)])
    assert ред["lumens_estimated"] and ред["lumens_kind"] == "estimate" and ред["power_kind"] == "shop"


# ------------------------------------------------------------------ сметките

def _и(поток, мощност, име="Тяло", **kw):
    return Източник(0, 0, 2000, поток, "всички", "обявен от магазина", име, 3000, мощност,
                    "обявена от магазина" if мощност is not None else "не е обявена", тяло=име, **kw)


def test_разбивката_брои_еднаквите_тела():
    редове = тела([_и(1400, 20, "Спот"), _и(1400, 20, "Спот"), _и(1400, 20, "Спот"), _и(4800, 40, "Пендел")])
    спот = next(р for р in редове if р["name"] == "Спот")
    assert (спот["qty"], спот["unit"], спот["power_w"], спот["power_total_w"], спот["lumens"], спот["lumens_total"]) == \
        (3, "pcs", 20, 60, 1400, 4200)
    assert спот["efficacy_lm_w"] == 70 and спот["kelvin"] == 3000
    assert редове[0]["name"] == "Пендел"                          # по-силното — първо


def test_сумата_е_само_от_известната_мощност():
    стая = мощност_на_стаята([_и(1000, 10, "А"), _и(900, None, "Б")])
    assert стая["power_w"] == 10 and стая["power_unknown"] == 1
    assert стая["efficacy_lm_w"] == 100                             # 1000 lm / 10 W — без неизвестното
    без = next(р for р in стая["fixtures"] if р["name"] == "Б")
    assert без["power_w"] is None and без["power_total_w"] is None and без["power_kind"] == "missing"
    assert мощност_на_стаята([_и(500, None)])["efficacy_lm_w"] is None


def test_лентата_е_в_метри(project):
    from core.lighting import лента_в_ниша
    from core.geometry import detect_rooms

    лента = данни()["cove_strip"]
    for room in detect_rooms(project):
        и = лента_в_ниша(project, room, данни(), "cove")
        if not и:
            continue
        [ред] = тела([и])
        assert ред["unit"] == "m" and ред["qty"] == pytest.approx(и.метри, abs=0.01)
        assert ред["power_total_w"] == pytest.approx(лента["watts_per_m"] * и.метри, abs=0.1)
        assert ред["power_w"] == pytest.approx(лента["watts_per_m"]) and ред["lumens"] == лента["lumens_per_m"]
        assert ред["power_kind"] == ред["lumens_kind"] == "strip"
        return
    pytest.skip("няма ниша в примера")


def test_луксовете_не_зависят_от_ватовете(project):
    """Осветеността е от лумените: друга мощност при същия поток — същите луксове."""
    from core.geometry import detect_rooms

    room = max(detect_rooms(project), key=lambda r: r.polygon.area)
    c = room.polygon.centroid
    a = [Източник(c.x, c.y, 2400, 2000, "всички", мощност=20.0)]
    b = [Източник(c.x, c.y, 2400, 2000, "всички", мощност=200.0)]
    import numpy as np

    assert np.allclose(np.nan_to_num(осветеност(room, a)[0]), np.nan_to_num(осветеност(room, b)[0]))


@pytest.mark.parametrize("ключ", [(с, т) for с in СТИЛОВЕ for т in ("plain", "cove", "lines")])
def test_всяка_стая_сбира_телата_си(стаи, ключ):
    for стая in стаи[ключ]:
        редове = стая["fixtures"]
        assert sum(р["lumens_total"] for р in редове) == pytest.approx(стая["lumens_total"], abs=len(редове))
        known = [р for р in редове if р["power_total_w"] is not None]
        assert sum(р["power_total_w"] for р in known) == pytest.approx(стая["power_w"], abs=0.1 * max(1, len(known)))
        assert стая["fixture_count"] == sum(р["qty"] for р in редове if р["unit"] == "pcs")
        for р in редове:
            assert р["power_kind"] in {"shop", "bulb", "strip", "missing"}
            assert р["lumens_kind"] in {"shop", "bulb", "strip", "estimate", "missing"}
            if р["power_total_w"]:
                assert р["efficacy_lm_w"] == pytest.approx(р["lumens_total"] / р["power_total_w"], rel=0.02)   # от закръглените
                assert 5 < р["efficacy_lm_w"] < 250, р                # LED: десетки до ~200 lm/W
            if р["unit"] == "pcs":
                assert isinstance(р["qty"], int) and р["qty"] >= 1


def test_мощност_има_за_всяко_тяло_в_примера(стаи):
    """Всички тела в каталога имат спецификация — нищо не остава неизвестно."""
    assert all(стая["power_unknown"] == 0 for стаи_ in стаи.values() for стая in стаи_)


def test_обобщението_на_апартамента(стаи):
    редове = стаи[("modern", "cove")]
    о = обобщение(редове, 4, 0.155)
    assert о["power_w"] == pytest.approx(sum(с["power_w"] for с in редове), abs=0.1)
    assert о["lumens"] == sum(с["lumens_total"] for с in редове)
    assert о["fixtures"] == sum(с["fixture_count"] for с in редове)
    assert о["kwh_day"] == pytest.approx(о["power_w"] * 4 / 1000, abs=0.001)
    assert о["eur_year"] == pytest.approx(о["kwh_day"] * 365 * 0.155, abs=0.05)


def test_сметката_за_тока_е_в_правилните_единици():
    о = обобщение([{"power_w": 100, "lumens_total": 8000, "fixture_count": 5, "strip_m": 2.5}], 5, 0.2)
    assert (о["kwh_day"], о["kwh_month"], о["kwh_year"]) == (0.5, 15.0, 182.5)      # 100 W × 5 h = 0,5 kWh
    assert (о["eur_month"], о["eur_year"]) == (3.0, 36.5)
    assert (о["fixtures"], о["strip_m"], о["lumens"]) == (5, 2.5, 8000)
    assert обобщение([], 4, 0.155)["power_w"] == 0
    for лошо in ((-1, 0.1), (25, 0.1), (4, -0.1)):
        with pytest.raises(ValueError):
            обобщение([], *лошо)


def test_началните_цена_и_часове_са_описани():
    е = данни()["electricity"]
    assert 0.05 < е["eur_per_kwh"] < 1 and "КЕВР" in е["eur_per_kwh_source"]
    assert 0 < е["hours_per_day"] <= 24 and е["hours_per_day_note"]


def test_огледът_показва_разбивката_и_сметката():
    огледа = (Path(__file__).parent.parent / "viewer" / "viewer.html").read_text(encoding="utf-8")
    assert 'id="lightSum"' in огледа and "function fixtureList(room)" in огледа
    assert "power * h / 1000" in огледа                        # kWh = W × h ÷ 1000
    assert "prefs.set(ESTIMATE_KEY" in огледа and "dometria-light-estimate" in огледа
    # редът на стаята вече не е бутон с таблица вътре
    assert "const row = document.createElement('button')" not in огледа.split("function showLux(){")[1].split("function resize")[0]
