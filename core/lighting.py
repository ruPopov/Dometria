"""Колко светло е във всяка стая — сметнато, а не на око.

Огледът може да запали лампите, но по картинката не се вижда дали стаята
е осветена добре: екранът има своя яркост, а окото се нагажда. Затова
осветеността се смята така, както я смята осветителен проектант, и се
сравнява с нормата за вида помещение.

Моделът е прост и честен за простотата си:

* **пряка светлина** — от всяко тяло до всяка точка на работната
  равнина (75 см над пода), по закона за обратния квадрат и косинуса на
  ъгъла. Полилей и лампион светят във всички посоки, луната — надолу по
  косинусов закон, какъвто е сноп от 120°;
* **отразена светлина** — приближение на интегриращата сфера: целият
  поток, отразен от стените и тавана с коефициент ρ, разпределен равно
  по всички повърхности на стаята. Скритата LED лента в окачения таван
  свети нагоре и стига до пода само така.

Резултатът е средна осветеност, най-ниска стойност и равномерност
U₀ = E_min / E_ср — трите числа, по които EN 12464-1 оценява осветлението.
Точките на половин метър от стените не се броят, както е по стандарта.

**Какво моделът НЕ прави** — и не бива да се представя, че прави:

* няма сенки: стени, мебели и абажури не спират пряката светлина, с едно
  изключение — горните кухненски шкафове засенчват плота;
* отразената светлина е една и съща навсякъде в стаята (интегрираща
  сфера), без цвета и мястото на стените; истинската е по-силна до
  светлите стени и по-слаба в ъглите;
* сноповете са идеални: полилей, лампион и аплик светят равно във всички
  посоки, а абажурът не поглъща нищо; луната е косинусов сноп;
* денем не се смята — дневната светлина зависи от посоката, сезона и
  часа, а те не са в плана.

Затова числата са **оценка с точност около ±20 %**, достатъчна да се
каже дали стаята е тъмна, в нормата или прекалено светла — не повече.

**Мощност, поток и ефективност (08.11.2026).** Три различни величини, които
не бива да се смесват: ватовете са електрическата консумация на тялото,
лумените — светлината, която излъчва, а луксовете — осветеността върху
повърхност (сметната по-горе от лумените, никога от ватовете). Мощността
е от спецификациите: обявената от магазина, от крушката за цокъла (×
броя крушки) или от ватовете на метър на лентата. Където я няма, остава
неизвестна — не се досмята. Ефективността (lm/W) е сметната само от телата
с известна мощност. Потокът, сметнат от ватовете на вграден LED, е
отбелязан като оценка.

**Нормите.** EN 12464-1 е стандарт за **работни места**; жилищата не
са в обхвата му. Числата в `data/lighting.json` са препоръки за дома от
източниците там (коридорът — от стандарта, за зона за движение), а от
стандарта е методът: работна равнина, E_ср, U₀, коефициент на поддръжка.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from shapely import contains_xy
from shapely.geometry import Point

from core.catalogue import Catalogue, Item
from core.furnish import Placement, room_kind
from core.geometry import detect_rooms
from core.schema import Project

ДАННИ = Path(__file__).resolve().parent.parent / "data" / "lighting.json"

РАБОТНА_РАВНИНА_MM = 750.0
ГРАНИЧНА_ИВИЦА_MM = 500.0
СТЪПКА_MM = 100.0
ОТРАЖЕНИЕ = 0.5          # светли стени и таван; тъмни биха били 0.3
ПОДДРЪЖКА = 0.8          # потокът пада с праха и стареенето

СВЕТЯТ = {"ceiling_lamp", "floor_lamp", "sconce", "downlight", "track_spot"}
ПЛОТ = "kitchen_run"          # по него се мери кухнята
ГОРЕН = "kitchen_upper"       # под него е лентата за плота
ЛЕНТА_ОТ_РЪБА_MM = 40.0       # лентата е в профил, до предния ръб отдолу


def данни() -> dict:
    return json.loads(ДАННИ.read_text(encoding="utf-8"))


@dataclass
class Източник:
    x: float
    y: float
    z: float
    поток: float                  # lm
    разпределение: str            # "всички" | "надолу" | "нагоре"
    откъде: str = ""              # как е намерен потокът
    име: str = ""
    kelvin: int | None = None
    мощност: float | None = None  # W — от спецификацията; None — не е известна
    мощност_откъде: str = ""
    оценен: bool = False          # потокът е сметнат от ватовете, не е обявен
    тяло: str = ""                # кое тяло (за разбивката): името или лентата
    метри: float | None = None    # лентата — колко метра е това парче
    крушка: dict | None = None    # лампа с цокъл: крушката, с която свети, и колко са


@dataclass
class Стая:
    име: str
    вид: str
    площ_m2: float
    средна: float
    най_ниска: float
    равномерност: float
    норма: dict
    източници: list[Източник] = field(default_factory=list)
    решетка: np.ndarray | None = None
    обхват: tuple[float, float, float, float] | None = None
    плот: float | None = None            # средно по кухненския плот
    плот_мин: float | None = None

    @property
    def мерено(self) -> float:
        """Кухнята се мери по плота — там се работи; другите — по стаята."""
        return self.плот if self.плот is not None else self.средна

    @property
    def присъда(self) -> str:
        if not self.норма:
            return "—"
        if self.мерено < self.норма["min"]:
            return "тъмно"
        if self.мерено > self.норма["max"] * 1.5:
            return "прекалено"
        if self.мерено > self.норма["max"]:
            return "ярко"
        if self.равномерност < self.норма.get("u0", 0.4):
            return "петна"
        return "добре"

    def като_речник(self) -> dict:
        return {
            "room": self.име, "kind": self.вид, "area_m2": round(self.площ_m2, 2),
            "lux_avg": round(self.средна), "lux_min": round(self.най_ниска),
            "uniformity": round(self.равномерност, 2),
            "norm": self.норма, "verdict": self.присъда,
            "counter_lux": None if self.плот is None else round(self.плот),
            "counter_lux_min": None if self.плот_мин is None else round(self.плот_мин),
            "lumens_total": round(sum(и.поток for и in self.източници)),
            "sources": [{"name": и.име, "lumens": round(и.поток), "how": и.откъде,
                         "kelvin": и.kelvin} for и in self.източници],
            **мощност_на_стаята(self.източници),
        }


def брой_крушки(име: str) -> int:
    """„До 6х40 W, 6хЕ27“ → 6; латиница и кирилица, „x“, „х“ и „×“."""
    import re

    намерено = re.search(r"(\d+)\s*[xх×]\s*(?:[EЕ]\s*\d{2}|G\s*9|GU\s*10)", име, re.I)
    return max(1, int(намерено.group(1))) if намерено else 1


def крушка_за(item: Item, настройки: dict) -> tuple[dict, int, str] | None:
    """Крушката, с която свети лампа, продавана без светлина: продуктът за
    цокъла ѝ, колко са и кой е цокълът. None — тялото има своя светлина."""
    if item.lumens:
        return None
    цокъл = item.socket or настройки["default_socket"].get(item.category)
    if not цокъл or цокъл not in настройки["bulbs"]:
        return None
    крушка = настройки["bulbs"][цокъл]
    # полилеят с „6хЕ27“ свети с шест крушки, не с една — и с по-меки
    брой = брой_крушки(item.name)
    мека = брой >= 3 or getattr(item, "role", None) in ("bedside", "accent")
    if мека and цокъл in настройки.get("bulbs_decorative", {}):
        крушка = настройки["bulbs_decorative"][цокъл]
    return крушка, брой, цокъл


def мощност_на(item: Item, настройки: dict) -> tuple[float | None, str]:
    """Колко вата консумира тялото и откъде се знае — по същия ред като потока.

    Ватовете на лампа с цокъл в името на магазина („1xG9 10W“) са най-голямата
    позволена крушка, не консумацията — затова там се брои крушката."""
    if item.lumens:
        return (item.watts, "обявена от магазина") if item.watts else (None, "не е обявена")
    с_крушка = крушка_за(item, настройки)
    if с_крушка:
        крушка, брой, цокъл = с_крушка
        if not крушка.get("watts"):
            return None, f"крушка {цокъл}: мощността не е обявена"
        типична = " (типична стойност)" if крушка.get("typical") else ""
        return (float(крушка["watts"]) * брой,
                (f"{брой} × {крушка['watts']:g} W" if брой > 1 else f"{крушка['watts']:g} W")
                + f" — крушка {цокъл}{типична}")
    if item.watts:
        return item.watts, "обявена от магазина"
    return None, "неизвестна"


def поток_на(item: Item, настройки: dict) -> tuple[float, str, int | None]:
    """Колко лумена дава тялото и откъде се знае.

    1. обявено на страницата на продукта;
    2. от крушката за цокъла му — истински продукт от `data/lighting.json`;
    3. вграден LED без обявен поток — от мощността, като оценка.
    """
    if item.lumens:
        return item.lumens, "обявен от магазина", item.kelvin
    с_крушка = крушка_за(item, настройки)
    if с_крушка:
        крушка, брой, цокъл = с_крушка
        return (float(крушка["lumens"]) * брой,
                f"{брой} × крушка {цокъл}: {крушка['name']}" if брой > 1 else f"крушка {цокъл}: {крушка['name']}",
                крушка.get("kelvin"))
    if item.watts:
        return (item.watts * настройки["integrated_lm_per_w"],
                f"оценка: {item.watts:g} W × {настройки['integrated_lm_per_w']} lm/W",
                item.kelvin)
    return 0.0, "неизвестен", item.kelvin


def източници(catalogue: Catalogue, placements: list[Placement],
              настройки: dict) -> dict[str, list[Източник]]:
    """Всички светещи тела, по стаи, с потока и мястото на светлината."""
    по_стая: dict[str, list[Източник]] = {}
    лента = настройки.get("cove_strip")
    for p in placements:
        item = catalogue.get(p.item_id)
        if item.category == ГОРЕН and лента:
            x, y = _предният_ръб(p, item)
            по_стая.setdefault(p.room_id, []).append(Източник(
                x, y, p.elevation_mm, лента["lumens_per_m"] * item.width_mm / 1000.0,
                "надолу", f"{лента['lumens_per_m']} lm/m × {item.width_mm / 1000:.1f} m",
                f"LED лента под {item.name}", лента.get("kelvin"),
                **_на_лентата(лента, item.width_mm / 1000.0)))
            continue
        if item.category not in СВЕТЯТ:
            continue
        поток, откъде, kelvin = поток_на(item, настройки)
        if поток <= 0:
            continue
        височина = item.height_mm * p.scale_z
        if item.category == "downlight":
            z, разпределение = p.elevation_mm, "надолу"
        elif item.category == "track_spot":
            # насочен към стената: на пода стига отразено от нея, не пряко
            z, разпределение = p.elevation_mm, "нагоре"
        elif item.category == "ceiling_lamp":
            # крушката е в долната част на абажура
            z, разпределение = p.elevation_mm + височина * 0.3, "всички"
        elif item.category == "floor_lamp":
            z, разпределение = p.elevation_mm + височина * 0.85, "всички"
        else:
            z, разпределение = p.elevation_mm + височина / 2, "всички"
        мощност, мощност_откъде = мощност_на(item, настройки)
        с_крушка = крушка_за(item, настройки)
        крушка = None
        if с_крушка:
            к, брой, цокъл = с_крушка
            крушка = {"name": к["name"], "socket": цокъл, "count": брой, "watts": к.get("watts"),
                      "lumens": к["lumens"], "typical": bool(к.get("typical"))}
        по_стая.setdefault(p.room_id, []).append(Източник(
            p.centre_mm[0], p.centre_mm[1], z, поток, разпределение,
            откъде, item.name, kelvin, мощност, мощност_откъде,
            оценен=откъде.startswith("оценка"), тяло=item.name, крушка=крушка))
    return по_стая


def _на_лентата(лента: dict, метри: float) -> dict:
    """Мощността на парче LED лента — от ватовете на метър на продукта."""
    w = лента.get("watts_per_m")
    return {"мощност": w * метри if w else None,
            "мощност_откъде": f"{w:g} W/m × {метри:.2f} m" if w else "не е обявена",
            "тяло": лента["name"], "метри": метри}


def _предният_ръб(p: Placement, item: Item) -> tuple[float, float]:
    """Точката под предния ръб на окачен шкаф — там е профилът с лентата.

    Предната страна е по-далечната от стената: от средата на шкафа
    навън, по посоката от най-близкия ъгъл на отпечатъка към средата."""
    c = p.footprint.centroid
    ъгли = list(p.footprint.exterior.coords)[:4]
    # средите на четирите страни; гърбът е най-близо до стената, а предът
    # е срещу него
    страни = [((ъгли[i][0] + ъгли[(i + 1) % 4][0]) / 2,
               (ъгли[i][1] + ъгли[(i + 1) % 4][1]) / 2) for i in range(4)]
    ъгъл = math.radians(p.rotation_deg)
    # в плана лицето на мебелта гледа по +y при 0° (−Z в glTF)
    напред = (-math.sin(ъгъл), math.cos(ъгъл))
    отпред = max(страни, key=lambda s: (s[0] - c.x) * напред[0] + (s[1] - c.y) * напред[1])
    dx, dy = отпред[0] - c.x, отпред[1] - c.y
    дълж = math.hypot(dx, dy) or 1.0
    return (отпред[0] - dx / дълж * ЛЕНТА_ОТ_РЪБА_MM,
            отпред[1] - dy / дълж * ЛЕНТА_ОТ_РЪБА_MM)


def лента_в_ниша(project: Project, room, настройки: dict,
                 ceiling_id: str = "cove") -> Източник | None:
    """Скритата LED лента в нишата на окачения таван — свети нагоре.

    Дължината е по вътрешния ръб на борда, както се реже лентата."""
    from core.ceiling import ниши

    лента = настройки.get("cove_strip")
    ниша = ниши(project, ceiling_id).get(room.room_id)
    if not лента or ниша is None:
        return None
    if ниша.вид == "lines":
        return None                 # линиите са отделни източници — `линии_в_тавана`
    c = ниша.поле.centroid
    височина = project.ceiling_mm - (ниша.спускане_mm - ниша.дебелина_mm if ниша.вид == "floating"
                                     else ниша.спускане_mm)
    return Източник(c.x, c.y, височина,
                    лента["lumens_per_m"] * ниша.лента_m, "нагоре",
                    f"{лента['lumens_per_m']} lm/m × {ниша.лента_m:.1f} m",
                    лента["name"], лента.get("kelvin"), **_на_лентата(лента, ниша.лента_m))


ЛИНИЯ_СТЪПКА_MM = 600.0


def линии_в_тавана(project: Project, room, настройки: dict, ceiling_id: str) -> list[Източник]:
    """LED линиите в окачения таван светят надолу: всяка е редица източници
    през 60 см, с потока на лентата за своето парче."""
    from core.ceiling import ниши

    лента = настройки.get("cove_strip")
    ниша = ниши(project, ceiling_id).get(room.room_id)
    if not лента or ниша is None or ниша.вид != "lines":
        return []
    out = []
    for линия in ниша.линии:
        брой = max(1, round(линия.length / ЛИНИЯ_СТЪПКА_MM))
        парче = линия.length / брой / 1000.0
        for к in range(брой):
            т = линия.interpolate((к + 0.5) / брой, normalized=True)
            out.append(Източник(т.x, т.y, project.ceiling_mm - 5.0, лента["lumens_per_m"] * парче,
                                "надолу", f"{лента['lumens_per_m']} lm/m × {парче:.2f} m",
                                "LED лента в профил", лента.get("kelvin"), **_на_лентата(лента, парче)))
    return out


def тела(светлини: list[Източник]) -> list[dict]:
    """Разбивката по тела: еднаквите се броят заедно, лентата — в метри.

    Всяко число е от спецификацията на продукта (и казва откъде е); сборът
    на мощността е само от известните — неизвестната не е нула."""
    групи: dict[tuple, dict] = {}
    for и in светлини:
        лента = и.метри is not None
        ключ = ("лента", и.тяло) if лента else ("тяло", и.тяло or и.име, None if и.мощност is None else round(и.мощност, 2),
                                               round(и.поток, 1), и.kelvin)
        г = групи.get(ключ)
        if г is None:
            г = групи[ключ] = {"name": и.тяло or и.име, "unit": "m" if лента else "pcs", "qty": 0.0,
                               "power_total_w": 0.0, "lumens_total": 0.0, "kelvin": и.kelvin,
                               "power_known": и.мощност is not None, "power_source": и.мощност_откъде,
                               "lumens_source": и.откъде, "lumens_estimated": и.оценен,
                               "bulb": и.крушка, "kind": _вид(и)}
        г["qty"] += и.метри if лента else 1
        г["lumens_total"] += и.поток
        if и.мощност is None:
            г["power_known"] = False
        else:
            г["power_total_w"] += и.мощност
        if лента:                      # парчетата на лентата — с общата дължина
            г["power_source"] = г["power_source"].split(" × ")[0] + f" × {г['qty']:.2f} m" if г["power_known"] else г["power_source"]
            г["lumens_source"] = г["lumens_source"].split(" × ")[0] + f" × {г['qty']:.2f} m"
    out = []
    for г in групи.values():
        брой = г["qty"]
        known = г["power_known"]
        out.append({
            "name": г["name"], "unit": г["unit"],
            "qty": round(брой, 2) if г["unit"] == "m" else int(брой),
            "power_w": round(г["power_total_w"] / брой, 2) if known and брой else None,
            "power_total_w": round(г["power_total_w"], 1) if known else None,
            "lumens": round(г["lumens_total"] / брой) if брой else 0,
            "lumens_total": round(г["lumens_total"]),
            "efficacy_lm_w": round(г["lumens_total"] / г["power_total_w"], 1) if known and г["power_total_w"] else None,
            "kelvin": г["kelvin"], "power_source": г["power_source"], "lumens_source": г["lumens_source"],
            "lumens_estimated": г["lumens_estimated"],
            # откъде са числата — за превода в огледа: shop | bulb | strip | estimate | missing
            "power_kind": "missing" if not known else ("strip" if г["unit"] == "m" else
                                                         "bulb" if г["bulb"] else "shop"),
            "lumens_kind": г["kind"],
            "bulb": г["bulb"],
        })
    out.sort(key=lambda r: (r["unit"] == "m", -r["lumens_total"]))
    return out


def _вид(и: Източник) -> str:
    """Откъде е потокът: от магазина, от крушката, от лентата, оценка или няма."""
    if и.метри is not None:
        return "strip"
    if и.оценен:
        return "estimate"
    if и.крушка:
        return "bulb"
    return "shop" if и.поток > 0 else "missing"


def мощност_на_стаята(светлини: list[Източник]) -> dict:
    """Ватовете, лумените и ефективността на стаята — само от спецификациите."""
    редове = тела(светлини)
    известни = [и for и in светлини if и.мощност is not None]
    ватове = sum(и.мощност for и in известни)
    return {
        "power_w": round(ватове, 1),
        "power_unknown": sum(1 for р in редове if р["power_total_w"] is None),
        "efficacy_lm_w": round(sum(и.поток for и in известни) / ватове, 1) if ватове else None,
        "fixture_count": sum(р["qty"] for р in редове if р["unit"] == "pcs"),
        "strip_m": round(sum(р["qty"] for р in редове if р["unit"] == "m"), 2),
        "fixtures": редове,
    }


def обобщение(стаи: list[dict], часа_на_ден: float, евро_за_kwh: float) -> dict:
    """Целият апартамент: инсталирана мощност, поток, тела и — като оценка —
    консумацията, ако всички лампи светят средно `часа_на_ден` на ден.

    Огледът смята същото в браузъра (с часовете и цената, които човекът
    въведе); тук е за проверката."""
    if часа_на_ден < 0 or часа_на_ден > 24:
        raise ValueError("часовете на ден са между 0 и 24")
    if евро_за_kwh < 0:
        raise ValueError("цената не може да е отрицателна")
    ватове = sum(с.get("power_w") or 0 for с in стаи)
    kwh_ден = ватове * часа_на_ден / 1000.0
    return {
        "power_w": round(ватове, 1),
        "lumens": round(sum(с.get("lumens_total") or 0 for с in стаи)),
        "fixtures": sum(с.get("fixture_count") or 0 for с in стаи),
        "strip_m": round(sum(с.get("strip_m") or 0 for с in стаи), 2),
        "power_unknown": sum(с.get("power_unknown") or 0 for с in стаи),
        "kwh_day": round(kwh_ден, 3),
        "kwh_month": round(kwh_ден * 30, 2),
        "kwh_year": round(kwh_ден * 365, 1),
        "eur_month": round(kwh_ден * 30 * евро_за_kwh, 2),
        "eur_year": round(kwh_ден * 365 * евро_за_kwh, 2),
    }


def осветеност(room, светлини: list[Източник], ceiling_mm: float = 2700.0):
    """Решетка на осветеността по работната равнина и нейният обхват."""
    ниско_x, ниско_y, високо_x, високо_y = room.polygon.bounds
    xs = np.arange(ниско_x + СТЪПКА_MM / 2, високо_x, СТЪПКА_MM)
    ys = np.arange(ниско_y + СТЪПКА_MM / 2, високо_y, СТЪПКА_MM)
    X, Y = np.meshgrid(xs, ys)
    # лентата в нишата стига до пода само отразена — от тавана, който осветява
    E = (_пряка(светлини, X, Y, РАБОТНА_РАВНИНА_MM)
         + _отразена(room, светлини, ceiling_mm)) * ПОДДРЪЖКА

    вътре = contains_xy(room.polygon, X, Y)
    мерено = contains_xy(room.polygon.buffer(-ГРАНИЧНА_ИВИЦА_MM), X, Y)
    E = np.where(вътре, E, np.nan)
    # обхватът е на клетките, не на стаята — картата ляга точно на пода
    return E, мерено, (float(ниско_x), float(ниско_y),
                       float(ниско_x + len(xs) * СТЪПКА_MM),
                       float(ниско_y + len(ys) * СТЪПКА_MM))


def доклад(project: Project, catalogue: Catalogue, placements: list[Placement],
           с_лента: bool = False, таван: str | None = None) -> list[Стая]:
    """Осветеността на всяка стая, сравнена с нормата ѝ.

    ``таван`` е вариантът от `data/lighting.json`; ``с_лента`` е краткото
    име за окачения таван с LED лента."""
    таван = таван or ("cove" if с_лента else "plain")
    настройки = данни()
    по_стая = източници(catalogue, placements, настройки)
    стаи = []
    for room in detect_rooms(project):
        светлини = list(по_стая.get(room.room_id, []))
        if таван != "plain":
            лента = лента_в_ниша(project, room, настройки, таван)
            if лента:
                светлини.append(лента)
            светлини.extend(линии_в_тавана(project, room, настройки, таван))
        вид = room_kind(room.name)
        норма = настройки["norms"].get(вид, {})
        if not светлини:
            стаи.append(Стая(room.name, вид, room.polygon.area / 1e6, 0, 0, 0, норма))
            continue
        E, мерено, обхват = осветеност(room, светлини, project.ceiling_mm)
        стойности = E[мерено & ~np.isnan(E)]
        if стойности.size == 0:
            стойности = E[~np.isnan(E)]
        средна = float(np.mean(стойности))
        най_ниска = float(np.min(стойности))
        плот, плот_мин = на_плота(room, светлини, catalogue, placements, project.ceiling_mm)
        стаи.append(Стая(room.name, вид, room.polygon.area / 1e6, средна, най_ниска,
                         най_ниска / средна if средна else 0.0, норма, светлини, E, обхват,
                         плот, плот_мин))
    return стаи


def за_огледа(project: Project, catalogue: Catalogue, placements: list[Placement],
              out_dir: Path, style: str) -> dict:
    """Докладът за всеки вариант на тавана, с картите като PNG до модела.

    Огледът показва числата до всяка стая нощем и слага картата върху
    пода; обхватът е в координатите на glTF (метри, Y нагоре, Z = −y)."""
    from core.ceiling import варианти

    папка = out_dir / "lighting"
    папка.mkdir(parents=True, exist_ok=True)
    стаи_id = {room.name: room.room_id for room in detect_rooms(project)}
    out = {}
    for в in варианти():
        редове = []
        for стая in доклад(project, catalogue, placements, таван=в["id"]):
            ред = стая.като_речник()
            ред["room_id"] = стаи_id.get(стая.име)
            if стая.решетка is not None:
                име = f"{style}-{в['id']}-{ред['room_id']}.png"
                карта(стая, папка / име)
                x0, y0, x1, y1 = стая.обхват
                ред["heatmap"] = f"lighting/{име}"
                ред["heatmap_bounds"] = [x0 / 1000, -y1 / 1000, x1 / 1000, -y0 / 1000]
            редове.append(ред)
        out[в["id"]] = редове
    return out


def под_шкафовете(catalogue: Catalogue, placements: list[Placement]) -> dict:
    """Какво струва лентата под горните шкафове: лента, профил, захранване."""
    from core.ceiling import вариант

    настройки = данни()
    лента = настройки["cove_strip"]
    метри = sum(catalogue.get(p.item_id).width_mm for p in placements
                if catalogue.get(p.item_id).category == ГОРЕН) / 1000.0
    if not метри:
        return {"lines": [], "total_eur": 0.0, "strip_m": 0.0}
    части = (вариант("cove") or {}).get("parts", {})
    редове = [{"name": лента["name"], "qty": math.ceil(метри / лента["roll_m"]), "unit": "бр.",
               "price": лента["price_per_roll"], "url": лента["url"], "shop": лента["shop"]}]
    if "profile" in части:
        п = части["profile"]
        редове.append({"name": п["name"], "qty": math.ceil(метри / п["length_m"]), "unit": "бр.",
                       "price": п["price"], "url": п["url"], "shop": п["shop"]})
    if "driver" in части:
        з = части["driver"]
        редове.append({"name": з["name"], "qty": 1, "unit": "бр.",
                       "price": з["price"], "url": з["url"], "shop": з["shop"]})
    for р in редове:
        р["total"] = round(р["qty"] * р["price"], 2)
    return {"lines": редове, "total_eur": round(sum(р["total"] for р in редове), 2),
            "strip_m": round(метри, 2)}


def карта(стая: Стая, път: Path, горна: float | None = None) -> Path:
    """Картата на осветеността като PNG — огледът я слага върху пода.

    Скалата е по нормата на стаята: зелено е в нормата, синьо под нея,
    жълто-червено над нея. Така на пода се вижда не само колко, но и къде
    е тъмно.
    """
    from PIL import Image

    E = стая.решетка
    норма = стая.норма or {"min": 100, "max": 300}
    горна = горна or норма["max"] * 1.6
    стойност = np.clip(np.nan_to_num(E, nan=0.0) / горна, 0, 1)
    долна = норма["min"] / горна
    горе = норма["max"] / горна

    rgba = np.zeros(E.shape + (4,), dtype=np.uint8)
    # под нормата: от тъмносиньо към синьо
    под = стойност < долна
    t = np.where(под, стойност / max(долна, 1e-6), 0)
    rgba[..., 0] = np.where(под, 40 + 30 * t, 0)
    rgba[..., 1] = np.where(под, 60 + 90 * t, 0)
    rgba[..., 2] = np.where(под, 140 + 100 * t, 0)
    # в нормата: зелено
    в = (стойност >= долна) & (стойност <= горе)
    rgba[..., 0] = np.where(в, 70, rgba[..., 0])
    rgba[..., 1] = np.where(в, 190, rgba[..., 1])
    rgba[..., 2] = np.where(в, 90, rgba[..., 2])
    # над нормата: от жълто към червено
    над = стойност > горе
    t = np.where(над, (стойност - горе) / max(1 - горе, 1e-6), 0)
    rgba[..., 0] = np.where(над, 240, rgba[..., 0])
    rgba[..., 1] = np.where(над, 210 - 150 * t, rgba[..., 1])
    rgba[..., 2] = np.where(над, 60, rgba[..., 2])
    rgba[..., 3] = np.where(np.isnan(E), 0, 170)
    # редовете на решетката вървят с y нагоре, картинката — надолу
    Image.fromarray(np.flipud(rgba), "RGBA").resize(
        (E.shape[1] * 4, E.shape[0] * 4), Image.NEAREST).save(път)
    return път


def _пряка(светлини: list[Източник], X, Y, z: float, препятствия=()) -> np.ndarray:
    """Пряката осветеност в точките (X, Y) на височина z.

    ``препятствия`` са кутии (отпечатък, долу, горе): светлина, чийто път
    минава през тях, не стига до точката — горният шкаф засенчва плота
    от луните в тавана."""
    E = np.zeros_like(X, dtype=float)
    for и in светлини:
        if и.разпределение == "нагоре":
            continue
        dx, dy = (X - и.x) / 1000.0, (Y - и.y) / 1000.0
        dz = (и.z - z) / 1000.0
        if dz <= 0:
            continue
        d2 = dx * dx + dy * dy + dz * dz
        cos_θ = dz / np.sqrt(d2)
        if и.разпределение == "надолу":
            сила = и.поток / math.pi * cos_θ          # косинусов сноп
        else:
            сила = и.поток / (4 * math.pi)            # равно във всички посоки
        принос = сила * cos_θ / d2
        if препятствия:
            принос = принос * ~_засенчено(и, X, Y, z, препятствия)
        E += принос
    return E


def _засенчено(и: Източник, X, Y, z: float, препятствия) -> np.ndarray:
    """Кои точки не виждат източника заради кутия по пътя."""
    from shapely.geometry import LineString

    скрити = np.zeros(X.shape, dtype=bool)
    for отпечатък, долу, горе in препятствия:
        if и.z <= долу:
            continue                  # източникът е под кутията — лентата
        for индекс in np.ndindex(X.shape):
            x, y = X[индекс], Y[индекс]
            # частта от пътя между долу и горе на кутията, в план
            t1 = max(0.0, (долу - z) / (и.z - z))
            t2 = min(1.0, (горе - z) / (и.z - z))
            if t1 >= t2:
                continue
            отсечка = LineString([(x + (и.x - x) * t1, y + (и.y - y) * t1),
                                  (x + (и.x - x) * t2, y + (и.y - y) * t2)])
            if отсечка.intersects(отпечатък):
                скрити[индекс] = True
    return скрити


def _отразена(room, светлини: list[Източник], ceiling_mm: float) -> float:
    """Отразената светлина: целият поток по ρ/(1−ρ), по всички повърхности."""
    площ = room.polygon.area / 1e6
    повърхности = 2 * площ + room.polygon.exterior.length / 1000.0 * ceiling_mm / 1000.0
    return sum(и.поток for и in светлини) * ОТРАЖЕНИЕ / (повърхности * (1 - ОТРАЖЕНИЕ))


def на_плота(room, светлини: list[Източник], catalogue: Catalogue,
             placements: list[Placement], ceiling_mm: float):
    """Средна и най-ниска осветеност върху кухненския плот, или (None, None).

    Нормата за кухнята е по работния плот, а той е до стената — точно в
    ивицата, която общото мерене изключва. Затова се мери отделно, в
    точки по плота, със сянката от горните шкафове."""
    плотове, препятствия = [], []
    # котлоните не са работен плот — както печката досега не беше
    котлони = [p.centre_mm for p in placements
               if p.room_id == room.room_id and catalogue.get(p.item_id).category == "hob"]
    for p in placements:
        if p.room_id != room.room_id:
            continue
        item = catalogue.get(p.item_id)
        if item.category == ПЛОТ and any(p.footprint.contains(Point(*c)) for c in котлони):
            continue
        if item.category == ПЛОТ:
            плотове.append((p.footprint, p.elevation_mm + item.height_mm * p.scale_z))
        elif item.category == ГОРЕН:
            препятствия.append((p.footprint, p.elevation_mm,
                                p.elevation_mm + item.height_mm * p.scale_z))
    if not плотове:
        return None, None
    стойности = []
    for отпечатък, височина in плотове:
        # точките са на 10 см от ръбовете — там се реже и готви
        вътре = отпечатък.buffer(-60.0)
        x0, y0, x1, y1 = вътре.bounds
        xs = np.arange(x0 + 50.0, x1, СТЪПКА_MM)
        ys = np.arange(y0 + 50.0, y1, СТЪПКА_MM)
        if not len(xs) or not len(ys):
            continue
        X, Y = np.meshgrid(xs, ys)
        E = _пряка(светлини, X, Y, височина, препятствия)
        стойности.extend(E[contains_xy(вътре, X, Y)].ravel().tolist())
    if not стойности:
        return None, None
    отразена = _отразена(room, светлини, ceiling_mm)
    стойности = (np.array(стойности) + отразена) * ПОДДРЪЖКА
    return float(np.mean(стойности)), float(np.min(стойности))


def средна_и_равномерност(room, светлини: list[Източник],
                          ceiling_mm: float) -> tuple[float, float]:
    """E_ср и U₀ в мерената зона — за проектиране до нормата."""
    if not светлини:
        return 0.0, 0.0
    E, мерено, _ = осветеност(room, светлини, ceiling_mm)
    стойности = E[мерено & ~np.isnan(E)]
    if стойности.size == 0:
        стойности = E[~np.isnan(E)]
    if not стойности.size:
        return 0.0, 0.0
    средна = float(np.mean(стойности))
    return средна, (float(np.min(стойности)) / средна if средна else 0.0)


def средна_за(room, светлини: list[Източник], ceiling_mm: float) -> float:
    """Средната осветеност в мерената зона — за проектиране до нормата."""
    if not светлини:
        return 0.0
    E, мерено, _ = осветеност(room, светлини, ceiling_mm)
    стойности = E[мерено & ~np.isnan(E)]
    if стойности.size == 0:
        стойности = E[~np.isnan(E)]
    return float(np.mean(стойности)) if стойности.size else 0.0


def main(argv=None) -> int:
    import argparse

    from core.catalogue import load
    from core.furnish import furnish

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, nargs="?", default=Path("samples/demo/plan.json"))
    parser.add_argument("--style", default="modern")
    parser.add_argument("--cove", action="store_true", help="със скритата LED лента в тавана")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    project = Project.model_validate(json.loads(args.plan.read_text(encoding="utf-8")))
    catalogue = load()
    placements = furnish(project, catalogue, args.style)
    for стая in доклад(project, catalogue, placements, args.cove):
        н = стая.норма
        print(f"{стая.име:9s} {стая.площ_m2:5.1f} м²  средно {стая.средна:4.0f} lx  "
              f"мин {стая.най_ниска:4.0f}  U₀ {стая.равномерност:.2f}  "
              f"норма {н.get('min', '?')}–{н.get('max', '?')}"
              + (f"  плот {стая.плот:.0f} (мин {стая.плот_мин:.0f})" if стая.плот is not None else "")
              + f"  → {стая.присъда}")
        if args.verbose:
            for и in стая.източници:
                print(f"      {и.поток:6.0f} lm  {и.име[:44]:46s} ({и.откъде})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

