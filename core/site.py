"""Данните на уебсайта — извадени от каталога и материалите.

Сайтът не носи нито едно свое число. Броят продукти, магазини и видове и
цените по вид мебел идват от `data/catalogue.json`; цените на квадратен
метър — от `data/materials.json` и `data/lighting.json`. Така страницата не
може да се размине с приложението: смени се каталогът, сменя се и тя.

Сумите на демо апартамента не се показват на сайта — той е пример, а не
оферта; сумите за собствения план се виждат след обработката му.
"""
from __future__ import annotations

import json
from pathlib import Path

from core.catalogue import Catalogue, Item

# Имената на видовете, както ги показва сайтът.
ВИДОВЕ = {
    "sofa": "Диван", "armchair": "Кресло", "ottoman": "Табуретка",
    "coffee_table": "Холна маса", "side_table": "Масичка", "tv": "Телевизор", "hood": "Абсорбатор",
    "tv_stand": "ТВ шкаф", "cabinet": "Шкаф", "rug": "Килим",
    "floor_lamp": "Лампион", "plant": "Растение", "plant_small": "Саксия",
    "vase": "Ваза", "books": "Книги", "wall_art": "Картина",
    "ceiling_lamp": "Полилей", "bed": "Легло", "nightstand": "Нощно шкафче",
    "wardrobe": "Гардероб", "desk": "Бюро", "kitchen_run": "Долен кухненски шкаф",
    "kitchen_upper": "Горен кухненски шкаф", "fridge": "Хладилник",
    "stove": "Готварска печка", "dining_table": "Трапезна маса", "chair": "Стол",
    "kitchen_sink": "Кухненска мивка", "faucet": "Смесител",
    "bar_stool": "Бар стол", "toilet": "Тоалетна", "sink": "Умивалник",
    "shower": "Душ кабина", "bathtub": "Вана", "washer": "Пералня",
    "mirror": "Огледало", "shoe_rack": "Шкаф за обувки", "coat_rack": "Закачалка",
    "cushion": "Възглавница", "throw": "Одеяло", "tray": "Поднос",
    "bowl": "Купа", "sconce": "Аплик", "curtain": "Завеса", "blind": "Щора",
    "downlight": "Луна за вграждане",
    "track": "Релса за осветление", "track_spot": "Спот за релса",
    "oven": "Фурна за вграждане", "hob": "Плот за вграждане",
    "dishwasher": "Съдомиялна", "microwave": "Микровълнова", "coffee_machine": "Кафемашина",
    "dryer": "Сушилня", "water_heater": "Бойлер", "air_conditioner": "Климатик",
    "heater": "Отоплителен уред", "vacuum": "Прахосмукачка",
    "vanity": "Шкаф с умивалник", "bath_cabinet": "Колонен шкаф за баня",
    "shower_screen": "Параван за душ", "shower_set": "Душ система", "towel_rail": "Лира за баня",
    "basin_faucet": "Смесител за умивалник",
}

def category_name(slug: str) -> str:
    """Името на вида — вграден или създаден от човека при внос."""
    if slug in ВИДОВЕ:
        return ВИДОВЕ[slug]
    from core.catalogue import custom_categories

    return custom_categories().get(slug, {}).get("name", slug)


СТИЛОВЕ = {"modern": "Модерен", "nordic": "Скандинавски", "classic": "Класически"}

# Кои видове представят каталога на началната страница — едри, разпознаваеми
# предмети. Кой точно продукт, решава каталогът: първият потвърден от вида.
ВИТРИНА = ("sofa", "dining_table", "bed", "floor_lamp", "chair", "wardrobe")


def продукт(item: Item) -> dict:
    """Един продукт, както го показва сайтът."""
    p = item.product
    return {
        "id": item.id,
        "name": (p.name if p and p.name else item.name),
        "category": item.category,
        "category_name": category_name(item.category),
        "price": p.price if p else None,
        "currency": p.currency if p else None,
        "shop": p.shop if p else None,
        "url": p.url if p else None,
        "image": p.image if p else None,
        "match": p.match if p else None,
        "checked_on": p.checked_on.isoformat() if p and p.checked_on else None,
        "styles": item.styles,
        "size_mm": [round(v) for v in item.target_mm],
        "size_from": item.size_from,
    }


