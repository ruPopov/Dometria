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


def _етикет(word: str) -> str:
    """Етикетът, мярката до него, после числото и мярката след него.

    Мярката е или след числото („Ширина: 60 см"), или в скоби до етикета
    („Ширина (мм) 600"), или направо до етикета, както пише Home Max
    („Широчина см | 60"). Без третия вид шкафовете TOTAL излизаха без
    размери, а описанието на същата страница дава числа на друг шкаф."""
    return (rf"\b{word}\b\s*(?:\(\s*({UNIT_WORD})?[^)]{{0,14}}\)|({UNIT_WORD})(?=[\s|:]))?"
            rf"\s*[:|\s]{{1,6}}({NUMBER})\s*({UNIT_WORD})?")


def _прочети(found) -> float | None:
    мярка = found.group(4) or found.group(1) or found.group(2)
    return _to_mm(float(found.group(3).replace(",", ".")), мярка)


def from_table(html: str) -> dict[str, float]:
    """Етикет и стойност от таблицата със спецификации."""
    text = _plain(html)
    out: dict[str, float] = {}
    for axis, words in LABELS.items():
        for word in words:
            found = re.search(_етикет(word), text, re.I)
            if not found:
                continue
            size = _прочети(found)
            if size is not None:
                out[axis] = size
                break

    if "width" not in out or "depth" not in out:
        for word in DIAMETER_WORDS:
            found = re.search(_етикет(word), text, re.I)
            if not found:
                continue
            size = _прочети(found)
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


# „Размери (В х Ш х Д см): 181 x 54.5 x 61", „Размер (ШхВхД): 54 х 144 х 57 см",
# „Размери (ШxДxВ) 55 x 56 x 180см" — редът на осите е написан в скобите.
_Ч = r"(\d{1,4}(?:[.,]\d{1,2})?)"
_ПО = r"\s*[xх×X*]\s*"
РЕД_НА_ОСИТЕ = re.compile(
    r"Размер[иа]?\s*\(\s*([ВШДвшдHWDhwd][ВШДвшдHWDhwd\s xх×X*/]*?)\s*(см|мм|cm|mm)?\s*\)\s*[:\-]?\s*"
    + _Ч + _ПО + _Ч + _ПО + _Ч + r"\s*(см|мм|cm|mm)?", re.I)
БУКВА_НА_ОС = {"в": "height", "h": "height", "ш": "width", "w": "width",
               "д": "depth", "d": "depth"}


def по_реда_на_осите(html: str) -> dict[str, float]:
    """Трите мерки, когато магазинът е написал и реда им.

    Home Max пише размерите на уредите в описанието, но всеки път в друг
    ред — „(В х Ш х Д см)" при хладилника, „(ШхВхД)" при печката. Редът е
    обявен, затова осите тук не се гадаят: буквите в скобите казват коя
    мярка е височина, коя ширина и коя дълбочина."""
    for found in РЕД_НА_ОСИТЕ.finditer(_plain(html)):
        букви = [БУКВА_НА_ОС[б.lower()] for б in re.findall(r"[ВШДвшдHWDhwd]", found.group(1))]
        if len(букви) != 3 or len(set(букви)) != 3:
            continue
        мярка = (found.group(2) or found.group(6) or "см").lower()
        множител = 1.0 if мярка in ("мм", "mm") else 10.0
        числа = [float(found.group(k).replace(",", ".")) * множител for k in (3, 4, 5)]
        return {ос: round(число, 1) for ос, число in zip(букви, числа)}
    return {}


def _мярка_на_страницата(html: str, name: str) -> str | None:
    """Мярката, с която страницата пише същите числа като името.

    „Кухненска мивка алпака, единична 600х450х200" — в името мярка няма и
    по подразбиране излизаха сантиметри: мивка шест метра. В описанието
    обаче пише „600x450x200мм"."""
    from core.dims import CHAIN

    found = CHAIN.search(name or "")
    if not found:
        return None
    числа = [re.escape(v) for v in found.groups() if v]
    шаблон = re.compile(r"(?<![\d.,])" + r"\s*[xX×хХ*/]\s*".join(числа)
                        + r"\s*(мм|mm|см|cm)\b", re.I)
    намерено = шаблон.search(_plain(html))
    return намерено.group(1).lower() if намерено else None


def dims_from_page(html: str, name: str = "") -> Size | None:
    """Ширина, дълбочина и височина в милиметри, или ``None``.

    Етикетите на страницата се ползват първи, защото казват коя ос коя е.
    После — редът на осите, написан в скоби до размерите. Името е
    последна възможност — там редът е само по подразбиране.
    """
    found = labelled(html)
    if len(found) == 3:
        return (found["width"], found["depth"], found["height"])
    подредени = по_реда_на_осите(html)
    if len(подредени) == 3:
        return (подредени["width"], подредени["depth"], подредени["height"])

    from_name = обем_от_името(name)
    if from_name and _мярка_на_страницата(html, name) in ("мм", "mm"):
        from core.dims import UNIT

        if not UNIT.search(name):
            from_name = tuple(round(v / 10.0, 1) for v in from_name)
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


