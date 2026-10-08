"""Добавя истински продукт в каталога по адреса му.

Свършва на едно място онова, което дотук се правеше на ръка: отваря
страницата, вади име, цена, размери и снимка, чете цвета от името и
записва реда. Нищо не се измисля — няма обявени размери, няма ред.

    python -m tools.add_product --category sofa --style modern --write \\
        https://jysk.bg/dnevna/divani/divan-falslev-trimesten-siv-platnen

Размерите са условие, а не удобство: по тях се строи моделът. Продукт без
обявени размери може да влезе само с библиотечен модел, а целта тук е
точно обратното.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.catalogue import CATALOGUE_PATH, load            # noqa: E402
from core.colours import colour_from_name                  # noqa: E402
from core.dims import dims_from_name, обем_от_името
from core.osi import ПО_ВИД, по_вида
from core.specs import (_plain, dims_from_page, from_free_text, labelled,  # noqa: E402
                        size_source, противоречие)
from tools.find_pages import declared_price, looks_specific, single_product  # noqa: E402
from tools.find_products import is_product_page, page_image
from tools.product_photos import fetch  # noqa: E402
from tools.product_photos import page_title                # noqa: E402
from core.shops import чисто_име                            # noqa: E402,F401
from tools.verify import MAX_DECLARED_ON_PAGE, load_page   # noqa: E402

ПРЕПИС = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh",
          "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
          "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
          "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a",
          "ь": "y", "ю": "yu", "я": "ya"}

МАГАЗИНИ = {"jysk.bg": "JYSK", "moemax.bg": "mömax", "technopolis.bg": "Технополис",
            "emag.bg": "eMAG", "praktiker.bg": "Praktiker", "videnov.bg": "Мебели Виденов",
            "onlinemebeli.bg": "Онлайн Мебели", "home-max.bg": "Home Max"}




def кратко(text: str, предел: int = 24) -> str:
    """Име на латиница за id на реда.

    Само знаци от ASCII: „Лампион KENT **Ø**30xВ140" минаваше през
    `isalnum` и id-то ставаше `…-ø30xv140sm`, а от него се именува и
    файлът на модела.
    """
    навън = []
    for знак in unicodedata.normalize("NFKD", text.lower()):
        if знак in ПРЕПИС:
            навън.append(ПРЕПИС[знак])
        elif знак.isascii() and знак.isalnum():
            навън.append(знак)
        elif навън and навън[-1] != "-":
            навън.append("-")
    return "".join(навън).strip("-")[:предел].strip("-")


def магазин(url: str) -> str:
    import urllib.parse

    хост = urllib.parse.urlsplit(url).netloc.removeprefix("www.").lower()
    return МАГАЗИНИ.get(хост, хост)


# Предметите, които лежат или висят плоски. Магазинът обявява двете
# големи страни и спира дотам: дебелината на влакното не е размер, по
# който се избира килим, и никъде не е написана. Приема се, и се записва
# в бележката на реда — за да се вижда, че не идва от страницата.
# Стойността е дебелината в милиметри; втората — по коя ос липсва.
# Килимът лежи: обявени са ширина и дълбочина, липсва височината на
# влакното. Картината виси: обявени са ширина и височина, липсва
# дебелината на рамката. Затова двете не се броят по един и същ начин.
ПЛОСКИ = {"rug": (14.0, "height"), "wall_art": (25.0, "depth"),
          "art": (25.0, "depth"), "mirror": (25.0, "depth"),
          # Възглавницата стои изправена — обявени са ширина и височина,
          # липсва дебелината. Одеялото лежи сгънато — обявени са двете
          # големи страни, липсва височината на купчинката.
          "cushion": (150.0, "depth"), "throw": (60.0, "height"),
          # завесата виси: обявени са ширина и дължина, липсва дебелината
          # на плата, сгънат на дипли
          "curtain": (110.0, "depth"), "blind": (55.0, "depth"),
          # параванът за душ: стъкло 8 мм в профил — обявени са ширина и
          # височина; лирата — ширина и височина, 10 см от стената
          "shower_screen": (40.0, "depth"), "towel_rail": (100.0, "depth")}

# Магазинът пише колко платна има в пакета пред размера: „завеса AMUNGEN
# **1x**140x300". Водещото число е брой, не мярка — остане ли, завесата
# излиза широка един сантиметър.
БРОЙ_ОТПРЕД = re.compile(r"\b([1-4])\s*[xх]\s*(?=\d{2,})")

# Какво означават двете обявени числа при плоските предмети. Килимът и
# одеялото лежат — двете им страни са ширина и дълбочина. Картината,
# огледалото, завесата и щората висят — ширина и височина. Едно и също
# „140x245" е различно нещо според това какво държиш в ръце.
ДВЕТЕ_ЧИСЛА = {
    "rug": ("width", "depth"), "throw": ("width", "depth"),
    "wall_art": ("width", "height"), "art": ("width", "height"),
    "mirror": ("width", "height"), "curtain": ("width", "height"),
    "blind": ("width", "height"), "cushion": ("width", "height"),
    "shower_screen": ("width", "height"), "towel_rail": ("width", "height"),
}

# Видове, при които магазинът обявява само височината: другите две са по
# вида (основа Ø5 см, чучур ~12 см) и се бележат като приети.
ДВЕ_ПРИЕТИ = {"basin_faucet": {"width": 55.0, "depth": 160.0}}
ЧУЧУР = re.compile(r"Чучур\s*(\d{1,2}(?:[.,]\d)?)\s*см", re.I)

# Продукти, които се продават легнали, а се поставят изправени.
ИЗПРАВЕНИ = {"cushion"}

# Продукти, чийто модел е в друго състояние от продавания: одеялото се
# обявява разгънато, а се строи и поставя сгънато.
СГЪНАТИ = {"throw"}

# Магазините за санитария и уреди пишат размерите слепени и без етикети:
# „Размери: 79.5х65х36 см". Кое число коя ос е, не пише никъде — и редът
# не е свойство дори на магазина: в Home Max чинията е записана иначе от
# умивалника. Затова осите се подреждат по **вида** на изделието
# (`core/osi.ПО_ВИД`), а редът го записва в бележката си.


ЛУМЕНИ = re.compile(r"(?:Светлинен поток|Light output)[^\d~]{0,12}~?\s*(\d{2,5})\s*lm(?!\s*/)", re.I)
ЛУМЕНИ_В_ИМЕТО = re.compile(r"\b(\d{2,5})\s*lm\b", re.I)
КЕЛВИНИ = re.compile(r"\b(2[5-9]\d\d|[3-6]\d{3})\s*K\b")
ВАТОВЕ = re.compile(r"(?:\b1x)?(\d{1,3}(?:[.,]\d)?)\s*W\b")
ЦОКЪЛ = re.compile(r"\b(E27|E14|G9|GU10|G4|GX53)\b", re.I)


def светлина(html: str, име: str) -> dict:
    """Потокът, цветната температура и цокълът — ако магазинът ги казва.

    Луната обявява „Светлинен поток: 850 lm". Лентата — „~240 lm/m", което
    е на метър и не е поток на тялото, затова „/m" се изключва. Лампа без
    обявен поток остава без него: ще се смята с крушката за цокъла ѝ.
    """
    from core.specs import _plain

    текст = _plain(html)
    м = re.search(r'"description"\s*:\s*"([^"]{0,1500})"', html)
    описание = (м.group(1) if м else "").replace("\\n", " ")
    out = {}
    намерено = ЛУМЕНИ.search(описание) or ЛУМЕНИ_В_ИМЕТО.search(име)
    if намерено:
        out["lumens"] = float(намерено.group(1))
    намерено = КЕЛВИНИ.search(име) or КЕЛВИНИ.search(описание)
    if намерено:
        out["kelvin"] = int(намерено.group(1))
    намерено = ВАТОВЕ.search(име) or ВАТОВЕ.search(описание)
    if намерено:
        out["watts"] = float(намерено.group(1).replace(",", "."))
    намерено = ЦОКЪЛ.search(име) or ЦОКЪЛ.search(описание) or ЦОКЪЛ.search(текст[:4000])
    if намерено:
        out["socket"] = намерено.group(1).upper()
    return out


def прочети(url: str, category: str = "") -> dict | None:
    """Всичко нужно за един ред, извадено от самата страница."""
    html, състояние = load_page(url, retries=1)
    if състояние != "ok":
        print(f"  {url[:60]}… — страницата не се чете ({състояние})")
        return None
    if not is_product_page(html) or not single_product(html, MAX_DECLARED_ON_PAGE):
        print(f"  {url[:60]}… — не е страница на един продукт")
        return None

    име = чисто_име(page_title(html).split("|")[0])
    if not looks_specific(име):
        print(f"  {url[:60]}… — заглавието е на раздел: „{име[:40]}“")
        return None

    цена, валута = declared_price(html)
    if цена is None:
        print(f"  {име[:44]} — без обявена цена")
        return None

    # Водещият брой платна се маха преди мерене, инак „1x140x245" се чете
    # като ширина 1 см.
    за_размери = (БРОЙ_ОТПРЕД.sub("", име)
                  if category in ("curtain", "blind") else име)
    if защо := противоречие(html, за_размери):
        print(f"  {име[:44]} — {защо}; не се добавя, провери на ръка")
        return None
    размери = dims_from_page(html, за_размери)
    дебелина_приета = False
    if размери is None and category in ПЛОСКИ:
        дебелина, липсва = ПЛОСКИ[category]
        оси = dict(labelled(html))
        ако_няма = обем_от_името(за_размери)
        if ако_няма:
            за, стойности = ("width", "depth", "height"), ако_няма
            оси = {ос: стойност for ос, стойност in zip(за, стойности)}
        elif not оси and category in ДВЕТЕ_ЧИСЛА:
            # Страницата на завесата не обявява нищо: двете числа са само
            # в името и кое коя ос е, казва видът на продукта.
            от_името = dims_from_name(за_размери)
            if от_името and len(от_името) >= 2:
                оси = dict(zip(ДВЕТЕ_ЧИСЛА[category], от_името[:2]))
        # Възглавницата се продава плоска и магазинът обявява двете ѝ
        # страни като ширина и дълбочина. На дивана обаче тя стои
        # изправена: втората страна ѝ е височина, а дълбочината е
        # дебелината на пълнежа.
        if category in ИЗПРАВЕНИ and "height" not in оси and "depth" in оси:
            оси["height"] = оси.pop("depth")
        if липсва not in оси:
            оси[липсва] = дебелина
            дебелина_приета = True
        if all(ос in оси for ос in ("width", "depth", "height")):
            размери = (оси["width"], оси["depth"], оси["height"])
    if размери is None and category in ДВЕ_ПРИЕТИ:
        # Смесителят обявява само височината (и дължината на чучура):
        # основата и изнасянето — по вида, отбелязано като оценка.
        оси = dict(labelled(html))
        if "height" in оси:
            приети = dict(ДВЕ_ПРИЕТИ[category])
            чучур = ЧУЧУР.search(_plain(html))
            if чучур:
                приети["depth"] = float(чучур.group(1).replace(",", ".")) * 10.0 + 40.0
            размери = (приети["width"], приети["depth"], оси["height"])
            дебелина_приета = True
    оси_по_вида = False
    if размери is None and category in ПО_ВИД:
        числа = from_free_text(html)
        подредено = по_вида(числа, category) if числа else None
        if подредено:
            размери = подредено
            оси_по_вида = True
    от_диагонала = False
    if размери is None and category == "tv":
        # Телевизорът обявява само диагонала. Екранът е 16:9 — ширината и
        # височината му се смятат точно; рамката (по 12 мм) и крачетата
        # (6 см височина, 20 см дълбочина) са приети и се отбелязват.
        размери = tv_от_диагонала(_plain(html) + " " + за_размери)
        от_диагонала = размери is not None
    if размери is None:
        print(f"  {име[:44]} — без обявени размери, не се добавя")
        return None

    return {"име": име[:90], "цена": цена, "валута": валута or "BGN",
            "размери": [round(v, 1) for v in размери],
            "произход": size_source(html, за_размери, размери),
            "дебелина_приета": дебелина_приета,
            "светлина": светлина(html, име),
            "оси_по_вида": оси_по_вида, "от_диагонала": от_диагонала,
            "снимка": page_image(html, url), "url": url,
            "цвят": цвят_от_описанието(html)}


ДИАГОНАЛ = re.compile(r"(\d{2,3})\s*(?:\"|”|″|''|inch|инча|in\b)")


def tv_от_диагонала(текст: str):
    """(ширина, дълбочина, височина) на телевизор по диагонала в инчове."""
    import math

    намерено = ДИАГОНАЛ.search(текст)
    if not намерено:
        return None
    диагонал = float(намерено.group(1)) * 25.4
    if not 400 <= диагонал <= 2600:
        return None
    ширина = диагонал * 16 / math.hypot(16, 9) + 24.0
    височина = диагонал * 9 / math.hypot(16, 9) + 24.0 + 60.0
    return (round(ширина, 1), 200.0, round(височина, 1))


ЦВЯТ_В_ОПИСАНИЕТО = re.compile(r"Цвят\s*:\s*([а-яА-Я][а-яА-Я /-]{1,40})")


def цвят_от_описанието(html: str) -> str:
    """„Цвят: сив" от описанието — уредите не го пишат в името."""
    from core.specs import _plain

    намерено = ЦВЯТ_В_ОПИСАНИЕТО.search(_plain(html))
    return намерено.group(1).strip().lower() if намерено else ""


