"""Размерите на продукта — от кой ред на страницата и доколко са сигурни.

Размерът е най-важното в реда: по него предметът влиза или не влиза в
стаята. Затова тук нищо не се взима на доверие и нищо не се измисля.
Всяко намерено число е **кандидат** с източник и увереност:

======================  ========  ===========================================
източник                увереност  пример
======================  ========  ===========================================
``json_ld``             0.97      ``"width": {"value": 220, "unitCode": "CMT"}``
``product_specifications`` 0.95   ``|Ширина|220 см|`` в таблицата
``ordered_label``       0.93      ``Размери (ШxДxВ): 220 x 95 x 82 см``
``labelled_text``       0.88      ``W: 220 cm``, ``220 cm width``, ``ширина 220 см``
``lettered_chain``      0.90      ``W 220 × D 95 × H 82 cm``, ``Ш120 x Д60 x В75``
``chain_text``          0.70      ``220 × 95 × 82 cm`` — без букви: редът е догадка
``product_name``        0.75      ``Килим MOGOP 140x200 см``
======================  ========  ===========================================

Числата до „опаковка", „packaging", „кашон" не са на продукта и се
прескачат. Два независими източника, които казват едно и също, вдигат
увереността; два, които си противоречат, я свалят и редът иска човек.

``verified`` е вярно само когато трите оси са обявени (нито една не е
приета) и увереността е поне ``VERIFIED_FROM``. Липсваща ос остава
``None`` — в ``missing`` — и не се попълва.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from core.dims import dims_from_name
from core.specs import _plain, from_json_ld, from_table, по_реда_на_осите

AXES = ("width", "depth", "height")
VERIFIED_FROM = 0.9
MIN_MM, MAX_MM = 10.0, 6000.0

# ---- единиците --------------------------------------------------------------

UNIT = r"(?:mm|мм|cm|см|m|м)\b"
TO_MM = {"mm": 1.0, "мм": 1.0, "cm": 10.0, "см": 10.0, "m": 1000.0, "м": 1000.0}
NUM = r"(\d{1,4}(?:[.,]\d{1,2})?)"
SEP = r"\s*[x×хX*]\s*"

# Кои думи коя ос са — български и английски. „Дължина/length" е спорна:
# при легло е дълбочината, при диван и вана — дългата страна до стената.
WORDS = {
    "width": ("ширина", "широчина", "width", "breite"),
    "depth": ("дълбочина", "depth", "tiefe"),
    "height": ("височина", "height", "höhe"),
    "length": ("дължина", "length", "länge"),
    "diameter": ("диаметър", "диаметар", "diameter", "ø", "⌀"),
}
LETTERS = {"w": "width", "ш": "width", "b": "width",
           "d": "depth", "д": "depth", "l": "length",
           "h": "height", "в": "height", "г": "height"}

# Опаковката не е продуктът.
PACKAGING = re.compile(r"опаков|пакет|кашон|колет|packag|shipping|box dimensions|carton|"
                       r"транспорт", re.I)
PACKAGING_WINDOW = 80

# Видовете, чиято дълга страна е до стената: там „дължина" е ширината.
# Масите не са тук: каталогът пише осите им както ги пише магазинът
# („Ш80 x Д120"), а подредбата сама решава как застава масата.
LONG_ALONG_WALL = {"sofa", "bathtub", "cabinet", "tv_stand", "wardrobe",
                   "vanity", "bench", "kitchen_run", "shoe_rack", "bath_cabinet"}


@dataclass
class DimensionCandidate:
    """Едно четене на страницата: осите, които казва, и откъде е."""

    values: dict[str, float]            # ос → мм
    source: str
    confidence: float
    raw: str = ""
    parts: list[dict] = field(default_factory=list)    # комплект: частите му

    def complete(self) -> bool:
        return all(self.values.get(a) for a in AXES)


@dataclass
class DimensionResult:
    """Решението: трите оси (или None), източникът, увереността и защо."""

    width: float | None = None
    depth: float | None = None
    height: float | None = None
    unit: str = "mm"
    source: str = ""
    confidence: float = 0.0
    verified: bool = False
    missing: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    candidates: list[DimensionCandidate] = field(default_factory=list)
    parts: list[dict] = field(default_factory=list)

    @property
    def size(self) -> tuple[float, float, float] | None:
        if None in (self.width, self.depth, self.height):
            return None
        return (self.width, self.depth, self.height)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["candidates"] = [asdict(c) for c in self.candidates]
        return d


def _mm(number: str, unit: str | None, default_unit: str | None = None) -> float | None:
    value = float(number.replace(",", "."))
    unit = (unit or default_unit or "").lower()
    if not unit:
        # без мярка: сантиметри, освен ако числото е прекалено голямо за тях
        unit = "mm" if value > 300 else "cm"
    mm = value * TO_MM.get(unit, 10.0)
    return round(mm, 1) if MIN_MM <= mm <= MAX_MM else None


def _packaging_near(text: str, start: int) -> bool:
    """„Опаковка" точно преди числата — между думата и тях няма други числа
    (иначе думата е казана за по-ранните)."""
    преди = text[max(0, start - PACKAGING_WINDOW):start]
    думи = list(PACKAGING.finditer(преди))
    return bool(думи) and not re.search(r"\d", преди[думи[-1].end():])


def _axis_of(word: str) -> str | None:
    word = word.lower()
    for axis, words in WORDS.items():
        if any(word.startswith(w) for w in words):
            return axis
    return None


# ---- четците ---------------------------------------------------------------

_WORD = "|".join(sorted({w for ws in WORDS.values() for w in ws if len(w) > 2}, key=len, reverse=True))
# „Ширина: 220 см", „W: 220 cm", „Width (cm) 220", „ширина 220"
LABEL_FIRST = re.compile(
    rf"\b({_WORD}|[WDHLШДВ])\b\.?\s*(?:\(\s*({UNIT})\s*\))?\s*[:=|\-–]?\s*{NUM}\s*({UNIT})?", re.I)
# „220 cm width", „95 см дълбочина"
NUMBER_FIRST = re.compile(rf"{NUM}\s*({UNIT})\s*(?:in\s+)?({_WORD})\b", re.I)
# „W 220 × D 95 × H 82 cm", „Ш120 x Д60 x В75 см", „220(W) x 95(D) x 82(H) cm"
LETTERED = re.compile(
    rf"\b([WDHLШДВГB])\s*[:.]?\s*{NUM}\s*({UNIT})?{SEP}([WDHLШДВГB])\s*[:.]?\s*{NUM}\s*({UNIT})?"
    rf"(?:{SEP}([WDHLШДВГB])\s*[:.]?\s*{NUM})?\s*({UNIT})?", re.I)
# „220 × 95 × 82 cm" — три числа, редът не е обявен
CHAIN = re.compile(rf"(?<![\d.,]){NUM}{SEP}{NUM}{SEP}{NUM}\s*({UNIT})?", re.I)


def labelled_text(text: str) -> DimensionCandidate | None:
    """Ос по име: „W: 220 cm", „Ширина 220 см", „220 cm width"."""
    values: dict[str, float] = {}
    raw = []
    for found in LABEL_FIRST.finditer(text):
        word = found.group(1)
        axis = LETTERS.get(word.lower()) if len(word) == 1 else _axis_of(word)
        if axis is None or axis in values or _packaging_near(text, found.start()):
            continue
        # единична буква е ос само ако след нея има мярка („H 82 cm"), иначе
        # е част от модел („D 1200")
        if len(word) == 1 and not found.group(4):
            continue
        mm = _mm(found.group(3), found.group(4) or found.group(2))
        if mm:
            values[axis] = mm
            raw.append(found.group(0).strip())
    for found in NUMBER_FIRST.finditer(text):
        axis = _axis_of(found.group(3))
        if axis is None or axis in values or _packaging_near(text, found.start()):
            continue
        mm = _mm(found.group(1), found.group(2))
        if mm:
            values[axis] = mm
            raw.append(found.group(0).strip())
    return DimensionCandidate(values, "labelled_text", 0.88, " · ".join(raw)[:200]) if values else None