# --- откъде са размерите ----------------------------------------------------

# Произходът на размерите на един ред, от най-сигурното към най-слабото.
ПРОИЗХОД = {
    "страница": "таблицата на магазина — трите оси с етикети",
    "описание": "описанието на магазина — трите числа, без да казва коя ос коя е",
    "име": "името на продукта; липсващото число е оценка",
    "оценка": "магазинът не обявява размери — оценка по вида",
}


def _същите(а, б, допуск: float = 0.015) -> bool:
    """Същите три числа, в който и да е ред — осите тук не се решават."""
    return all(abs(x - y) <= max(3.0, допуск * y) for x, y in zip(sorted(а), sorted(б)))


ЕДНО_ЧИСЛО = re.compile(r"(?<![\d.,x×х])(\d{2,4})\s*(см|cm|мм|mm)\b", re.I)


def числа_в_името(name: str) -> tuple[float, ...]:
    """Всички размери в името, в мм — и верига „135x245", и самотно „60см"."""
    верига = dims_from_name(name) or ()
    самотни = tuple(float(m.group(1)) * (10.0 if m.group(2).lower() in ("см", "cm") else 1.0)
                    for m in ЕДНО_ЧИСЛО.finditer(name or ""))
    return tuple(верига) + самотни


def противоречие(html: str, name: str) -> str | None:
    """Казва ли страницата два различни размера — и на кой да се вярва.

    Home Max пише размера и в таблица, и в описанието, и в името, и
    понякога те се разминават: шкафът за мивка TOTAL „60см" има в
    таблицата ширина 90, а в описанието 60×47×82. Връща ``None``, ако
    няма противоречие или таблицата е потвърдена от името; иначе — защо
    таблицата не бива да се ползва."""
    по_етикет = labelled(html)
    свободно = from_free_text(html)
    if len(по_етикет) != 3 or not свободно:
        return None
    таблица = (по_етикет["width"], по_етикет["depth"], по_етикет["height"])
    if _същите(таблица, свободно):
        return None
    от_името = числа_в_името(name)
    def потвърдено(размери) -> bool:
        return any(abs(ч - р) <= 3.0 for ч in от_името for р in размери)
    if потвърдено((таблица[0],)) and not потвърдено(свободно):
        return None
    if потвърдено(свободно) and not потвърдено((таблица[0],)):
        return (f"таблицата казва {таблица[0]:.0f}×{таблица[1]:.0f}×{таблица[2]:.0f}, "
                f"а името и описанието — {'×'.join(f'{v:.0f}' for v in свободно)}")
    return (f"страницата си противоречи: таблица {таблица[0]:.0f}×{таблица[1]:.0f}×{таблица[2]:.0f}, "
            f"описание {'×'.join(f'{v:.0f}' for v in свободно)}")


def size_source(html: str, name: str, size_mm) -> str:
    """Откъде са размерите на реда: ключ от `ПРОИЗХОД`.

    Не се гадае — сравнява се записаното в каталога с онова, което
    страницата и името наистина казват."""
    if size_mm is None:
        return "оценка"
    по_етикет = labelled(html)
    if len(по_етикет) == 3 and all(
            abs(по_етикет[ос] - стойност) <= max(3.0, 0.015 * стойност)
            for ос, стойност in zip(("width", "depth", "height"), size_mm)):
        return "страница"
    # „Размери (В х Ш х Д см): 181 x 54.5 x 61" — осите са казани в скобите
    подредени = по_реда_на_осите(html)
    if len(подредени) == 3 and all(
            abs(подредени[ос] - стойност) <= max(3.0, 0.015 * стойност)
            for ос, стойност in zip(("width", "depth", "height"), size_mm)):
        return "страница"
    свободно = from_free_text(html)
    if свободно and _същите(свободно, size_mm):
        return "описание"
    # числата са в името без мярка, а описанието ги пише с „мм"
    мярка = _мярка_на_страницата(html, name)
    от_името = обем_от_името(name)
    if от_името and мярка in ("мм", "mm"):
        от_името = tuple(v / 10.0 for v in от_името)
        if _същите(от_името, size_mm):
            return "описание"
    if от_името and _същите(от_името, size_mm):
        return "име"
    # поне две от трите числа са от името; третото (дебелина на плат,
    # дълбочина на диплите) е оценка
    съвпадат = {i for ч in числа_в_името(name)
                for i, с in enumerate(size_mm) if abs(ч - с) <= 3.0}
    if len(съвпадат) >= 2:
        return "име"
    return "оценка"