def ред_за(данни: dict, category: str, styles: list[str]) -> dict:
    цвят, дума = colour_from_name(данни["име"])
    ид = f"{category}-{кратко(данни['име'])}"
    return {
        "id": ид,
        "name": данни["име"],
        "category": category,
        # Моделът още го няма: `make_furniture` го строи по размерите и
        # записва истинския габарит. Дотогава редът не влиза в апартамента.
        "model": f"photo:{ид}",
        "natural_mm": данни["размери"],
        "size_mm": данни["размери"],
        "size_from": данни.get("произход"),
        **данни.get("светлина", {}),
        # Одеялото се строи сгънато и не се разтяга до обявения размер.
        "fit": "as_built" if category in СГЪНАТИ else "stretch",
        "styles": styles,
        "product": {
            "shop": магазин(данни["url"]), "url": данни["url"],
            "price": данни["цена"], "currency": данни["валута"],
            "checked_on": date.today().isoformat(), "match": "exact",
            "image": данни["снимка"], "name": данни["име"],
        },
        "note": "; ".join(бележка for бележка in (
            f"цвят „{дума}“ от името" if дума else
            (f"цвят „{данни['цвят']}“ от описанието" if данни.get("цвят") else ""),
            "дебелината не е обявена от магазина" if данни.get("дебелина_приета")
            else "",
            "магазинът дава трите мерки, без да казва коя ос коя е — "
            "подредени са по вида на изделието"
            if данни.get("оси_по_вида") else "",
            "размерът е сметнат от обявения диагонал (екран 16:9); рамката и крачетата са приети"
            if данни.get("от_диагонала") else "") if бележка),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Добавя продукт в каталога по адрес")
    parser.add_argument("urls", nargs="+")
    parser.add_argument("--category", required=True)
    parser.add_argument("--styles", nargs="*", default=[])
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    познати = {item.id for item in load().items}
    данни_файл = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))
    добавени = 0

    for url in args.urls:
        данни = прочети(url, args.category)
        if данни is None:
            continue
        ред = ред_за(данни, args.category, args.styles)
        ако_същият = next((с for с in данни_файл["items"]
                           if с.get("product", {}).get("url") == url), None)
        if ако_същият is not None:
            print(f"  вече го има: {ако_същият['id']}")
            continue
        # Две разновидности на един модел дават едно и също съкратено име:
        # „шкаф за обувки BAKHUSE 2 отделения" и „…3 отделения" се събират
        # в 24 знака. Различават се с брояч, вместо вторият да отпадне.
        основа = ред["id"]
        брой = 2
        while ред["id"] in познати:
            ред["id"] = f"{основа}-{брой}"
            брой += 1
        ш, д, в = ред["size_mm"]
        print(f"  + {ред['id']:34s} {ред['product']['price']:7.2f} "
              f"{ред['product']['currency']}  {ш:.0f}×{д:.0f}×{в:.0f} мм")
        данни_файл["items"].append(ред)
        познати.add(ред["id"])
        добавени += 1

    if args.write and добавени:
        CATALOGUE_PATH.write_text(
            json.dumps(данни_файл, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nДобавени {добавени} реда. Построй ги с `python -m tools.make_furniture --write`.")
    elif not args.write:
        print("\nНищо не е записано — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
