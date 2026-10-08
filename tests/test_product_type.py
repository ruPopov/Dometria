"""Видът избира шаблона на геометрията — затова се решава от гласове,
с правдоподобност на размерите и с Gemini при съмнение (тук — подставен)."""
import json

from core.ingest.product_type import decide, plausible, words_in_name

ODDER = "Гардероб ODDER 179x201 с огледало цвят див натурален дъб"
SIZE = (1790.0, 620.0, 2010.0)


class Отговор:
    """Подставен Gemini: брои въпросите, връща зададен отговор."""

    def __init__(self, **answer):
        self.answer = {"subtype": "sliding_wardrobe", "reasoning": "три плъзгащи врати, огледало в средата",
                       "doors": 3, "door_type": "sliding", "mirror": True, "mirror_door": 2,
                       "confidence": 0.95, **answer}
        self.calls = 0

    def ask(self, parts, schema, temperature=0.0):
        self.calls += 1
        return json.dumps(self.answer)


def test_огледало_62_см_дълбоко_не_е_огледало():
    ok, why = plausible("mirror", SIZE)
    assert not ok and "дълбочина" in why
    assert plausible("wardrobe", SIZE)[0]


def test_два_вида_в_името_са_съмнение(tmp_path):
    assert [k for _, _, k in words_in_name(ODDER)] == ["wardrobe", "mirror"]
    g = Отговор(category="wardrobe")
    d = decide(ODDER, size_mm=SIZE, provider=g, cache_dir=tmp_path)
    assert g.calls == 1                         # съмнение → Gemini е питан
    assert d.category == "wardrobe" and "gemini" in d.source and "name" in d.source
    assert d.gemini["doors"] == 3 and d.gemini["door_type"] == "sliding"
    # вторият път — от кеша, без нова заявка
    d2 = decide(ODDER, size_mm=SIZE, provider=g, cache_dir=tmp_path)
    assert g.calls == 1 and d2.gemini["cached"]


def test_без_съмнение_не_се_пита(tmp_path):
    g = Отговор(category="sofa")
    d = decide("Диван FALSLEV триместен сив текстил", size_mm=(2160, 840, 780), provider=g, cache_dir=tmp_path)
    assert g.calls == 0 and d.category == "sofa" and d.source == "name"


def test_невъзможният_вид_губи_и_без_gemini(tmp_path):
    """Правилото казва огледало, размерите — не; другият глас (пътеката) печели."""

    class Недостъпен:
        def ask(self, *a, **k):
            raise RuntimeError("няма ключ")

    d = decide("Огледало голямо 179x201", ["Начало", "Спалня", "Гардероби"], size_mm=SIZE,
               provider=Недостъпен(), cache_dir=tmp_path)
    assert d.category == "wardrobe"
    assert any("Gemini не отговори" in n for n in d.notes)


def test_грешният_отговор_на_gemini_се_проверява(tmp_path):
    """Gemini казва огледало за 62 см дълбок предмет — правдоподобността го сваля."""
    d = decide(ODDER, size_mm=SIZE, provider=Отговор(category="mirror", confidence=0.9), cache_dir=tmp_path)
    assert d.category == "wardrobe"