def lettered_chain(text: str) -> DimensionCandidate | None:
    """Верига с букви: редът на осите е написан до числата."""
    for found in LETTERED.finditer(text):
        if _packaging_near(text, found.start()):
            continue
        g = found.groups()
        unit = g[8] or g[5] or g[2]
        pairs = [(g[0], g[1], g[2]), (g[3], g[4], g[5])] + ([(g[6], g[7], unit)] if g[6] else [])
        values = {}
        for letter, number, own_unit in pairs:
            axis = LETTERS.get(letter.lower())
            mm = _mm(number, own_unit or unit)
            if axis and mm and axis not in values:
                values[axis] = mm
        if len(values) >= 2:
            return DimensionCandidate(values, "lettered_chain", 0.90, found.group(0).strip())
    return None


def plain_chain(text: str) -> DimensionCandidate | None:
    """Три числа без букви — първото ширина, второто дълбочина, третото
    височина. Най-честият ред в каталозите, но само ред: увереност 0.7."""
    for found in CHAIN.finditer(text):
        if _packaging_near(text, found.start()) or not found.group(4):
            continue
        nums = [_mm(found.group(k), found.group(4)) for k in (1, 2, 3)]
        if all(nums):
            return DimensionCandidate(dict(zip(AXES, nums)), "chain_text", 0.70, found.group(0).strip())
    return None


