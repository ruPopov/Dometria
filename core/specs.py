"""Размерите, които магазинът обявява на страницата на продукта.

`core/dims.py` ги чете от **името** — „Килим MOGOP 140x200 см". Работи, но
покрива малко: от 78 реда в каталога само 17 имат размери оттам. Повечето
магазини не пишат нищо в името, а слагат таблица със спецификации:

    Ширина       200 см
    Дълбочина     90 см
    Височина      85 см

или обявяват същото за Google в `application/ld+json`. Това са числа на
самия магазин — точно толкова истински, колкото и тези в името, и точно
затова могат да се ползват за размер на предмета в апартамента.

Редът на търсене е от най-надеждното към най-слабото:

1. **JSON-LD** — магазинът сам го е сложил, за да го разбере машина;
2. **таблицата със спецификации** — етикет и стойност;
3. **името** — `core.dims.dims_from_name`, което вече го има.

Нищо не се гади. Няма ли трите числа, връща се ``None`` и редът си остава
с размерите на модела.
"""
from __future__ import annotations

import json
import re

from core.dims import NUMBER, dims_from_name, обем_от_името

# Връща се (ширина, дълбочина, височина) в милиметри — редът на `size_mm`
Size = tuple[float, float, float]

# Мерни единици, както ги пише JSON-LD (UN/CEFACT) и както ги пише човек
UNIT_CODES = {"MMT": 1.0, "CMT": 10.0, "MTR": 1000.0, "INH": 25.4}
UNIT_WORDS = {"мм": 1.0, "mm": 1.0, "см": 10.0, "cm": 10.0,
              "м": 1000.0, "m": 1000.0, "inch": 25.4, '"': 25.4}

# Как българските магазини наричат трите оси. „Дължина" е нарочно при
# дълбочината: легло „Ширина 160, Дължина 200" мери точно нея.
LABELS = {
    "width": ("ширина", "широчина", "width"),
    "depth": ("дълбочина", "дължина", "depth", "length"),
    "height": ("височина", "height"),
}

# Кръглите продукти нямат ширина и дълбочина, а диаметър — и той е и
# двете: „Полилей HJALTE · Размер: Диаметър: 35 см, Височина: 18 см".
# Без него страницата изглеждаше като обявила само височина и редът
# отпадаше, макар магазинът да е казал всичко нужно.
DIAMETER_WORDS = ("диаметър", "диаметар", "diameter")

# Мебел под сантиметър и над пет метра няма — такова число е цена,
# тегло, гаранция в месеци или брой на нещо.
MIN_MM, MAX_MM = 10.0, 5000.0

# Без единица: сантиметри, освен ако числото е твърде голямо за тях.
# „Ширина: 2000" не е двайсет метра, а два — магазинът е писал в мм.
ASSUME_MM_ABOVE = 300.0

LD_SCRIPT = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S)
TAG = re.compile(r"<[^>]+>")
DROP = re.compile(r"<(script|style)\b.*?</\1>", re.I | re.S)
UNIT_WORD = r"мм|mm|см|cm|м|m|inch|\""


def _plausible(value: float) -> float | None:
    return value if MIN_MM <= value <= MAX_MM else None


def _to_mm(value: float, unit: str | None) -> float | None:
    """Числото в милиметри, по единицата която магазинът е написал."""
    if unit:
        factor = UNIT_WORDS.get(unit.strip().lower()) or UNIT_CODES.get(unit.strip().upper())
        if factor is None:
            return None
    else:
        factor = 1.0 if value > ASSUME_MM_ABOVE else 10.0
    return _plausible(round(value * factor, 1))


# --- 1. JSON-LD -----------------------------------------------------------

