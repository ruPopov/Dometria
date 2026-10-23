"""Строи мебел в Blender по размерите на магазина и я вкарва в каталога.

Единственият път към модел в проекта. Преди него бяха опитани готови
библиотеки (Poly Haven, Kenney) и възстановяване от снимка (TripoSR,
Tripo3D) — и двата отпаднаха; защо, е в README. Тук:

* **размерите са по построение** — щом JYSK пише 800×510×1930, моделът е
  точно такъв, а не „силует 87 %";
* **видът е на самия продукт** — строителят е писан по снимката му, а
  цветът се чете от името („бял/цвят натурален дъб");
* **поправя се с едно число** — дебелина на плота, дълбочина на фугата,
  големина на дръжка.

Иска обявени размери. Няма ли ги, редът не се строи: по-добре библиотечен
модел, отколкото шкаф с измислена дълбочина.

    python -m tools.make_furniture --only wardrobe-billund --write
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BLENDER = ROOT / "vendor" / "blender" / "blender"
СЦЕНАРИЙ = ROOT / "blender" / "furniture.py"
MODELS = ROOT / "assets" / "photo"

from core.catalogue import load, patch_item                  # noqa: E402
from core.colours import материали_от_името, тяло_и_детайл  # noqa: E402
from core.dims import dims_from_name                         # noqa: E402

# кой вид с кой строител се прави, и колко крила/чекмеджета по подразбиране
СТРОИТЕЛИ = {
    # корпусни
    "wardrobe": ("wardrobe", 2),
    "cabinet": ("drawers", 4),
    "nightstand": ("drawers", 2),
    "tv_stand": ("tv", 2),
    "shoe_rack": ("rack", 4),
    "desk": ("drawers", 2),
    # мека мебел — креслото е диван с едно място
    "sofa": ("sofa", 3),
    "armchair": ("armchair", 1),
    "ottoman": ("pouffe", 0),
    # на крака
    "coffee_table": ("table", 0),
    "side_table": ("table", 0),
    "dining_table": ("table", 0),
    "chair": ("chair", 0),
    "floor_lamp": ("lamp_floor", 0),
    "ceiling_lamp": ("lamp_pendant", 0),
    "mirror": ("mirror", 0),
    "rug": ("rug", 0),
    "coat_rack": ("coat_rack", 0),
    "vase": ("vase", 0),
    "plant": ("plant", 0),
    "plant_small": ("plant", 0),
    "wall_art": ("wall_art", 0),
    "toilet": ("toilet", 0),
    "sink": ("sink", 0),
    "shower": ("shower", 0),
    "kitchen_run": ("kitchen_run", 1),
    "kitchen_upper": ("kitchen_upper", 1),
    "cushion": ("cushion", 0),
    "throw": ("throw", 0),
    "tray": ("tray", 0),
    "bowl": ("bowl", 0),
    "sconce": ("sconce", 0),
    "curtain": ("curtain", 0),
    "blind": ("blind", 0),
    "downlight": ("downlight", 0),
    "track": ("track", 0), "track_spot": ("track_spot", 0),
    "oven": ("oven", 0), "hob": ("hob", 0),
    "bed": ("bed", 0),
    # кухнята: мивка за вграждане, смесител и уредите
    "kitchen_sink": ("kitchen_sink", 0),
    "faucet": ("faucet", 0),
    "fridge": ("fridge", 2),
    "stove": ("stove", 4),
    "hood": ("hood", 0),
    # телевизорът — категорията „tv"; генераторът „tv" е ТВ шкафът
    "tv": ("television", 0),
    # банята като стая: шкаф с умивалник, колона, walk-in параван, душ
    # колона, лира, вана, смесител
    "vanity": ("vanity", 2),
    "bath_cabinet": ("column", 2),
    "shower_screen": ("screen", 0),
    "shower_set": ("shower_column", 0),
    "towel_rail": ("towel_rail", 0),
    "bathtub": ("bathtub", 0),
    "basin_faucet": ("basin_faucet", 0),
}


@dataclass
class Доклад:
    """Какво е построено и от какво — стои до модела."""

    item_id: str
    category: str
    builder: str
    product_url: str
    photo_used: str
    size_mm: list[float]
    size_from: str
    parts: int
    faces: int
    built_on: str
    verdict: str
    why: str
    # лицето гледа към -Z. Не се мери, а се гарантира от строителя: той
    # слага лицевите плоскости към +Y в Blender, а изнасянето превръща
    # това в -Z. Извеждането от геометрията се обръща според вида — при
    # скрин голямата плоскост е лицето, при диван е гърбът.
    faces_minus_z: bool = True


# Един и същ вид в каталога покрива различна мебел: „cabinet" е и скрин с
# чекмеджета, и отворена етажерка. Магазинът обаче ги нарича различно, а
# думата му е по-точна от нашата категория.
ПО_ИМЕ = (
    # Двете по-точни фрази вървят преди „рафт" и „стелаж": иначе „Шкаф за
    # обувки BAKHUSE 3 отделения" се хваща от „стелаж", а „Стойка за дрехи
    # VANDSTED 1 рафт" — от „рафт", и двете излизат като друга мебел.
    ("шкаф за обувки", ("drawers", 3)),
    # шкафът под мивката има изрез в плота — там влиза мивката
    ("шкаф за мивка", ("kitchen_sink_base", 1)),
    ("стойка за дрехи", ("coat_rack", 0)),
    ("конзолна маса", ("table", 0)),
    # бюрото е плот на крака (с чекмедже или без), не скрин
    ("бюро", ("table", 0)),
    ("тоалетка", ("drawers", 4)),
    ("бюфет", ("wardrobe", 2)),
    ("етажерк", ("shelf", 4)),
    ("библиотек", ("shelf", 5)),
    ("рафт", ("shelf", 3)),
    ("скрин", ("drawers", 4)),
    ("комод", ("drawers", 3)),
    ("тв шкаф", ("tv", 2)),
    ("тв стойка", ("tv", 2)),
    ("шкаф за телевизор", ("tv", 2)),
    ("стелаж", ("rack", 4)),
    ("табуретк", ("pouffe", 0)),
    ("пуф", ("pouffe", 0)),
)


РАФТОВЕ = re.compile(r"(\d+)\s*рафт")
ОТДЕЛЕНИЯ = re.compile(r"(\d+)\s*отделени")
ВРАТИ = re.compile(r"(\d+)\s*врат")
ЧЕКМЕДЖЕТА = re.compile(r"(\d+)\s*чекмедж")


def брой_рафтове(име: str, по_подразбиране: int) -> int:
    """Колкото пише магазинът — „ASTRUP **4 рафта** черна"."""
    намерено = РАФТОВЕ.search(име)
    return int(намерено.group(1)) if намерено else по_подразбиране


