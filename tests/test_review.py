"""Проверката на разчетения план (core/review.py) — без сървър и без интернет."""
import json
from pathlib import Path

import pytest

from core import review
from core.schema import Project

ДЕМО = Path(__file__).resolve().parent.parent / "samples" / "demo_apartment" / "plan.json"


def демо() -> Project:
    return Project.model_validate_json(ДЕМО.read_text(encoding="utf-8"))


def като_речник(project: Project) -> dict:
    return json.loads(project.model_dump_json())


def test_демото_минава_проверката_с_площите_на_сайта():
    резултат = review.check(демо())
    assert резултат["ok"] and not резултат["problems"] and not резултат["dangling"]
    assert резултат["area_m2"] == pytest.approx(81.48, abs=0.05)
    assert all(стая["polygon"] and стая["area_m2"] > 0 for стая in резултат["rooms"])


def test_изтрита_външна_стена_оставя_стаята_отворена():
    p = демо()
    стена = next(w for w in p.walls if w.exterior)
    без = p.model_copy(update={"walls": [w for w in p.walls if w.id != стена.id],
                               "openings": [o for o in p.openings if o.wall_id != стена.id]})
    резултат = review.check(без)
    assert not резултат["ok"]
    assert any(п["kind"] == "room" for п in резултат["problems"])
    assert резултат["dangling"]                      # двата висящи края се показват


def test_т_образна_стена_малко_встрани_се_закача():
    """Нова стена, която свършва на 8 мм от средата на друга, затваря стаята като истинска."""
    p = демо()
    данни = като_речник(p)
    # квадрат 4×3 м с вътрешна стена, която „почти“ стига до горната
    данни["walls"] = [
        {"id": "A", "start": [0, 0], "end": [4000, 0], "thickness_mm": 200},
        {"id": "B", "start": [4000, 0], "end": [4000, 3000], "thickness_mm": 200},
        {"id": "C", "start": [4000, 3000], "end": [0, 3000], "thickness_mm": 200},
        {"id": "D", "start": [0, 3000], "end": [0, 0], "thickness_mm": 200},
        {"id": "E", "start": [2000, 0], "end": [2000, 2992], "thickness_mm": 100},
    ]
    данни["openings"] = []
    данни["rooms"] = [{"id": "R1", "name": "Ляво", "marker": [1000, 1500]},
                      {"id": "R2", "name": "Дясно", "marker": [3000, 1500]}]
    план = review.parse(данни, "Проба")
    нормален = review.normalize(план)
    край = next(w for w in нормален.walls if w.id == "E").end
    assert край[1] > 3000                            # минава зад оста — линиите се пресичат
    резултат = review.check(нормален)
    assert резултат["ok"], резултат["problems"]
    assert sorted(с["name"] for с in резултат["rooms"]) == ["Дясно", "Ляво"]
    ляво, дясно = (с["area_m2"] for с in резултат["rooms"])
    assert ляво == pytest.approx(дясно, rel=0.05)


def test_близките_краища_стават_една_точка_и_отворите_остават_на_място():
    данни = {"walls": [
        {"id": "A", "start": [0, 0], "end": [4000, 0], "thickness_mm": 200},
        {"id": "B", "start": [4012, 6], "end": [4000, 3000], "thickness_mm": 200},
        {"id": "C", "start": [4000, 3000], "end": [0, 3000], "thickness_mm": 200},
        {"id": "D", "start": [0, 3000], "end": [0, 0], "thickness_mm": 200}],
        "openings": [{"id": "O1", "kind": "door", "wall_id": "B", "offset_mm": 1500, "width_mm": 800, "height_mm": 2050}],
        "rooms": [{"id": "R1", "name": "Стая", "marker": [2000, 1500], "stated_area_m2": 11.2}]}
    нормален = review.normalize(review.parse(данни, "Проба"))
    a, b = (next(w for w in нормален.walls if w.id == i) for i in "AB")
    assert tuple(a.end) == tuple(b.start)
    врата = нормален.openings[0]
    assert 1490 < врата.offset_mm < 1510             # началото се премести с ~6 мм — вратата не
    assert review.check(нормален)["ok"]


@pytest.mark.parametrize("развали, дума", [
    (lambda д: д.update(walls=[]), "стена"),
    (lambda д: д["rooms"][0].update(name=""), "име"),
    (lambda д: д["walls"][0].update(thickness_mm=5), "дебелината"),
    (lambda д: д["openings"][0].update(kind="портал"), ""),
    (lambda д: д["openings"][0].update(wall_id="НЯМА"), "стена"),
    (lambda д: д["rooms"][0].update(stated_area_m2=-3), "площта"),
    (lambda д: д.update(ceiling_mm=900), "тавана"),
    (lambda д: д["walls"][0].update(id="<script>"), "номер"),
])
def test_лошият_план_се_отказва_разбираемо(развали, дума):
    данни = като_речник(демо())
    развали(данни)
    with pytest.raises(review.ReviewError) as грешка:
        review.parse(данни, "Проба")
    assert дума in str(грешка.value)


def test_твърде_голям_план_се_отказва():
    данни = като_речник(демо())
    данни["walls"] = данни["walls"] * 30
    with pytest.raises(review.ReviewError, match="твърде много"):
        review.parse(данни, "Проба")


def test_разчетеното_се_пази_а_записът_и_връщането_работят(tmp_path):
    p = демо()
    review.save_reading(tmp_path, p, 2.5, (10.0, 900.0), ["бележка"], {"method": "размери"}, "input.png")
    разчетено = (tmp_path / "plan-read.json").read_text(encoding="utf-8")
    заредено = review.load(tmp_path)
    assert заредено["mm_per_px"] == 2.5 and заредено["origin_px"] == [10.0, 900.0]
    assert заредено["edited"] is False and заредено["check"]["ok"]
    данни = като_речник(p)
    данни["rooms"][0]["name"] = "Детска"
    review.save(tmp_path, review.parse(данни, p.name), mm_per_px=2.6)
    assert "Детска" in (tmp_path / "plan.json").read_text(encoding="utf-8")
    assert (tmp_path / "plan-read.json").read_text(encoding="utf-8") == разчетено
    assert review.load(tmp_path)["mm_per_px"] == 2.6 and review.load(tmp_path)["edited"]
    върнато = review.reset(tmp_path)
    assert върнато["mm_per_px"] == 2.5 and not върнато["edited"]
    assert (tmp_path / "plan.json").read_text(encoding="utf-8") == разчетено
    assert review.warnings_and_calibration(tmp_path) == (["бележка"], {"method": "размери"})
