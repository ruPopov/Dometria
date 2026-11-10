"""Бюджетът: обзавеждане, което се събира в сумата, и същият апартамент с други суми.

Цената на един и същ вид почти не мени сметката: в каталога диванът е
между 225 и 285 €, а с най-евтините продукти за всяко място примерният
апартамент излиза 7400 €, с най-скъпите — 8000 €. Сметката се мени от това
колко неща влизат: само необходимото (легло, гардероб, кухня, баня, лампи
на тавана) или и креслото, масичките, килимите, стенните лампи и картините.
Затова бюджетът се нагласява така:

1. Три пълни обзавеждания — с най-скъпите, с подбраните по стила и с
   най-евтините продукти за всяко място (`furnish(..., цени=…)`). Взима се
   първото, което се побира в сумата.
2. Не се ли побира и най-евтиното — от него се махат предмети по ред от
   по-малко нужното към по-нужното (`РАНГ`: декор с цена, допълнителна
   светлина, удобства), по-скъпите първо, докато сметката влезе в сумата.
   После се връщат махнатите, които пак се побират — по-нужните и
   по-евтините първо. Необходимото не се маха: ако и то не се побира,
   остава само то и бюджетът е отбелязан като недостигащ.

Предмет, който стои върху махнат (възглавницата на креслото, телевизорът
на шкафа), се маха с него и се връща само с него.

Сравнението в огледа е с няколко суми между най-малката (само
необходимото) и най-голямата (пълно, най-скъпите) за този апартамент —
закръглени, без повторения — и сумата на човека.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import Point

from core.catalogue import Catalogue
from core.furnish import Placement, furnish
from core.schema import Project

# Колко е нужен един вид: 1 — махат се първи; всичко, което не е тук, е 5
# (необходимото: легло, гардероб, диван, маса и столове, кухня и уреди,
# баня, лампите на тавана) и не се маха.
РАНГ = {
    # декор с цена
    "wall_art": 1, "vase": 1, "plant": 1, "plant_small": 1, "cushion": 1, "throw": 1,
    "tray": 1, "bowl": 1, "books": 1,
    # допълнителна светлина — таванът свети и без нея
    "sconce": 2, "floor_lamp": 2, "track": 2, "track_spot": 2,
    # удобства
    "ottoman": 3, "side_table": 3, "armchair": 3, "rug": 3, "desk": 3, "cabinet": 3,
    "coat_rack": 3, "shoe_rack": 3, "tv": 3, "towel_rail": 3, "bath_cabinet": 3,
    # почти необходимото
    "coffee_table": 4, "tv_stand": 4, "nightstand": 4, "mirror": 4, "curtain": 4, "blind": 4,
}
НЕОБХОДИМО = 5
# Таванните тела висят, не стоят върху нещо (и нищо не стои върху тях)
ТАВАННИ = {"ceiling_lamp", "downlight", "track", "track_spot"}
# Колко суми за сравнение и на колко се закръглят
СРАВНЕНИЯ = 4
ЗАКРЪГЛЯНЕ_EUR = 500
# Сумите за избор при качването (web/upload.html) — само примери
ПРИМЕРИ_EUR = (3000, 5000, 8000, 12000)


def ранг(catalogue: Catalogue, placement: Placement) -> int:
    return РАНГ.get(catalogue.get(placement.item_id).category, НЕОБХОДИМО)


def цена(catalogue: Catalogue, placement: Placement) -> float:
    """Цената в евро; без проверена цена — 0 (така е и в сметката на огледа)."""
    from core.build3d import to_eur

    product = catalogue.get(placement.item_id).product
    if product is None or product.price is None:
        return 0.0
    return to_eur(product.price, product.currency)


def сметка(catalogue: Catalogue, placements: list[Placement]) -> float:
    return sum(цена(catalogue, p) for p in placements)


def опори(catalogue: Catalogue, placements: list[Placement]) -> dict[int, int]:
    """Кой върху кого стои: индекс → индекс на опората.

    Предмет над пода, чийто център е в отпечатъка на друг в същата стая и
    който е не по-високо от горната му страна — стои върху него
    (възглавницата на креслото, телевизорът на шкафа). Картините и
    стенните лампи са по-високо от мебелите под тях и не броят. Спотовете
    висят на релсата на стаята."""
    out: dict[int, int] = {}
    for i, p in enumerate(placements):
        категория = catalogue.get(p.item_id).category
        if категория == "track_spot":
            релса = next((j for j, q in enumerate(placements)
                          if q.room_id == p.room_id and catalogue.get(q.item_id).category == "track"), None)
            if релса is not None:
                out[i] = релса
            continue
        if p.elevation_mm < 100 or категория in ТАВАННИ:
            continue
        център = Point(p.centre_mm)
        най, най_горе = None, -math.inf
        for j, q in enumerate(placements):
            if i == j or q.room_id != p.room_id or q.footprint is None \
                    or catalogue.get(q.item_id).category in ТАВАННИ:
                continue
            горе = q.elevation_mm + catalogue.get(q.item_id).height_mm * q.scale_z
            if q.elevation_mm < p.elevation_mm <= горе + 50 and q.footprint.contains(център) and горе > най_горе:
                най, най_горе = j, горе
        if най is not None:
            out[i] = най
    return out


def вмести(catalogue: Catalogue, placements: list[Placement], бюджет: float) -> list[Placement]:
    """Обзавеждането без най-малко нужното, докато сметката влезе в бюджета."""
    опора = опори(catalogue, placements)
    зависими: dict[int, list[int]] = {}
    for i, j in опора.items():
        зависими.setdefault(j, []).append(i)

    def с_зависимите(i: int) -> list[int]:
        out, ред, видени = [], [i], {i}
        while ред:
            k = ред.pop()
            out.append(k)
            for z in зависими.get(k, []):
                if z not in видени:              # без кръг: всеки — веднъж
                    видени.add(z)
                    ред.append(z)
        return out

    цени = [цена(catalogue, p) for p in placements]
    рангове = [ранг(catalogue, p) for p in placements]
    тук = set(range(len(placements)))
    общо = sum(цени)
    махнати: list[int] = []
    for i in sorted((i for i in тук if рангове[i] < НЕОБХОДИМО), key=lambda i: (рангове[i], -цени[i])):
        if общо <= бюджет:
            break
        if i not in тук:
            continue
        for k in с_зависимите(i):
            if k in тук:
                тук.discard(k)
                общо -= цени[k]
                махнати.append(k)
    # връщане: каквото пак се побира — по-нужното и по-евтиното първо;
    # предмет без опората си не се връща
    for i in sorted(махнати, key=lambda i: (-рангове[i], цени[i])):
        if i in тук or (i in опора and опора[i] not in тук):
            continue
        if общо + цени[i] <= бюджет:
            тук.add(i)
            общо += цени[i]
    return [p for i, p in enumerate(placements) if i in тук]


@dataclass
class Вариант:
    сума: float | None            # бюджетът; None — без ограничение
    placements: list[Placement]
    общо: float                   # сметката в евро
    побира: bool                  # сметката е в бюджета (без ограничение — винаги)


def _кръгло(сума: float) -> int:
    return int(math.ceil(сума / ЗАКРЪГЛЯНЕ_EUR) * ЗАКРЪГЛЯНЕ_EUR)


def суми_за_сравнение(най_малко: float, най_много: float) -> list[int]:
    """Няколко кръгли суми от необходимото до пълното с най-скъпите."""
    долу, горе = _кръгло(най_малко), _кръгло(най_много)
    if горе <= долу:
        return [долу]
    стъпка = (горе - долу) / (СРАВНЕНИЯ - 1)
    суми = {долу, горе}
    for k in range(1, СРАВНЕНИЯ - 1):
        суми.add(_кръгло(долу + стъпка * k))
    return sorted(суми)


def варианти(project: Project, catalogue: Catalogue, style: str, бюджет: float | None,
             sources: set[str] | None = None) -> tuple[Вариант, list[Вариант], dict]:
    """Избраният вариант, всички за сравнение (с избрания) и границите.

    Без бюджет избраният е обзавеждането по стила, както досега."""
    основи = {вид: furnish(project, catalogue, style, sources, цени=вид) for вид in ("скъпо", "", "евтино")}
    сметки = {вид: сметка(catalogue, pl) for вид, pl in основи.items()}
    необходимо = вмести(catalogue, основи["евтино"], 0.0)
    граници = {"min_eur": round(сметка(catalogue, необходимо), 2), "max_eur": round(сметки["скъпо"], 2)}

    def за(сума: float | None) -> Вариант:
        if сума is None:
            return Вариант(None, основи[""], сметки[""], True)
        for вид in ("скъпо", "", "евтино"):
            if сметки[вид] <= сума:
                return Вариант(сума, основи[вид], сметки[вид], True)
        pl = вмести(catalogue, основи["евтино"], сума)
        общо = сметка(catalogue, pl)
        return Вариант(сума, pl, общо, общо <= сума + 0.005)

    избран = за(бюджет)
    всички = [избран]
    видени = {_подпис(избран.placements)}
    for сума in суми_за_сравнение(граници["min_eur"], граници["max_eur"]):
        if бюджет is not None and abs(сума - бюджет) <= 0.03 * бюджет:
            continue                                  # почти същата като на човека
        вариант = за(float(сума))
        подпис = _подпис(вариант.placements)
        if подпис in видени:                          # същите мебели — не е друг вариант
            continue
        видени.add(подпис)
        всички.append(вариант)
    всички.sort(key=lambda в: (в.сума is None, в.сума or 0))
    return избран, всички, граници


# Телата, които светят — от тях зависи докладът за осветеността
ЛАМПИ = {"ceiling_lamp", "downlight", "sconce", "floor_lamp", "track", "track_spot"}


def лампов_подпис(catalogue: Catalogue, placements: list[Placement]) -> frozenset:
    """Кои лампи къде са: вариантите с еднакви лампи имат еднакво осветление."""
    return frozenset(ключ(p) for p in placements if catalogue.get(p.item_id).category in ЛАМПИ)


def ключ(p: Placement) -> tuple:
    """Едно и също място с един и същ предмет — в различните варианти."""
    return (p.item_id, p.room_id, round(p.centre_mm[0]), round(p.centre_mm[1]),
            round(p.rotation_deg), round(p.elevation_mm))


def _подпис(placements: list[Placement]) -> frozenset:
    return frozenset(ключ(p) for p in placements)