def отворена_конструкция(item, име: str, избор) -> tuple[str, int] | None:
    """Мебелите, през които се вижда, и затова не са корпуси.

    Черната етажерка на JYSK е метална рамка с кръстачки; стелажът за
    обувки е или извити тръби с пръти, или бамбукови крака с летви.
    И трите се строяха като затворени шкафове с гръб и страници — през
    стелаж обаче се вижда, а през шкаф не, и това личи от другия край на
    стаята.
    """
    строител, части = избор
    рафтове = брой_рафтове(име, части)
    метален = any(дума in име for дума in МЕТАЛНИ)
    if строител == "shelf" and "етажерк" in име and метален:
        return "rack_metal", рафтове
    if item.category == "shoe_rack" and "стелаж" in име:
        # Само **стелажът** е открит. „Шкаф за обувки BAKHUSE 3 отделения"
        # е затворен корпус с падащи чела и остава на общия строител —
        # иначе всички шкафове за обувки излизаха като голи рамки.
        return ("rack_tube" if метален else "rack_slat"), рафтове
    return None


# Мебели, чиято форма не се чете от вида, нито от името. Моделът на JYSK
# е достатъчен ключ — „FALSLEV" е точно един диван и винаги същият.
# Списъкът е кратък нарочно: влиза продукт само след като съм сверил
# модела със снимката и съм видял, че общият строител не го хваща.
ПО_МОДЕЛ = {"falslev": ("sofa_slim", 3), "egedal": ("sofa_shell", 1),
            # лампите — по серията на производителя, както е на снимката
            "isidro": ("lamp_linear", 0), "finesse": ("lamp_ring", 0),
            "just light lago": ("plafond", 0), "just light mio": ("plafond_wood", 0),
            "nebula": ("plafond", 0),
            "teddy": ("plafond_drum", 0), "meadow": ("lamp_cylinder", 0),
            "siruela": ("lamp_palm", 0), "thetis": ("chandelier_globes", 6),
            "karpathia": ("chandelier_shades", 5), "-conical": ("sconce_arm", 0),
            "verner": ("sconce_arm", 0), "nivaro": ("sconce_tube", 0),
            "wimea": ("sconce_slats", 0), "woody": ("sconce_bulb", 0),
            "robby": ("sconce_spot", 0),
            # само гардеробът: леглото и бюрото BILLUND са друга мебел
            "гардероб billund": ("wardrobe_drawers", 2),
            "kent": ("lamp_dome", 0),
            "risskov": ("chair_shell", 0), "adslev": ("chair_shell_ribs", 0),
            # SIMON е конзола с метална рамка, не корпус с чекмеджета
            "симон": ("vanity_console", 1), "torino cube": ("bathtub_cube", 0),
            "огледало с led": ("mirror_led", 0)}


