"""Кухнята по стилове: всяка със своя серия, фронтовете в цвета от името."""
import json
from pathlib import Path

import pytest

from core.catalogue import load
from core.furnish import RoomFurnisher, furnish, kitchen_sills
from core.schema import Project
from tools.make_furniture import кухненска_серия, по_снимки

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


def _серия(низ):
    return dict(ч.split("=", 1) for ч in низ.split(";"))


def test_бяло_дъб_пучини_е_бял_корпус_с_дъбови_врати():
    каталог = load()
    total = каталог.get("kitchen_run-dolen-shkaf-total-60sm-b")
    серия = _серия(кухненска_серия(total))
    фронт = [float(v) for v in серия["front"].split(",")]
    корпус = [float(v) for v in серия["carcass"].split(",")]
    assert фронт[0] > фронт[2] + 0.2            # дъбът е топъл, не бял
    assert min(корпус) > 0.9                    # корпусът е бял
    parma = _серия(кухненска_серия(каталог.get("kitchen_run-parma-60-dve-vrati")))
    assert parma["style"] == "shaker" and parma["handle"] == "gold" and parma["doors"] == "2"


@pytest.fixture(scope="module")
def кухни():
    проект = kitchen_sills(Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8"))))
    каталог = load()
    return каталог, {стил: [p for p in furnish(проект, каталог, стил) if p.room_id == "R3"]
                     for стил in ("modern", "nordic", "classic")}


def test_всеки_стил_има_своя_серия_и_мивка(кухни):
    каталог, по_стил = кухни
    серии = {}
    for стил, мебели in по_стил.items():
        модули = [каталог.get(p.item_id) for p in мебели if каталог.get(p.item_id).category == "kitchen_run"]
        assert len(модули) >= 4, стил
        assert all(стил in м.styles for м in модули), стил
        assert sum(RoomFurnisher._роля(м) == "мивка" for м in модули) == 1, стил
        assert any(каталог.get(p.item_id).category == "kitchen_sink" for p in мебели), стил
        серии[стил] = {кухненска_серия(м).split(";")[0] for м in модули}
    # три различни кухни, не една и съща в три цвята на стените
    assert len({frozenset(с) for с in серии.values()}) == 3


def test_възстановените_по_снимки_не_се_преправят():
    каталог = load()
    assert по_снимки(каталог.get("shoe_rack-pei-ka-oldekrog-3-chekme"))
    assert по_снимки(каталог.get("kitchen_run-parma-45")) is None