# Комплект: „Бюфет Ш132 x В88 x Дълб.43 см Надстройка Ш132 x В111 x Дълб.36 см"
_ОС = r"(Ш|W|В|H|Дълб\.?|Дълж\.?|Д|D|L)"
ЧАСТ = re.compile(rf"([А-Яа-яA-Za-z][А-Яа-яA-Za-z\- ]{{2,30}}?)\s*[:\-–]?\s*"
                  rf"{_ОС}\s*[:.]?\s*{NUM}{SEP}{_ОС}\s*[:.]?\s*{NUM}{SEP}{_ОС}\s*[:.]?\s*{NUM}\s*({UNIT})?", re.I)
_БУКВА = {"ш": "width", "w": "width", "в": "height", "h": "height", "д": "depth", "дълб": "depth",
          "d": "depth", "дълж": "length", "l": "length"}
# горната част стои върху долната — височините се събират
НАДСТРОЙКА = re.compile(r"надстрой|горн[аи] част|горен модул|витрина|hutch|top unit|upper", re.I)


def composite_parts(text: str) -> DimensionCandidate | None:
    """Комплект от части една върху друга („бюфет + надстройка"): общият
    габарит е най-широкото и най-дълбокото, а височините се събират.
    Страницата често дава в таблицата размера само на едната част."""
    части = []
    for m in ЧАСТ.finditer(text):
        label = m.group(1).strip().split()[-1]
        g = m.groups()
        оси = {}
        for букви, число in ((g[1], g[2]), (g[3], g[4]), (g[5], g[6])):
            ос = _БУКВА.get(букви.lower().rstrip("."))
            mm = _mm(число, g[7])
            if ос and mm:
                оси[ос] = mm
        if "length" in оси and "depth" not in оси:
            оси["depth"] = оси.pop("length")
        if all(a in оси for a in AXES) and not any(p["label"].lower() == label.lower() for p in части):
            части.append({"label": label, **{a: оси[a] for a in AXES}, "raw": m.group(0).strip()})
    if len(части) < 2:
        return None
    горни = [p for p in части if НАДСТРОЙКА.search(p["label"])]
    еднакви_ширини = max(p["width"] for p in части) - min(p["width"] for p in части) <= 0.03 * max(p["width"] for p in части)
    if not горни and not еднакви_ширини:
        return None                          # отделни предмети в комплект — не са една мебел
    values = {"width": max(p["width"] for p in части), "depth": max(p["depth"] for p in части),
              "height": round(sum(p["height"] for p in части), 1)}
    raw = " + ".join(f"{p['label']} {p['width'] / 10:.0f}×{p['depth'] / 10:.0f}×{p['height'] / 10:.0f}"
                     for p in части) + " — една върху друга"
    return DimensionCandidate(values, "composite_parts", 0.9, raw, части)


def _resolve_length(values: dict[str, float], category: str) -> dict[str, float]:
    """„Дължина" и „диаметър" → ширина/дълбочина според вида."""
    values = dict(values)
    if "diameter" in values:
        d = values.pop("diameter")
        values.setdefault("width", d)
        values.setdefault("depth", d)
    if "length" in values:
        length = values.pop("length")
        if category == "bed" or category not in LONG_ALONG_WALL:
            if "depth" not in values:
                values["depth"] = length
            elif "width" not in values:
                values["width"] = length
        else:
            # дългата страна е до стената; обявената „ширина" е тогава дълбочината
            if "width" in values and "depth" not in values:
                values["depth"] = min(values["width"], length)
                values["width"] = max(values["width"], length)
            else:
                values.setdefault("width", length)
    values = {a: v for a, v in values.items() if a in AXES}
    # вана 170 × 80: магазинът пише „дължина 170, ширина 80" и таблицата
    # слага дължината в дълбочината — при тези видове дългата страна е до стената
    if category in LONG_ALONG_WALL and values.get("depth", 0) > values.get("width", 1e9):
        values["width"], values["depth"] = values["depth"], values["width"]
    return values


def _agree(a: float, b: float, tolerance: float = 0.02) -> bool:
    return abs(a - b) <= tolerance * max(a, b) + 5.0


def candidates(html: str, name: str = "", category: str = "") -> list[DimensionCandidate]:
    """Всички четения на страницата — от най-надеждното надолу."""
    text = _plain(html)
    out: list[DimensionCandidate] = []
    ld = from_json_ld(html)
    if ld:
        out.append(DimensionCandidate(ld, "json_ld", 0.97, "application/ld+json"))
    table = from_table(html)
    if table:
        out.append(DimensionCandidate(table, "product_specifications", 0.95, "таблица със спецификации"))
    ordered = по_реда_на_осите(html)
    if ordered:
        out.append(DimensionCandidate(ordered, "ordered_label", 0.93, "размери с обявен ред на осите"))
    комплект = composite_parts(text)
    if комплект:
        out.append(комплект)
    for reader in (lettered_chain, labelled_text, plain_chain):
        found = reader(text)
        if found:
            out.append(found)
    if name:
        from_name = dims_from_name(name)
        if from_name and len(from_name) == 3:
            out.append(DimensionCandidate(dict(zip(AXES, from_name)), "product_name", 0.75, name))
    for c in out:
        c.values = _resolve_length(c.values, category)
    return [c for c in out if c.values]