# Масите, обявени с диаметър, са кръгли — стига габаритът да е кръгъл.
# NYBO Ø40 е обявена 43 × 53 см: плотът е кръг, но рамката е по-дълга, и
# като кръгла маса с диаметър 43 би излъгала за дълбочината.
КРЪГЛИ = {"coffee_table", "side_table", "dining_table"}


def кръгла(item) -> bool:
    if item.category not in КРЪГЛИ or "ø" not in item.name.lower():
        return False
    размер, _ = размери(item)
    return bool(размер) and abs(размер[0] - размер[1]) <= 0.05 * max(размер[0], размер[1])


# Строители, които без обявен цвят знаят по-добре от общата догадка:
# смесителят е хром, ваната — бял акрил, колоната — бял лак.
СВОЙ_ЦВЯТ = {"vanity", "vanity_console", "column", "screen", "shower_column", "towel_rail",
             "bathtub", "bathtub_cube", "basin_faucet", "mirror_led"}


def строител_за(item) -> tuple[str, int] | None:
    """Кой строител и с колко части — първо по думата на магазина."""
    име = item.name.lower()
    if item.category == "kitchen_run" and getattr(item, "role", None) == "sink_base":
        return "kitchen_sink_base", 1         # мивката е в него — изрез в плота
    if item.category == "kitchen_run" and "за фурна" in име:
        return "kitchen_oven_base", 1         # ниша за фурната, котлоните — в плота
    if item.category == "oven" and "ретро" in име:
        return "oven_retro", 0
    if кръгла(item):
        return "table_round", 0
    for модел, избор in ПО_МОДЕЛ.items():
        if модел in име:
            return избор
    избор = None
    for дума, намерено in ПО_ИМЕ:
        if дума in име:
            избор = намерено
            break
    if избор is None:
        избор = СТРОИТЕЛИ.get(item.category)
    if избор is None:
        return None
    отворена = отворена_конструкция(item, име, избор)
    if отворена:
        return отворена
    строител, части = избор
    if строител == "shelf":                 # „HORSENS **3 рафта** широка бяла"
        части = брой_рафтове(име, части)
    if строител == "kitchen_run" and "чекмедж" in име:
        # „Долен шкаф **с 3 чекмеджета** TOTAL" — чела едно над друго
        намерено = ЧЕКМЕДЖЕТА.search(име)
        строител, части = "kitchen_drawers", int(намерено.group(1)) if намерено else 3
    if строител == "drawers":               # „BAKHUSE **3 отделения** бял"
        намерено = ОТДЕЛЕНИЯ.search(име) or ЧЕКМЕДЖЕТА.search(име)
        if намерено:
            части = int(намерено.group(1))
    if строител in ("wardrobe", "wardrobe_drawers"):
        намерено = ВРАТИ.search(име)        # „БЮФЕТ ALSTED **3 врати**"
        if намерено:
            части = int(намерено.group(1))
    if строител == "bed" and any(дума in име for дума in ТАПИЦЕРИЯ):
        # „KONGSBERG 140x200 **бежов текстил**" — тапицирано легло с
        # копчета и крачета, а не дървена рамка с плътна табла.
        строител = "bed_soft"
    return строител, части


