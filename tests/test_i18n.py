"""Езикът: английски по подразбиране, български по избор (core/i18n.py).

Всичко, което се вижда, трябва да има превод: текстът на страниците, на
3D огледа и всеки `t('…')` в JS. Българският изглед е изходният текст."""
import json
import re
from pathlib import Path

import pytest

from core import i18n
from tests.viewer_code import МОДУЛИ

ROOT = Path(__file__).resolve().parent.parent
СТРАНИЦИ = ["web/index.html", "web/catalog.html", "web/login.html", "web/upload.html", "web/privacy.html", "web/terms.html", "web/tochnost.html", "web/3d-ot-chertezh.html", "web/obzavezhdane.html", "web/za-brokeri.html", "web/report.html",
            "web/404.html", "web/links.html", "web/scan.html", "web/cookies.html", "web/checkout.html", "web/discord.html", "web/reset.html", "viewer/viewer.html", "viewer/sheet.html"]


@pytest.mark.parametrize("страница", СТРАНИЦИ)
def test_всичко_на_страницата_е_преведено(страница):
    assert not i18n.missing((ROOT / страница).read_text(encoding="utf-8")), \
        "добави ги в i18n/en/*.json"


@pytest.mark.parametrize("страница", СТРАНИЦИ)
def test_българският_изглед_е_изходният_текст(страница):
    """С lang=bg страницата е байт по байт същата — освен `<html lang>`."""
    s = (ROOT / страница).read_text(encoding="utf-8")
    assert i18n.translate_html(s, "bg") == s
    en = i18n.translate_html(s, "en")
    assert len(re.findall(r"<(?:script|style)\b", en)) == len(re.findall(r"<(?:script|style)\b", s))


ЛИТЕРАЛ = re.compile(r"""(?<![\w.$])(?:t|tr)\(\s*(['"`])((?:(?!\1)[^\\]|\\.)*?)\1""")


def _js():
    files = sorted((ROOT / "web" / "assets").glob("*.js")) + [ROOT / "viewer" / "viewer.html", *МОДУЛИ, ROOT / "viewer" / "ai-render.js"]
    for f in files:
        for m in ЛИТЕРАЛ.finditer(f.read_text(encoding="utf-8")):
            text = m.group(2)
            if i18n.CYRILLIC.search(text) and "${" not in text:
                yield f.name, text


def test_всеки_текст_в_js_има_превод():
    речник = i18n.client_dict()
    липсват = sorted({(f, t) for f, t in _js() if i18n.normal(t) not in речник})
    assert not липсват, липсват


def test_шаблоните_не_хващат_произволен_текст():
    assert i18n.tr("Комплект от 2 възглавници") == "Комплект от 2 възглавници"
    assert i18n.tr("Качвате снимка на плана — получавате обзаведен 3D апартамент с истински мебели от магазините и сметка до евро.") \
        .startswith("Upload a photo")
    assert i18n.tr("Gemini е претоварен — нов опит след 30 с") == "Gemini is overloaded — retrying in 30 s"
    assert i18n.tr("От прочетеното не става план: не е разпозната нито една стена") == \
        "Couldn't build a plan from what was read: no walls were recognised"


def test_имената_от_чертежа():
    assert i18n.tr("ДНЕВНА") == "LIVING ROOM"
    assert i18n.tr("Спалня 2") == "Bedroom 2"
    assert i18n.tr("ДНЕВНА — общ план") == "LIVING ROOM — overview"
    assert i18n.tr("Иванови") == "Иванови"          # непознато име — както е


def test_json_пази_идентификаторите():
    данни = {"stage": "готово", "stage_text": "Готово", "size_from": "страница", "rooms": [{"name": "Кухня"}]}
    assert i18n.translate_json(данни, "en") == {"stage": "готово", "stage_text": "Ready", "size_from": "страница",
                                                "rooms": [{"name": "Kitchen"}]}
    assert i18n.translate_json(данни, "bg") == данни


def test_езикът_на_заявката():
    assert i18n.pick(None) == "en"
    assert i18n.pick("as_session=x; lang=bg") == "bg"
    assert i18n.pick("lang=bg", "en") == "en"
    assert i18n.pick("lang=xx") == "en"


def test_речниците_са_валидни():
    for f in (ROOT / "i18n" / "en").glob("*.json"):
        данни = json.loads(f.read_text(encoding="utf-8"))
        for ключ, превод in данни.items():
            if ключ.startswith("_"):
                continue
            assert set(re.findall(r"\{(\w+)\}", ключ)) == set(re.findall(r"\{(\w+)\}", превод)), (f.name, ключ)


def test_полетата_в_js_се_попълват_и_на_кирилица():
    """`{брой}` — в JS `\\w` е само латиница, а полетата са на български."""
    редове = [ред for f in (ROOT / "web" / "assets" / "i18n.js", *МОДУЛИ)
              for ред in f.read_text(encoding="utf-8").splitlines() if r".replace(/\{(" in ред]
    assert len(редове) == 2
    assert not [ред for ред in редове if r"\w" in ред]
