"""Банята като композиция: зони, walk-in душ, умивалник, тоалетна, съхранение.

Досега банята се подреждаше правило по правило — душ кабина в далечния
ъгъл, тоалетна до стена, умивалник, където остане. Всяко поотделно беше
разумно, заедно не беше баня: малка кабина в стая от 11 м², умивалникът
до казанчето, етажерка, където се побере.

`BathroomLayoutPlanner` мисли като проектант. Получава многоъгълника на
стаята, вратите, прозорците, стила и продуктите и **пробва** подредбите:

1. душ зона в ъгъл — стъклото по откритата дълга страна, опряно на
   крайната стена, входът — в другия край; душ колоната на гърба, в
   защитената от стъклото част;
2. умивалник — двоен, ако стената го побира, с огледало над всеки и
   смесител на плота; по възможност срещу вратата (първото, което се
   вижда) и близо до нея (първото, което се ползва);
3. тоалетна — с 60 см отпред и по 15 см встрани, настрана от умивалника
   и не срещу вратата;
4. колонен шкаф — до умивалника; лира за хавлии — до входа на душа;
5. свободностояща вана — **само** ако след всичко останало от вратата до
   всяко място за ползване има проход от 80 см.

Пробването е търсене с лъч: на всяка стъпка остават най-добрите частични
подредби. Твърдите условия (в стаята, извън вратите и прозорците, без
застъпване в три измерения, свободно място за ползване, 20 см между
санитарните тела, проход от вратата до всяко място за ползване) отсяват;
оценката (фокус, баланс, обиколка ВРАТА → УМИВАЛНИК → ДУШ → ТОАЛЕТНА →
ШКАФ) подрежда. Координати на ръка няма — всичко се мери от стените и
отворите, затова работи и за друг план.

Не се ли побира walk-in (малка баня), `plan()` връща None и стаята се
подрежда по старата рецепта — с душ кабина.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

from core.catalogue import Catalogue, Item
from core.furnish import WallSegment, pick_all, wall_segments, Отвор

# --- мерките (мм) --------------------------------------------------------------

ДУШ_ДЪЛБОЧИНА = (1000.0, 900.0)   # от стената до стъклото
ДУШ_ВХОД = (700.0, 600.0)         # отворът след стъклото
ПЛОТ_MM = 850.0                   # горният ръб на умивалника
ОГЛЕДАЛО_НАД_MM = 200.0           # от плота до долния ръб на огледалото
МЕЖДУ_УМИВАЛНИЦИ_MM = 20.0
ОКАЧЕНО_ОТ_СТЕНАТА_MM = 10.0
ВАНА_ОТ_СТЕНАТА_MM = 150.0
КОЛОНА_ГОРЕ_MM = 1900.0           # горният ръб на колонния шкаф
ЛИРА_ДОЛУ_MM = 900.0
ДУШ_КОЛОНА_ДОЛУ_MM = 950.0        # термостатът — на около метър
ПРОСТОР_БАНЯ = {                  # (отпред, отстрани)
    "vanity": (700.0, 0.0),
    "toilet": (600.0, 150.0),
    "bath_cabinet": (450.0, 0.0),
    "bathtub": (700.0, 0.0),
}
ПРОХОД_MM = 700.0                 # до всяко място за ползване
ПРОХОД_С_ВАНА_MM = 800.0          # ваната влиза само ако остава толкова
ЛУФТ_MM = 200.0                   # между санитарните тела
ВАНА_ОТ_M2 = 8.0
ВАНА_БОНУС = 2.0                  # свободностоящата вана е премиум
ЛЪЧ = 20
_КЕШ: dict[tuple, "BathPlan | None"] = {}


def правоъгълник(s: WallSegment, от: float, до: float, навътре_от: float, навътре_до: float) -> Polygon:
    """Правоъгълник по стената: от–до по дължината ѝ, навътре_от–навътре_до към стаята."""
    return Polygon([s.at(от, навътре_от), s.at(до, навътре_от), s.at(до, навътре_до), s.at(от, навътре_до)])


@dataclass
class Елемент:
    """Един предмет от плана: какво, къде, на каква височина."""

    роля: str                 # категорията в каталога
    item: Item
    centre: tuple[float, float]
    rotation: float
    elevation: float = 0.0
    зона: Polygon | None = None   # душът: подът зад стъклото

    @property
    def footprint(self) -> Polygon:
        from core.furnish import _footprint

        return _footprint(self.item, self.centre, self.rotation)


@dataclass
class BathPlan:
    """Резултатът: предметите, зоните и защо е така."""

    elements: list[Елемент]
    zones: dict[str, Polygon]
    notes: list[str]
    score: float

    def роля(self, име: str) -> list[Елемент]:
        return [e for e in self.elements if e.роля == име]


@dataclass
class _Тяло:
    роля: str
    следа: Polygon
    долу: float
    горе: float
    санитарно: bool = False
    тънко: bool = False        # лирата: 10 см от стената, над коляното — не пречи


@dataclass
class _Състояние:
    елементи: list[Елемент] = field(default_factory=list)
    тела: list[_Тяло] = field(default_factory=list)
    простори: list[tuple[str, Polygon]] = field(default_factory=list)
    точки: dict[str, tuple[float, float]] = field(default_factory=dict)
    зони: dict[str, Polygon] = field(default_factory=dict)
    стени: dict[str, WallSegment] = field(default_factory=dict)
    оценка: float = 0.0
    бележки: list[str] = field(default_factory=list)

    def копие(self) -> "_Състояние":
        return _Състояние(list(self.елементи), list(self.тела), list(self.простори), dict(self.точки),
                          dict(self.зони), dict(self.стени), self.оценка, list(self.бележки))


@dataclass
class Продукти:
    """Продуктите за банята в един стил — всичките от каталога, с цена."""

    screen: Item | None
    shower_set: Item | None
    vanity: Item | None
    mirror: Item | None
    faucet: Item | None
    toilet: Item | None
    cabinet: Item | None
    towel_rail: Item | None
    bathtubs: list[Item]
    downlight: Item | None

    @classmethod
    def от_каталога(cls, catalogue: Catalogue, style: str) -> "Продукти":
        def първи(категория: str) -> Item | None:
            return next(iter(pick_all(catalogue, категория, style)), None)

        vanity = първи("vanity")
        огледала = pick_all(catalogue, "mirror", style)
        # над умивалника — огледалото с LED, после което се побира над него
        огледала.sort(key=lambda i: ("led" not in i.name.lower(),
                                     vanity is not None and i.width_mm > vanity.width_mm + 60))
        # ваните — от стила, по-голямата първа; по-малката е резервата
        вани = sorted(pick_all(catalogue, "bathtub", style),
                      key=lambda i: (style not in i.styles, -i.width_mm))
        return cls(първи("shower_screen"), първи("shower_set"), vanity, next(iter(огледала), None),
                   първи("basin_faucet"), първи("toilet"), първи("bath_cabinet"), първи("towel_rail"),
                   вани, първи("downlight"))


class BathroomLayoutPlanner:
    """Планира банята: входове — стаята, отворите, стилът и продуктите;
    изход — `BathPlan` с предметите и зоните."""

    def __init__(self, polygon: Polygon, openings: list[Отвор], style: str,
                 products: Продукти, ceiling_mm: float = 2700.0,
                 blocked: list[Polygon] | None = None, open_edges=None):
        self.polygon = polygon
        self.style = style
        self.p = products
        self.ceiling_mm = ceiling_mm
        self.врати = [о for о in openings if о.вид != "window"]
        self.прозорци = [о for о in openings if о.вид == "window"]
        self.segments = wall_segments(polygon, open_edges)
        # пред вратите не се мебелира — нито на пода, нито на стената
        self.забранени = list(blocked or []) + [о.зона for о in self.врати]
        self.вход = next((о for о in self.врати if о.навън), self.врати[0] if self.врати else None)
        self.площ_m2 = polygon.area / 1e6

    # --- геометрия ----------------------------------------------------------

    def _вратата(self, навътре: float = 400.0) -> tuple[float, float]:
        if self.вход is None:
            c = self.polygon.representative_point()
            return (c.x, c.y)
        return self.вход.в_стаята(навътре)

    def _ъгъл(self, s: WallSegment, в_началото: bool, навътре: float) -> bool:
        """Има ли стена в края на отсечката — истински ъгъл, а не проход."""
        отвъд = s.at(-60.0 if в_началото else s.length + 60.0, навътре)
        return not self.polygon.contains(Point(отвъд))

    def _виждане(self, точка) -> float:
        """Колко право напред от вратата е точката: 1 — точно срещу нея."""
        if self.вход is None:
            return 0.0
        о = self._вратата(0.0)
        dx, dy = точка[0] - о[0], точка[1] - о[1]
        d = math.hypot(dx, dy) or 1.0
        return (dx * self.вход.навътре[0] + dy * self.вход.навътре[1]) / d

    def _срещу_вратата(self, s: WallSegment) -> float:
        """1 — стената е срещу вратата (нормалата ѝ гледа към нея)."""
        if self.вход is None:
            return 0.0
        return -(s.inward[0] * self.вход.навътре[0] + s.inward[1] * self.вход.навътре[1])

    # --- проверки -----------------------------------------------------------

    def _годно(self, st: _Състояние, тяло: _Тяло, простор: Polygon | None = None,
               простор_в_стаята: bool = False) -> bool:
        следа = тяло.следа
        if not self.polygon.buffer(1.0).contains(следа):
            return False
        if тяло.долу < 2100.0 and any(следа.intersection(з).area > 100.0 for з in self.забранени):
            return False
        for о in self.прозорци:
            if следа.intersection(о.зона).area > 100.0 and тяло.долу < о.горе and тяло.горе > о.долу + 20.0:
                return False
        for друго in st.тела:
            if min(друго.горе, тяло.горе) - max(друго.долу, тяло.долу) <= 15.0:
                continue
            if следа.intersection(друго.следа).area > 100.0:
                return False
        # в мястото за ползване на друг — само онова, което виси над главата
        if тяло.долу < 1200.0 and not тяло.тънко:
            for _, зона in st.простори:
                if следа.intersection(зона).area > 100.0:
                    return False
        if простор is not None:
            if простор_в_стаята and not self.polygon.buffer(5.0).contains(простор):
                return False
            if any(простор.intersection(друго.следа).area > 100.0 for друго in st.тела
                   if друго.долу < 1200.0 and not друго.тънко):
                return False
        if тяло.санитарно:
            for друго in st.тела:
                if друго.санитарно and следа.distance(друго.следа) < ЛУФТ_MM - 1.0:
                    return False
        return True

    def _достъпно(self, st: _Състояние, ширина: float = ПРОХОД_MM) -> bool:
        """От вратата до всяко място за ползване има път с тази ширина."""
        if self.вход is None:
            return True
        r = ширина / 2
        пречки = [т.следа for т in st.тела if т.долу < 1200.0 and not т.тънко]
        свободно = self.polygon.difference(unary_union(пречки)).buffer(-r) if пречки else self.polygon.buffer(-r)
        if свободно.is_empty:
            return False
        части = list(getattr(свободно, "geoms", [свободно]))

        def част(т) -> int | None:
            точка = Point(т)
            i = min(range(len(части)), key=lambda k: части[k].distance(точка))
            return i if части[i].distance(точка) <= r + 60.0 else None

        начало = част(self._вратата(r + 60.0))
        if начало is None:
            return False
        return all(част(т) == начало for т in st.точки.values())

    # --- стъпките -----------------------------------------------------------

    def _позиции(self, s: WallSegment, широчина: float, стъпка: float = 100.0):
        свободно = s.length - широчина - 2 * 25.0
        if свободно < 0:
            return []
        брой = max(1, int(свободно // стъпка))
        return [25.0 + широчина / 2 + свободно * i / брой for i in range(брой + 1)]

    def _душ(self) -> list[_Състояние]:
        """Всички места за walk-in душа: всеки ъгъл, всяка ориентация."""
        стъкло, колона = self.p.screen, self.p.shower_set
        out = []
        for s in self.segments:
            for D in ДУШ_ДЪЛБОЧИНА:
                for вход in ДУШ_ВХОД:
                    L = стъкло.width_mm + вход
                    if s.length < L + 50:
                        continue
                    for в_началото in (True, False):
                        if not self._ъгъл(s, в_началото, D / 2):
                            continue
                        a0, a1 = (0.0, L) if в_началото else (s.length - L, s.length)
                        г0, г1 = (a0, a0 + стъкло.width_mm) if в_началото else (a1 - стъкло.width_mm, a1)
                        о0, о1 = (г1, a1) if в_началото else (a0, г0)
                        зона = правоъгълник(s, a0, a1, 0.0, D)
                        st = _Състояние()
                        тяло = _Тяло("shower", зона, 0.0, 2100.0, санитарно=True)
                        простор = правоъгълник(s, о0, о1, D, D + 600.0)
                        if not self._годно(st, тяло, простор, простор_в_стаята=True):
                            continue
                        st.тела.append(тяло)
                        st.простори.append(("shower", простор))
                        st.зони["душ"] = зона
                        st.стени["душ"] = s
                        st.точки["душ"] = s.at((о0 + о1) / 2, D + 350.0)
                        # стъклото: по откритата страна, от крайната стена
                        ц = s.at((г0 + г1) / 2, D - стъкло.depth_mm / 2)
                        st.елементи.append(Елемент("shower_screen", стъкло, ц, s.rotation_deg, 0.0, зона))
                        # душ колоната — на гърба, в средата на защитената част
                        if колона is not None:
                            ц = s.at((г0 + г1) / 2, колона.depth_mm / 2 + ОКАЧЕНО_ОТ_СТЕНАТА_MM)
                            st.елементи.append(Елемент("shower_set", колона, ц, s.rotation_deg,
                                                       min(ДУШ_КОЛОНА_ДОЛУ_MM,
                                                           self.ceiling_mm - 250.0 - колона.height_mm)))
                        if self.p.downlight is not None:
                            ц = s.at((г0 + г1) / 2, D / 2)
                            st.елементи.append(Елемент("downlight", self.p.downlight, ц, 0.0,
                                                       self.ceiling_mm - self.p.downlight.height_mm))
                        # далеч от вратата; дълбок и с широк вход — по-удобен
                        далеч = зона.distance(Point(self._вратата()))
                        st.оценка = -далеч / 1000.0 * 1.5 - (D - 900.0) / 200.0 - (вход - 600.0) / 200.0
                        st.бележки.append(f"душ: walk-in {L / 10:.0f}×{D / 10:.0f} см в ъгъла, "
                                          f"на {далеч / 10:.0f} см от вратата")
                        out.append(st)
        return out

    def _умивалник(self, st: _Състояние) -> list[_Състояние]:
        ум = self.p.vanity
        out = []
        долу = ПЛОТ_MM - ум.height_mm
        for брой in (2, 1):
            W = брой * ум.width_mm + (брой - 1) * МЕЖДУ_УМИВАЛНИЦИ_MM
            for s in self.segments:
                for c in self._позиции(s, W):
                    следа = правоъгълник(s, c - W / 2, c + W / 2, ОКАЧЕНО_ОТ_СТЕНАТА_MM,
                                         ОКАЧЕНО_ОТ_СТЕНАТА_MM + ум.depth_mm)
                    горе_огледало = ПЛОТ_MM + ОГЛЕДАЛО_НАД_MM + (self.p.mirror.height_mm if self.p.mirror else 0)
                    тяло = _Тяло("vanity", следа, долу, горе_огледало, санитарно=True)
                    простор = правоъгълник(s, c - W / 2, c + W / 2, ОКАЧЕНО_ОТ_СТЕНАТА_MM + ум.depth_mm,
                                           ОКАЧЕНО_ОТ_СТЕНАТА_MM + ум.depth_mm + ПРОСТОР_БАНЯ["vanity"][0])
                    if not self._годно(st, тяло, простор):
                        continue
                    нов = st.копие()
                    нов.тела.append(тяло)
                    нов.простори.append(("vanity", простор))
                    нов.точки["умивалник"] = s.at(c, ОКАЧЕНО_ОТ_СТЕНАТА_MM + ум.depth_mm + 350.0)
                    нов.зони["умивалник"] = следа.union(простор)
                    нов.стени["умивалник"] = s
                    for k in range(брой):
                        x = c + (k - (брой - 1) / 2) * (ум.width_mm + МЕЖДУ_УМИВАЛНИЦИ_MM)
                        ц = s.at(x, ОКАЧЕНО_ОТ_СТЕНАТА_MM + ум.depth_mm / 2)
                        нов.елементи.append(Елемент("vanity", ум, ц, s.rotation_deg, долу))
                        if self.p.faucet is not None:
                            f = self.p.faucet
                            ц = s.at(x, ОКАЧЕНО_ОТ_СТЕНАТА_MM + 25.0 + f.depth_mm / 2)
                            нов.елементи.append(Елемент("basin_faucet", f, ц, s.rotation_deg, ПЛОТ_MM))
                        if self.p.mirror is not None:
                            m = self.p.mirror
                            ц = s.at(x, ОКАЧЕНО_ОТ_СТЕНАТА_MM + m.depth_mm / 2)
                            нов.елементи.append(Елемент("mirror", m, ц, s.rotation_deg, ПЛОТ_MM + ОГЛЕДАЛО_НАД_MM))
                    точка = s.at(c, 0.0)
                    близо = math.dist(точка, self._вратата()) / 1000.0
                    нов.оценка += (-2.0 * max(0.0, self._срещу_вратата(s)) - 1.0 * self._виждане(точка)
                                   + 0.6 * близо - (1.5 if брой == 2 else 0.0))
                    нов.бележки.append(f"умивалник: {'двоен' if брой == 2 else 'единичен'}, "
                                       f"{W / 10:.0f} см, огледало над всеки")
                    out.append(нов)
        return out

    def _тоалетна(self, st: _Състояние) -> list[_Състояние]:
        т = self.p.toilet
        отпред, отстрани = ПРОСТОР_БАНЯ["toilet"]
        out = []
        for s in self.segments:
            for c in self._позиции(s, т.width_mm + 2 * отстрани):
                следа = правоъгълник(s, c - т.width_mm / 2, c + т.width_mm / 2, 25.0, 25.0 + т.depth_mm)
                простор = правоъгълник(s, c - т.width_mm / 2 - отстрани, c + т.width_mm / 2 + отстрани,
                                       25.0, 25.0 + т.depth_mm + отпред).difference(следа)
                тяло = _Тяло("toilet", следа, 0.0, т.height_mm, санитарно=True)
                if not self._годно(st, тяло, простор, простор_в_стаята=True):
                    continue
                нов = st.копие()
                нов.тела.append(тяло)
                нов.простори.append(("toilet", простор))
                нов.точки["тоалетна"] = s.at(c, 25.0 + т.depth_mm + 300.0)
                нов.зони["тоалетна"] = следа.union(простор)
                нов.стени["тоалетна"] = s
                нов.елементи.append(Елемент("toilet", т, s.at(c, 25.0 + т.depth_mm / 2), s.rotation_deg))
                умивалник = next((т_.следа for т_ in st.тела if т_.роля == "vanity"), None)
                оценка = 1.5 * max(0.0, self._виждане(s.at(c, 300.0)))   # не първото, което се вижда
                if умивалник is not None:
                    d = следа.distance(умивалник)
                    оценка += max(0.0, 700.0 - d) / 350.0
                    if st.стени.get("умивалник") is s:
                        оценка += 0.4
                нов.оценка += оценка
                out.append(нов)
        return out

    def _шкаф(self, st: _Състояние) -> list[_Състояние]:
        к = self.p.cabinet
        out = []
        долу = max(150.0, КОЛОНА_ГОРЕ_MM - к.height_mm)
        for s in self.segments:
            for c in self._позиции(s, к.width_mm):
                следа = правоъгълник(s, c - к.width_mm / 2, c + к.width_mm / 2, ОКАЧЕНО_ОТ_СТЕНАТА_MM,
                                     ОКАЧЕНО_ОТ_СТЕНАТА_MM + к.depth_mm)
                простор = правоъгълник(s, c - к.width_mm / 2, c + к.width_mm / 2,
                                       ОКАЧЕНО_ОТ_СТЕНАТА_MM + к.depth_mm,
                                       ОКАЧЕНО_ОТ_СТЕНАТА_MM + к.depth_mm + ПРОСТОР_БАНЯ["bath_cabinet"][0])
                тяло = _Тяло("bath_cabinet", следа, долу, долу + к.height_mm)
                if not self._годно(st, тяло, простор):
                    continue
                нов = st.копие()
                нов.тела.append(тяло)
                нов.простори.append(("bath_cabinet", простор))
                нов.точки["шкаф"] = s.at(c, ОКАЧЕНО_ОТ_СТЕНАТА_MM + к.depth_mm + 300.0)
                нов.зони["съхранение"] = следа.union(простор)
                нов.елементи.append(Елемент("bath_cabinet", к, s.at(c, ОКАЧЕНО_ОТ_СТЕНАТА_MM + к.depth_mm / 2),
                                            s.rotation_deg, долу))
                умивалник = next((т.следа for т in st.тела if т.роля == "vanity"), None)
                if умивалник is not None:
                    нов.оценка += следа.distance(умивалник) / 1500.0
                # не на пътя към душа: до входа му остава въздух
                if "душ" in st.зони and следа.distance(st.зони["душ"]) < 400.0:
                    нов.оценка += 0.6
                out.append(нов)
        return out

    def _лира(self, st: _Състояние) -> list[_Състояние]:
        л = self.p.towel_rail
        до = st.точки.get("душ")
        out = []
        for s in self.segments:
            for c in self._позиции(s, л.width_mm):
                следа = правоъгълник(s, c - л.width_mm / 2, c + л.width_mm / 2, ОКАЧЕНО_ОТ_СТЕНАТА_MM,
                                     ОКАЧЕНО_ОТ_СТЕНАТА_MM + л.depth_mm)
                тяло = _Тяло("towel_rail", следа, ЛИРА_ДОЛУ_MM, ЛИРА_ДОЛУ_MM + л.height_mm, тънко=True)
                if "душ" in st.зони and следа.intersects(st.зони["душ"]):
                    continue
                if not self._годно(st, тяло):
                    continue
                d = следа.distance(Point(до)) if до else 0.0
                if d > 1500.0:
                    continue
                нов = st.копие()
                нов.тела.append(тяло)
                нов.зони["хавлии"] = следа.buffer(250.0).intersection(self.polygon)
                нов.елементи.append(Елемент("towel_rail", л, s.at(c, ОКАЧЕНО_ОТ_СТЕНАТА_MM + л.depth_mm / 2),
                                            s.rotation_deg, ЛИРА_ДОЛУ_MM))
                нов.оценка += d / 1000.0
                out.append(нов)
        return out

    def _вана(self, st: _Състояние) -> list[_Състояние]:
        """Свободностоящата вана: дългата страна успоредно на стена, на 15 см
        от нея, със 70 см отпред. Ваната е гледка — срещу вратата е най-добре."""
        out = []
        for в in self.p.bathtubs:
            for s in self.segments:
                for c in self._позиции(s, в.width_mm + 2 * ВАНА_ОТ_СТЕНАТА_MM):
                    следа = правоъгълник(s, c - в.width_mm / 2, c + в.width_mm / 2, ВАНА_ОТ_СТЕНАТА_MM,
                                         ВАНА_ОТ_СТЕНАТА_MM + в.depth_mm)
                    простор = правоъгълник(s, c - в.width_mm / 2, c + в.width_mm / 2,
                                           ВАНА_ОТ_СТЕНАТА_MM + в.depth_mm,
                                           ВАНА_ОТ_СТЕНАТА_MM + в.depth_mm + ПРОСТОР_БАНЯ["bathtub"][0])
                    тяло = _Тяло("bathtub", следа, 0.0, в.height_mm, санитарно=True)
                    if not self._годно(st, тяло, простор, простор_в_стаята=True):
                        continue
                    нов = st.копие()
                    нов.тела.append(тяло)
                    нов.простори.append(("bathtub", простор))
                    нов.точки["вана"] = s.at(c, ВАНА_ОТ_СТЕНАТА_MM + в.depth_mm + 350.0)
                    нов.зони["вана"] = следа.union(простор)
                    нов.стени["вана"] = s
                    нов.елементи.append(Елемент("bathtub", в, s.at(c, ВАНА_ОТ_СТЕНАТА_MM + в.depth_mm / 2),
                                                s.rotation_deg))
                    # центрирана на стената и срещу вратата — фокусът на стаята
                    центрирана = abs(c - s.length / 2) / s.length
                    нов.оценка += (-1.2 * max(0.0, self._срещу_вратата(s)) + 1.0 * центрирана
                                   - в.width_mm / 1800.0 - ВАНА_БОНУС
                                   + (1.0 if self.style not in в.styles else 0.0))
                    нов.бележки.append(f"вана: {в.name} ({в.width_mm / 10:.0f}×{в.depth_mm / 10:.0f} см)")
                    out.append(нов)
        return out

    # --- целият план --------------------------------------------------------

    def _стъпка(self, състояния: list[_Състояние], стъпка, по_желание: bool = False,
                наказание: float = 0.0) -> list[_Състояние]:
        нови = [н for st in състояния for н in стъпка(st)]
        if по_желание:
            for st in състояния:
                без = st.копие()
                без.оценка += наказание
                нови.append(без)
        нови.sort(key=lambda s: s.оценка)
        out = []
        for н in нови:
            if self._достъпно(н):
                out.append(н)
                if len(out) >= ЛЪЧ:
                    break
        return out

    def _търси(self, с_вана: bool) -> _Състояние | None:
        p = self.p
        състояния = self._стъпка([None], lambda _: self._душ())
        if с_вана and състояния:
            # ваната е голяма — идва веднага след душа, докато има стени
            състояния = self._стъпка(състояния, self._вана)
        if not състояния:
            return None
        състояния = self._стъпка(състояния, self._умивалник)
        състояния = self._стъпка(състояния, self._тоалетна)
        if not състояния:
            return None
        # лирата е част от душа — преди шкафа, който може навсякъде
        if p.towel_rail is not None:
            състояния = self._стъпка(състояния, self._лира, по_желание=True, наказание=2.5)
        if p.cabinet is not None:
            състояния = self._стъпка(състояния, self._шкаф, по_желание=True, наказание=2.0)
        if с_вана:
            # с вана проходът е по-широк: 80 см до всяко място за ползване
            състояния = [s for s in състояния if self._достъпно(s, ПРОХОД_С_ВАНА_MM)]
        return min(състояния, key=lambda s: s.оценка, default=None)

    def _ключ(self) -> tuple:
        продукти = tuple(getattr(i, "id", None) for i in (
            self.p.screen, self.p.shower_set, self.p.vanity, self.p.mirror, self.p.faucet,
            self.p.toilet, self.p.cabinet, self.p.towel_rail, self.p.downlight))
        return (self.polygon.wkt, tuple((о.вид, о.център, о.широчина, о.навън) for о in self.врати + self.прозорци),
                tuple(з.wkt for з in self.забранени), self.style, self.ceiling_mm, продукти,
                tuple(i.id for i in self.p.bathtubs))

    def plan(self) -> BathPlan | None:
        """Най-добрата подредба (или None, ако walk-in не се побира).
        Търсенето трае секунда-две; едни и същи входове дават същия план."""
        ключ = self._ключ()
        if ключ not in _КЕШ:
            _КЕШ[ключ] = self._план()
        return _КЕШ[ключ]

    def _план(self) -> BathPlan | None:
        p = self.p
        if p.screen is None or p.vanity is None or p.toilet is None:
            return None
        най = self._търси(False)
        if най is None:
            return None
        # ваната се оценява, не се налага: цялата подредба се търси и с нея
        # и печели по-добрата
        if not p.bathtubs:
            бележка = "вана: няма в каталога"
        elif self.площ_m2 < ВАНА_ОТ_M2:
            бележка = f"вана: банята е {self.площ_m2:.1f} м² — под {ВАНА_ОТ_M2:.0f} м² не се слага"
        else:
            с_вана = self._търси(True)
            if с_вана is None:
                бележка = (f"вана: не се побира — с нея не остава проход от "
                           f"{ПРОХОД_С_ВАНА_MM / 10:.0f} см до всички места за ползване")
            elif с_вана.оценка < най.оценка:
                най, бележка = с_вана, "вана: побира се с проход от 80 см и подредбата с нея е по-добра"
            else:
                бележка = (f"вана: побира се, но без нея подредбата е по-добра "
                           f"({най.оценка:.1f} срещу {с_вана.оценка:.1f})")
        най.бележки.append(бележка)
        # проходът: колко широк остава
        for ширина in (900.0, 800.0, 700.0):
            if self._достъпно(най, ширина):
                най.бележки.append(f"проход: {ширина / 10:.0f} см от вратата до всяко място за ползване")
                break
        пречки = [т.следа for т in най.тела if т.долу < 1200.0 and not т.тънко]
        най.зони["проход"] = self.polygon.difference(unary_union(пречки)) if пречки else self.polygon
        return BathPlan(най.елементи, най.зони, най.бележки, най.оценка)
