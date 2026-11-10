"""Видът на продукта: думите на магазина → категорията на каталога.

Категориите са **същите** като в `core.catalogue.Category` — вносът не
въвежда нови имена. „Bathroom vanity" е `vanity`, „Pendant lamp" —
`ceiling_lamp`, „Outdoor chair" — `chair`: така продуктът веднага влиза
в рецептите на стаите и в строителите на Blender.

Правилата са подредени: по-точната фраза е първа („нощно шкафче" преди
„шкаф", „маса за хранене" преди „маса"). Търси се в заглавието, после в
пътеката (breadcrumbs) и категорията от JSON-LD — заглавието е за самия
продукт, пътеката понякога е за целия раздел.
"""
from __future__ import annotations

import re

# (дума или начало на дума, категория) — английски и български
RULES: tuple[tuple[str, str], ...] = (
    # баня
    ("шкаф с умивалник", "vanity"), ("шкаф за баня с умивалник", "vanity"), ("bathroom vanity", "vanity"),
    ("vanity unit", "vanity"), ("vanity", "vanity"),
    ("колонен шкаф", "bath_cabinet"), ("tall bathroom cabinet", "bath_cabinet"),
    ("свободностояща вана", "bathtub"), ("вана", "bathtub"), ("bathtub", "bathtub"), ("bath tub", "bathtub"),
    ("умивалник", "sink"), ("мивка за баня", "sink"), ("washbasin", "sink"), ("basin", "sink"),
    ("параван", "shower_screen"), ("shower screen", "shower_screen"), ("walk-in", "shower_screen"),
    ("душ кабина", "shower"), ("shower enclosure", "shower"), ("shower cabin", "shower"),
    ("душ система", "shower_set"), ("shower system", "shower_set"),
    ("смесител за умивалник", "basin_faucet"), ("basin mixer", "basin_faucet"),
    ("смесител", "faucet"), ("кухненска мивка", "kitchen_sink"),
    ("лира", "towel_rail"), ("towel rail", "towel_rail"), ("towel radiator", "towel_rail"),
    ("тоалетна", "toilet"), ("моноблок", "toilet"), ("toilet", "toilet"), ("wc", "toilet"),
    ("огледало", "mirror"), ("mirror", "mirror"),
    # осветление
    ("полилей", "ceiling_lamp"), ("пендел", "ceiling_lamp"), ("висяща лампа", "ceiling_lamp"),
    ("лампа за таван", "ceiling_lamp"), ("плафон", "ceiling_lamp"), ("pendant", "ceiling_lamp"),
    ("ceiling lamp", "ceiling_lamp"), ("ceiling light", "ceiling_lamp"), ("chandelier", "ceiling_lamp"),
    ("лампион", "floor_lamp"), ("подова лампа", "floor_lamp"), ("floor lamp", "floor_lamp"),
    ("аплик", "sconce"), ("wall lamp", "sconce"), ("wall light", "sconce"), ("sconce", "sconce"),
    ("луна", "downlight"), ("led панел", "downlight"), ("downlight", "downlight"),
    # спалня
    ("нощно шкафче", "nightstand"), ("нощно", "nightstand"), ("bedside table", "nightstand"),
    ("nightstand", "nightstand"),
    ("рамка за легло", "bed"), ("спалня", "bed"), ("легло", "bed"), ("bed frame", "bed"), ("bed", "bed"),
    ("гардероб", "wardrobe"), ("wardrobe", "wardrobe"),
    # маси и столове
    ("маса за хранене", "dining_table"), ("трапезна маса", "dining_table"), ("кухненска маса", "dining_table"),
    ("разтегателна маса", "dining_table"), ("dining table", "dining_table"), ("kitchen table", "dining_table"),
    ("холна маса", "coffee_table"), ("маса за кафе", "coffee_table"), ("coffee table", "coffee_table"),
    ("помощна маса", "side_table"), ("масичка", "side_table"), ("side table", "side_table"),
    ("бюро", "desk"), ("конзолна маса", "desk"), ("desk", "desk"), ("console table", "desk"),
    ("бар стол", "bar_stool"), ("bar stool", "bar_stool"),
    ("трапезен стол", "chair"), ("стол", "chair"), ("dining chair", "chair"), ("outdoor chair", "chair"),
    ("chair", "chair"),
    ("кресло", "armchair"), ("фотьойл", "armchair"), ("armchair", "armchair"),
    ("табуретка", "ottoman"), ("пуф", "ottoman"), ("ottoman", "ottoman"), ("pouffe", "ottoman"),
    ("диван", "sofa"), ("sofa", "sofa"), ("couch", "sofa"), ("канапе", "sofa"),
    # съхранение
    ("тв шкаф", "tv_stand"), ("шкаф за тв", "tv_stand"), ("tv stand", "tv_stand"), ("tv bench", "tv_stand"),
    ("шкаф за обувки", "shoe_rack"), ("шкаф обувки", "shoe_rack"), ("shoe cabinet", "shoe_rack"),
    ("закачалка", "coat_rack"), ("coat rack", "coat_rack"),
    ("скрин", "cabinet"), ("бюфет", "cabinet"), ("етажерка", "cabinet"), ("стелаж", "cabinet"),
    ("шкаф", "cabinet"), ("cabinet", "cabinet"), ("sideboard", "cabinet"), ("bookcase", "cabinet"),
    ("shelving", "cabinet"), ("dresser", "cabinet"), ("chest of drawers", "cabinet"),
    # кухня
    ("долен шкаф", "kitchen_run"), ("горен шкаф", "kitchen_upper"), ("хладилник", "fridge"),
    ("fridge", "fridge"), ("печка", "stove"), ("стелаж за обувки", "shoe_rack"),
    ("стойка за дрехи", "coat_rack"), ("тоалетка", "desk"), ("dressing table", "desk"),
    # декор
    ("ваза", "vase"), ("vase", "vase"), ("изкуствено растение", "plant"), ("растение", "plant"),
    ("рамка за снимка", "wall_art"), ("картина", "wall_art"), ("поднос", "tray"), ("tray", "tray"),
    ("купа", "bowl"), ("bowl", "bowl"),
    # текстил и дребни
    ("килим", "rug"), ("rug", "rug"), ("завеса", "curtain"), ("curtain", "curtain"),
    ("щора", "blind"), ("blind", "blind"), ("възглавница", "cushion"), ("cushion", "cushion"),
    ("одеяло", "throw"), ("throw", "throw"),
)

