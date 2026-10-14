"""Проверка на подредбата: къде обзавеждането е сбъркано и защо.

Разполагането се пише правило по правило и всяко поотделно изглежда
разумно. Сбърканото излиза, когато правилата се срещнат: картината
„над дивана" пада върху прозореца, защото диванът е под него; завесата
стига до пода, а пред прозореца вече стои етажерка; аплиците се лепят
на стената, която вече е облицована с ламели, и потъват в тях.

Затова проверката не гледа правилата, а **резултата** — всички
поставени предмети заедно, в три измерения, с отворите и облицовката.
Всяка грешка идва с име на вид, за да може да се брои и да се пази с
тест, че не се връща.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import MultiLineString, Point, Polygon

from core.build3d import CUT_MARGIN_MM, opening_footprint
from core.catalogue import Catalogue
from core.furnish import Placement
from core.geometry import detect_rooms, wall_lines
from core.schema import Project

# Окачени по стената — за тях отворите и облицовката са пречка.
ПО_СТЕНАТА = {"wall_art", "mirror", "sconce", "kitchen_upper", "hood",
              "vanity", "bath_cabinet", "towel_rail", "shower_set"}
# Окачени, но на височината на човек: шкафът с умивалник и колоната се
# заобикалят като мебел на пода.
ОКАЧЕНИ_ПРЕЧАТ = {"vanity", "bath_cabinet"}
# Висят, но на своето място: умивалникът е на стената, но стои и над пода
# на банята; завесата и щората висят над прозореца, не върху него.
ОКАЧЕНИ = ПО_СТЕНАТА | {"sink", "curtain", "blind"}
# Висят от тавана — горният им ръб е таванът.
ОТ_ТАВАНА = {"ceiling_lamp", "downlight", "track", "track_spot"}
# спотът виси под релсата — горният му ръб е долният ръб на релсата
ПОД_РЕЛСАТА_MM = 60.0
ВИСЯЩА_С_КАБЕЛ_MM = 400.0
# Под тях трябва свободен под: окачен умивалник над казанче не става.
ПОД_НЕГО_ПРАЗНО = {"sink", "vanity"}
# Пред прозорец могат само ниските — под перваза — и самите завеси.
ПРЕД_ПРОЗОРЕЦА_МОЖЕ = {"curtain", "blind", "rug"}

# Нарочно стоят един в друг: възглавницата е в габарита на дивана, защото
# лежи на седалката му; килимът е под всичко.
ВЪТРЕ_В = {
    "cushion": {"sofa", "bed", "armchair"},
    "throw": {"sofa", "bed", "armchair"},
    # мивката за вграждане е в шкафа за мивка: коритото е под плота
    "kitchen_sink": {"kitchen_run"},
    # фурната е в шкафа за фурна, котлоните — в изреза на плота
    "oven": {"kitchen_run", "hob"},
    "hob": {"kitchen_run", "oven"},
}
ПОД_ВСИЧКО = {"rug"}

# Поставени върху друг предмет: допирът отгоре е нарочен.
ОТГОРЕ = {"vase", "tray", "bowl", "plant_small", "tv", "books", "faucet", "basin_faucet"}

ПЛАН_ТЪРПИМОСТ = 0.02      # дял от по-малкия отпечатък
ВИСОЧИНА_ТЪРПИМОСТ = 15.0  # мм — допир отгоре не е застъпване
СТЕНА_ТЪРПИМОСТ_MM2 = 2000.0   # 2 × 100 см² от отпечатъка може да докосва стената
ПЕРВАЗ_ТЪРПИМОСТ = 20.0        # мебел до перваза не затваря прозореца
ВРАТА_НАВЪТРЕ_MM = 600.0       # толкова пред врата остава за минаване


@dataclass
class Проблем:
    вид: str
    стая: str
    предмет: str
    пояснение: str

    def __str__(self) -> str:
        return f"[{self.вид}] {self.стая}: {self.предмет} — {self.пояснение}"


def _облицовки(project: Project) -> dict[str, Polygon]:
    from core.build3d import cladding_footprints

    return cladding_footprints(project)


def _пред_вратите(project: Project) -> list[Polygon]:
    """Ивицата пред всяка врата и проход, от двете страни на стената."""
    from core.build3d import opening_footprint as следа

    out = []
    for wall in project.walls:
        for opening in project.openings_of(wall.id):
            if opening.kind != "window":
                # margin е отвъд лицето на стената, от всяка страна
                out.append(следа(wall, opening, ВРАТА_НАВЪТРЕ_MM))
    return out


def _отвори(project: Project) -> list[tuple[str, Polygon, float, float]]:
    """Всеки отвор: вид, отпечатък в план (с малко навътре), долу, горе."""
    out = []
    for wall in project.walls:
        for opening in project.openings_of(wall.id):
            следа = opening_footprint(wall, opening, CUT_MARGIN_MM + 250.0)
            долу = opening.sill_mm if opening.kind == "window" else 0.0
            out.append((opening.kind, следа, долу, долу + opening.height_mm))
    return out


def _кутия(catalogue: Catalogue, p: Placement):
    item = catalogue.get(p.item_id)
    return (item, p.footprint, p.elevation_mm,
            p.elevation_mm + item.height_mm * getattr(p, "scale_z", 1.0))


def check(project: Project, catalogue: Catalogue,
          placements: list[Placement]) -> list[Проблем]:
    """Всички намерени проблеми в една подредба."""
    стаи = {room.room_id: room for room in detect_rooms(project)}
    облицовки = _облицовки(project)
    отвори = _отвори(project)
    врати = _пред_вратите(project)
    таван = project.ceiling_mm
    проблеми: list[Проблем] = []

    def име(p: Placement) -> str:
        return catalogue.get(p.item_id).name[:38]

    def стая(p: Placement) -> str:
        return стаи[p.room_id].name if p.room_id in стаи else p.room_id

    кутии = [(_кутия(catalogue, p), p) for p in placements]

    def опора_под(item, следа, долу, p) -> bool:
        """Стои ли на нещо: горната плоскост на друг предмет под него."""
        for (друг, сл, д, г), q in кутии:
            if q is p or q.room_id != p.room_id:
                continue
            if not сл.contains(следа.centroid):
                continue
            if item.category in ВЪТРЕ_В and друг.category in ВЪТРЕ_В[item.category]:
                if д <= долу <= г + ВИСОЧИНА_ТЪРПИМОСТ:
                    return True
            elif abs(долу - г) <= ВИСОЧИНА_ТЪРПИМОСТ:
                return True
        return False

    for (item, следа, долу, горе), p in кутии:
        стая_п = стаи.get(p.room_id)
        на_пода = item.category not in ОКАЧЕНИ | ОТ_ТАВАНА | ОТГОРЕ | set(ВЪТРЕ_В)
        # висящата лампа е с регулируем кабел: обявената височина е с най-
        # дългия; горе ли е над тавана, кабелът е скъсен — тялото виси под него
        if item.category == "ceiling_lamp" and item.height_mm >= ВИСЯЩА_С_КАБЕЛ_MM \
                and горе > таван and долу < таван - 150.0:
            горе = таван

        # 0. през стената: отпечатъкът излиза от стаята
        # фурната е по-дълбока от шкафа — гърбът ѝ е в нишата до стената
        if стая_п is not None and item.category not in ОТ_ТАВАНА | {"oven"}:
            навън = следа.difference(стая_п.polygon).area
            if навън > СТЕНА_ТЪРПИМОСТ_MM2:
                проблеми.append(Проблем(
                    "в_стената", стая(p), име(p), f"{навън / 100:.0f} см² са в стената"))

        # 0б. над тавана
        if горе > таван + ВИСОЧИНА_ТЪРПИМОСТ:
            проблеми.append(Проблем(
                "над_тавана", стая(p), име(p), f"горният ръб е на {горе / 10:.0f} см"))

        # 0в. пред врата — мебел на пода в ивицата за минаване
        if на_пода and item.category not in ПОД_ВСИЧКО:
            for зона in врати:
                if следа.intersection(зона).area > 0.05 * следа.area:
                    проблеми.append(Проблем("пред_врата", стая(p), име(p),
                                            "стои в ивицата пред врата"))
                    break

        # 0г. пред прозорец — по-висока от перваза
        if на_пода and item.category not in ПРЕД_ПРОЗОРЕЦА_МОЖЕ:
            for вид, отпечатък, от, до in отвори:
                if (вид == "window" and горе > от + ПЕРВАЗ_ТЪРПИМОСТ
                        and следа.intersection(отпечатък).area > 100.0):
                    проблеми.append(Проблем(
                        "пред_прозорец", стая(p), име(p),
                        f"висока {горе / 10:.0f} см, первазът е на {от / 10:.0f} см"))
                    break

        # 0д. във въздуха: мебел, която не е на пода, на опора или окачена
        if на_пода and долу > 1.0:
            проблеми.append(Проблем("във_въздуха", стая(p), име(p),
                                    f"на {долу / 10:.0f} см над пода"))
        if (item.category in ОТГОРЕ or item.category in ВЪТРЕ_В) and долу > 1.0 \
                and not опора_под(item, следа, долу, p):
            проблеми.append(Проблем("във_въздуха", стая(p), име(p),
                                    "не стои върху нищо"))
        if item.category in ОТ_ТАВАНА and abs(горе - таван) > (
                ПОД_РЕЛСАТА_MM if item.category == "track_spot" else 30.0):
            проблеми.append(Проблем("във_въздуха", стая(p), име(p),
                                    f"не виси от тавана — горният ръб е на {горе / 10:.0f} см"))

        # 0е. под окачения умивалник трябва свободен под
        if item.category in ПОД_НЕГО_ПРАЗНО:
            for (друг, сл, д, г), q in кутии:
                if (q is not p and q.room_id == p.room_id and д < 1.0
                        and друг.category not in ПОД_ВСИЧКО
                        and следа.intersection(сл).area > 0.05 * следа.area):
                    проблеми.append(Проблем("под_мивката", стая(p),
                                            f"{име(p)} × {име(q)}", "под умивалника няма място"))
        # 1. в облицовката: всичко, което я пресича, освен килима на пода
        облицовка = облицовки.get(p.room_id)
        if (облицовка is not None and item.category not in ПОД_ВСИЧКО
                and следа.intersection(облицовка).area > 50.0):
            проблеми.append(Проблем(
                "в_облицовката", стая(p), име(p),
                f"влиза {следа.intersection(облицовка).area / 1000:.0f} см² в ламелите"))

        # 2. окачено върху отвор
        if item.category in ПО_СТЕНАТА:
            for вид, отпечатък, от, до in отвори:
                if (следа.intersects(отпечатък) and долу < до and горе > от
                        and следа.intersection(отпечатък).area > 100.0):
                    проблеми.append(Проблем(
                        "върху_отвор", стая(p), име(p),
                        "виси върху " + ("прозорец" if вид == "window" else "врата")))
                    break

        # 3. окачено, но не на стена — виси във въздуха
        if item.category in ОКАЧЕНИ and p.room_id in стаи:
            стени = wall_lines(стаи[p.room_id])           # делителната линия не държи нищо
            граница = MultiLineString(стени) if стени else стаи[p.room_id].polygon.exterior
            до_стената = следа.distance(граница)
            if облицовка is not None:
                до_стената = min(до_стената, следа.distance(облицовка))
            if до_стената > 80.0:
                проблеми.append(Проблем(
                    "във_въздуха", стая(p), име(p),
                    f"на {до_стената / 10:.0f} см от най-близката стена"))

    # 4. застъпване в три измерения
    for индекс, ((а, сл_а, д_а, г_а), p_а) in enumerate(кутии):
        for (б, сл_б, д_б, г_б), p_б in кутии[индекс + 1:]:
            if p_а.room_id != p_б.room_id:
                continue
            if а.category in ПОД_ВСИЧКО or б.category in ПОД_ВСИЧКО:
                continue
            if б.category in ВЪТРЕ_В.get(а.category, set()) or \
               а.category in ВЪТРЕ_В.get(б.category, set()):
                continue
            if min(г_а, г_б) - max(д_а, д_б) <= ВИСОЧИНА_ТЪРПИМОСТ:
                continue          # единият е над другия, допират се най-много
            общо = сл_а.intersection(сл_б).area
            if общо <= ПЛАН_ТЪРПИМОСТ * min(сл_а.area, сл_б.area):
                continue
            # поставеното отгоре лежи в габарита на основата си — ако
            # стъпва на горната ѝ плоскост, не е застъпване
            if а.category in ОТГОРЕ and abs(д_а - г_б) <= ВИСОЧИНА_ТЪРПИМОСТ:
                continue
            if б.category in ОТГОРЕ and abs(д_б - г_а) <= ВИСОЧИНА_ТЪРПИМОСТ:
                continue
            вид = ("завеса_в_мебел"
                   if "curtain" in (а.category, б.category) else "застъпване")
            проблеми.append(Проблем(
                вид, стая(p_а), f"{име(p_а)} × {име(p_б)}",
                f"{общо / 100:.0f} см² в план"))

    # 5. в простора на друга мебел — място за минаване и за вратите
    from core.furnish import FLAT, ПРОСТОР_ТЪРПИМОСТ_MM2, СПЪТНИЦИ, простор

    for (item, следа, долу, горе), p in кутии:
        if долу > 1.0:
            continue
        зона = простор(item, p.centre_mm, p.rotation_deg)
        if зона is None:
            continue
        for (друг, сл, д, г), q in кутии:
            if (q is p or q.room_id != p.room_id or д > 1.0 or друг.category in FLAT
                    or друг.category in ОКАЧЕНИ | ОТ_ТАВАНА
                    or друг.category in СПЪТНИЦИ.get(item.category, set())):
                continue
            if сл.intersection(зона).area > ПРОСТОР_ТЪРПИМОСТ_MM2:
                проблеми.append(Проблем("без_място", стая(p), f"{име(q)} × {име(p)}",
                                        "стои в мястото за ползване"))

    проблеми += проходи(project, catalogue, placements)
    проблеми += липсващи(project, catalogue, placements)
    проблеми += санитарни(project, catalogue, placements)
    return проблеми


# --- функцията на стаята -----------------------------------------------------

# Без тях стаята не е това, за което е: кухня без мивка, баня без тоалетна.
ИЗИСКВА = {
    # котлоните — печка, или вграден плот над фурната
    "kitchen": {"kitchen_run", "kitchen_sink", ("stove", "hob"), "fridge"},
    # умивалник или шкаф с умивалник; душ, walk-in или вана
    "bath": {"toilet", ("sink", "vanity"), ("shower", "shower_screen", "bathtub")},
    "toilet": {"toilet"},
    "bedroom": {"bed"},
    "living": {"sofa"},
    "hall": {"shoe_rack"},
    "storage": {"cabinet"},
}

# Пред тези човек трябва да може да застане — там се ползват.
ПОЛЗВАТ_СЕ_ОТПРЕД = {"bed", "sofa", "toilet", "sink", "shower", "kitchen_run", "stove", "fridge",
                     "wardrobe", "desk", "shoe_rack", "cabinet", "tv_stand",
                     "vanity", "bath_cabinet", "bathtub"}
ЛЕКО_ПРОХОД_MM = 600.0       # до мястото за ползване — поне толкова
# До дивана, телевизора и бюфета се стига между тях и масичката — там 45 см
# са нормата (разстоянието от дивана до холната маса), не 60.
ТЕСЕН_ПОДХОД_MM = 440.0
ТЕСЕН_ПОДХОД = {"sofa", "tv_stand", "cabinet", "desk"}
НЕ_ПРЕЧИ = (ОКАЧЕНИ - ОКАЧЕНИ_ПРЕЧАТ) | ОТ_ТАВАНА | ОТГОРЕ | set(ВЪТРЕ_В) | ПОД_ВСИЧКО | {"ceiling_lamp"}


def _пречки(catalogue: Catalogue, placements: list[Placement]):
    """Отпечатъците, които спират човек — мебелите на пода."""
    return [(p, p.footprint) for p in placements
            if p.footprint is not None and p.elevation_mm < 1200.0
            and catalogue.get(p.item_id).category not in НЕ_ПРЕЧИ]


def _компонента(части, точка) -> int | None:
    т = Point(точка)
    най = min(range(len(части)), key=lambda i: части[i].distance(т), default=None)
    return най


def проходи(project: Project, catalogue: Catalogue, placements: list[Placement]) -> list[Проблем]:
    """1) Във всяка стая с две и повече врати остава път между тях, широк
    колкото `ПРОХОД_MM` за вида ѝ (80–90 см). 2) От входната врата се стига
    до мястото пред всяка основна мебел — с поне 60 см: леглото, дивана,
    тоалетната, мивката, душа, плота, хладилника, гардероба."""
    from shapely.ops import unary_union

    from core.furnish import (ПРОХОД_MM, ПРОХОД_ПО_ПОДРАЗБИРАНЕ_MM, _openings_of, _footprint,
                              room_kind)

    стаи = detect_rooms(project)
    пречки = _пречки(catalogue, placements)
    out: list[Проблем] = []
    вход = None
    проходи_врати = []
    for стая_ in стаи:
        отвори = [о for о in _openings_of(project, стая_) if о.вид != "window"]
        for о in отвори:
            if о.навън:
                вход = о.в_стаята()
        if len(отвори) < 2:
            continue
        ширина = ПРОХОД_MM.get(room_kind(стая_.name), ПРОХОД_ПО_ПОДРАЗБИРАНЕ_MM)
        тук = unary_union([f for p, f in пречки if p.room_id == стая_.room_id] or [Polygon()])
        свободно = стая_.polygon.difference(тук).buffer(-ширина / 2)
        части = list(getattr(свободно, "geoms", [свободно])) if not свободно.is_empty else []
        if not части:
            out.append(Проблем("без_проход", стая_.name, "врати", f"няма път от {ширина / 10:.0f} см"))
            continue
        къде = {}
        for о in отвори:
            т = о.в_стаята(ширина / 2 + 60.0)
            номер = _компонента(части, т)
            if части[номер].distance(Point(т)) > ширина / 2 + 50:
                къде[id(о)] = None
            else:
                къде[id(о)] = номер
        if len(set(къде.values())) > 1 or None in къде.values():
            out.append(Проблем("без_проход", стая_.name, "врати",
                               f"между вратите не остава {ширина / 10:.0f} см"))
    # целият апартамент: стаите, свързани през вратите
    за_врати = []
    for wall in project.walls:
        for o in project.openings_of(wall.id):
            if o.kind != "window":
                from core.build3d import opening_footprint

                за_врати.append(opening_footprint(wall, o, 400.0))
    целият = unary_union([с.polygon for с in стаи] + за_врати)
    празно = целият.difference(unary_union([f for _, f in пречки] or [Polygon()]))
    if вход is None:
        return out
    по_ширина = {}
    for ширина in (ЛЕКО_ПРОХОД_MM, ТЕСЕН_ПОДХОД_MM):
        свободно = празно.buffer(-ширина / 2)
        части = list(getattr(свободно, "geoms", [свободно])) if not свободно.is_empty else []
        по_ширина[ширина] = (части, _компонента(части, вход) if части else None)
    for p in placements:
        item = catalogue.get(p.item_id)
        if item.category not in ПОЛЗВАТ_СЕ_ОТПРЕД or p.footprint is None:
            continue
        ширина = ТЕСЕН_ПОДХОД_MM if item.category in ТЕСЕН_ПОДХОД else ЛЕКО_ПРОХОД_MM
        части, от_входа = по_ширина[ширина]
        if not части:
            continue
        ъгъл = math.radians(p.rotation_deg)
        напред = (-math.sin(ъгъл), math.cos(ъгъл))
        d = item.depth_mm / 2 + ширина / 2 + 30.0
        т = (p.centre_mm[0] + напред[0] * d, p.centre_mm[1] + напред[1] * d)
        номер = _компонента(части, т)
        if номер != от_входа or части[номер].distance(Point(т)) > ширина / 2 + 60.0:
            стая_ = next((с.name for с in стаи if с.room_id == p.room_id), p.room_id)
            out.append(Проблем("без_проход", стая_, item.name[:38], "до нея не се стига от входа"))
    # walk-in душът: влиза се през отвора до стъклото, не през стъклото
    части, от_входа = по_ширина[ЛЕКО_ПРОХОД_MM]
    for p in placements:
        зона = getattr(p, "зона", None)
        if зона is None or not части:
            continue
        стая_ = next((с for с in стаи if с.room_id == p.room_id), None)
        пръстен = зона.buffer(ЛЕКО_ПРОХОД_MM / 2 + 30.0, join_style=2).exterior
        точки = [пръстен.interpolate(d) for d in range(0, int(пръстен.length), 100)]
        точки = [т for т in точки if стая_ is not None and стая_.polygon.contains(т)
                 and т.distance(p.footprint) > ЛЕКО_ПРОХОД_MM / 2]
        if not any(_компонента(части, (т.x, т.y)) == от_входа
                   and части[от_входа].distance(т) <= ЛЕКО_ПРОХОД_MM / 2 + 60.0 for т in точки):
            out.append(Проблем("без_проход", стая_.name if стая_ else p.room_id,
                               catalogue.get(p.item_id).name[:38], "до входа на душа не се стига"))
    return out


def липсващи(project: Project, catalogue: Catalogue, placements: list[Placement]) -> list[Проблем]:
    from core.furnish import room_kind

    out = []
    for стая_ in detect_rooms(project):
        нужни = ИЗИСКВА.get(room_kind(стая_.name), set())
        има = {catalogue.get(p.item_id).category for p in placements if p.room_id == стая_.room_id}
        for вид in sorted(нужни, key=str):
            варианти = вид if isinstance(вид, tuple) else (вид,)
            if not има & set(варианти):
                out.append(Проблем("липсва", стая_.name, "/".join(варианти),
                                   "без него стаята не върши работата си"))
    return out


def санитарни(project: Project, catalogue: Catalogue, placements: list[Placement]) -> list[Проблем]:
    """Тоалетната, умивалникът, душът и ваната — на поне 20 см един от
    друг. За walk-in душа се мери зоната зад стъклото, не самото стъкло; в
    нея не стои нищо друго."""
    from core.furnish import САНИТАРЕН_ЛУФТ_MM, САНИТАРИЯ

    out = []
    видове = САНИТАРИЯ | {"vanity", "bathtub", "shower_screen"}
    тела = [p for p in placements if catalogue.get(p.item_id).category in видове]

    def следа(p):
        return p.зона if getattr(p, "зона", None) is not None else p.footprint

    for i, a in enumerate(тела):
        for b in тела[i + 1:]:
            if a.room_id != b.room_id:
                continue
            if catalogue.get(a.item_id).category == catalogue.get(b.item_id).category == "vanity":
                continue            # двойният умивалник е една мебел от два модула
            d = следа(a).distance(следа(b))
            if d < САНИТАРЕН_ЛУФТ_MM - 1:
                out.append(Проблем("санитарен_луфт", a.room_id,
                                   f"{catalogue.get(a.item_id).name[:30]} × {catalogue.get(b.item_id).name[:30]}",
                                   f"{d / 10:.0f} см един от друг"))
    for p in placements:
        зона = getattr(p, "зона", None)
        if зона is None:
            continue
        for q in placements:
            кат = catalogue.get(q.item_id).category
            if (q is p or q.room_id != p.room_id or q.elevation_mm > 1200.0
                    or кат in ПОД_ВСИЧКО | {"shower_set", "downlight"}):
                continue
            if q.footprint.intersection(зона).area > 100.0:
                out.append(Проблем("в_душа", p.room_id, catalogue.get(q.item_id).name[:38],
                                   "стои в душа"))
    return out


def по_вид(проблеми: list[Проблем]) -> dict[str, int]:
    брой: dict[str, int] = {}
    for п in проблеми:
        брой[п.вид] = брой.get(п.вид, 0) + 1
    return брой


def main(argv=None) -> int:
    import argparse
    import json
    from pathlib import Path

    from core.catalogue import load
    from core.furnish import furnish

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, nargs="?",
                        default=Path("samples/demo/plan.json"))
    parser.add_argument("--style", action="append", default=None)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    project = Project.model_validate(json.loads(args.plan.read_text(encoding="utf-8")))
    catalogue = load()
    общо = 0
    for style in args.style or ["modern", "nordic", "classic"]:
        placements = furnish(project, catalogue, style)
        проблеми = check(project, catalogue, placements)
        общо += len(проблеми)
        print(f"{style:8s} {len(placements):3d} предмета · {len(проблеми):2d} проблема  "
              + "  ".join(f"{k} {v}" for k, v in sorted(по_вид(проблеми).items())))
        if args.verbose:
            for п in проблеми:
                print("   ", п)
    return 1 if общо else 0


if __name__ == "__main__":
    raise SystemExit(main())