def каталог(catalogue: Catalogue) -> list[dict]:
    """Всички потвърдени продукти — онези, които влизат в апартамента."""
    return [продукт(i) for i in catalogue.items if i.confirmed and i.built]


def статистика(catalogue: Catalogue) -> dict:
    редове = [i for i in catalogue.items if i.confirmed and i.built]
    return {
        "products": len(редове),
        # по брой продукти — първо магазинът с повечето
        "shops": sorted({i.product.shop for i in редове},
                        key=lambda s: -sum(1 for i in редове if i.product.shop == s)),
        "categories": len({i.category for i in редове}),
        "styles": len(catalogue.styles),
    }


def витрина(catalogue: Catalogue, style: str = "modern") -> list[dict]:
    """По един продукт от всеки вид във витрината — от стила, ако го има."""
    out = []
    for вид in ВИТРИНА:
        кандидати = [i for i in catalogue.by_category(вид) if i.confirmed and i.built
                     and i.product.image]
        кандидати.sort(key=lambda i: style not in i.styles)
        if кандидати:
            out.append(продукт(кандидати[0]))
    return out


# Видовете в секцията „Цени" — едрите покупки, по които се планира.
ВИДОВЕ_ЗА_ЦЕНИ = ("sofa", "armchair", "coffee_table", "bed", "wardrobe", "dining_table",
                  "chair", "kitchen_run", "floor_lamp", "ceiling_lamp", "rug", "curtain")


def цени_по_вид(catalogue: Catalogue) -> list[dict]:
    """От колко до колко струва всеки вид мебел в каталога."""
    out = []
    for вид in ВИДОВЕ_ЗА_ЦЕНИ:
        цени = sorted(i.product.price for i in catalogue.by_category(вид)
                      if i.confirmed and i.built)
        if цени:
            out.append({"category": вид, "name": category_name(вид),
                        "min": цени[0], "max": цени[-1], "count": len(цени)})
    return out


def цени_на_квадрат() -> dict:
    """Настилките, облицовките и таванът — цена на единица, не за апартамент."""
    from core.lighting import данни
    from core.materials import for_viewer, load as материали

    def повърхности(вид: str) -> list[dict]:
        return [{"id": р["id"], "name": р["name"], "price_per_m2": р["product"]["price_per_m2"],
                 "shop": р["product"]["shop"], "url": р["product"]["url"]}
                for р in for_viewer(материали(), 1.0, вид) if р["product"]]

    таван = next((в for в in данни().get("ceilings", []) if "parts" in в), None)
    лента = данни().get("cove_strip")
    части = []
    if таван:
        г = таван["parts"]["gypsum"]
        части.append({"name": г["name"], "price": г["price_per_m2"], "unit": "м²",
                      "range": г.get("range"), "url": г.get("url")})
        for ключ in ("profile", "driver"):
            ч = таван["parts"][ключ]
            части.append({"name": ч["name"], "price": ч["price"], "unit": "бр.",
                          "shop": ч.get("shop"), "url": ч.get("url")})
    if лента:
        части.insert(1, {"name": лента["name"], "price": лента["price_per_roll"],
                         "unit": f"ролка {лента['roll_m']} м", "shop": лента["shop"],
                         "url": лента["url"]})
    return {"floors": повърхности("floors"), "walls": повърхности("walls"), "ceiling": части}


def модел(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def стилове(model: dict) -> list[dict]:
    """Стиловете на демо апартамента — без сумите му."""
    out = [{"id": име, "name": СТИЛОВЕ.get(име, име)} for име in (model.get("styles") or {})]
    return sorted(out, key=lambda s: list(СТИЛОВЕ).index(s["id"]) if s["id"] in СТИЛОВЕ else 99)


def за_сайта(catalogue: Catalogue, model: dict | None) -> dict:
    """Всичко за началната страница наведнъж."""
    данни = {"stats": статистика(catalogue), "showcase": витрина(catalogue),
             "prices": {"furniture": цени_по_вид(catalogue), **цени_на_квадрат()}}
    if model:
        данни["styles"] = стилове(model)
    return данни