def размери(item) -> tuple[tuple[float, float, float] | None, str]:
    if item.size_mm:
        return tuple(float(v) for v in item.size_mm), "от реда в каталога"
    прочетени = dims_from_name(item.name)
    if прочетени and len(прочетени) == 3:
        return tuple(float(v) for v in прочетени), "от името на продукта"
    return None, "няма обявени размери"


# на какво стъпва мебелта по подразбиране, ако магазинът не подсказва друго
СТЪПВА = {"armchair": "wood", "drawers": "plinth", "wardrobe": "plinth", "shelf": "plinth", "tv": "wood",
          "table": "wood", "chair": "wood", "bed": "wood", "sofa": "wood",
          # табуретките за съхранение и стелажите стъпват направо на пода
          "pouffe": "none", "rack": "none",
          # отворените конструкции стъпват на собствените си стойки
          "rack_metal": "none", "rack_tube": "none", "rack_slat": "none",
          "lamp_floor": "none", "lamp_dome": "none", "lamp_pendant": "none",
          "mirror": "none", "rug": "none", "coat_rack": "none",
          # банята: окачено или на собственото си дъно
          "vanity": "none", "vanity_console": "none", "column": "none", "screen": "none",
          "shower_column": "none", "towel_rail": "none", "bathtub": "none", "bathtub_cube": "none",
          "basin_faucet": "none", "mirror_led": "none",
          "vase": "none", "plant": "none", "wall_art": "none",
          "toilet": "none", "sink": "none", "shower": "none",
          "kitchen_run": "plinth", "kitchen_drawers": "plinth", "kitchen_upper": "none", "cushion": "none", "throw": "none",
          "kitchen_sink_base": "plinth", "table_round": "wood",
          "kitchen_sink": "none", "faucet": "none", "fridge": "none", "stove": "none",
          "hood": "none", "television": "none",
          "tray": "none", "bowl": "none", "sconce": "none",
          "curtain": "none", "blind": "none", "downlight": "none",
          "track": "none", "track_spot": "none", "oven": "none", "hob": "none",
          "kitchen_oven_base": "plinth"}

# как се чете пред човек на какво стъпва мебелта
СТЪПВАНЕ = {"metal": "на метална рамка", "plinth": "на цокъл",
            "wood": "на крака", "none": "направо на пода"}

# думи, с които магазинът описва тапицирана мебел
ТАПИЦЕРИЯ = ("текстил", "кадифе", "плат", "велур", "букле")

# думи, с които магазинът описва метална конструкция
МЕТАЛНИ = ("черно", "черен", "черна", "метал", "хром", "антрацит")


def крака_за(item, builder: str, разчетено: str) -> str:
    """На какво стъпва: цокъл, дървени крака или метална рамка.

    Решава се по втория тон в името — „цвят топъл дъб**/черно**" е дъбов
    корпус върху черна метална конструкция. Дебел цокъл на негово място
    променя целия вид на мебелта.
    """
    втори = разчетено.split("/")[-1].strip().lower() if "/" in разчетено else ""
    if втори and any(дума in втори for дума in МЕТАЛНИ):
        return "metal"
    return СТЪПВА.get(builder, "wood")


# Кухненските серии: фронт, корпус и плот — магазинът пише „бяло/дъб пучини“
# за бял корпус с дъбови врати, не обратното.
БЯЛ_КОРПУС = (0.93, 0.93, 0.92)
КУХНЕНСКИ_СЕРИИ = (
    # TOTAL: бял корпус, дъбови врати, черни дръжки; плотът — светъл камък
    ("бяло/дъб пучини", {"front": (0.74, 0.60, 0.43), "frontkind": "дърво", "carcass": БЯЛ_КОРПУС,
                          "top": (0.91, 0.90, 0.88), "topkind": "мрамор", "handle": "black"}),
    # TOTAL: бял корпус, гладки сиво-бежови врати — модерният тон
    ("бяло/бежово", {"front": (0.76, 0.72, 0.66), "frontkind": "лак", "carcass": БЯЛ_КОРПУС,
                      "top": (0.91, 0.90, 0.88), "topkind": "мрамор", "handle": "black"}),
    # Parma: тъмнозелени рамкови врати върху дъбов корпус, златни дръжки
    ("parma", {"front": (0.27, 0.34, 0.28), "frontkind": "лак", "carcass": (0.72, 0.57, 0.40),
               "carcasskind": "дърво", "top": (0.93, 0.92, 0.89), "topkind": "мрамор",
               "handle": "gold", "style": "shaker"}),
)


