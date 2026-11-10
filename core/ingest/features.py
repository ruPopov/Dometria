"""Спецификациите на продукта — цялата таблица и числата, по които се строи.

Размерите (ширина, дълбочина, височина) се четат в `core.ingest.dimensions`. Но
магазините обявяват още: височина и дълбочина на седалката, височина на
подлакътниците и на краката, от какво е всяка част („Крака: масивен дъб“,
„Седалка: полиестер“), цветовете. Досега това се изхвърляше и моделът налучкваше
къде е седалката; сега таблицата се пази цяла (`spec_table`), а от нея се вадят
числата и материалите по части (`features`), подават се на описанието и се
проверяват върху готовия модел.

Нищо не се допълва: каквото го няма в таблицата, го няма и тук.
"""
from __future__ import annotations

import html as htmllib
import re

from core.specs import DROP, TAG, _to_mm

ROW = re.compile(r"<tr\b[^>]*>\s*<t[hd]\b[^>]*>(.*?)</t[hd]>\s*<td\b[^>]*>(.*?)</td>\s*</tr>", re.I | re.S)
DL = re.compile(r"<dt\b[^>]*>(.*?)</dt>\s*<dd\b[^>]*>(.*?)</dd>", re.I | re.S)
NUMBER = re.compile(r"(\d{1,4}(?:[.,]\d{1,2})?)\s*(мм|mm|см|cm|м|m)?(?![a-zа-я0-9])", re.I)
MAX_ROWS = 80

# число → име на полето; думите са както ги пишат магазините (малки букви)
MEASURES: dict[str, tuple[str, ...]] = {
    "seat_height_mm": ("височина на седалката", "височина на седалка", "височина на сядане", "височина на седене",
                       "seat height"),
    "seat_depth_mm": ("дълбочина на седалката", "дълбочина на седалка", "seat depth"),
    "seat_width_mm": ("ширина на седалката", "широчина на седалката", "ширина на седалка", "seat width"),
    "armrest_height_mm": ("височина на подлакътниците", "височина на подлакътника", "височина на подлакътник",
                          "armrest height"),
    "backrest_height_mm": ("височина на облегалката", "височина на облегалка", "backrest height"),
    "leg_height_mm": ("височина на краката", "височина на крака", "височина на крачетата", "leg height"),
    "clearance_mm": ("разстояние от пода", "разстояние до пода", "свободна височина под", "височина под леглото",
                     "floor clearance"),
    "top_thickness_mm": ("дебелина на плота", "дебелина на плот", "top thickness", "tabletop thickness"),
    "diameter_mm": ("диаметър", "diameter"),
}
# редове за материала и вида на отделните части
PARTS: dict[str, tuple[str, ...]] = {
    "legs": ("крака", "крак", "крачета", "legs"),
    "seat": ("седалка", "seat"),
    "backrest": ("облегалка", "backrest"),
    "armrest": ("подлакътник", "подлакътници", "armrest"),
    "frame": ("рамка", "frame", "конструкция"),
    "top": ("плот", "tabletop", "top"),
    "upholstery": ("тапицерия", "дамаска", "вид текстил", "материя", "upholstery", "fabric"),
    "body": ("корпус", "body"),
    "fronts": ("лица", "врати", "чела", "fronts"),
    "handles": ("дръжки", "дръжка", "handles"),
    "base": ("основа", "база", "base"),
    "surface": ("повърхност", "покритие", "finish", "surface"),
}
COLOUR = ("цвят", "цветове", "colour", "color")
MATERIAL = ("материал", "материали", "material")


def _text(fragment: str) -> str:
    text = htmllib.unescape(TAG.sub(" ", DROP.sub(" ", fragment or "")))
    return re.sub(r"[ \t\r\n\xa0]+", " ", text).strip(" :–-")


def spec_table(html: str) -> dict[str, str]:
    """Етикет → стойност, в реда на страницата. Повторен етикет (JYSK пише
    „Материал“ два пъти — общо и по части) се долепя с „ | “."""
    out: dict[str, str] = {}
    for pattern in (ROW, DL):
        for label, value in pattern.findall(html or ""):
            label, value = _text(label)[:80], _text(value)[:400]
            if not label or not value or len(label) < 2:
                continue
            if label in out:
                if value not in out[label]:
                    out[label] = f"{out[label]} | {value}"[:600]
            elif len(out) < MAX_ROWS:
                out[label] = value
    return out


def _number_mm(value: str) -> float | None:
    """Първото число в стойността, в мм. Без мярка — както при размерите:
    до 300 е в см (JYSK пише „Височина на седалката: 45“)."""
    found = NUMBER.search(value or "")
    if not found:
        return None
    return _to_mm(float(found.group(1).replace(",", ".")), found.group(2))


def features(specs: dict[str, str]) -> dict:
    """Числата и материалите по части от таблицата. Само обявеното."""
    out: dict = {}
    parts: dict[str, str] = {}
    lower = {label.lower(): value for label, value in specs.items()}
    for field, words in MEASURES.items():
        for label, value in lower.items():
            if any(label == w or label.startswith(w + " ") or label.startswith(w + ",") for w in words):
                mm = _number_mm(value)
                if mm is not None:
                    out[field] = round(mm, 1)
                    break
    for part, words in PARTS.items():
        for label, value in lower.items():
            if label in words:
                parts[part] = specs[next(k for k in specs if k.lower() == label)]
                break
    if parts:
        out["parts"] = parts
    for label, value in lower.items():
        if label in COLOUR:
            out["colours"] = [c.strip() for c in re.split(r"[,/;|]", value) if c.strip()][:6]
        elif label in MATERIAL:
            out.setdefault("materials", value)
    return out


НА_БЪЛГАРСКИ = {"seat_height_mm": "височина на седалката от пода", "seat_depth_mm": "дълбочина на седалката",
                "seat_width_mm": "ширина на седалката", "armrest_height_mm": "височина на подлакътниците от пода",
                "backrest_height_mm": "височина на облегалката", "leg_height_mm": "височина на краката",
                "clearance_mm": "разстояние от пода до дъното", "top_thickness_mm": "дебелина на плота",
                "diameter_mm": "диаметър"}
ЧАСТИ_НА_БЪЛГАРСКИ = {"legs": "крака", "seat": "седалка", "backrest": "облегалка", "armrest": "подлакътници",
                      "frame": "рамка", "top": "плот", "upholstery": "тапицерия", "body": "корпус", "fronts": "лица",
                      "handles": "дръжки", "base": "основа", "surface": "повърхност"}


def for_model(found: dict) -> dict:
    """Същото, с думи — за описанието на модела (Gemini) и за човека."""
    out: dict = {}
    for field, name in НА_БЪЛГАРСКИ.items():
        if field in found:
            out[f"{name}, мм"] = found[field]
    for part, value in (found.get("parts") or {}).items():
        out[ЧАСТИ_НА_БЪЛГАРСКИ.get(part, part)] = value[:160]
    if found.get("colours"):
        out["цветове"] = found["colours"]
    if found.get("materials"):
        out["материали"] = found["materials"][:300]
    return out
