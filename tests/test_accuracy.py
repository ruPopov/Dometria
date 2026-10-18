"""Измерванията на точността: сравнението, записаните данни и страницата /tochnost."""
import datetime as dt
import re
from pathlib import Path

from core import accuracy
from tools import accuracy as инструмент

ROOT = Path(__file__).resolve().parent.parent
СТРАНИЦА = (ROOT / "web" / "tochnost.html").read_bytes()


def test_сравнението_е_по_име_и_брои_неразпознатите():
    намерени = {"дневна": 21.0, "кухня": 9.0}
    истина = {"дневна": ("Дневна", 20.0), "кухня": ("Кухня", 10.0), "баня": ("Баня", 4.0)}
    р = инструмент.compare(намерени, истина)
    assert (р["rooms_found"], р["rooms_total"]) == (2, 3)
    assert р["mean_error_pct"] == 7.5 and р["max_error_pct"] == 10.0      # |+5 %| и |−10 %|
    баня = next(с for с in р["per_room"] if с["name"] == "Баня")
    assert баня["area_m2"] is None and баня["error_pct"] is None


def test_геометрията_на_примерния_план():
    """Без разчитане: светлата площ срещу изписаната в плана — същото като записаното."""
    р = инструмент.measure("geometry", truth=ROOT / "samples" / "demo" / "plan.json")
    assert р["rooms_found"] == р["rooms_total"] == 4
    assert р["max_error_pct"] < 0.5


def test_записаните_измервания_са_пълни():
    мерки = accuracy.load()
    assert мерки, "data/accuracy.json е празен"
    for м in мерки:
        dt.date.fromisoformat(м["date"])
        assert м["kind"] in accuracy.ВИД and м["method"] == инструмент.МЕТОД[м["kind"]]
        assert 0 <= м["rooms_found"] <= м["rooms_total"] and м.get("plans", 1) >= 1
        assert len(м["per_room"]) == м["rooms_total"]
        if м["kind"] != "geometry":
            assert м.get("model"), "разчитането е с някой модел"
        if м.get("files"):
            assert (ROOT / м["files"]).is_dir(), м["files"]


def test_страницата_показва_записаното():
    мерки = accuracy.load()
    текст = accuracy.render(СТРАНИЦА, "bg", 812, мерки).decode("utf-8")
    assert f"Измервания: <b>{len(мерки)}</b>" in текст
    for м in мерки:
        assert f"{м['rooms_found']} от {м['rooms_total']}" in текст
        assert f"{м['mean_error_pct']:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " %" in текст
    assert "<b>812</b>" in текст
    assert "Още няма записано измерване върху истински чертеж" in текст      # истински — още няма


def test_бележката_за_истинските_чертежи_изчезва_с_първото_измерване():
    истинско = {"date": "2026-11-02", "kind": "real", "plans": 1, "method": инструмент.МЕТОД["real"],
                "rooms_total": 1, "rooms_found": 1, "mean_error_pct": 3.0, "max_error_pct": 3.0,
                "model": "gemini-3.5-flash", "per_room": [{"name": "Кухня", "area_m2": 10.3, "truth_m2": 10.0,
                                                           "error_pct": 3.0}]}
    текст = accuracy.render(СТРАНИЦА, "bg", None, [истинско]).decode("utf-8")
    assert "Истински чертеж" in текст and "Още няма записано измерване" not in текст
    assert "data-acc=\"tests\"></span>" in текст           # без брой тестове — без изречението


def test_без_измервания_няма_таблица():
    текст = accuracy.render(СТРАНИЦА, "bg", None, []).decode("utf-8")
    assert "Още няма записани измервания." in текст and "<table" not in текст


def test_английският_изглед_е_преведен():
    from core import i18n

    тяло = accuracy.render(i18n.page(ROOT / "web" / "tochnost.html", "en"), "en", 812).decode("utf-8")
    основно = тяло[тяло.index("<main"):тяло.index("</main>")]
    assert not re.findall(r"[А-Яа-яЁёЪъЬь]", основно), sorted(set(re.findall(r"[А-Яа-яЁёЪъЬь][^<>\"]*", основно)))[:5]
    assert "Mean error" in основно and "1.73%" in основно