def resolve(cands: list[DimensionCandidate]) -> DimensionResult:
    """Решението: по оси, от най-надеждния източник, с проверка за
    съгласие. Нищо не се допълва от въображение."""
    result = DimensionResult(candidates=cands)
    if not cands:
        result.missing = list(AXES)
        result.notes.append("страницата не обявява размери")
        return result
    ordered = sorted(cands, key=lambda c: -c.confidence)
    # пълното четене от надежден източник бие парчетата
    best = next((c for c in ordered if c.complete()), None)
    # комплект: ако най-надеждното четене е размерът само на една от частите
    # (таблицата на JYSK дава надстройката), габаритът е този на целия комплект
    комплект = next((c for c in cands if c.source == "composite_parts"), None)
    if комплект is not None:
        result.parts = комплект.parts
        една_част = best is not None and best is not комплект and any(
            all(_agree(best.values[a], p[a]) for a in AXES) for p in комплект.parts)
        if best is None or една_част:
            if една_част:
                result.notes.append(f"{best.source} дава размерите само на една част ({best.raw}); "
                                    f"габаритът е на целия комплект: {комплект.raw}")
            best = комплект
    chosen: dict[str, tuple[float, DimensionCandidate]] = {}
    if best is not None:
        chosen = {a: (best.values[a], best) for a in AXES}
    else:
        for c in ordered:
            for a in AXES:
                if a not in chosen and c.values.get(a):
                    chosen[a] = (c.values[a], c)
    for a in AXES:
        if a in chosen:
            setattr(result, a, chosen[a][0])
        else:
            result.missing.append(a)
    used = {id(c) for _, c in chosen.values()}
    sources = [c for c in ordered if id(c) in used]
    result.source = "+".join(dict.fromkeys(c.source for c in sources))
    confidence = min(c.confidence for c in sources) if sources else 0.0

    # съгласие и противоречие с другите четения
    others = [c for c in ordered if id(c) not in used]
    agreeing = 0
    против: list[DimensionCandidate] = []
    for c in others:
        shared = [a for a in AXES if c.values.get(a) and a in chosen]
        if not shared:
            continue
        if result.parts and any(all(_agree(c.values[a], part[a]) for a in shared if a in part)
                                for part in result.parts):
            continue                # размерът на една от частите на комплекта — не противоречи
        if all(_agree(c.values[a], chosen[a][0]) for a in shared):
            agreeing += 1
        elif sorted(round(c.values[a]) for a in shared) == sorted(round(chosen[a][0]) for a in shared) \
                or sorted(round(v) for v in c.values.values()) == sorted(round(v) for v, _ in chosen.values()):
            agreeing += 1           # същите числа в друг ред — осите са разменени, не противоречат
        elif c.confidence >= 0.85:
            против.append(c)
    # Непълно четене, което противоречи, не бие пълно и потвърдено от друг
    # източник: JYSK обявява за машините размера на матрака (140×200), а
    # таблицата и текстът казват рамката 154×216×101.
    conflicting = 0
    for c in против:
        if not c.complete() and agreeing >= 1 and best is not None:
            result.notes.append(f"{c.source} казва друго ({c.raw[:60]}) — пренебрегнато: непълно, "
                                f"а пълното е потвърдено от {agreeing} източник(а)")
            continue
        conflicting += 1
        result.notes.append(f"{c.source} казва друго: {c.raw[:80]}")
    if agreeing:
        confidence = min(0.99, confidence + 0.03 * agreeing)
    if conflicting:
        confidence = min(confidence, 0.5)
    if result.missing:
        confidence = min(confidence, 0.6)
        result.notes.append("липсват: " + ", ".join(result.missing) + " — не се попълват")
    result.confidence = round(confidence, 2)
    result.verified = not result.missing and not conflicting and confidence >= VERIFIED_FROM
    if result.source.startswith("composite_parts"):
        # сборът не е обявен — изведен е; потвърждава човекът
        result.verified = False
        result.confidence = min(result.confidence, 0.85)
        result.notes.append("габаритът е сбор от частите — потвърди го")
    return result


def extract_dimensions(html: str, name: str = "", category: str = "") -> DimensionResult:
    return resolve(candidates(html, name, category))