def кухненска_серия(item) -> str | None:
    """Разновидността за кухненския модул по серията: „front=…;carcass=…“."""
    име = item.name.lower()
    for дума, серия in КУХНЕНСКИ_СЕРИИ:
        if дума in име:
            части = [f"{к}={','.join(f'{c:.3f}' for c in v)}" if isinstance(v, tuple) else f"{к}={v}"
                     for к, v in серия.items()]
            if "две врати" in име:
                части.append("doors=2")
            if getattr(item, "role", None) == "drawers" and "чекмедже" in име and "чекмеджета" not in име:
                части.append("drawer=1")
            return ";".join(части)
    return None


def вариант_за(item, видове) -> str | None:
    """Разновидността за меките неща: кадифената възглавница е с по-плътен
    пълнеж и по-малко гънки от ленената. Числото след „:" е семето на
    неравностите — от името на реда, за да е същото при всяко строене."""
    if item.category == "cushion":
        вид = {"кадифе": "velvet", "букле": "boucle", "лен": "linen",
               "плетиво": "knit"}.get((видове or ("", ""))[0], "square")
        return f"{вид}:{sum(map(ord, item.id)) % 97}"
    if item.category == "throw":
        return {"плетиво": "knit", "лен": "linen", "букле": "boucle"}.get((видове or ("", ""))[0])
    if item.category in ("kitchen_run", "kitchen_upper"):
        return кухненска_серия(item)
    if item.category == "wall_art" and getattr(item, "art", None) is not None:
        # „жанр|палитра|рамка|брой“ — строителят `картина` го разчита
        art = item.art
        return f"{art.genre}|{','.join(art.palette)}|{art.frame}|{art.pieces}"
    return None


def построй(item, size, builder: str, parts: int,
            цвят=None, детайл=None, legs: str | None = None,
            видове: tuple[str, str] | None = None, вариант: str | None = None,
            папка: Path = MODELS, параметри: Path | None = None) -> Path:
    """Пуска Blender без екран и връща готовия модел. ``папка`` — къде:
    каталогът (`MODELS`) или работната папка на внос (`products/<id>/model`)."""
    папка.mkdir(parents=True, exist_ok=True)
    цел = папка / f"{item.id}.glb"
    отдалеч = папка / f"{item.id}.lod1.glb"
    отдалеч.unlink(missing_ok=True)      # старият не бива да остане, ако вече не трябва
    команда = [str(BLENDER), "--background", "--python", str(СЦЕНАРИЙ), "--",
               "--kind", builder,
               "--width", f"{size[0]:.1f}",
               "--depth", f"{size[1]:.1f}",
               "--height", f"{size[2]:.1f}",
               "--parts", str(parts),
               "--out", str(цел), "--lod1", str(отдалеч)]
    if цвят:
        команда += ["--colour", ",".join(f"{v:.3f}" for v in цвят)]
    if детайл:
        команда += ["--accent", ",".join(f"{v:.3f}" for v in детайл)]
    if legs:
        команда += ["--legs", legs]
    if вариант:
        команда += ["--variant", вариант]
    if параметри:
        команда += ["--params", str(параметри)]
    if видове:
        # от какво е — „зелено кадифе/цвят натурален дъб" е кадифе и дърво;
        # огледът избира по това текстура и отражение
        команда += ["--body-kind", видове[0], "--accent-kind", видове[1]]
    # Времето преди пускането решава дали моделът е от **това** пускане.
    # Само „съществува ли файлът" не стига: когато Blender гръмне, старият
    # модел си стои и инструментът рапортува „приет" за нещо, което не е
    # строил. Точно така табуретката остана с крака, след като ѝ ги
    # махнахме — `--legs none` не беше сред разрешените стойности, Blender
    # излизаше с грешка, а отчетът я мереше от вчерашния файл.
    започнато = time.time()
    готово = subprocess.run(команда, capture_output=True, text=True, timeout=900)
    пресен = цел.exists() and цел.stat().st_mtime >= започнато
    if готово.returncode or not пресен:
        опашка = (готово.stderr or готово.stdout).strip()[-500:]
        raise RuntimeError(f"Blender не изнесе нов модел: {опашка}")
    return цел


