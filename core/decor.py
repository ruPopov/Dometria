"""Декорът: кое къде отива.

Обзавеждането (`core.furnish`) слага мебелите и продуктите с цени. Декорът
е слоят отгоре — книги, свещи, вази с клонки, възглавници, растения,
картини, кърпи — предметите, по които стаята се чете като обитавана. Те не
са продукти от магазин (`data/decor.json`, „декор Dometria") и не влизат
в сметката, в проверките на подредбата и в осветеността.

Нищо не се разпилява случайно. Всеки предмет има **мястото си**:

- ``table`` — върху маса, шкафче, плот (`Повърхност`): търси се свободно
  място на горната страна, без да застъпва онова, което вече е там
  (подносът, купата от каталога, другия декор);
- ``countertop`` — на кухненския плот, само в задната ивица до стената —
  отпред плотът остава свободен за работа; мивката и котлоните — никога;
- ``floor`` — на пода, до стена, в ъгъл: извън мебелите, простора пред
  тях и зоните пред вратите;
- ``wall`` — на стена, над ниска мебел, извън прозорците, вратите и вече
  окаченото;
- ``sofa`` / ``bed`` — възглавници: пред тези от каталога, облегнати назад;
  одеялото — в края на леглото.

Колко декор има, се избира с **нивото** (`LEVELS`): минимален, стандартен,
премиум, лукс. Всеки предмет в композицията носи нивото, от което нататък
се показва; огледът крие по-високите. Така „минимален" е подмножество на
„стандартен" и т.н.

Композициите са по стил: модерният е с черна керамика, травертин и сухи
клонки; скандинавският — със светло дърво, лен, евкалипт и плетиво;
класическият — с месинг, мрамор, бели цветя и тъмнозелено.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box

from core.geometry import wall_lines
from shapely.ops import unary_union

from core.catalogue import Catalogue
from core.furnish import FLAT, Placement, _blocked_zones, room_kind, простор
from core.geometry import detect_rooms
from core.schema import Project

ROOT = Path(__file__).resolve().parent.parent
DECOR_JSON = ROOT / "data" / "decor.json"
LEVELS = {"minimal": 1, "standard": 2, "premium": 3, "luxury": 4}
DEFAULT_LEVEL = "premium"

# колко над повърхността седят нещата, които са ВЪРХУ мебелта (не в нея)
ВЪРХУ_ДОПУСК_MM = 30.0
ОТ_РЪБА_MM = 20.0          # от ръба на плота
МЕЖДУ_MM = 14.0            # между два предмета на една повърхност


def load() -> dict:
    return json.loads(DECOR_JSON.read_text(encoding="utf-8"))


@dataclass
class Decor:
    """Един поставен предмет от декора."""

    asset_id: str
    room_id: str
    centre_mm: tuple[float, float]
    rotation_deg: float
    elevation_mm: float
    level: int
    size_mm: tuple[float, float, float]
    host: str = ""                 # върху какво стои: id на мебелта, „floor", „wall"
    lean_deg: float = 0.0
    sink_mm: float = 0.0
    footprint: Polygon | None = field(default=None, repr=False)

    @property
    def top_mm(self) -> float:
        return self.elevation_mm + self.size_mm[2]


def _правоъгълник(w: float, d: float, x: float = 0.0, y: float = 0.0, ъгъл: float = 0.0) -> Polygon:
    return translate(rotate(box(-w / 2, -d / 2, w / 2, d / 2), ъгъл, origin=(0, 0)), x, y)


def _в_план(centre, rotation_deg: float, x: float, y: float) -> tuple[float, float]:
    """Точка в координатите на мебелта (x по широчината, y към лицето) → план."""
    a = math.radians(rotation_deg)
    return (centre[0] + x * math.cos(a) - y * math.sin(a),
            centre[1] + x * math.sin(a) + y * math.cos(a))


def _към_мебелта(centre, rotation_deg: float, p) -> tuple[float, float]:
    a = math.radians(-rotation_deg)
    x, y = p[0] - centre[0], p[1] - centre[1]
    return (x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a))


# --- повърхност ------------------------------------------------------------------

@dataclass
class Повърхност:
    """Горната страна на мебел, в нейните координати: x по широчината, y към
    лицето (+Y). ``зона`` е използваемата част (x0, y0, x1, y1); ``горе`` —
    височината ѝ; ``таван`` — колко високо може да е предметът (горен шкаф)."""

    placement: Placement
    item: object
    зона: tuple[float, float, float, float]
    горе: float
    таван: float = 1e9
    заети: list[Polygon] = field(default_factory=list)

    @property
    def център(self):
        return self.placement.centre_mm

    @property
    def ъгъл(self):
        return self.placement.rotation_deg

    def сложи(self, w: float, d: float, h: float, предпочитано=(0.0, 0.0), завъртане: float = 0.0,
              стъпка: float = 25.0) -> tuple[float, float] | None:
        """Намира място за правоъгълник w×d (в мм) — най-близо до
        предпочитаното (в дялове от зоната, −1..1). None, ако няма."""
        if h > self.таван:
            return None
        x0, y0, x1, y1 = self.зона
        граница = box(x0 + ОТ_РЪБА_MM, y0 + ОТ_РЪБА_MM, x1 - ОТ_РЪБА_MM, y1 - ОТ_РЪБА_MM)
        цел = ((x0 + x1) / 2 + предпочитано[0] * (x1 - x0) / 2,
               (y0 + y1) / 2 + предпочитано[1] * (y1 - y0) / 2)
        кандидати = [цел]
        nx = int((x1 - x0) / стъпка) + 1
        ny = int((y1 - y0) / стъпка) + 1
        for i in range(nx):
            for j in range(ny):
                кандидати.append((x0 + i * стъпка, y0 + j * стъпка))
                # и огледално: решетката от левия ръб не е симетрична и
                # лявата ивица до коритото оставаше без място
                кандидати.append((x1 - i * стъпка, y0 + j * стъпка))
        кандидати.sort(key=lambda p: (p[0] - цел[0]) ** 2 + (p[1] - цел[1]) ** 2)
        препятствия = unary_union(self.заети).buffer(МЕЖДУ_MM) if self.заети else None
        for x, y in кандидати:
            стъпка_ = _правоъгълник(w, d, x, y, завъртане)
            if not граница.contains(стъпка_):
                continue
            if препятствия is not None and препятствия.intersects(стъпка_):
                continue
            self.заети.append(стъпка_)
            return (x, y)
        return None


# Височината, на която стои онова, което е ВЪРХУ мебелта — различна от
# габарита ѝ там, където мебелта е по-висока от повърхността (казанчето,
# облегалката на дивана).
def _повърхност(placement: Placement, item, всички: list[Placement], catalogue) -> Повърхност | None:
    w, d, h = item.width_mm, item.depth_mm, item.height_mm
    cat = item.category
    зона = (-w / 2, -d / 2, w / 2, d / 2)
    горе = placement.elevation_mm + h * getattr(placement, "scale_z", 1.0)
    if cat == "toilet":
        # само капакът на казанчето отзад
        зона = (-w / 2 + 20, -d / 2, w / 2 - 20, -d / 2 + 170)
    elif cat == "sink":
        # задният ръб на мивката — между стената и коритото
        зона = (-w / 2, -d / 2, w / 2, -d / 2 + 120)
    elif cat not in ("coffee_table", "side_table", "dining_table", "nightstand", "desk",
                     "tv_stand", "shoe_rack", "sideboard", "drawers", "kitchen_run", "cabinet",
                     "vanity", "bath_cabinet"):
        return None
    повърхност = Повърхност(placement, item, зона, горе)
    if cat == "vanity":
        # коритото е вградено в плота (виж строителя): свободни са ивиците встрани
        повърхност.заети.append(box(-0.31 * w, -0.25 * d, 0.31 * w, 0.33 * d))
    отпечатък = placement.footprint.buffer(5)
    for друг in всички:
        if друг is placement or друг.room_id != placement.room_id:
            continue
        if друг.elevation_mm < горе - ВЪРХУ_ДОПУСК_MM or друг.footprint is None:
            continue
        if not отпечатък.intersects(друг.footprint):
            continue
        друг_item = catalogue.get(друг.item_id)
        if друг.elevation_mm > горе + 200:
            # окачено отгоре (горният шкаф): ограничава височината
            повърхност.таван = min(повърхност.таван, друг.elevation_mm - горе - 40)
            continue
        локален = [_към_мебелта(placement.centre_mm, placement.rotation_deg, p)
                   for p in друг.footprint.exterior.coords]
        повърхност.заети.append(Polygon(локален))
        if друг_item.category in ("kitchen_sink", "faucet"):
            # мивката и смесителят: целият модул е зает
            повърхност.заети.append(box(*зона))
    return повърхност


# --- рафтовете ------------------------------------------------------------------

_РАФТОВЕ: dict[str, list[float]] = {}


def рафтове(item) -> list[float]:
    """Височините на рафтовете (мм над пода) — прочетени от самия модел:
    хоризонталните повърхности, които покриват поне една трета от отпечатъка.
    Така важат за всяка етажерка, колкото и рафта да е построил строителят.
    Горната плоскост не е рафт — там е `НА_МАСАТА`."""
    if item.id in _РАФТОВЕ:
        return _РАФТОВЕ[item.id]
    from core.furnish import отворен_стелаж

    if not отворен_стелаж(item):
        _РАФТОВЕ[item.id] = []
        return []
    import numpy as np
    import trimesh

    out: list[float] = []
    try:
        сцена = trimesh.load(item.model_path, process=False)
        мрежа = сцена.to_geometry() if hasattr(сцена, "geometry") else сцена
        нагоре = мрежа.face_normals[:, 1] > 0.97
        височини = np.round(мрежа.triangles_center[нагоре][:, 1] * 1000 / 5) * 5
        площи = мрежа.area_faces[нагоре] * 1e6
        естествена = (мрежа.bounds[1][1] - мрежа.bounds[0][1]) * 1000
        k = item.target_mm[2] / естествена if естествена else 1.0
        праг = 0.3 * item.natural_mm[0] * item.natural_mm[1]
        for h in sorted(set(височини.tolist())):
            if площи[височини == h].sum() >= праг and 40.0 < h < естествена - 30.0:
                out.append(round(float(h) * float(k), 1))
    except (OSError, ValueError):
        out = []
    _РАФТОВЕ[item.id] = out
    return out


# --- стилът: кое от декора ------------------------------------------------------

# роля → предмет по стил
ИЗБОР = {
    "vase_tall": {"modern": "vase-branches", "nordic": "vase-eucalyptus", "classic": "vase-flowers"},
    "vase_small": {"modern": "vase-sculpt", "nordic": "vase-bud", "classic": "vase-bud"},
    "sculpture": {"modern": "sculpture-stones", "nordic": "sculpture-stones", "classic": "sculpture-orb"},
    "sculpture_2": {"modern": "sculpture-ring", "nordic": "vase-sculpt", "classic": "sculpture-ring"},
    "lamp": {"modern": "table-lamp", "nordic": "table-lamp", "classic": "table-lamp-brass"},
    "candle": {"modern": "candle-trio", "nordic": "candle-glass", "classic": "candle-holder"},
    "tray": {"modern": "tray-marble", "nordic": "bowl-stone", "classic": "tray-marble"},
    "pillow_front": {"modern": "pillow-boucle", "nordic": "pillow-knit", "classic": "pillow-pattern"},
    "plant_big": {"modern": "plant-monstera", "nordic": "plant-olive", "classic": "plant-ficus"},
    "plant_second": {"modern": "plant-ficus", "nordic": "plant-monstera", "classic": "plant-monstera"},
}


def _избери(роля: str, стил: str, assets: dict) -> str | None:
    """Ролята в композицията → предметът за стила (или самият предмет)."""
    ид = ИЗБОР.get(роля, {}).get(стил, роля)
    asset = assets.get(ид)
    return ид if asset and стил in asset["styles"] else None


# Композиция: (роля, ниво, предпочитано място (−1..1, −1..1), завъртане, върху)
# „върху" е номерът на по-ранен елемент — свещта стъпва на книгите.
НА_МАСАТА = {
    # Следите от живот (списания, чаша, лаптоп, моливник) са подредени: успоредно на ръба или с
    # няколко градуса, на групи, никога разпилени — обитавано, но като за снимка.
    "coffee_table": [("books-stack", 1, (0.0, -0.55), 8.0, None),
                     ("candle", 3, (0.0, 0.0), -4.0, 0),
                     ("sculpture", 4, (0.3, -0.2), 0.0, None),
                     ("magazines", 2, (0.0, 0.62), 0.0, None),
                     ("cup", 3, (0.0, 0.92), 20.0, None)],
    "dining_table": [("runner", 3, (0.0, 0.0), 0.0, None),
                     ("vase_tall", 1, (0.0, 0.0), 0.0, 0),
                     ("candle-holder", 4, (0.0, -0.5), 0.0, 0),
                     ("candle-holder", 4, (0.0, 0.5), 0.0, 0),
                     ("carafe", 3, (0.0, 0.72), 90.0, None)],
    # без лампа: до дивана масичката е ниска и тясна, лампата с абажур я претоварваше
    "side_table": [("books-small", 3, (0.0, 0.0), 12.0, None),
                   ("cup", 2, (0.0, 0.0), 30.0, 0)],
    "nightstand": [("table-lamp-small", 1, (-0.25, 0.0), 0.0, None),
                   ("books-small", 3, (0.4, 0.2), -9.0, None),
                   ("vase-bud", 4, (0.4, -0.3), 0.0, None)],
    "desk": [("laptop", 2, (0.0, 0.1), 0.0, None),
             ("pen-cup", 2, (0.8, -0.55), 0.0, None),
             ("cup", 3, (0.5, 0.45), -25.0, None),
             ("books-stack", 3, (-0.6, 0.0), 0.0, None),
             ("vase_small", 3, (0.55, -0.2), 0.0, None),
             ("candle-glass", 4, (-0.6, 0.0), 0.0, 0)],
    "tv_stand": [("books-stack", 3, (-0.55, 0.0), 6.0, None),
                 ("sculpture_2", 3, (-0.2, 0.0), 0.0, None),
                 ("vase_small", 4, (0.45, -0.1), 0.0, None),
                 ("plant-pothos", 4, (0.8, 0.0), 0.0, None)],
    "shoe_rack": [("tray", 2, (0.35, 0.0), 0.0, None),
                  ("vase_small", 3, (-0.5, 0.0), 0.0, None),
                  ("candle-glass", 4, (0.0, 0.0), 0.0, None)],
    "toilet": [("candle-glass", 3, (-0.35, 0.0), 0.0, None),
               ("vase-bud", 4, (0.35, 0.0), 0.0, None)],
    "sink": [("dispenser", 2, (0.6, 0.0), 0.0, None)],
    # на плота — встрани от коритото: сапунът отдясно, четките отляво
    "vanity": [("dispenser", 2, (0.9, 0.2), 0.0, None),
               ("toothbrush-cup", 3, (-0.9, 0.2), 0.0, None)],
    # колоната е висока — отгоре едно висящо растение
    "bath_cabinet": [("plant-trailing", 4, (0.0, 0.0), 0.0, None)],
}


@dataclass
class Декоратор:
    project: Project
    placements: list[Placement]
    catalogue: Catalogue
    style: str
    data: dict = field(default_factory=load)

    def __post_init__(self):
        self.assets = {a["id"]: a for a in self.data["assets"]}
        self.rooms = {r.room_id: r for r in detect_rooms(self.project)}
        self.out: list[Decor] = []

    # --- помощни -----------------------------------------------------------------
    def размер(self, ид: str) -> tuple[float, float, float]:
        return tuple(self.assets[ид]["size_mm"])

    def _сложи(self, ид: str, room_id: str, centre, ъгъл: float, elevation: float, level: int,
               host: str, lean: float = 0.0, sink: float = 0.0) -> Decor:
        w, d, h = self.размер(ид)
        decor = Decor(ид, room_id, (round(centre[0], 1), round(centre[1], 1)),
                      round((ъгъл + 180) % 360 - 180, 2), round(elevation, 1), level, (w, d, h),
                      host, lean, sink, _правоъгълник(w, d, centre[0], centre[1], ъгъл))
        self.out.append(decor)
        return decor

    def _мебели(self, room_id: str, *категории):
        for p in self.placements:
            if p.room_id == room_id and self.catalogue.get(p.item_id).category in категории:
                yield p

    # --- върху мебелите ------------------------------------------------------------
    def по_повърхностите(self):
        готови: dict[int, Повърхност] = {}
        for p in self.placements:
            item = self.catalogue.get(p.item_id)
            композиция = НА_МАСАТА.get(item.category)
            if not композиция or p.footprint is None:
                continue
            # в килера декор няма — там никой не снима
            стая = self.rooms.get(p.room_id)
            if стая is None or room_kind(стая.name) == "storage":
                continue
            повърхност = _повърхност(p, item, self.placements, self.catalogue)
            if повърхност is None:
                continue
            готови[id(p)] = повърхност
            сложени: list[tuple[Decor, tuple[float, float]] | None] = []
            for роля, ниво, предпочитано, завъртане, върху in композиция:
                ид = _избери(роля, self.style, self.assets)
                if ид is None:
                    сложени.append(None)
                    continue
                w, d, h = self.размер(ид)
                if върху is not None:
                    основа = сложени[върху] if върху < len(сложени) else None
                    if основа is None:
                        сложени.append(None)
                        continue
                    долу, (bx, by) = основа
                    # стъпва на по-ранния: вътре в неговия отпечатък. Пътеката
                    # на масата е тънка — вазата върху нея не зависи от нея:
                    # без пътеката стои на плота, пет милиметра по-ниско
                    ow, od, oh = долу.size_mm
                    собствено = oh < 10
                    if w > ow + 1 or d > od + 1 or долу.top_mm + h - повърхност.горе > повърхност.таван:
                        сложени.append(None)
                        continue
                    x = bx + предпочитано[0] * (ow - w) / 2
                    y = by + предпочитано[1] * (od - d) / 2
                    centre = _в_план(p.centre_mm, p.rotation_deg, x, y)
                    decor = self._сложи(ид, p.room_id, centre, p.rotation_deg + завъртане,
                                        долу.top_mm, ниво if собствено else max(ниво, долу.level),
                                        p.item_id)
                    сложени.append((decor, (x, y)))
                    continue
                място = повърхност.сложи(w, d, h, предпочитано, завъртане)
                if място is None:
                    сложени.append(None)
                    continue
                centre = _в_план(p.centre_mm, p.rotation_deg, *място)
                decor = self._сложи(ид, p.room_id, centre, p.rotation_deg + завъртане,
                                    повърхност.горе, ниво, p.item_id)
                сложени.append((decor, място))
        return готови

    # --- кухненският плот -------------------------------------------------------
    def кухнята(self):
        """Плотът се чете като използван, но отпред остава празен: всичко е
        в задната ивица до стената (до 30 см), мивката и котлоните — свободни.
        Кафето — на модула най-далеч от мивката; дъските и зехтинът — до
        котлоните; бурканите — до мивката; плодовете — на останалия."""
        for room_id, room in self.rooms.items():
            модули = list(self._мебели(room_id, "kitchen_run"))
            if not модули:
                continue
            мивка = next(self._мебели(room_id, "kitchen_sink"), None)
            котлони = next(self._мебели(room_id, "stove", "hob"), None)
            свободни = []
            for m in модули:
                item = self.catalogue.get(m.item_id)
                if мивка is not None and m.footprint.contains(Point(мивка.centre_mm)):
                    continue
                # вградените котлони са в плота на шкафа за фурна — там не се слага нищо
                if котлони is not None and m.footprint.contains(Point(котлони.centre_mm)):
                    continue
                повърхност = _повърхност(m, item, self.placements, self.catalogue)
                if повърхност is None:
                    continue
                x0, y0, x1, y1 = повърхност.зона
                # задната ивица до стената; предната остава за работа
                повърхност.зона = (x0, y0, x1, y0 + min(360.0, (y1 - y0) * 0.78))
                свободни.append(повърхност)
            if not свободни:
                continue

            def разстояние(п, до):
                return Point(п.център).distance(Point(до.centre_mm)) if до is not None else 0.0

            хладилник = next(self._мебели(room_id, "fridge"), None)
            # зоните на плота: кафе — до хладилника; подготовка — между мивката
            # и котлоните; съхранение — от другата страна на котлоните; препаратът
            # — на плота до мивката
            def между(п):
                if мивка is None or котлони is None:
                    return 0.0
                a_, b_ = Point(мивка.centre_mm), Point(котлони.centre_mm)
                return abs(Point(п.център).distance(a_) + Point(п.център).distance(b_) - a_.distance(b_))

            план = [
                ("coffee-machine", 1, lambda п: разстояние(п, хладилник), (0.45, 0.0)),
                ("mugs", 3, lambda п: разстояние(п, хладилник), (-0.55, 0.0)),
                ("boards", 3, между, (0.4, -0.2)),
                ("oil-bottles", 3, между, (-0.5, 0.0)),
                ("dish-soap", 2, lambda п: разстояние(п, мивка), (0.0, 0.0)),
                ("canisters", 2, lambda п: -разстояние(п, мивка), (-0.3, 0.0)),
                ("fruit-bowl", 2, lambda п: разстояние(п, хладилник), (0.0, 0.3)),
                ("herbs", 4, lambda п: -разстояние(п, мивка), (0.6, 0.0)),
            ]
            for ид, ниво, ред, предпочитано in план:
                if ид not in self.assets or self.style not in self.assets[ид]["styles"]:
                    continue
                w, d, h = self.размер(ид)
                for повърхност in sorted(свободни, key=ред):
                    място = повърхност.сложи(w, d, h, предпочитано)
                    if място is None:
                        continue
                    centre = _в_план(повърхност.център, повърхност.ъгъл, *място)
                    self._сложи(ид, room_id, centre, повърхност.ъгъл, повърхност.горе, ниво,
                                повърхност.placement.item_id)
                    break

    # --- меките неща -------------------------------------------------------------
    def възглавниците(self):
        """На дивана: пред големите възглавници от каталога — лумбална в
        средата, кадифена и една в стила пред тях, облегнати назад. На
        фотьойла — една. На леглото — пред възглавниците за спане, и
        сгънато одеяло в края му."""
        for p in self.placements:
            item = self.catalogue.get(p.item_id)
            if item.category == "sofa":
                self._на_дивана(p, item)
            elif item.category == "armchair":
                self._на_фотьойла(p, item)
            elif item.category == "bed":
                self._на_леглото(p, item)

    def _на_дивана(self, p: Placement, item):
        w, d = item.width_mm, item.depth_mm
        СЕДАЛКА = 450.0
        рамо = max(150.0, w * 0.10)
        # големите от каталога: къде по широчината са
        заети = []
        for c in self.placements:
            if c.room_id == p.room_id and self.catalogue.get(c.item_id).category in ("cushion", "throw") \
                    and p.footprint.contains(Point(c.centre_mm)):
                x, _ = _към_мебелта(p.centre_mm, p.rotation_deg, c.centre_mm)
                заети.append((x, self.catalogue.get(c.item_id).category))
        отпред_y = -d / 2 + 170 + 95 + 150 + 70     # пред облегалката и големите възглавници
        вътре = w / 2 - рамо - 60
        # (роля, ниво, x по широчината в дялове, завъртане, наклон)
        план = [("pillow-lumbar", 2, 0.0, 3.0, 16.0),
                ("pillow-velvet", 3, -0.55, -6.0, 18.0),
                ("pillow_front", 4, 0.55, 5.0, 18.0),
                ("throw-knit", 3, 0.78, 0.0, 0.0)]
        for роля, ниво, дял, завъртане, наклон in план:
            ид = _избери(роля, self.style, self.assets)
            if ид is None:
                continue
            ширина = self.размер(ид)[0]
            x = дял * (вътре - ширина / 2)
            if роля == "throw-knit":
                # сгънатото одеяло — само ако каталогът не е сложил свое
                if any(к == "throw" for _, к in заети):
                    continue
                y = 0.0
                elevation, sink = СЕДАЛКА + 20.0, 12.0
            else:
                y = отпред_y
                elevation, sink = СЕДАЛКА, 30.0
            centre = _в_план(p.centre_mm, p.rotation_deg, x, y)
            self._сложи(ид, p.room_id, centre, p.rotation_deg + завъртане, elevation, ниво,
                        p.item_id, lean=наклон, sink=sink)

    def _на_фотьойла(self, p: Placement, item):
        ид = _избери("pillow-velvet", self.style, self.assets)
        if ид is None:
            return
        седалка = item.height_mm * 0.5
        centre = _в_план(p.centre_mm, p.rotation_deg, 0.0, -item.depth_mm / 2 + 230.0)
        self._сложи(ид, p.room_id, centre, p.rotation_deg + 4.0, седалка, 3, p.item_id,
                    lean=16.0, sink=40.0)

    def _на_леглото(self, p: Placement, item):
        w, d, h = item.width_mm, item.depth_mm, item.height_mm
        матрак = h * 0.46 + 150.0
        # възглавниците за спане са в модела на леглото: ~45 см от таблата
        пред_спалните = -d / 2 + 90 + 480 * 0.91 + 60
        план = [("pillow-lumbar", 1, 0.0, 0.0, 22.0, пред_спалните),
                ("pillow-accent", 3, -0.28, -7.0, 24.0, пред_спалните - 60),
                ("pillow-accent", 4, 0.28, 6.0, 24.0, пред_спалните - 60)]
        for ид, ниво, дял, завъртане, наклон, y in план:
            if ид not in self.assets or self.style not in self.assets[ид]["styles"]:
                continue
            centre = _в_план(p.centre_mm, p.rotation_deg, дял * w, y)
            self._сложи(ид, p.room_id, centre, p.rotation_deg + завъртане, матрак + 40.0, ниво,
                        p.item_id, lean=наклон, sink=25.0)
        ид = "throw-bed-runner"
        if ид in self.assets and self.style in self.assets[ид]["styles"]:
            rw, rd, _ = self.размер(ид)
            if rw <= w - 60:
                centre = _в_план(p.centre_mm, p.rotation_deg, 0.0, d / 2 - rd / 2 - 90)
                self._сложи(ид, p.room_id, centre, p.rotation_deg, матрак + 70.0, 3, p.item_id,
                            sink=10.0)

    # --- на пода --------------------------------------------------------------------
    def _свободно(self, room_id: str) -> Polygon:
        """Където на пода може да стои декор: стаята без мебелите (с 10 см
        въздух), простора пред тях, зоните пред вратите и вече сложения декор."""
        room = self.rooms[room_id]
        пречки = []
        for p in self.placements:
            if p.room_id != room_id or p.footprint is None:
                continue
            item = self.catalogue.get(p.item_id)
            if p.elevation_mm > 1200:          # таванно тяло
                continue
            if item.category in ("curtain", "blind"):
                пречки.append(p.footprint.buffer(40))
                continue
            пречки.append(p.footprint.buffer(100 if item.category not in FLAT else 20))
            if p.зона is not None:                 # подът на душа
                пречки.append(p.зона.buffer(100))
            зона = простор(item, p.centre_mm, p.rotation_deg)
            if зона is not None:
                пречки.append(зона)
        пречки += _blocked_zones(self.project, room)
        пречки += [d.footprint.buffer(80) for d in self.out if d.room_id == room_id and d.host in ("floor",)]
        return room.polygon.difference(unary_union(пречки)) if пречки else room.polygon

    def на_пода(self, ид: str, room_id: str, ниво: int, до_прозорец: bool = False,
                до: str | None = None) -> Decor | None:
        """Предмет на пода, до стена — за предпочитане в ъгъл."""
        if ид not in self.assets or self.style not in self.assets[ид]["styles"]:
            return None
        room = self.rooms[room_id]
        w, d, h = self.размер(ид)
        r = max(w, d) / 2
        свободно = self._свободно(room_id)
        вътре = room.polygon.buffer(-(r + 40), join_style="mitre")
        if вътре.is_empty:
            return None
        кандидати = []
        for част in getattr(вътре, "geoms", [вътре]):
            контур = част.exterior
            for k in range(int(контур.length // 150) + 1):
                кандидати.append(контур.interpolate(k * 150.0))
            кандидати += [Point(c) for c in контур.coords]
        прозорци = [LineString([w_.start, w_.end]).interpolate(o.offset_mm)
                    for w_ in self.project.walls for o in self.project.openings_of(w_.id)
                    if o.kind == "window"]
        мебел = next(self._мебели(room_id, до), None) if до else None
        врати = [LineString([w_.start, w_.end]).interpolate(o.offset_mm)
                 for w_ in self.project.walls for o in self.project.openings_of(w_.id)
                 if o.kind != "window" and LineString([w_.start, w_.end]).distance(room.polygon) < 300]

        def оценка(т: Point) -> float:
            стени = sorted(LineString(л).distance(т) for л in wall_lines(room)) + [1e9, 1e9]
            с = стени[0] + стени[1]                    # в ъгъла — малко до две стени
            if до_прозорец and прозорци:
                с += 0.5 * min(т.distance(p) for p in прозорци)
            if мебел is not None:
                с += 0.8 * т.distance(Point(мебел.centre_mm))
            # далеч от вратите — там се минава и оттам се гледа
            if врати:
                с += max(0.0, 1800.0 - min(т.distance(v) for v in врати)) * 0.8
            return с

        for т in sorted(кандидати, key=оценка):
            кръг = _правоъгълник(w, d, т.x, т.y)
            if свободно.buffer(1).contains(кръг):
                return self._сложи(ид, room_id, (т.x, т.y), 0.0, 0.0, ниво, "floor")
        return None

    # --- на стената ------------------------------------------------------------------
    def на_стената(self, room_id: str, ниво: int, композиция: list[str], над: tuple[str, ...] = (),
                   отстояние: float = 60.0) -> list[Decor]:
        """Картини на стената: над ниска мебел, ако има такава до стена, иначе
        по средата на най-дългия свободен участък. Центърът е на 1,5 м, но
        долният ръб е поне на 25 см над мебелта. Извън прозорци, врати,
        окаченото и високите мебели."""
        ids = [ид for ид in композиция if ид in self.assets and self.style in self.assets[ид]["styles"]]
        if not ids:
            return []
        размери = [self.размер(ид) for ид in ids]
        обща_ш = sum(s[0] for s in размери) + отстояние * (len(ids) - 1)
        обща_в = max(s[2] for s in размери)
        room = self.rooms[room_id]
        точки = list(room.polygon.exterior.coords)
        # всичко, което заема стена: отвори, окачено, високо
        from core.build3d import opening_footprint

        заето = []
        for w_ in self.project.walls:
            for o in self.project.openings_of(w_.id):
                заето.append(opening_footprint(w_, o, 200.0).buffer(150))
        for p in self.placements:
            if p.room_id != room_id or p.footprint is None:
                continue
            item = self.catalogue.get(p.item_id)
            if item.category in ("wall_art", "mirror", "sconce", "curtain", "blind", "kitchen_upper") \
                    or p.elevation_mm + item.height_mm > 1250:
                заето.append(p.footprint.buffer(250))
        заето += [d.footprint.buffer(200) for d in self.out if d.room_id == room_id and d.host == "wall"]
        # ламелите сами са украсата — картина зад тях не се вижда, а пред тях
        # е излишна (`НЕ_НА_АКЦЕНТА` при мебелировката)
        from core.build3d import cladding_footprints

        облицовка = cladding_footprints(self.project).get(room_id)
        if облицовка is not None:
            заето.append(облицовка.buffer(250))
        заето_u = unary_union(заето) if заето else None
        най = None
        for начало, край in wall_lines(room):              # само истинските стени
            a, b = Point(начало), Point(край)
            стена = LineString([a, b])
            if стена.length < обща_ш + 300:
                continue
            ux, uy = (b.x - a.x) / стена.length, (b.y - a.y) / стена.length
            навътре = (-uy, ux)
            if not room.polygon.contains(Point(a.x + ux * стена.length / 2 + навътре[0] * 100,
                                               a.y + uy * стена.length / 2 + навътре[1] * 100)):
                навътре = (uy, -ux)
            # над коя мебел е тази стена
            мебели_тук = [p for p in self._мебели(room_id, *над)
                          if p.footprint is not None and p.footprint.distance(стена) < 250]
            котва = мебели_тук[0] if мебели_тук else None
            if котва is not None:
                t = стена.project(Point(котва.centre_mm))
                # центрирано над мебелта, а ако не става — малко встрани от нея
                опити = [t] + [t + s * 100 * n for n in range(1, 7) for s in (1, -1)]
            else:
                опити = [стена.length / 2 + k * 150 for k in range(-12, 13)]
            for t in опити:
                if t - обща_ш / 2 < 150 or t + обща_ш / 2 > стена.length - 150:
                    continue
                ивица = LineString([(a.x + ux * (t - обща_ш / 2), a.y + uy * (t - обща_ш / 2)),
                                    (a.x + ux * (t + обща_ш / 2), a.y + uy * (t + обща_ш / 2))]).buffer(40)
                if заето_u is not None and заето_u.intersects(ивица):
                    continue
                под = max((p.elevation_mm + self.catalogue.get(p.item_id).height_mm
                           for p in self.placements if p.room_id == room_id and p.footprint is not None
                           and p.footprint.distance(ивица) < 300 and p.elevation_mm < 1200),
                          default=0.0)
                долу = max(1500.0 - обща_в / 2, под + 250.0)
                if долу + обща_в > self.project.ceiling_mm - 250:
                    continue
                оценка = (0 if котва is not None else 1, abs(t - стена.length / 2))
                if най is None or оценка < най[0]:
                    най = (оценка, a, (ux, uy), навътре, t, долу)
                break
        if най is None:
            return []
        _, a, (ux, uy), навътре, t, долу = най
        ъгъл = math.degrees(math.atan2(-навътре[0], навътре[1]))
        x = t - обща_ш / 2
        сложени = []
        for ид, (w, d, h) in zip(ids, размери):
            c = x + w / 2
            centre = (a.x + ux * c + навътре[0] * (d / 2 + 2), a.y + uy * c + навътре[1] * (d / 2 + 2))
            # по-малките картини — центрирани по височина на по-голямата
            сложени.append(self._сложи(ид, room_id, centre, ъгъл, долу + (обща_в - h) / 2, ниво, "wall"))
            x += w + отстояние
        return сложени

    # --- балконът -------------------------------------------------------------------
    def балкона(self, room_id: str):
        """Бистро маса с два стола по дължината на балкона, фенер на масата,
        килимче под тях; маслина в ъгъла."""
        room = self.rooms[room_id]
        правоъгълник = room.polygon.minimum_rotated_rectangle
        точки = list(правоъгълник.exterior.coords)
        страни = [(Point(точки[i]).distance(Point(точки[i + 1])), i) for i in range(4)]
        дълга, i = max(страни)
        ux, uy = ((точки[i + 1][0] - точки[i][0]) / дълга, (точки[i + 1][1] - точки[i][1]) / дълга)
        ъгъл_по_дължина = math.degrees(math.atan2(uy, ux))
        c = room.polygon.centroid
        свободно = self._свободно(room_id)
        tw, td, th = self.размер("bistro-table")
        cw, cd, ch = self.размер("bistro-chair")
        for k in range(-12, 13):
            t = k * 150.0
            център = (c.x + ux * t, c.y + uy * t)
            стол1 = (център[0] - ux * (tw / 2 + cd / 2 - 40), център[1] - uy * (tw / 2 + cd / 2 - 40))
            стол2 = (център[0] + ux * (tw / 2 + cd / 2 - 40), център[1] + uy * (tw / 2 + cd / 2 - 40))
            група = unary_union([Point(център).buffer(tw / 2),
                                 _правоъгълник(cw, cd, *стол1, ъгъл_по_дължина - 90),
                                 _правоъгълник(cw, cd, *стол2, ъгъл_по_дължина + 90)])
            if not свободно.buffer(1).contains(група):
                continue
            # столовете гледат към масата: лицето (+Y) — по посоката към центъра
            if "outdoor-rug" in self.assets:
                rw, rd, _ = self.размер("outdoor-rug")
                килим = _правоъгълник(rw, rd, *център, ъгъл_по_дължина - 90)
                if room.polygon.buffer(-30).contains(килим):
                    self._сложи("outdoor-rug", room_id, център, ъгъл_по_дължина - 90, 0.0, 4, "floor")
            маса = self._сложи("bistro-table", room_id, център, 0.0, 0.0, 1, "floor")
            self._сложи("bistro-chair", room_id, стол1, ъгъл_по_дължина - 90, 0.0, 1, "floor")
            self._сложи("bistro-chair", room_id, стол2, ъгъл_по_дължина + 90, 0.0, 1, "floor")
            if "lantern" in self.assets:
                self._сложи("lantern", room_id, (център[0] + uy * 80, център[1] - ux * 80), 0.0,
                            маса.top_mm, 3, "bistro-table")
            break
        self.на_пода("plant-olive", room_id, 3)

    # --- по рафтовете -----------------------------------------------------------------
    def по_рафтовете(self):
        """Етажерките в килера и в банята: на всеки рафт — по едно нещо,
        подредено отпред назад и по средата: кутии и кошници в килера,
        сгънати хавлии и кошничка в банята. Само ако над рафта има място.
        Съседните етажерки не са копия: редът се измества с една позиция, а
        по един рафт на всяка остава празен — килер, не склад."""
        поредна: dict[str, int] = {}
        for p in self.placements:
            item = self.catalogue.get(p.item_id)
            if item.category != "cabinet" or p.footprint is None:
                continue
            стая = self.rooms.get(p.room_id)
            вид = room_kind(стая.name) if стая else ""
            if вид == "storage":
                ред = [("storage-box-lid", 2), ("storage-box", 2), ("storage-basket", 3), ("storage-box", 3)]
            elif вид == "bath":
                ред = [("towels-small", 2), ("storage-basket", 3), ("towels-small", 3), ("storage-basket", 4)]
            elif вид in ("living", "bedroom", "hall"):
                # отворените рафтове в стаите: редове книги, между тях — кутия; подравнени ту вляво, ту вдясно
                ред = [("books-row", 2), ("books-row-small", 2), ("books-row", 3), ("storage-box-lid", 3)]
            else:
                continue
            нива = рафтове(item)
            n = поредна.get(p.room_id, 0)
            поредна[p.room_id] = n + 1
            празен = (n * 2 + 1) % max(1, len(нива)) if len(нива) > 2 and вид in ("storage", "bath") else -1
            for номер, височина in enumerate(нива):
                if номер == празен:
                    continue
                ид, ниво = ред[(номер + n) % len(ред)]
                if ид not in self.assets or self.style not in self.assets[ид]["styles"]:
                    continue
                w, d, h = self.размер(ид)
                над = (нива[номер + 1] if номер + 1 < len(нива) else item.target_mm[2]) - височина
                if h > над - 25 or w > item.width_mm - 50 or d > item.depth_mm - 30:
                    continue
                встрани = 0.0
                if ид.startswith("books-row"):               # книгите се опират в едната страна на рафта
                    встрани = (1 if (номер + n) % 2 else -1) * max(0.0, (item.width_mm - w) / 2 - 40.0)
                centre = _в_план(p.centre_mm, p.rotation_deg, встрани, (item.depth_mm - d) / 2 - 15.0)
                self._сложи(ид, p.room_id, centre, p.rotation_deg, височина + 10.0, ниво, p.item_id)
                # до късия ред книги, в другия край на рафта — една малка ваза: рафтът е подреден, не натъпкан
                малко = _избери("vase_small", self.style, self.assets)
                if ид == "books-row-small" and малко:
                    vw, vd, vh = self.размер(малко)
                    if vh <= над - 25 and vw + w + 80 <= item.width_mm and vd <= item.depth_mm - 30:
                        до_вазата = -(1 if встрани >= 0 else -1) * ((item.width_mm - vw) / 2 - 50.0)
                        centre = _в_план(p.centre_mm, p.rotation_deg, до_вазата, (item.depth_mm - vd) / 2 - 20.0)
                        self._сложи(малко, p.room_id, centre, p.rotation_deg, височина + 10.0, 3, p.item_id)

    def _вход(self, room_id: str):
        from core.furnish import _openings_of

        for о in _openings_of(self.project, self.rooms[room_id]):
            if о.вид != "window" and о.навън:
                return о.в_стаята()
        return None

    def до_входа(self, ид: str, room_id: str, ниво: int, горе_mm: float = 1800.0) -> Decor | None:
        """Закачалката на стената — възможно най-близо до входната врата:
        извън отворите и окаченото, а под нея — нищо по-високо от
        долния ѝ край (палтата висят до него)."""
        if ид not in self.assets or self.style not in self.assets[ид]["styles"]:
            return None
        from core.build3d import opening_footprint

        вход = self._вход(room_id)
        if вход is None:
            return None
        w, d, h = self.размер(ид)
        долу = горе_mm - h
        room = self.rooms[room_id]
        отвори = unary_union([opening_footprint(w_, o, 200.0).buffer(120)
                              for w_ in self.project.walls for o in self.project.openings_of(w_.id)])
        пречки = [p.footprint for p in self.placements if p.room_id == room_id and p.footprint is not None
                  and (p.elevation_mm + self.catalogue.get(p.item_id).height_mm > долу
                       and self.catalogue.get(p.item_id).category not in FLAT)]
        точки = list(room.polygon.exterior.coords)
        най = None
        for начало, край in wall_lines(room):              # само истинските стени
            a, b = Point(начало), Point(край)
            стена = LineString([a, b])
            if стена.length < w + 200:
                continue
            ux, uy = (b.x - a.x) / стена.length, (b.y - a.y) / стена.length
            навътре = (-uy, ux)
            if not room.polygon.contains(Point(a.x + ux * стена.length / 2 + навътре[0] * 100,
                                               a.y + uy * стена.length / 2 + навътре[1] * 100)):
                навътре = (uy, -ux)
            for k in range(int((стена.length - w - 200) // 50) + 1):
                t = 100 + w / 2 + k * 50
                c = (a.x + ux * t + навътре[0] * (d / 2 + 5), a.y + uy * t + навътре[1] * (d / 2 + 5))
                отпечатък = _правоъгълник(w, d, *c, math.degrees(math.atan2(-навътре[0], навътре[1])))
                if отпечатък.intersects(отвори) or any(отпечатък.intersects(п) for п in пречки):
                    continue
                разстояние = отпечатък.distance(Point(вход))
                if най is None or разстояние < най[0]:
                    най = (разстояние, c, math.degrees(math.atan2(-навътре[0], навътре[1])))
        if най is None:
            return None
        return self._сложи(ид, room_id, най[1], най[2], долу, ниво, "wall")

    def пред(self, ид: str, room_id: str, категория: str, ниво: int, напред: float = 80.0) -> Decor | None:
        """Постелката — пред душа (или мивката), подравнена по него."""
        if ид not in self.assets or self.style not in self.assets[ид]["styles"]:
            return None
        опора = next(self._мебели(room_id, категория), None)
        if опора is None:
            return None
        item = self.catalogue.get(опора.item_id)
        w, d, h = self.размер(ид)
        # постелката е напречно пред входа на душа: дългата ѝ страна — по него
        centre = _в_план(опора.centre_mm, опора.rotation_deg, 0.0, item.depth_mm / 2 + напред + w / 2)
        ъгъл = опора.rotation_deg + 90.0
        отпечатък = _правоъгълник(w, d, *centre, ъгъл)
        if not self.rooms[room_id].polygon.buffer(-20).contains(отпечатък):
            return None
        if any(отпечатък.intersects(p.footprint) for p in self.placements
               if p.room_id == room_id and p.footprint is not None and p.elevation_mm < 700
               and self.catalogue.get(p.item_id).category not in FLAT):
            return None
        return self._сложи(ид, room_id, centre, ъгъл, 0.0, ниво, "floor")

    def до(self, ид: str, room_id: str, категория: str, ниво: int, отстояние: float = 60.0) -> Decor | None:
        """На пода плътно до мебел, подравнено по нея (чехлите до леглото, кошът до дивана, обувките до
        шкафа): отляво или отдясно, към предния ѝ край — където има място и не пречи на минаването."""
        if ид not in self.assets or self.style not in self.assets[ид]["styles"]:
            return None
        w, d, h = self.размер(ид)
        room = self.rooms[room_id].polygon.buffer(-20)
        пречки = [p.footprint for p in self.placements if p.room_id == room_id and p.footprint is not None
                  and p.elevation_mm < 700 and self.catalogue.get(p.item_id).category not in FLAT]
        пречки += [x.footprint for x in self.out if x.room_id == room_id and x.host == "floor"]
        врати = _blocked_zones(self.project, self.rooms[room_id])
        for опора in self._мебели(room_id, категория):
            item = self.catalogue.get(опора.item_id)
            for страна in (1, -1):
                centre = _в_план(опора.centre_mm, опора.rotation_deg, страна * (item.width_mm / 2 + отстояние + w / 2),
                                 item.depth_mm / 2 - d / 2 - 40.0)
                отпечатък = _правоъгълник(w, d, *centre, опора.rotation_deg)
                if room.contains(отпечатък) and not any(отпечатък.intersects(x) for x in пречки) \
                        and not any(отпечатък.intersects(z) for z in врати):
                    return self._сложи(ид, room_id, centre, опора.rotation_deg, 0.0, ниво, "floor")
        return None

    # --- банята ----------------------------------------------------------------------
    def _на_стена_до(self, ид: str, room_id: str, точка, долу: float, ниво: int,
                     макс_mm: float = 1500.0, пази: list[Polygon] | None = None) -> Decor | None:
        """Нещо на стената (кука, държач) — възможно най-близо до точката:
        извън отворите, окаченото и високите мебели на тази височина и извън
        `пази` (душа)."""
        if ид not in self.assets or self.style not in self.assets[ид]["styles"]:
            return None
        from core.build3d import opening_footprint
        from core.furnish import wall_segments

        w, d, h = self.размер(ид)
        room = self.rooms[room_id]
        отвори = unary_union([opening_footprint(w_, o, 200.0).buffer(120)
                              for w_ in self.project.walls for o in self.project.openings_of(w_.id)])
        тела = [(p.footprint, p.elevation_mm, p.elevation_mm + self.catalogue.get(p.item_id).height_mm)
                for p in self.placements if p.room_id == room_id and p.footprint is not None
                and self.catalogue.get(p.item_id).category not in FLAT]
        тела += [(д.footprint, д.elevation_mm, д.top_mm) for д in self.out if д.room_id == room_id]
        най = None
        for s in wall_segments(room.polygon, room.open_edges):
            k = w / 2 + 60.0
            while k <= s.length - w / 2 - 60.0:
                c = s.at(k, d / 2 + 3.0)
                k += 50.0
                отпечатък = _правоъгълник(w, d, *c, s.rotation_deg)
                if отпечатък.intersects(отвори) or any(отпечатък.intersects(з) for з in (пази or [])):
                    continue
                if any(отпечатък.buffer(30).intersects(f) and min(г, долу + h) - max(д_, долу) > -30
                       for f, д_, г in тела):
                    continue
                разстояние = отпечатък.distance(Point(точка))
                if разстояние <= макс_mm and (най is None or разстояние < най[0]):
                    най = (разстояние, c, s.rotation_deg)
        if най is None:
            return None
        return self._сложи(ид, room_id, най[1], най[2], долу, ниво, "wall")

    def баня(self, room_id: str):
        """Банята по функция: сифонът и рафтът — в душа, постелката — пред
        входа му, куките с хавлията — до него; хавлия на лирата; хартията —
        до тоалетната; кърпа до умивалника, сапун и четки на плота; столче с
        хавлии до ваната; едно растение. Нищо случайно."""
        екран = next((p for p in self._мебели(room_id, "shower_screen") if p.зона is not None), None)
        if екран is None:
            # малка баня с кабина: постелка пред нея, столче с хавлии, растение
            self.пред("bath-mat", room_id, "shower", 1)
            столче = self.на_пода("bath-stool", room_id, 2, до="shower")
            if столче is not None:
                self._сложи("towels-stack", room_id, столче.centre_mm, столче.rotation_deg,
                            столче.top_mm, 2, "bath-stool")
            self.на_пода("plant-snake", room_id, 3)
            return
        стъкло = self.catalogue.get(екран.item_id)
        зона = екран.зона
        # в координатите на стъклото: x по него, y навън от душа
        локални = [_към_мебелта(екран.centre_mm, екран.rotation_deg, c) for c in зона.exterior.coords]
        x0, x1 = min(c[0] for c in локални), max(c[0] for c in локални)
        y0 = min(c[1] for c in локални)                    # гърбът на душа
        край = x0 if abs(x0 + стъкло.width_mm / 2) < abs(x1 - стъкло.width_mm / 2) else x1
        посока = 1.0 if край == x0 else -1.0               # от крайната стена към входа
        вход_x = (стъкло.width_mm / 2 * посока + (x1 if посока > 0 else x0)) / 2
        в_план = lambda x, y: _в_план(екран.centre_mm, екран.rotation_deg, x, y)

        # сифонът — по крайната стена, където водата се събира
        if "linear-drain" in self.assets:
            dw, dd, _ = self.размер("linear-drain")
            if dw < -y0 - 80:
                self._сложи("linear-drain", room_id, в_план(край + посока * (dd / 2 + 50.0), y0 / 2),
                            екран.rotation_deg + 90.0, 0.0, 1, "floor")
        # рафтът — на гърба, между крайната стена и душ колоната
        if "shower-shelf" in self.assets:
            sw, sd, _ = self.размер("shower-shelf")
            колона = next(self._мебели(room_id, "shower_set"), None)
            x = край + посока * (sw / 2 + 80.0)
            if колона is not None:
                cx, _ = _към_мебелта(екран.centre_mm, екран.rotation_deg, колона.centre_mm)
                cw = self.catalogue.get(колона.item_id).width_mm
                if abs(x - cx) < (sw + cw) / 2 + 40.0:
                    x = cx - посока * ((sw + cw) / 2 + 60.0)
            self._сложи("shower-shelf", room_id, в_план(x, y0 + sd / 2 + 3.0), екран.rotation_deg,
                        1150.0, 2, "wall")
        # постелката — пред входа на душа, дългата страна по него
        вход = в_план(вход_x, стъкло.depth_mm / 2 + 330.0)
        if "bath-mat" in self.assets:
            mw, md, _ = self.размер("bath-mat")
            c = в_план(вход_x, стъкло.depth_mm / 2 + 60.0 + mw / 2)
            отпечатък = _правоъгълник(mw, md, *c, екран.rotation_deg + 90.0)
            if self.rooms[room_id].polygon.buffer(-20).contains(отпечатък) and not any(
                    отпечатък.intersects(p.footprint) for p in self.placements
                    if p.room_id == room_id and p.footprint is not None and p.elevation_mm < 700
                    and self.catalogue.get(p.item_id).category not in FLAT):
                self._сложи("bath-mat", room_id, c, екран.rotation_deg + 90.0, 0.0, 1, "floor")
        # хавлията — метната през горната тръба на лирата: тръбите са
        # отпред (гърбът е скобите към стената), горната — на 0,9 от височината
        for лира in self._мебели(room_id, "towel_rail"):
            item = self.catalogue.get(лира.item_id)
            if "towel-draped" in self.assets:
                _, _, h = self.размер("towel-draped")
                centre = _в_план(лира.centre_mm, лира.rotation_deg, 0.0, item.depth_mm / 2 - 12.0)
                self._сложи("towel-draped", room_id, centre, лира.rotation_deg,
                            лира.elevation_mm + 0.905 * item.height_mm + 12.0 - h, 1, "wall")
        # куките с хавлия — до входа на душа
        self._на_стена_до("towel-hooks", room_id, вход, 1130.0, 2, пази=[зона.buffer(50)])
        # хартията — до тоалетната, на 70 см
        тоалетна = next(self._мебели(room_id, "toilet"), None)
        if тоалетна is not None:
            item = self.catalogue.get(тоалетна.item_id)
            for страна in (1.0, -1.0):
                точка = _в_план(тоалетна.centre_mm, тоалетна.rotation_deg, страна * (item.width_mm / 2 + 250.0),
                                0.0)
                if self._на_стена_до("paper-holder", room_id, точка, 700.0, 1, макс_mm=450.0,
                                     пази=[зона]) is not None:
                    break
        # кърпа за ръце — до умивалника, на стената
        умивалници = list(self._мебели(room_id, "vanity"))
        if умивалници:
            item = self.catalogue.get(умивалници[0].item_id)
            for страна in (-1.0, 1.0):
                крайни = sorted(умивалници, key=lambda p: _към_мебелта(умивалници[0].centre_mm,
                                                                       умивалници[0].rotation_deg,
                                                                       p.centre_mm)[0] * страна)
                точка = _в_план(крайни[-1].centre_mm, крайни[-1].rotation_deg,
                                страна * (item.width_mm / 2 + 200.0), 0.0)
                if self._на_стена_до("hand-towel", room_id, точка, 1000.0, 2, макс_mm=500.0,
                                     пази=[зона]) is not None:
                    break
        # столче с хавлии — до ваната, иначе до входа на душа
        до = "bathtub" if next(self._мебели(room_id, "bathtub"), None) is not None else "shower_screen"
        столче = self.на_пода("bath-stool", room_id, 2, до=до)
        if столче is not None:
            self._сложи("towels-stack", room_id, столче.centre_mm, столче.rotation_deg,
                        столче.top_mm, 2, "bath-stool")
        self.на_пода("plant-snake", room_id, 3)

    # --- всичко --------------------------------------------------------------------
    def подреди(self) -> list[Decor]:
        self.възглавниците()
        self.по_повърхностите()
        self.по_рафтовете()
        self.кухнята()
        for room_id, room in self.rooms.items():
            вид = room_kind(room.name)
            if вид == "living":
                self.на_стената(room_id, 2, ["art-large"], над=("tv_stand", "sideboard"))
                self.на_пода(ИЗБОР["plant_big"][self.style], room_id, 2, до_прозорец=True)
                self.на_пода(ИЗБОР["plant_second"][self.style], room_id, 4, до_прозорец=True)
                self.до("throw-basket", room_id, "sofa", 3)
            elif вид == "bedroom":
                self.на_стената(room_id, 3, ["art-medium", "art-medium"], над=("desk", "drawers"))
                self.на_пода("plant-snake", room_id, 3, до_прозорец=True)
                self.до("slippers", room_id, "bed", 2)
            elif вид == "hall":
                # палтата — до входа; после картините и растението
                self.до_входа("coat-hooks", room_id, 1)
                self.на_стената(room_id, 3, ["art-small", "art-small", "art-small"], над=("shoe_rack",),
                                отстояние=50.0)
                self.на_пода("plant-snake", room_id, 4)
                if self.до("shoes", room_id, "shoe_rack", 2, отстояние=40.0) is None:
                    self.на_пода("shoes", room_id, 2)        # няма място до шкафа — до стената
            elif вид in ("bath", "toilet"):
                self.баня(room_id)
            elif вид == "storage":
                # зоната за почистване — в ъгъла, далеч от вратата
                self.на_пода("vacuum", room_id, 2)
                self.на_пода("bucket-mop", room_id, 3)
            elif вид == "balcony":
                self.балкона(room_id)
            elif вид == "kitchen":
                self.на_стената(room_id, 2, ["wall-clock"], над=())
                self.на_стената(room_id, 4, ["art-small"], над=())
        return self.out


def decorate(project: Project, placements: list[Placement], catalogue: Catalogue, style: str,
             data: dict | None = None) -> list[Decor]:
    """Декорът за един стил — всички нива; огледът показва до избраното."""
    return Декоратор(project, placements, catalogue, style, data or load()).подреди()


# --- за огледа ------------------------------------------------------------------

def model_path(style: str, asset_id: str) -> Path:
    return ROOT / "assets" / "decor" / style / f"{asset_id}.glb"


def for_viewer(decor: list[Decor], room_names: dict, style: str, data: dict | None = None) -> list[dict]:
    """Редовете за огледа — като тези на мебелите, но без продукт и цена, с
    нивото, от което нататък се показват. Координатите са на glTF (метри, Y
    нагоре; Z на сцената е −Y на плана)."""
    data = data or load()
    assets = {a["id"]: a for a in data["assets"]}
    out = []
    for index, d in enumerate(decor):
        asset = assets[d.asset_id]
        lod1 = model_path(style, d.asset_id).with_suffix(".lod1.glb")
        out.append({
            "node": f"Декор_{index:03d}_{d.asset_id}",
            "item_id": d.asset_id,
            "name": asset["name"],
            "category": asset["category"],
            "room": room_names.get(d.room_id, ""),
            "decor": True,
            "level": d.level,
            "placement": asset["placement"],
            "host": d.host,
            "model_url": f"assets/decor/{style}/{d.asset_id}.glb",
            "lod1_url": f"assets/decor/{style}/{d.asset_id}.lod1.glb" if lod1.exists() else None,
            "position": [d.centre_mm[0] / 1000.0, d.elevation_mm / 1000.0, -d.centre_mm[1] / 1000.0],
            "yaw_deg": d.rotation_deg,
            "lean_deg": d.lean_deg,
            "sink_mm": d.sink_mm,
            "scale": [1.0, 1.0, 1.0],
            "size_mm": [round(v) for v in d.size_mm],
            "material": asset.get("material"),
            "source": asset["source"],
            "credit": "декор Dometria — построен в Blender по размерите си; не е продукт от магазин",
            "product": None,
            "options": [],
        })
    return out
