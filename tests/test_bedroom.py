"""Спалнята — на малък тестов апартамент, не на демото.

Демо апартаментът няма спалня, затова правилата за нея не се проверяваха
от нищо. `tests/fixtures/spalnya.json` е спалня 3,8 × 3,4 м с прозорец и
врата, и антре. Тук се пази онова, което беше грешно: нощните шкафчета
стояха до средата на леглото, на 1,1 м от таблата.
"""
import json
import math
from pathlib import Path

import pytest

from core.catalogue import load
from core.furnish import furnish
from core.layout_check import check
from core.lighting import доклад
from core.schema import Project

ПЛАН = Path(__file__).parent / "fixtures" / "spalnya.json"
СТИЛОВЕ = ["modern", "nordic", "classic"]


@pytest.fixture(scope="module")
def project():
    return Project.model_validate(json.loads(ПЛАН.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def catalogue():
    return load()


@pytest.fixture(scope="module")
def подредби(project, catalogue):
    return {стил: furnish(project, catalogue, стил) for стил in СТИЛОВЕ}


def _от_вид(catalogue, placements, вид):
    return [p for p in placements if catalogue.get(p.item_id).category == вид]


def _назад(p) -> tuple[float, float]:
    """Посоката към гърба на предмета: лицето гледа по +y при 0°."""
    ъгъл = math.radians(p.rotation_deg)
    return (math.sin(ъгъл), -math.cos(ъгъл))


@pytest.mark.parametrize("style", СТИЛОВЕ)
def test_спалнята_е_без_грешки(project, catalogue, подредби, style):
    проблеми = check(project, catalogue, подредби[style])
    assert not проблеми, "\n".join(map(str, проблеми))


@pytest.mark.parametrize("style", СТИЛОВЕ)
def test_има_каквото_трябва(catalogue, подредби, style):
    for вид, брой in (("bed", 1), ("nightstand", 2), ("wardrobe", 1), ("ceiling_lamp", 1)):
        assert len(_от_вид(catalogue, подредби[style], вид)) == брой, вид
    # завесата на единствения прозорец — две крила, дръпнати встрани, или
    # едно, ако от другата страна няма място
    assert len(_от_вид(catalogue, подредби[style], "curtain")) in (1, 2)


@pytest.mark.parametrize("style", СТИЛОВЕ)
def test_нощните_шкафчета_са_до_таблата(catalogue, подредби, style):
    """Гърбът на шкафчето е на линията на таблата, не на средата на леглото."""
    легло = _от_вид(catalogue, подредби[style], "bed")[0]
    дълбочина = catalogue.get(легло.item_id).depth_mm
    bx, by = _назад(легло)
    табла = (легло.centre_mm[0] + bx * дълбочина / 2, легло.centre_mm[1] + by * дълбочина / 2)
    for шкафче in _от_вид(catalogue, подредби[style], "nightstand"):
        д = catalogue.get(шкафче.item_id).depth_mm
        гръб = (шкафче.centre_mm[0] + bx * д / 2, шкафче.centre_mm[1] + by * д / 2)
        # разстоянието до линията на таблата, по посоката на леглото
        отклонение = abs((гръб[0] - табла[0]) * bx + (гръб[1] - табла[1]) * by)
        assert отклонение < 30.0, f"{отклонение:.0f} мм от таблата"
        assert шкафче.rotation_deg == легло.rotation_deg


@pytest.mark.parametrize("style", СТИЛОВЕ)
def test_до_леглото_се_минава(catalogue, подредби, style):
    """От двете страни и в краката на леглото остават 60 см свободни,
    пред гардероба — 70 см за вратите (`core.furnish.ПРОСТОР`)."""
    from core.furnish import простор

    for опора in ("bed", "wardrobe"):
        for p in _от_вид(catalogue, подредби[style], опора):
            зона = простор(catalogue.get(p.item_id), p.centre_mm, p.rotation_deg)
            for q in подредби[style]:
                вид = catalogue.get(q.item_id).category
                if q is p or q.elevation_mm > 0 or вид in {"nightstand", "rug", "curtain"}:
                    continue
                assert зона.intersection(q.footprint).area < 100.0, f"{вид} в простора на {опора}"


@pytest.mark.parametrize("style", СТИЛОВЕ)
@pytest.mark.parametrize("таван", ["plain", "cove"])
def test_спалнята_е_в_нормата(project, catalogue, подредби, style, таван):
    """Нормата за спалня е 100–150 lx. Правилото „луна на всеки 2 м"
    слагаше четири луни над полилея и аплиците и спалнята излизаше 201 lx;
    сега броят се решава по сметнатата равномерност."""
    спалня = next(с for с in доклад(project, catalogue, подредби[style], таван=таван)
                  if с.вид == "bedroom")
    # Лентата в нишата е отделна, декоративна верига; сметката пали всичко
    # наведнъж и тогава спалнята може да е над 150 — „ярко", не повече.
    допустими = {"добре"} if таван == "plain" else {"добре", "ярко"}
    assert спалня.присъда in допустими, f"{спалня.средна:.0f} lx, U₀ {спалня.равномерност:.2f}"
