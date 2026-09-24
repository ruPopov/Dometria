"""Разполагане с ИИ: предложението се проверява, преди да влезе."""
import json
from pathlib import Path

import pytest

from core.catalogue import load as load_catalogue
from core.geometry import detect_rooms
from core.layout_ai import (AiRoomLayout, LayoutReport, allowance, items_for,
                            plan_layout, room_brief)
from core.schema import Project

PLAN = Path(__file__).parent.parent / "samples" / "demo" / "plan.json"
STYLE = "modern"


@pytest.fixture(scope="module")
def project():
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def catalogue():
    """Истинският каталог.

    Тестовете тук проверяват данни, не код: докато каталогът е празен,
    няма какво да се провери и те се пропускат, вместо да гърмят. Щом в
    него влезе първият ред, се включват от само себе си.
    """
    зареден = load_catalogue()
    липсващи = {"sofa"} - {i.category for i in зареден.items}
    if липсващи:
        pytest.skip(f"каталогът още няма: {', '.join(sorted(липсващи))}")
    return зареден


class FakeProvider:
    """Отговаря вместо Gemini — така проверката се тества без заявки."""

    model = "тестов"

    def __init__(self, answer):
        self.answer = answer
        self.asked = []

    def ask(self, parts, schema, temperature=0.0):
        self.asked.append(parts)
        brief = json.loads(parts[-1])
        return json.dumps(self.answer(brief), ensure_ascii=False)


def test_описанието_съдържа_ъглите_отворите_и_размерите(project, catalogue):
    room = next(r for r in detect_rooms(project) if r.name == "Дневна")
    items = [item for item, _, _ in items_for(catalogue, room, STYLE)]
    brief = room_brief(project, room, items)

    assert len(brief["ъгли"]) >= 4
    assert all({"x_mm", "y_mm"} <= set(corner) for corner in brief["ъгли"])
    assert brief["отвори"], "дневната има поне един отвор"
    assert brief["предмети"], "има какво да се разположи"
    for row in brief["предмети"]:
        assert row["широчина_mm"] > 0 and row["дълбочина_mm"] > 0
    # описанието трябва да е само данни, без указания вътре
    assert "reason" not in json.dumps(brief, ensure_ascii=False)


def test_предложение_извън_стаята_се_отхвърля(project, catalogue):
    """ИИ предлага център далеч навън — правилото трябва да поеме."""
    provider = FakeProvider(lambda brief: {
        "room_id": brief["room_id"],
        "placements": [{"item_id": row["item_id"], "x_mm": 999_000.0, "y_mm": 999_000.0,
                        "facing_deg": 0.0, "reason": "нарочно навън"}
                       for row in brief["предмети"]],
    })
    placements, report = plan_layout(provider, project, catalogue, STYLE)

    assert report.from_ai == 0, "нищо извън стаята не бива да влиза"
    assert report.from_rules > 0, "правилото поема всичко"
    assert report.rejected, "отказите се описват"
    assert placements, "апартаментът пак е обзаведен"


def test_разумно_предложение_се_приема(project, catalogue):
    """Център в средата на стаята, обърнат навътре — трябва да мине."""
    def answer(brief):
        xs = [corner["x_mm"] for corner in brief["ъгли"]]
        ys = [corner["y_mm"] for corner in brief["ъгли"]]
        centre_x, centre_y = sum(xs) / len(xs), sum(ys) / len(ys)
        row = brief["предмети"][0]
        return {"room_id": brief["room_id"],
                "placements": [{"item_id": row["item_id"], "x_mm": centre_x,
                                "y_mm": centre_y, "facing_deg": 0.0,
                                "reason": "в средата"}]}

    provider = FakeProvider(answer)
    placements, report = plan_layout(provider, project, catalogue, STYLE)
    assert report.from_ai >= 1
    assert report.total == len(placements)


def test_измислен_предмет_не_влиза(project, catalogue):
    provider = FakeProvider(lambda brief: {
        "room_id": brief["room_id"],
        "placements": [{"item_id": "диван-от-нищото", "x_mm": 1000.0, "y_mm": 1000.0,
                        "facing_deg": 0.0, "reason": "измислен"}],
    })
    _, report = plan_layout(provider, project, catalogue, STYLE)
    assert report.from_ai == 0
    assert any("непознат" in why for _, why in report.rejected)


def test_питането_е_по_веднъж_на_помещение(project, catalogue):
    provider = FakeProvider(lambda brief: {"room_id": brief["room_id"], "placements": []})
    plan_layout(provider, project, catalogue, STYLE)
    rooms_with_recipe = [room for room in detect_rooms(project)
                         if items_for(catalogue, room, STYLE)]
    assert len(provider.asked) == len(rooms_with_recipe)


def test_не_може_да_сложи_три_дивана(project, catalogue):
    """Един диван е един диван, дори ИИ да предложи три на различни места."""
    def answer(brief):
        xs = [corner["x_mm"] for corner in brief["ъгли"]]
        ys = [corner["y_mm"] for corner in brief["ъгли"]]
        row = brief["предмети"][0]
        spots = [(sum(xs) / len(xs), sum(ys) / len(ys)),
                 (min(xs) + 1200, min(ys) + 1200),
                 (max(xs) - 1200, max(ys) - 1200)]
        return {"room_id": brief["room_id"],
                "placements": [{"item_id": row["item_id"], "x_mm": x, "y_mm": y,
                                "facing_deg": 0.0, "reason": "тест"}
                               for x, y in spots]}

    provider = FakeProvider(answer)
    placements, _ = plan_layout(provider, project, catalogue, STYLE)
    first = items_for(catalogue,
                      next(r for r in detect_rooms(project) if r.name == "Дневна"),
                      STYLE)[0][0]
    assert sum(1 for p in placements if p.item_id == first.id) == 1


@pytest.mark.parametrize("rule,argument,expected", [
    ("against_wall", None, 1),
    ("repeat_along_wall", 3, 3),
    ("around", 4, 4),
    ("centre", None, 1),
    ("around", "не-число", 4),
])
def test_допустимият_брой_зависи_от_правилото(rule, argument, expected):
    assert allowance(rule, argument) == expected


def test_отчетът_брои_и_двата_източника():
    report = LayoutReport()
    report.from_ai, report.from_rules = 4, 6
    assert report.total == 10
    assert report.rejected == []


def test_схемата_не_ползва_забранени_ключове():
    """Gemini не приема tuple и exclusiveMinimum в схемата на отговора."""
    schema = json.dumps(AiRoomLayout.model_json_schema())
    assert "prefixItems" not in schema
    assert "exclusiveMinimum" not in schema
