"""Лампите: всяка на своето място, окачени на правилната височина."""
import json
from pathlib import Path

import pytest

from core.catalogue import load
from core.furnish import ВИСЯЩА_НАД_ГЛАВАТА_MM, furnish, kitchen_sills
from core.lighting import брой_крушки, данни, поток_на
from core.schema import Project

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


def test_крушките_се_броят_от_името():
    assert брой_крушки("Пендел Aca Lighting Thetis 6хЕ27, месинг") == 6      # кирилица
    assert брой_крушки("Полилей 5xE14") == 5
    assert брой_крушки("Аплик 1хGU10") == 1
    assert брой_крушки("LED пендел Eglo Isidro") == 1


def test_полилеят_свети_с_всичките_си_крушки():
    каталог, настройки = load(), данни()
    полилей = каталог.get("ceiling_lamp-aca-thetis")
    поток, откъде, _ = поток_на(полилей, настройки)
    assert поток == pytest.approx(6 * настройки["bulbs_decorative"]["E27"]["lumens"])
    assert откъде.startswith("6 ×")
    спот = каталог.get("sconce-globo-robby")
    assert поток_на(спот, настройки)[0] == настройки["bulbs"]["GU10"]["lumens"]


@pytest.fixture(scope="module")
def по_стил():
    проект = kitchen_sills(Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8"))))
    каталог = load()
    return проект, каталог, {стил: furnish(проект, каталог, стил) for стил in ("modern", "nordic", "classic")}


def test_всяка_лампа_на_своето_място(по_стил):
    проект, каталог, стилове = по_стил
    for стил, мебели in стилове.items():
        роли = {}
        for p in мебели:
            i = каталог.get(p.item_id)
            if i.category in ("ceiling_lamp", "sconce") and i.role:
                роли.setdefault(p.room_id, set()).add(i.role)
        assert {"statement", "dining"} <= роли["R2"], стил        # дневната с трапезарията
        assert {"flush", "bedside"} <= роли["R1"], стил           # спалнята


def test_над_масата_ниско_над_главата_високо(по_стил):
    проект, каталог, стилове = по_стил
    for мебели in стилове.values():
        for p in мебели:
            i = каталог.get(p.item_id)
            if i.category != "ceiling_lamp" or i.role not in ("dining", "statement"):
                continue
            if i.role == "statement":
                assert p.elevation_mm >= ВИСЯЩА_НАД_ГЛАВАТА_MM - 1     # под нея се минава
            else:
                assert 1400 <= p.elevation_mm <= 1800                   # 70–80 см над масата


def test_линейната_следва_масата_малките_са_по_две(по_стил):
    проект, каталог, стилове = по_стил
    маса = next(p for p in стилове["modern"] if p.room_id == "R2"
                and каталог.get(p.item_id).category == "dining_table")
    линейна = next(p for p in стилове["modern"] if p.item_id == "ceiling_lamp-eglo-isidro" and p.room_id == "R2")
    основа = каталог.get(маса.item_id)
    дълга = маса.rotation_deg + (90 if основа.depth_mm > основа.width_mm else 0)
    assert (линейна.rotation_deg - дълга) % 180 == pytest.approx(0, abs=1)
    цилиндри = [p for p in стилове["nordic"] if p.item_id == "ceiling_lamp-searchlight-meadow" and p.room_id == "R2"]
    assert len(цилиндри) == 2