def _products(node) -> list[dict]:
    """Всички възли от JSON-LD дървото, обявени за продукт."""
    found = []
    if isinstance(node, dict):
        kind = node.get("@type")
        kinds = kind if isinstance(kind, list) else [kind]
        if any(str(k).lower() == "product" for k in kinds):
            found.append(node)
        for value in node.values():
            found.extend(_products(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_products(value))
    return found


def _quantity(value) -> float | None:
    """Едно измерение от JSON-LD: число, или QuantitativeValue с единица."""
    if isinstance(value, (int, float)):
        return _to_mm(float(value), None)
    if isinstance(value, str):
        found = re.match(rf"\s*({NUMBER})\s*({UNIT_WORD})?", value, re.I)
        return _to_mm(float(found.group(1).replace(",", ".")),
                      found.group(2)) if found else None
    if isinstance(value, dict):
        raw = value.get("value", value.get("@value"))
        if raw is None:
            return None
        unit = value.get("unitCode") or value.get("unitText")
        try:
            number = float(str(raw).replace(",", "."))
        except ValueError:
            return None
        return _to_mm(number, unit)
    return None


def from_json_ld(html: str) -> dict[str, float]:
    """Каквото магазинът е обявил за машините."""
    out: dict[str, float] = {}
    for block in LD_SCRIPT.findall(html or ""):
        try:
            data = json.loads(block.strip())
        except (ValueError, TypeError):
            continue
        for product in _products(data):
            for axis in ("width", "depth", "height"):
                if axis in out:
                    continue
                size = _quantity(product.get(axis))
                if size is not None:
                    out[axis] = size
    return out


# --- 2. таблицата със спецификации ---------------------------------------

def _plain(html: str) -> str:
    """Страницата без код, с „|" на мястото на всеки етикет.

    Разделителят е важен: в `<td>Ширина</td><td>200 см</td>` етикетът и
    стойността се допират само през тага. Без него двете думи се сливат и
    нищо не се разпознава; с него редът става „|Ширина|200 см|".
    """
    text = TAG.sub("|", DROP.sub(" ", html or ""))
    return re.sub(r"[ \t\r\n\xa0]+", " ", text)


def from_table(html: str) -> dict[str, float]:
    """Етикет и стойност от таблицата със спецификации."""
    text = _plain(html)
    out: dict[str, float] = {}
    for axis, words in LABELS.items():
        for word in words:
            # етикетът, после незадължително „(см)", двоеточие или
            # разделител, после числото и неговата единица
            found = re.search(
                rf"\b{word}\b\s*(?:\([^)]{{0,16}}\))?\s*[:|\s]{{1,6}}({NUMBER})\s*({UNIT_WORD})?",
                text, re.I)
            if not found:
                continue
            size = _to_mm(float(found.group(1).replace(",", ".")), found.group(2))
            if size is not None:
                out[axis] = size
                break

    if "width" not in out or "depth" not in out:
        for word in DIAMETER_WORDS:
            found = re.search(
                rf"\b{word}\b\s*(?:\([^)]{{0,16}}\))?\s*[:|\s]{{1,6}}({NUMBER})"
                rf"\s*({UNIT_WORD})?", text, re.I)
            if not found:
                continue
            size = _to_mm(float(found.group(1).replace(",", ".")), found.group(2))
            if size is not None:
                out.setdefault("width", size)
                out.setdefault("depth", size)
                break
    return out


# --- общото --------------------------------------------------------------

def labelled(html: str) -> dict[str, float]:
    """Каквото страницата казва за трите оси — по име на оста.

    **Пълното описание бие непълното.** JYSK обявява за машините размера
    на матрака — „ширина 1400, височина 2000" за легло 140×200 — и щом
    тези две числа минат пред таблицата, леглото излиза високо два метра.
    Таблицата на същата страница дава 1440×2160×800, тоест истинските
    габарити.

    Затова: обяви ли единият източник и трите оси, той решава; иначе двата
    се допълват — но **таблицата решава коя ос кое число е**. Килимът
    MOGOP: таблицата пише „Ширина 80, Дължина 200", а кодът дава ширина
    80 и височина 200. Долепени, стават 80×200×200 и килимът излиза
    изправен два метра. Едно и също число под две имена е едно число.
    """
    от_код = from_json_ld(html)
    от_таблица = from_table(html)

    if len(от_код) == 3:
        return от_код
    if len(от_таблица) == 3:
        return от_таблица

    по_таблица = set(от_таблица.values())
    found = {axis: size for axis, size in от_код.items()
             if axis in от_таблица or size not in по_таблица}
    for axis, size in от_таблица.items():
        found[axis] = size
    return found


def dims_from_page(html: str, name: str = "") -> Size | None:
    """Ширина, дълбочина и височина в милиметри, или ``None``.

    Етикетите на страницата се ползват първи, защото казват коя ос коя е.
    Името е последна възможност — там редът е само по подразбиране.
    """
    found = labelled(html)
    if len(found) == 3:
        return (found["width"], found["depth"], found["height"])

    from_name = обем_от_името(name)
    if from_name and len(from_name) == 3:
        # етикетираното бие наредбата по подразбиране, щом го има
        axes = dict(zip(("width", "depth", "height"), from_name))
        axes.update(found)
        return (axes["width"], axes["depth"], axes["height"])
    return None


РАЗМЕРИ_РЕД = re.compile(r"Размер[иа]?\s*[:\-]\s*([^<\n\"]{5,60})", re.I)


def from_free_text(html: str) -> tuple[float, float, float] | None:
    """Трите числа от реда „Размери: 79.5х65х36 см" в описанието.

    Home Max не ги слага в таблица и не ги пише в заглавието — само в
    описанието. Без този прочит всяка тоалетна чиния и всеки умивалник
    отпадаха като „без обявени размери". Кое число коя ос е, тук не се
    решава: връщат се в реда, в който ги е написал магазинът.
    """
    text = _plain(html)
    for found in РАЗМЕРИ_РЕД.finditer(text):
        числа = обем_от_името(found.group(1))
        if числа and len(числа) == 3:
            return числа
    return None