def параметри(item) -> dict | None:
    """Всичко, с което Blender строи реда: строител, части, цветове, крака,
    материали, вариант. Общо за каталога и за вноса на нов продукт."""
    избор = строител_за(item)
    if избор is None:
        return None
    builder, parts = избор
    цвят, детайл, откъде_цвят = тяло_и_детайл(item.name, item.note)
    обявен_детайл = детайл if "/" in откъде_цвят else None
    if not откъде_цвят and builder in СВОЙ_ЦВЯТ:
        цвят = None
    видове = материали_от_името(item.name, item.category)
    return {"builder": builder, "parts": parts, "цвят": цвят, "детайл": обявен_детайл,
            "откъде_цвят": откъде_цвят, "legs": крака_за(item, builder, откъде_цвят),
            "видове": видове, "вариант": вариант_за(item, видове)}


def one_item(item, write: bool) -> Доклад | None:
    избор = строител_за(item)
    if избор is None:
        print(f"  {item.id}: няма строител за вида „{item.category}“")
        return None

    size, откъде = размери(item)
    if size is None:
        print(f"  {item.id}: {откъде} — не се строи")
        return None

    builder, parts = избор

    # Цветът се чете от името на продукта, а не от снимката. При JYSK
    # галерията е обзаведени стаи: там предметът не се отделя от фона и
    # „изрязаното лице" излизаше снимка на цялата стая. Името обаче казва
    # „бял", „дъб сонома", „антрацит" — дума на магазина, не наша догадка.
    цвят, детайл, откъде_цвят = тяло_и_детайл(item.name, item.note)
    # Вторият тон се подава само ако магазинът наистина го е обявил. Иначе
    # всеки строител си има по-добра догадка за своята мебел: скринът
    # затъмнява собствения си цвят за цокъла, гардеробът слага тъмен. Като
    # се подаваше по подразбиране тъмно дърво, изцяло белият скрин TANGE
    # излизаше с кафяв цокъл, какъвто продуктът няма.
    обявен_детайл = детайл if "/" in откъде_цвят else None
    if not откъде_цвят and builder in СВОЙ_ЦВЯТ:
        цвят = None                 # хромът и бялата керамика не са „бежово"
    стъпва = крака_за(item, builder, откъде_цвят)
    видове = материали_от_името(item.name, item.category)
    # Прочетеното по снимките (tools/look_from_photos.py): цветовете и на
    # какво стъпва — по-точни от думите в името; формата остава от вида.
    по_снимки = прочетен_вид(item) if builder in С_ПАРАМЕТРИ else None
    if по_снимки:
        цвят = _rgb(по_снимки.get("body_colour")) or цвят
        обявен_детайл = _rgb(по_снимки.get("frame_colour")) or обявен_детайл
        стъпва = ОСНОВА_КЪМ_СТЪПВА.get(по_снимки.get("base"), стъпва)
        откъде_цвят = "снимките (Gemini)"
    цел = построй(item, size, builder, parts, цвят, обявен_детайл, стъпва, видове,
                  вариант_за(item, видове),
                  параметри=MODELS / f"{item.id}.look.json" if по_снимки else None)

    import trimesh

    зареден = trimesh.load(цел, process=False)
    мрежа = (trimesh.util.concatenate(list(зареден.geometry.values()))
             if hasattr(зареден, "geometry") else зареден)
    габарит = [round(float(v) * 1000, 1) for v in (мрежа.bounds[1] - мрежа.bounds[0])]

    доклад = Доклад(
        item_id=item.id, category=item.category, builder=builder,
        product_url=item.product.url if item.product else "",
        photo_used=("форма и цветове от снимките (Gemini)" if по_снимки
                    else f"цвят „{откъде_цвят}“ от името" if откъде_цвят else ""),
        size_mm=list(size),
        size_from=откъде, parts=parts, faces=len(мрежа.faces),
        built_on=date.today().isoformat(), verdict="годен",
        why=(f"{size[0]:.0f}×{size[1]:.0f}×{size[2]:.0f} мм {откъде}, "
             f"построен в Blender"
             + (", детайлите и цветовете — по снимките (Gemini)" if по_снимки
                else f", цвят „{откъде_цвят}“ от името" if откъде_цвят else "")
             + f", {СТЪПВАНЕ.get(стъпва, 'на крака')}"),
    )
    print(f"  {item.id}: {доклад.verdict} — {доклад.why}  ({доклад.faces} стени)")

    (MODELS / f"{item.id}.json").write_text(
        json.dumps(asdict(доклад), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")

    if write:
        from tools.measure_models import measure as measure_model

        промени = {"model": f"photo:{item.id}"}
        промени["natural_mm"] = list(measure_model(f"photo:{item.id}", item.category))
        patch_item(item.id, промени)
        print(f"      приет · габарит {[round(v) for v in промени['natural_mm']]}")
    return доклад


# Строителите, които разбират прочетеното по снимките (`--params`), и как
# основата от снимките се превежда в „на какво стъпва“.
С_ПАРАМЕТРИ = {"table", "bed", "shelf", "drawers"}
ОСНОВА_КЪМ_СТЪПВА = {"wooden_legs": "wood", "metal_legs": "metal", "metal_frame_x_brace": "metal",
                     "side_panels": "none", "plinth": "plinth", "solid_to_floor": "none", "none": "none"}


def прочетен_вид(item) -> dict | None:
    """`assets/photo/<id>.look.json` — какво Gemini е видял на снимките."""
    файл = MODELS / f"{item.id}.look.json"
    if not файл.exists():
        return None
    return json.loads(файл.read_text(encoding="utf-8"))


def _rgb(текст: str | None):
    """„#rrggbb“ → 0..1, в същия вид като цветовете от името (белият до 0,9)."""
    чисто = (текст or "").lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", чисто):
        return None
    return tuple(min(int(чисто[i:i + 2], 16) / 255, 0.9) for i in (0, 2, 4))


# строители, които работят по снимките на продукта, не по размерите му
ПО_СНИМКИ = {"assembly", "case_spec", "wardrobe_photo", "silhouette"}


def по_снимки(item) -> str | None:
    """С какво е възстановен моделът по снимки — или None, ако е по размери."""
    мерки = MODELS / f"{item.id}.json"
    if not мерки.exists():
        return None
    try:
        данни = json.loads(мерки.read_text(encoding="utf-8"))
    except ValueError:
        return None
    if данни.get("builder") in ПО_СНИМКИ or данни.get("provider") == "photo_reconstruction":
        return данни.get("method") or данни.get("builder")
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Строи мебел в Blender по размери")
    parser.add_argument("--only", nargs="*", default=None, help="кои редове (id)")
    parser.add_argument("--categories", nargs="*", default=None)
    parser.add_argument("--write", action="store_true", help="записва в каталога")
    parser.add_argument("--force-photo", action="store_true",
                        help="строи наново и моделите, възстановени по снимки (сглобка, по описание)")
    args = parser.parse_args(argv)

    if not BLENDER.exists():
        print(f"Няма Blender в {BLENDER}.\n"
              f"Свали го от https://www.blender.org/download/ и разархивирай там.")
        return 1

    catalogue = load()
    редове = [i for i in catalogue.items
              if строител_за(i) is not None
              and (not args.only or i.id in args.only)
              and (not args.categories or i.category in args.categories)]
    # Моделите, възстановени по снимки (вносът, сглобката по описание), не са
    # от общ строител: строени наново оттук, ставаха етажерка вместо пейка.
    if not args.force_photo:
        пазени = [i for i in редове if по_снимки(i)]
        for i in пазени:
            print(f"  {i.id}: възстановен по снимки ({по_снимки(i)}) — пропуснат; --force-photo, ако наистина")
        редове = [i for i in редове if i not in пазени]
    if not редове:
        print("Няма редове за строене.")
        return 0

    print(f"{len(редове)} реда:\n")
    построени = sum(1 for i in редове if one_item(i, args.write) is not None)
    print(f"\nПостроени: {построени} от {len(редове)}.")
    if not args.write:
        print("В каталога не е записано нищо — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
