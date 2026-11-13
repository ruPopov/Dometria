"""Каталогът за хората (08.11.2026): същите продукти, подредени за разглеждане.

Нищо тук не измисля данни. Всичко е от `data/catalogue.json` и казва откъде е:

* **стая и вид** — от вида на продукта (`category`), по таблицата `ГРУПИ`;
  детските — и от `rooms`;
* **марка** — само ако името на магазина я съдържа (Eglo, Osram, Cersanit…);
  собствените марки на JYSK нямат отделна марка — продавачът е JYSK;
* **материал и цвят** — разчетени от името на продукта в магазина, с думата,
  по която са познати; където името не казва нищо — празно, не предположено;
* **размерите** — `проверени`, ако са от страницата, името или описанието в
  магазина; `оценка`, ако са сметнати по вида (`size_from == "оценка"`);
* **цената** — с датата на проверка; след `ОСТАРЯЛА_СЛЕД_ДНИ` се казва, че
  може да е остаряла — цените не се обновяват на живо;
* **3D моделът** — всеки потвърден продукт има модел, направен от Dometria
  по размерите (и по снимката, където я има); не е модел от производителя;
* **„последно добавени“** — по реда в каталога (новите се добавят най-отдолу);
* **„препоръчани“** — използваните в примерния апартамент, после с най-пълни
  данни. Няма продажби, оценки и отзиви — и не се показват.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from core.catalogue import Catalogue, Item

ROOT = Path(__file__).resolve().parent.parent
КОЛЕКЦИИ = ROOT / "data" / "collections.json"
ОСТАРЯЛА_СЛЕД_ДНИ = 45

# група (стая) → вид → подгрупа. Редът е редът в менюто.
ГРУПИ: dict[str, dict] = {
    "living": {"name": "Дневна", "kinds": {
        "sofa": "Дивани", "armchair": "Кресла", "ottoman": "Табуретки и пейки", "coffee_table": "Холни маси",
        "side_table": "Масички", "tv_stand": "ТВ шкафове", "tv": "Телевизори", "rug": "Килими",
        "air_conditioner": "Климатици", "heater": "Отоплителни уреди", "vacuum": "Прахосмукачки",
        "cushion": "Възглавници", "throw": "Одеяла", "curtain": "Завеси", "blind": "Щори"}},
    "bedroom": {"name": "Спалня", "kinds": {
        "bed": "Легла", "nightstand": "Нощни шкафчета", "wardrobe": "Гардероби", "desk": "Бюра и тоалетки"}},
    "kitchen": {"name": "Кухня и трапезария", "kinds": {
        "kitchen_run": "Долни шкафове", "kitchen_upper": "Горни шкафове", "kitchen_sink": "Мивки",
        "faucet": "Смесители", "fridge": "Хладилници", "stove": "Печки", "oven": "Фурни", "hob": "Плотове",
        "hood": "Абсорбатори", "dishwasher": "Съдомиялни", "microwave": "Микровълнови",
        "coffee_machine": "Кафемашини", "dining_table": "Трапезни маси", "chair": "Столове", "bar_stool": "Бар столове"}},
    "bathroom": {"name": "Баня", "kinds": {
        "shower": "Душ кабини", "shower_screen": "Паравани", "shower_set": "Душ системи", "bathtub": "Вани",
        "vanity": "Шкафове с умивалник", "bath_cabinet": "Шкафове за баня", "sink": "Умивалници",
        "basin_faucet": "Смесители", "toilet": "Тоалетни", "towel_rail": "Лири", "washer": "Перални",
        "dryer": "Сушилни", "water_heater": "Бойлери"}},
    "hallway": {"name": "Антре", "kinds": {
        "shoe_rack": "Шкафове и пейки за обувки", "coat_rack": "Закачалки", "mirror": "Огледала"}},
    "storage": {"name": "Съхранение", "kinds": {"cabinet": "Шкафове, скринове и етажерки"}},
    "lighting": {"name": "Осветление", "kinds": {
        "ceiling_lamp": "Полилеи и пендели", "sconce": "Аплици и спотове", "floor_lamp": "Лампиони",
        "downlight": "Луни за вграждане", "track": "Релси", "track_spot": "Спотове за релса"}},
    "decor": {"name": "Декорация", "kinds": {
        "wall_art": "Картини и рамки", "vase": "Вази", "plant": "Растения", "plant_small": "Растения",
        "tray": "Подноси", "bowl": "Купи", "books": "Книги"}},
}
ДРУГИ = "other"
ВИД_КЪМ_ГРУПА = {вид: група for група, г in ГРУПИ.items() for вид in г["kinds"]}

# Марки, които се срещат в имената на продуктите. Само тези — не се гадае.
МАРКИ = ("Eglo", "Osram", "Vivalux", "Rabalux", "Searchlight", "Brilliant", "Aca Lighting", "Aca Lightning",
         "Just Light", "Globo", "Smarter", "Krono", "EGGER", "Optonica", "Cersanit", "Inter Ceramic", "Camargue",
         "Mixomat", "Admiral", "Arielli", "Hansa", "Kumtel", "ProArt", "Styler", "Ksanti")
ПРОДАВАЧИ = {"bauhaus.bg": "Bauhaus", "onlinemebeli": "Onlinemebeli", "jysk": "JYSK", "home max": "Home Max"}

# Цветове и материали — думите от имената (основата на думата, без окончания)
ЦВЕТОВЕ = [
    ("white", "Бял", r"бял|бяла|бяло|бели|white"),
    ("black", "Черен", r"черен|черна|черно|черни|black|венге"),
    ("grey", "Сив", r"сив|сива|сиво|сиви|светлосив|тъмносив|графит|антрацит|grey|gray|graphit"),
    ("beige", "Бежов и пясък", r"бежов|бежова|бежово|беж\b|пясък|пясъчен|крем|кремав|капучино|травертин|траверт"),
    ("brown", "Кафяв", r"кафяв|кафява|кафяво|орех|венге|тъмна дървесина"),
    ("wood", "Натурално дърво", r"дъб|натурал|дървесина|бамбук|ратан|бук\b|ясен|сонома|пучини|небраска|уестминстър"),
    ("green", "Зелен", r"зелен|зелена|зелено|маслина|тъмнозелен|green"),
    ("gold", "Месинг и злато", r"месинг|златист|gold"),
    ("silver", "Хром и сребро", r"хром|инокс|сребрист|алпака|silver"),
]
МАТЕРИАЛИ = [
    ("wood", "Дърво", r"дъб|дървесина|дърво|масив|фурнир|орех|бук\b|ясен"),
    ("board", "ПДЧ и МДФ", r"мдф|mdf|пдч|меламин"),
    ("rattan", "Ратан и бамбук", r"ратан|бамбук|палмови листа"),
    ("metal", "Метал", r"метал|стомана|хром|месинг|инокс|алпака|алуминий"),
    ("glass", "Стъкло", r"стъкло|стъклен|огледало"),
    ("fabric", "Текстил", r"текстил|плат|плюш|полар|кадифе|букле|лен\b|памук"),
    ("velvet", "Кадифе", r"кадифе"),
    ("ceramic", "Керамика и порцелан", r"порцелан|керамик|ceramic|гранитогрес|фаянс"),
    ("stone", "Камък и мрамор", r"мрамор|камък|травертин|синтерован"),
]


def продавач(shop: str | None) -> str | None:
    if not shop:
        return None
    return ПРОДАВАЧИ.get(shop.strip().lower(), shop.strip())


def марка(име: str) -> str | None:
    for м in МАРКИ:
        if re.search(rf"(?<![\w]){re.escape(м)}(?![\w])", име, re.I):
            return "Aca Lighting" if м == "Aca Lightning" else м
    return None


def от_името(име: str, таблица) -> list[dict]:
    """Кои цветове или материали казва името — и с коя дума."""
    малко = име.lower()
    out = []
    for код, етикет, шаблон in таблица:
        м = re.search(rf"(?<![а-яa-z])(?:{шаблон})", малко)
        if м:
            out.append({"id": код, "name": етикет, "word": м.group(0)})
    return out


def група_на(item: Item) -> tuple[str, str]:
    """(група, подгрупа) — детските са и в „Детска стая“ като стая, не като група."""
    група = ВИД_КЪМ_ГРУПА.get(item.category, ДРУГИ)
    подгрупа = ГРУПИ[група]["kinds"][item.category] if група in ГРУПИ else "Други"
    return група, подгрупа


def стаи_на(item: Item, група: str) -> list[str]:
    """В кои стаи отива — за филтъра „Стая“. От групата и от `rooms` на продукта."""
    стаи = {"living": ["living"], "bedroom": ["bedroom"], "kitchen": ["kitchen"], "bathroom": ["bathroom"],
            "hallway": ["hallway"], "storage": ["living", "bedroom"], "lighting": [], "decor": ["living", "bedroom"]}.get(група, [])
    if item.category == "mirror":
        стаи = ["hallway", "bathroom", "bedroom"]
    if item.category == "desk":
        стаи = ["bedroom"]
    for r in item.rooms or []:
        if r not in стаи:
            стаи.append(r)
    return стаи


def размерите(item: Item) -> dict:
    оценка = item.size_from == "оценка"
    return {"verified": not оценка, "source": item.size_from,
            "label": {"страница": "от страницата на магазина", "име": "от името в магазина",
                      "описание": "от описанието в магазина", "оценка": "оценка по вида — не са от магазина",
                      "ръчно": "въведени ръчно"}
            .get(item.size_from, item.size_from)}


def пълнота(item: Item, днес: date | None = None) -> dict:
    """Кое е налице, кое липсва и кое е оценка — за статуса на продукта."""
    p = item.product
    липсват = [поле for поле, има in (
        ("name", bool(p and p.name)), ("price", bool(p and p.price)), ("currency", bool(p and p.currency)),
        ("url", bool(p and p.url)), ("shop", bool(p and p.shop)), ("image", bool(p and p.image)),
        ("dimensions", bool(item.target_mm and all(item.target_mm))), ("category", bool(item.category)),
        ("model", bool(item.built))) if not има]
    оценени = ["dimensions"] if item.size_from == "оценка" else []
    днес = днес or date.today()
    проверена = p.checked_on if p else None
    дни = (днес - проверена).days if проверена else None
    return {"missing": липсват, "estimated": оценени,
            "status": "complete" if not липсват and not оценени else "partial",
            "price_checked": проверена.isoformat() if проверена else None,
            "price_age_days": дни, "price_outdated": дни is None or дни > ОСТАРЯЛА_СЛЕД_ДНИ}


def модел(item: Item) -> dict | None:
    if not item.built or not item.model:
        return None
    return {"entry": f"/api/catalogue/entry/{item.id}",     # моделът с мащаба и посоката — както в огледа
            "made_by": "dometria",
            "note": "3D модел, направен от Dometria по размерите на продукта — не е от производителя"}


def в_демото(demo_dir: Path | None) -> set[str]:
    """Кои продукти са в примерния апартамент (който и да е стил)."""
    if demo_dir is None:
        return set()
    try:
        m = json.loads((demo_dir / "model.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {i.get("item_id") for s in m.get("styles", {}).values() for i in s.get("items", []) if i.get("item_id")}


def продукт_за_каталога(item: Item, ред: int, демо: set[str], днес: date | None = None) -> dict:
    from core.site import продукт

    out = продукт(item)
    група, подгрупа = група_на(item)
    име = out["name"] or ""
    out.update({
        "shop": продавач(out["shop"]),
        "brand": марка(име),
        "group": група, "subgroup": подгрупа,
        "rooms": стаи_на(item, група),
        "colours": от_името(име, ЦВЕТОВЕ),
        "materials": от_името(име, МАТЕРИАЛИ),
        "dimensions": размерите(item),
        "data": пълнота(item, днес),
        "model": модел(item),
        "added_order": ред,
        "in_demo": item.id in демо,
        "kind": "retailer",           # всички в каталога са продукти от магазини; декорът на Dometria не е тук
    })
    return out


def колекции(продукти: dict[str, dict]) -> list[dict]:
    """Колекциите от `data/collections.json` — само с продуктите, които ги има."""
    try:
        данни = json.loads(КОЛЕКЦИИ.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for к in данни.get("collections", []):
        ids = [i for i in к["items"] if i in продукти]
        if len(ids) >= 3:
            out.append({**{k: v for k, v in к.items() if k != "items"}, "items": ids,
                        "total": round(sum(продукти[i]["price"] or 0 for i in ids), 2)})
    return out


_кеш: dict = {}


def _печат(path: Path | None) -> int:
    try:
        return path.stat().st_mtime_ns if path else 0
    except OSError:
        return 0


def за_каталога(catalogue: Catalogue, demo_dir: Path | None = None, днес: date | None = None) -> dict:
    """С кеш: едно и също, докато не се сменят каталогът, демото, колекциите или денят."""
    ключ = (id(catalogue), len(catalogue.items), _печат(demo_dir / "model.json" if demo_dir else None),
            _печат(КОЛЕКЦИИ), (днес or date.today()).isoformat())
    if _кеш.get("ключ") != ключ:
        _кеш.update(ключ=ключ, данни=_за_каталога(catalogue, demo_dir, днес))
    return _кеш["данни"]


def _за_каталога(catalogue: Catalogue, demo_dir: Path | None = None, днес: date | None = None) -> dict:
    демо = в_демото(demo_dir)
    редове = [продукт_за_каталога(i, n, демо, днес)
              for n, i in enumerate(catalogue.items) if i.confirmed and i.built]
    по_id = {р["id"]: р for р in редове}
    групи = []
    for код, г in ГРУПИ.items():
        подгрупи = {}
        for р in редове:
            if р["group"] == код:
                подгрупи.setdefault(р["subgroup"], []).append(р["category"])
        if подгрупи:                     # само групите с продукти
            групи.append({"id": код, "name": г["name"], "count": sum(1 for р in редове if р["group"] == код),
                          "subgroups": [{"name": n, "categories": sorted(set(c)), "count": len(c)}
                                        for n, c in подгрупи.items()]})
    if any(р["group"] == ДРУГИ for р in редове):
        групи.append({"id": ДРУГИ, "name": "Други", "count": sum(1 for р in редове if р["group"] == ДРУГИ),
                      "subgroups": [{"name": "Други", "categories": sorted({р["category"] for р in редове if р["group"] == ДРУГИ}),
                                     "count": sum(1 for р in редове if р["group"] == ДРУГИ)}]})
    return {"products": редове, "groups": групи, "collections": колекции(по_id),
            "outdated_after_days": ОСТАРЯЛА_СЛЕД_ДНИ}