# МVP: видовете, за които има строител и които вносът поддържа от начало
MVP = {"sofa", "chair", "armchair", "dining_table", "coffee_table", "side_table", "desk", "bed",
       "cabinet", "wardrobe", "nightstand", "tv_stand", "vanity", "bath_cabinet", "bathtub", "sink",
       "ceiling_lamp", "floor_lamp", "sconce", "mirror", "toilet", "shower_screen", "towel_rail"}


def _има(текст: str, дума: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(дума)}", текст, re.I) is not None


# латински букви, които магазините пишат вместо кирилски („Oгледало")
ДВОЙНИЦИ = str.maketrans("aceopxyAEKMHOPCTBX", "асеорхуАЕКМНОРСТВХ")


def _първа(текст: str) -> str | None:
    """Видът по **най-ранната** дума в текста — магазинът пише първо какво е
    продуктът, после с какво е: „Гардероб ODDER 179x201 **с огледало**" е
    гардероб, не огледало. При равно начало печели по-дългата фраза
    („шкаф с умивалник" пред „шкаф")."""
    най = None
    for дума, категория in RULES:
        found = re.search(rf"(?<![\w]){re.escape(дума)}", текст, re.I)
        if found and (най is None or (found.start(), -len(дума)) < (най[0], -най[1])):
            най = (found.start(), len(дума), категория)
    return най[2] if най else None


def detect_category(name: str, breadcrumbs: list[str] | None = None,
                    declared: str = "") -> tuple[str | None, str, float]:
    """(категория, откъде, увереност). Заглавието е най-сигурно."""
    for откъде, текст, увереност in (("name", name, 0.9),
                                      ("json_ld", declared, 0.8),
                                      ("breadcrumbs", " / ".join(reversed(breadcrumbs or []))[:200], 0.7)):
        if текст and (категория := _първа(текст.lower()) or _първа(текст.translate(ДВОЙНИЦИ).lower())):
            return категория, откъде, увереност
    return None, "", 0.0
