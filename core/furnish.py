"""Автоматично обзавеждане: кое къде се слага в помещението.

Алгоритъмът е детерминистичен и се защитава лесно, защото повтаря това,
което прави всеки човек, когато мебелира стая:

1. **Свободните стени.** Контурът на помещението се реже на отсечки, от
   които се махат зоните пред вратите — там не се слага нищо, за да може
   да се минава.
2. **Едрите мебели първи.** Диванът, леглото и гардеробът заемат най-дългата
   свободна стена. Гърбът им ляга на стената, лицето гледа навътре.
3. **Останалото се подрежда спрямо вече сложеното** — холната маса пред
   дивана, нощните шкафчета от двете страни на леглото, столовете около
   масата.
4. **Проверка на всяка стъпка.** Новият отпечатък трябва да е изцяло в
   помещението и да не се застъпва с вече заетото. Ако не става на
   избраната стена, се пробва следващата.

Единиците са милиметри, както навсякъде в ``core``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box

from core.catalogue import Catalogue, Item
from core.geometry import RoomGeometry, detect_rooms
from core.palette import в_палитрата
from core.schema import Project

DOOR_CLEARANCE_MM = 900.0   # колко място пред врата остава свободно
WALL_GAP_MM = 25.0          # луфт между мебел и стена
MIN_WALL_MM = 400.0         # по-къса стена не става за нищо

# Плоски неща, по които се стъпва — не пречат на другите мебели
FLAT = {"rug"}


@dataclass
class Placement:
    """Един поставен предмет."""

    item_id: str
    room_id: str
    style: str = ""
    centre_mm: tuple[float, float] = (0.0, 0.0)
    rotation_deg: float = 0.0    # 0 = лицето гледа към +Y
    elevation_mm: float = 0.0    # над пода; за таванни тела и огледала
    footprint: Polygon | None = field(default=None, repr=False)
    # Скъсяване по височина. Завесата над шкаф се вдига до перваза: същият
    # продукт, окачен по-ниско и по-къс, а не друг продукт.
    scale_z: float = 1.0
    # Площта, която предметът затваря: стъклото на walk-in душа — подът
    # зад него. Там не стои нищо друго, а проверката и декорът я четат.
    зона: Polygon | None = field(default=None, repr=False)
    # Свиване по ширина: дръпнатата завеса е същото крило, събрано встрани
    scale_x: float = 1.0


# --- разпознаване на типа помещение по име -------------------------------

ROOM_KINDS = {
    "дневна": "living", "хол": "living", "всекидневна": "living",
    "спалня": "bedroom", "детска": "bedroom",
    # „кухня с трапезария" е кухня: думата „кухня" е първа
    "кухня": "kitchen", "кухненски": "kitchen",
    "трапезария": "dining",
    "антре": "hall", "коридор": "hall", "прихожая": "hall", "вестибюл": "hall",
    # „баня с тоалетна" е баня; самостоятелната тоалетна е отделен вид
    "санузел": "bath", "баня": "bath",
    "тоалетна": "toilet", "wc": "toilet", "клозет": "toilet",
    "перално": "utility", "мокро помещение": "utility",
    "килер": "storage", "склад": "storage", "гардеробна": "storage",
    "балкон": "balcony", "тераса": "balcony", "лоджия": "balcony",
}

# Проходът: най-малката ширина на пътя между вратите в помещението.
# Реални стойности, не луфт между мебели: 90 см в дневната и
# трапезарията, 80 см в антрето и другаде (толкова е и вратата).
ПРОХОД_MM = {"hall": 800.0, "living": 900.0, "dining": 900.0}
ПРОХОД_ПО_ПОДРАЗБИРАНЕ_MM = 800.0

# Дневна от толкова квадрата нагоре се обзавежда като отворено
# пространство: телевизорът на стена, диванът с лице към него в стаята,
# трапезарията в другата половина. По-малката — по стените, както досега.
ОТВОРЕНА_ДНЕВНА_M2 = 22.0
ГЛЕДАНЕ_MM = (2000.0, 2200.0, 2400.0, 2600.0)   # от телевизора до дивана
МЯСТО_ЗА_СТОЛ_MM = 600.0                          # стол и място да се дръпне


def кухня_в_дневната(name: str) -> bool:
    """„Дневна и кухня", „Кухня-дневна", „Хол с кухненски бокс" — дневна с кухня."""
    lowered = name.lower()
    return room_kind(name) == "living" and any(дума in lowered for дума in ("кухн", "kitchen"))


def room_kind(name: str) -> str:
    lowered = name.lower()
    for word, kind in ROOM_KINDS.items():
        if word in lowered:
            return kind
    return "other"


# --- рецепти: какво влиза в кой тип помещение ----------------------------
# ("категория", "правило", допълнителен параметър)

RECIPES: dict[str, list[tuple[str, str, object]]] = {
    # Редът има значение: всяко правило за композиция се мери спрямо вече
    # разположен предмет, затова опорите вървят първи.
    "living": [
        # голяма дневна: медийна стена и диван с лице към нея
        ("tv_stand", "media_wall", None),
        ("sofa", "facing", "tv_stand"),
        ("rug", "under", "sofa"),
        ("coffee_table", "in_front_of", "sofa"),
        ("cushion", "scatter_on", ("sofa", 4)),
        ("throw", "drape_on", "sofa"),
        ("tray", "on_top_of", "coffee_table"),
        ("bowl", "on_top_of", "coffee_table"),
        ("tv_stand", "opposite_unless_placed", "sofa"),
        ("tv", "on_top_of", "tv_stand"),
        # масичката — точно до масата пред дивана (по-рано до креслото: в ъгъла, сама с лампа)
        ("side_table", "next_to", ("coffee_table", "sofa")),
        # креслото — от другата страна на масичката, малко напред и обърнато на 45° към масата
        ("armchair", "by_table", "side_table"),
        ("cabinet", "against_wall", None),
        ("vase", "on_top_of", "cabinet"),
        ("plant", "corner", None),
        ("floor_lamp", "near", "sofa"),
        ("wall_art", "row_on_wall", ("sofa", 1550.0, 3)),
        ("sconce", "flanking", ("sofa", 1650.0)),
        ("curtain", "on_window", "curtain"),
        ("ceiling_lamp", "over", "coffee_table"),
        # релса със спотове, насочени към акцентната стена — ламелите вечер
        ("track", "track_wall", None),
        ("track_spot", "on_track", 3),
        # трапезарията — в голямата дневна, в другата ѝ половина
        ("dining_table", "dining_zone", None),
        ("chair", "around", "dining_table"),
        ("ceiling_lamp", "over", "dining_table"),
        # втората картина — до трапезата, друга от тази над дивана
        ("wall_art", "row_on_wall", ("dining_table", 1550.0, 1)),
        ("downlight", "ceiling_grid", None),
    ],
    "bedroom": [
        ("bed", "bed_wall", None),
        ("nightstand", "beside", "bed"),
        ("plant_small", "on_top_of", "nightstand"),
        ("cushion", "scatter_on", ("bed", 3)),
        ("throw", "drape_on", "bed"),
        ("rug", "under", "bed"),
        ("wardrobe", "against_wall", None),
        ("desk", "against_wall", None),
        ("cabinet", "against_wall", None),
        ("wall_art", "row_on_wall", ("bed", 1600.0, 2)),
        ("sconce", "flanking", ("bed", 1350.0)),
        ("curtain", "on_window", "curtain"),
        ("ceiling_lamp", "over", "bed"),
        ("downlight", "ceiling_grid", None),
    ],
    "kitchen": [
        # редицата от ъгъла: шкаф, котлони, чекмеджета, мивка, шкаф — и
        # хладилникът в края ѝ; уредите са от каталога, с обявените размери
        ("kitchen_run", "kitchen_set", 5),
        # вградената техника — в шкафа за фурна, ако серията го има
        ("oven", "built_in", "фурна"),
        ("hob", "built_in", "котлони"),
        # абсорбаторът — преди горните шкафове: той е по-широк от котлоните
        # и горните застават около него, не той между тях
        ("hood", "above", ("stove", 650.0)),
        ("kitchen_upper", "uppers_over", "kitchen_run"),
        ("kitchen_sink", "into", "kitchen_run"),
        ("faucet", "behind", "kitchen_sink"),
        ("dining_table", "centre", None),
        ("chair", "around", "dining_table"),
        ("bowl", "on_top_of", "dining_table"),
        ("plant_small", "corner", None),
        ("wall_art", "row_on_wall", ("dining_table", 1550.0, 2)),
        ("blind", "on_window", "blind"),
        ("ceiling_lamp", "over", "dining_table"),
        ("downlight", "ceiling_grid", None),
    ],
    # Антрето е вход, не стая: всичко за излизане е до входната врата —
    # обувки, закачалка, пейка, огледало — а от вратата до всяка друга
    # врата има проход от 80 см (`_проходимо`). Пътеката лежи по него.
    "hall": [
        ("shoe_rack", "entrance", None),
        ("coat_rack", "entrance", None),
        ("ottoman", "entrance", None),
        ("mirror", "entrance_wall", 1450),
        # комплект малки картини над шкафа за обувки — посреща на входа
        ("wall_art", "row_on_wall", ("shoe_rack", 1500.0, 1)),
        ("rug", "runner", None),
        ("tray", "on_top_of", "shoe_rack"),
        ("downlight", "ceiling_grid", None),
    ],
    # Килерът е за съхранение: стелажите — редица по стената срещу вратата,
    # на втората стена — шкафът за ботуши; средата — за минаване.
    "storage": [
        ("cabinet", "shelving", 4),
        ("shoe_rack", "shelving_side", 2),
        ("downlight", "ceiling_grid", None),
    ],
    # Балконът: саксиите — в далечния край, вратата остава свободна;
    # седящият кът (маса и столове) е в декора.
    "balcony": [
        ("plant", "far_corner", None),
        ("plant_small", "far_corner", None),
    ],
    # Банята се планира наведнъж (`core.bathroom`): walk-in душ в ъгъла,
    # умивалник с огледало и смесител — двоен, ако се побира — тоалетна
    # настрана, колонен шкаф, лира до душа, вана само ако остава проход.
    # Луна над душа идва от плана; решетката допълва до нормата.
    "bath": [
        ("bathroom", "bathroom_plan", None),
        ("blind", "on_window", "blind"),
        ("downlight", "ceiling_grid", None),
    ],
    # Самостоятелната тоалетна: чинията, малка мивка на 20 см от нея,
    # огледало над мивката.
    "toilet": [
        ("toilet", "fixture", None),
        ("sink", "vanity", 850),
        ("mirror", "above", "sink"),
        ("sconce", "flanking", ("sink", 1700.0)),
        ("downlight", "ceiling_grid", None),
    ],
    "dining": [
        ("dining_table", "centre", None),
        ("chair", "around", "dining_table"),
        ("cabinet", "against_wall", None),
        ("wall_art", "row_on_wall", ("dining_table", 1550.0, 2)),
        ("ceiling_lamp", "over", "dining_table"),
        ("downlight", "ceiling_grid", None),
    ],
    "utility": [
        ("washer", "against_wall", None),
        ("cabinet", "against_wall", None),
        ("downlight", "ceiling_grid", None),
    ],
}

# Малка баня, в която walk-in душ не се побира: кабина в далечния ъгъл,
# тоалетна до стена, умивалник на 20 см от тях, огледало над него.
БАНЯ_С_КАБИНА = [
    ("shower", "far_corner", None),
    ("toilet", "fixture", None),
    ("sink", "vanity", 850),
    ("mirror", "above", "sink"),
    ("cabinet", "optional_against_wall", 7.0),
]

# Когато трапезарията е в дневната, кухнята получава кът за закуска: малка
# маса с дългата страна до свободна стена и два стола в краищата ѝ —
# само ако пред плота остава работната пътека.
КУХНЕНСКИ_КЪТ = [
    ("dining_table", "wall_table", None),
    ("ceiling_lamp", "over", "dining_table"),
]
КЪТ_ОТ_M2 = 8.0        # кът за закуска от 8 м²; под 12 м² е с един стол (с два в 9–10 м² е претрупване)
КЪТ_С_ДВА_СТОЛА_ОТ_M2 = 12.0


# --- геометрични помощници ------------------------------------------------

def _footprint(item: Item, centre: tuple[float, float], rotation_deg: float,
               scale_x: float = 1.0) -> Polygon:
    """Правоъгълникът, който предметът заема в план."""
    half_w, half_d = item.width_mm * scale_x / 2, item.depth_mm / 2
    rectangle = box(-half_w, -half_d, half_w, half_d)
    return translate(rotate(rectangle, rotation_deg, origin=(0, 0)), *centre)


# Място за ползване около мебелта, в мм: (отпред, отстрани). Легло, до
# което гардеробът е на 30 см, е подредено, но не се живее в него:
# леглото иска 60 см от двете страни и в краката, гардеробът — място да
# се отворят вратите, бюрото — за стола. Лицето на мебелта е по +y при 0°.
ПРОСТОР: dict[str, tuple[float, float]] = {
    "bed": (600.0, 600.0),
    "wardrobe": (700.0, 0.0),
    "desk": (600.0, 0.0),
    # санитарията: пред тоалетната 60 см и по 15 см встрани (оста ѝ поне на
    # 33 см от стена или друго тяло); пред душа — да се влиза
    "toilet": (600.0, 150.0),
    "shower": (600.0, 0.0),
    # кухнята: работната пътека пред плота и пред уредите — вратата на
    # фурната и на хладилника се отварят
    "kitchen_run": (1000.0, 0.0),
    "stove": (1000.0, 0.0),
    "fridge": (900.0, 0.0),
    # антре и килер: пред шкафа за обувки, закачалката и стелажа се стои
    "shoe_rack": (500.0, 0.0),
    "coat_rack": (450.0, 0.0),
    # шкафът и бюфетът се отварят — отпред не стои кресло
    "cabinet": (450.0, 0.0),
}
# Тези искат страничния си простор в стаята — тоалетна, опряна странично
# в стена, не става.
ПРОСТОР_В_СТАЯТА = {"toilet"}
САНИТАРИЯ = {"toilet", "sink", "shower"}
САНИТАРЕН_ЛУФТ_MM = 200.0
# Тези стоят нарочно в простора на опората си — шкафчетата до леглото.
СПЪТНИЦИ = {"bed": {"nightstand"}}
# Колко от простора може да се засегне — същото число ползва проверката.
ПРОСТОР_ТЪРПИМОСТ_MM2 = 100.0


def простор(item: Item, centre: tuple[float, float], rotation_deg: float) -> Polygon | None:
    """Ивицата пред и около мебелта, която трябва да остане свободна."""
    отпред, отстрани = ПРОСТОР.get(item.category, (0.0, 0.0))
    if not (отпред or отстрани):
        return None
    w, d = item.width_mm / 2, item.depth_mm / 2
    зона = box(-w - отстрани, -d, w + отстрани, d + отпред)
    зона = translate(rotate(зона, rotation_deg, origin=(0, 0)), *centre)
    return зона.difference(_footprint(item, centre, rotation_deg))


def _blocked_zones(project: Project, room: RoomGeometry) -> list[Polygon]:
    """Зоните пред вратите — там не се мебелира."""
    zones = []
    for opening in project.openings:
        if opening.kind == "window":
            continue
        wall = project.wall_by_id(opening.wall_id)
        (x1, y1), (x2, y2) = wall.start, wall.end
        length = wall.length_mm
        dx, dy = (x2 - x1) / length, (y2 - y1) / length
        centre = (x1 + dx * opening.offset_mm, y1 + dy * opening.offset_mm)
        zone = Point(centre).buffer(max(opening.width_mm, DOOR_CLEARANCE_MM) / 2 + 200)
        if zone.intersects(room.polygon):
            zones.append(zone)
    return zones


@dataclass
class Отвор:
    """Отвор, който пада в това помещение — прозорец, врата или проход.

    Разполагането дотук знаеше само за вратите, и то като кръг пред тях.
    Затова картината „над дивана" падаше върху прозореца, умивалникът —
    върху вратата на банята, а телевизорът заставаше срещу светлината.
    """

    вид: str
    зона: Polygon          # отпечатък в план, изтеглен навътре в стаята
    долу: float            # мм над пода: перваз за прозорец, 0 за врата
    горе: float
    център: tuple[float, float]
    навътре: tuple[float, float]
    въртене: float
    широчина: float
    лице: float            # половин дебелина на стената
    навън: bool = False    # отвъд е извън жилището — входната врата

    def в_стаята(self, навътре_mm: float = 350.0) -> tuple[float, float]:
        """Точката пред отвора, вътре в стаята — оттам се влиза."""
        d = self.лице + навътре_mm
        return (self.център[0] + self.навътре[0] * d, self.център[1] + self.навътре[1] * d)


def _openings_of(project: Project, room: RoomGeometry) -> list[Отвор]:
    """Всички отвори по стените на това помещение."""
    from core.build3d import CUT_MARGIN_MM, opening_footprint

    намерени = []
    всички = [r.polygon for r in detect_rooms(project)]
    for opening in project.openings:
        wall = project.wall_by_id(opening.wall_id)
        (x1, y1), (x2, y2) = wall.start, wall.end
        length = wall.length_mm
        dx, dy = (x2 - x1) / length, (y2 - y1) / length
        centre = (x1 + dx * opening.offset_mm, y1 + dy * opening.offset_mm)
        # навътре е онзи от двата перпендикуляра, който пада в стаята
        for нормала in ((-dy, dx), (dy, -dx)):
            проба = Point(centre[0] + нормала[0] * 300, centre[1] + нормала[1] * 300)
            if room.polygon.contains(проба):
                долу = opening.sill_mm if opening.kind == "window" else 0.0
                отвъд = Point(centre[0] - нормала[0] * (wall.thickness_mm / 2 + 300),
                              centre[1] - нормала[1] * (wall.thickness_mm / 2 + 300))
                намерени.append(Отвор(
                    вид=opening.kind,
                    зона=opening_footprint(wall, opening, CUT_MARGIN_MM + 300.0),
                    долу=долу, горе=долу + opening.height_mm,
                    център=centre, навътре=нормала,
                    въртене=math.degrees(math.atan2(dy, dx)),
                    широчина=opening.width_mm, лице=wall.thickness_mm / 2,
                    навън=not any(п.contains(отвъд) for п in всички)))
                break
    return намерени


def _windows_of(project: Project, room: RoomGeometry) -> list[dict]:
    """Прозорците като речници — за стария вход на мебелировача."""
    return [{"centre": о.център, "inward": о.навътре, "rotation": о.въртене,
             "width": о.широчина, "head": о.горе, "sill": о.долу, "лице": о.лице}
            for о in _openings_of(project, room) if о.вид == "window"]


@dataclass
class WallSegment:
    start: tuple[float, float]
    end: tuple[float, float]
    inward: tuple[float, float]   # единична нормала навътре в стаята
    extra: float = 0.0            # облицовка по нея: с толкова мебелите се отдръпват

    @property
    def length(self) -> float:
        return math.dist(self.start, self.end)

    @property
    def midpoint(self) -> tuple[float, float]:
        return ((self.start[0] + self.end[0]) / 2, (self.start[1] + self.end[1]) / 2)

    @property
    def direction(self) -> tuple[float, float]:
        return ((self.end[0] - self.start[0]) / self.length,
                (self.end[1] - self.start[1]) / self.length)

    @property
    def rotation_deg(self) -> float:
        """Ъгъл, при който лицето (+Y) сочи по вътрешната нормала."""
        return math.degrees(math.atan2(self.inward[1], self.inward[0])) - 90.0

    def point_at(self, fraction: float) -> tuple[float, float]:
        return (
            self.start[0] + (self.end[0] - self.start[0]) * fraction,
            self.start[1] + (self.end[1] - self.start[1]) * fraction,
        )

    def at(self, distance: float, out: float = 0.0) -> tuple[float, float]:
        """Точка на `distance` мм по стената и `out` мм навътре в стаята."""
        dx, dy = self.direction
        return (self.start[0] + dx * distance + self.inward[0] * out,
                self.start[1] + dy * distance + self.inward[1] * out)

    def project(self, point) -> float:
        """На колко мм по стената пада проекцията на точката."""
        dx, dy = self.direction
        return (point[0] - self.start[0]) * dx + (point[1] - self.start[1]) * dy


def wall_segments(polygon: Polygon, open_edges=None) -> list[WallSegment]:
    """Стените на помещението, подредени от най-дългата надолу.

    `open_edges` — частите от контура без стена зад тях (делителна линия
    между незатворени стаи, ``RoomGeometry.open_edges``). Те не са стена:
    изрязват се, иначе облицовка или диван застават във въздуха."""
    from core.geometry import boundary_walls

    segments = []
    for start, end in boundary_walls(polygon, open_edges):
        length = math.dist(start, end)
        if length < MIN_WALL_MM:
            continue
        # нормала навън спрямо обхода; коя от двете сочи навътре проверяваме
        dx, dy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
        for normal in ((-dy, dx), (dy, -dx)):
            probe = Point(
                (start[0] + end[0]) / 2 + normal[0] * 100,
                (start[1] + end[1]) / 2 + normal[1] * 100,
            )
            if polygon.contains(probe):
                segments.append(WallSegment(start, end, normal))
                break
    return sorted(segments, key=lambda s: s.length, reverse=True)


# --- самото разполагане ---------------------------------------------------

# Дръпнатата завеса: 140 см плат, събран встрани от прозореца, заема
# около 60 см; в отвора влиза толкова, колкото в проектите — рамкира го.
СЪБРАНА_ЗАВЕСА = 0.42
ЗАСТЪП_MM = 120.0

КАРТИНА_ЛУФТ_MM = 400.0
ВИСЯЩА_НАД_ГЛАВАТА_MM = 1950.0
РЕЛСА_ОТ_СТЕНАТА_MM = 700.0
КАРТИНА_ОТ_ПРОЗОРЕЦ_MM = 650.0

# От тази ширина картината виси сама, не в редица; истинските картини
# (с рисунка, `Item.art`) — винаги сами, редица е само от празни рамки
ГОЛЯМА_КАРТИНА_MM = 550.0

# Окачват се на стената: за тях отворите са пречка, а подът — не.
ОКАЧЕНИ = {"wall_art", "mirror", "sconce"}


def ОКАЧЕН(category: str) -> bool:
    """Виси (стена, таван) — не пречи на минаването."""
    return category in ОКАЧЕНИ | {"kitchen_upper", "ceiling_lamp", "downlight", "track", "track_spot", "sink",
                                  "towel_rail", "shower_set", "basin_faucet"}
# Ламелите сами са украсата. Картина върху тях е грешка на вкуса; аплиците
# обаче стоят точно там — така е и на снимката, от която тръгна всичко.
НЕ_НА_АКЦЕНТА = {"wall_art", "mirror"}
# Телевизор срещу прозореца е отблясък през целия ден.
ДАЛЕЧ_ОТ_ПРОЗОРЕЦ = {"tv_stand"}
# Лежат в габарита на мебелта, върху седалката ѝ — застъпването е нарочно.
ВЪРХУ_СЕДАЛКА = {"cushion": {"sofa", "bed", "armchair"},
                 "throw": {"sofa", "bed", "armchair"}}
ПЕРВАЗ_ТЪРПИМОСТ_MM = 20.0   # мебел до перваза не затваря прозореца
# Под тях трябва свободен под: умивалникът висеше над казанчето, защото
# двете се разминаваха по височина с 13 мм и за 3D проверката не се пипаха.
ПОД_НЕГО_ПРАЗНО = {"sink"}
ПОД_НЕГО_ПРАЗНО_ЛУФТ_MM = 100.0
# Над тях не се окачват картини: над плота е мястото на горните шкафове.
НАД_НЕГО_НЕ = {"kitchen_run", "stove", "fridge"}
ОБЛИЦОВКА_ДЕБЕЛИНА_MM = 40.0


class RoomFurnisher:
    """Мебелира едно помещение, като помни какво вече е заето."""

    def __init__(self, room: RoomGeometry, blocked: list[Polygon], catalogue: Catalogue,
                 style: str = "", windows: list[dict] | None = None,
                 openings: list[Отвор] | None = None, cladding: Polygon | None = None,
                 ceiling_mm: float = 2700.0):
        self.room = room
        self.catalogue = catalogue
        self.style = style
        self.windows = windows or []
        self.openings = openings or []
        self.cladding = cladding
        self.ceiling_mm = ceiling_mm
        self.occupied: list[Polygon] = list(blocked)
        if cladding is not None:
            # Облицовката е 4 см дълбока и стои на пода като мебел: нищо не
            # влиза в нея, а диванът пред нея се отдръпва с толкова.
            self.occupied.append(cladding)
        self.segments = wall_segments(room.polygon, room.open_edges)
        for segment in self.segments:
            if cladding is not None and LineString(
                    [segment.start, segment.end]).distance(cladding) < 5.0:
                segment.extra = ОБЛИЦОВКА_ДЕБЕЛИНА_MM
        self.placements: list[Placement] = []
        self.простори: list[tuple[Polygon, str]] = []
        # пътищата между вратите — по тях лежи пътеката в антрето; вратите и
        # ширината на прохода — за проверката `_проходимо`
        self.пътища: list[LineString] = []
        self.врати_тук: list[tuple[float, float]] = []
        self.ширина_на_прохода = ПРОХОД_ПО_ПОДРАЗБИРАНЕ_MM
        self.by_category: dict[str, Placement] = {}
        self.bath_plan = None
        self._отгоре: dict[int, int] = {}

    # --- проверки ------------------------------------------------------------

    def fits(self, footprint: Polygon) -> bool:
        if not self.room.polygon.contains(footprint.buffer(-1)):
            return False
        return not any(footprint.intersects(other) for other in self.occupied)

    def _на_отвор(self, footprint: Polygon, долу: float, горе: float,
                  само: str | None = None) -> bool:
        """Попада ли тялото върху отвор — в план и по височина."""
        for о in self.openings:
            if само and о.вид != само:
                continue
            if footprint.intersection(о.зона).area <= 100.0:
                continue
            if долу < о.горе and горе > о.долу + ПЕРВАЗ_ТЪРПИМОСТ_MM:
                return True
        return False

    def _сблъсък(self, item: Item, footprint: Polygon, долу: float, горе: float,
                 освен: Placement | None = None) -> bool:
        """Застъпва ли се с нещо вече поставено — в три измерения."""
        for p in self.placements:
            if p is освен:
                continue
            друг = self.catalogue.get(p.item_id)
            if друг.category in FLAT or item.category in FLAT:
                continue
            if друг.category in ВЪРХУ_СЕДАЛКА.get(item.category, set()) or \
               item.category in ВЪРХУ_СЕДАЛКА.get(друг.category, set()):
                continue
            д, г = p.elevation_mm, p.elevation_mm + друг.height_mm * p.scale_z
            if min(г, горе) - max(д, долу) <= 15.0:
                continue
            if footprint.intersection(p.footprint).area > 0.02 * min(
                    footprint.area, p.footprint.area):
                return True
        return False

    def _на_пода(self, item: Item, footprint: Polygon, пази_прозорци: bool = False,
                 centre=None, rotation: float | None = None) -> bool:
        """Става ли за мебел на пода тук.

        Пред прозорец може само мебел, по-ниска от перваза — иначе го
        затваря. Телевизорът не може изобщо. Нищо не влиза в простора на
        друга мебел, а собственият простор трябва да е свободен.
        """
        if not self.fits(footprint):
            return False
        if item.category not in FLAT:
            # и в три измерения: етажерка под окачения умивалник не става
            if self._сблъсък(item, footprint, 0.0, item.height_mm):
                return False
            # санитарията — на поне 20 см една от друга и от всичко край нея
            for p in self.placements:
                друг = self.catalogue.get(p.item_id).category
                if (друг in САНИТАРИЯ or item.category in САНИТАРИЯ) and друг not in FLAT | ОКАЧЕНИ \
                        and друг != "downlight" and footprint.distance(p.footprint) < САНИТАРЕН_ЛУФТ_MM:
                    return False
            if not self._проходимо(footprint):
                return False
            for зона, чия in self.простори:
                if item.category in СПЪТНИЦИ.get(чия, set()):
                    continue
                if footprint.intersection(зона).area > ПРОСТОР_ТЪРПИМОСТ_MM2:
                    return False
            if centre is not None and rotation is not None:
                свой = простор(item, centre, rotation)
                if свой is not None and item.category in ПРОСТОР_В_СТАЯТА and \
                        not self.room.polygon.buffer(5).contains(свой):
                    return False
                if свой is not None and any(
                        свой.intersection(p.footprint).area > ПРОСТОР_ТЪРПИМОСТ_MM2
                        for p in self.placements
                        if p.elevation_mm == 0.0
                        and self.catalogue.get(p.item_id).category not in
                        FLAT | СПЪТНИЦИ.get(item.category, set())):
                    return False
        if пази_прозорци:
            return not self._на_отвор(footprint, 0.0, 10_000.0, само="window")
        return not self._на_отвор(footprint, 0.0, item.height_mm, само="window")

    def _проходимо(self, footprint: Polygon) -> bool:
        """Остава ли път от всяка врата до всяка друга, широк колкото
        `ширина_на_прохода`, ако тук застане още една мебел.

        Не е ивица около предварително начертан път — тя гонеше шкафа за
        обувки от тесния коридор, макар до него да остават 80 см. Питането е
        дали човек още минава: свободният под, свит с половин ширина,
        трябва да свързва всички врати."""
        if len(self.врати_тук) < 2:
            return True
        r = self.ширина_на_прохода / 2
        заето = [footprint] + [p.footprint for p in self.placements
                               if p.elevation_mm < 1200.0
                               and self.catalogue.get(p.item_id).category not in FLAT | {"curtain", "blind"}
                               and not ОКАЧЕН(self.catalogue.get(p.item_id).category)]
        if self.cladding is not None:
            заето.append(self.cladding)
        from shapely.ops import unary_union

        свободно = self.room.polygon.difference(unary_union(заето)).buffer(-r)
        if свободно.is_empty:
            return False
        части = list(getattr(свободно, "geoms", [свободно]))
        къде = set()
        for точка in self.врати_тук:
            т = Point(точка)
            номер = min(range(len(части)), key=lambda i: части[i].distance(т))
            if части[номер].distance(т) > r + 50.0:
                return False
            къде.add(номер)
        return len(къде) == 1

    def _на_стената(self, item: Item, footprint: Polygon, долу: float,
                    освен: Placement | None = None) -> bool:
        """Става ли за нещо окачено тук."""
        горе = долу + item.height_mm
        if горе > self.ceiling_mm - 30.0 or долу < 0.0:
            return False
        if not self.room.polygon.buffer(1).contains(footprint):
            return False
        if self._на_отвор(footprint, долу, горе):
            return False
        if self.cladding is not None and footprint.intersection(self.cladding).area > 50.0:
            return False
        if item.category == "wall_art":
            # картината диша: до друга картина или огледало — поне 40 см,
            # иначе двете се четат като една разкъсана
            for p in self.placements:
                друг = self.catalogue.get(p.item_id).category
                if друг in ("wall_art", "mirror") and footprint.distance(p.footprint) < КАРТИНА_ЛУФТ_MM:
                    return False
                # и не зад завесата — тя виси пред стената
                if друг == "curtain" and footprint.distance(p.footprint) < 150.0:
                    return False
            # до прозореца е мястото на дръпнатата завеса, а отблясъкът по
            # стъклото на картината пречи — картината е по-навътре
            if any(о.вид == "window" and footprint.distance(о.зона) < КАРТИНА_ОТ_ПРОЗОРЕЦ_MM
                   for о in self.openings):
                return False
        if item.category in ПОД_НЕГО_ПРАЗНО:
            свободно = footprint.buffer(ПОД_НЕГО_ПРАЗНО_ЛУФТ_MM)
            for p in self.placements:
                друг = self.catalogue.get(p.item_id)
                if p.elevation_mm == 0.0 and друг.category not in FLAT \
                        and свободно.intersects(p.footprint):
                    return False
        return not self._сблъсък(item, footprint, долу, горе, освен)

    # --- помощни ------------------------------------------------------------

    def commit(self, item: Item, centre, rotation, elevation=0.0,
               scale_z: float = 1.0, зона: Polygon | None = None,
               scale_x: float = 1.0) -> Placement:
        rotation = (rotation + 180) % 360 - 180   # -180..180, без 360°
        footprint = _footprint(item, centre, rotation, scale_x)
        placement = Placement(item.id, self.room.room_id, self.style,
                              centre, rotation, elevation, footprint, scale_z, зона, scale_x)
        self.placements.append(placement)
        self.by_category.setdefault(item.category, placement)
        if elevation == 0.0 and (място := простор(item, centre, rotation)) is not None:
            self.простори.append((място, item.category))
        if elevation == 0.0 and item.category not in FLAT:
            self.occupied.append(footprint)
        if зона is not None:
            self.occupied.append(зона)
        return placement

    def uncommit(self, placement: Placement) -> None:
        """Връща поставеното обратно — за опит с друга подредба."""
        item = self.catalogue.get(placement.item_id)
        self.placements.remove(placement)
        if self.by_category.get(item.category) is placement:
            del self.by_category[item.category]
            заместник = next((p for p in self.placements if self.catalogue.get(p.item_id).category == item.category), None)
            if заместник is not None:
                self.by_category[item.category] = заместник
        self.простори = [(з, к) for з, к in self.простори
                         if not (к == item.category and placement.footprint is not None and з.intersects(placement.footprint))]
        if placement.footprint is not None and placement.footprint in self.occupied:
            self.occupied.remove(placement.footprint)
        if placement.зона is not None and placement.зона in self.occupied:
            self.occupied.remove(placement.зона)

    @staticmethod
    def _по_стената(segment: WallSegment, width: float, около: float | None = None,
                    стъпка: float = 100.0) -> list[float]:
        """Разстояния по стената, където предмет с тази ширина се побира.

        Подредени от предпочитаното място навън — по подразбиране средата.
        """
        свободно = segment.length - 2 * WALL_GAP_MM - width
        if свободно < 0:
            return []
        брой = max(1, int(свободно // стъпка))
        точки = [WALL_GAP_MM + width / 2 + свободно * i / брой for i in range(брой + 1)]
        цел = segment.length / 2 if около is None else около
        return sorted(точки, key=lambda d: abs(d - цел))

    def _стена_до(self, placement: Placement) -> WallSegment | None:
        """Стената, до която стои предметът — ако стои до стена."""
        най = min(self.segments, key=lambda s: LineString(
            [s.start, s.end]).distance(placement.footprint), default=None)
        if най is None:
            return None
        if LineString([най.start, най.end]).distance(placement.footprint) > 300.0:
            return None
        return най

    def _към_стената(self, anchor: Placement) -> tuple[float, float]:
        """Единичен вектор от предмета към стената, до която той стои."""
        ъгъл = math.radians(anchor.rotation_deg)
        перпендикуляр = (-math.sin(ъгъл), math.cos(ъгъл))
        вътре = self.room.polygon.representative_point()
        към_центъра = (вътре.x - anchor.centre_mm[0], вътре.y - anchor.centre_mm[1])
        знак = 1.0 if (перпендикуляр[0] * към_центъра[0]
                       + перпендикуляр[1] * към_центъра[1]) >= 0 else -1.0
        return (-перпендикуляр[0] * знак, -перпендикуляр[1] * знак)

    # --- правила: мебел на пода ---------------------------------------------

    def against_wall(self, item: Item) -> Placement | None:
        """Гърбът на предмета ляга на стена — най-дългата, която го побира.

        Отворите се пазят: пред врата нищо, пред прозорец само по-ниското
        от перваза.
        """
        пази = item.category in ДАЛЕЧ_ОТ_ПРОЗОРЕЦ
        for segment in self.segments:
            отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
            for d in self._по_стената(segment, item.width_mm):
                centre = segment.at(d, отстъп)
                footprint = _footprint(item, centre, segment.rotation_deg)
                if self._на_пода(item, footprint, пази, centre, segment.rotation_deg):
                    return self.commit(item, centre, segment.rotation_deg)
        return None

    def repeat_along_wall(self, item: Item, count: int) -> list[Placement]:
        """Непрекъсната редица модули — кухненският плот.

        Дотук модулите се разпределяха по стената поотделно и там, където
        един не влезеше, оставаше дупка: кухнята излизаше като две
        разхвърляни шкафчета. Плотът е едно цяло — тръгва от ъгъла и върви
        модул до модул, докато стената или броят свършат.
        """
        най: tuple[WallSegment, list] | None = None
        for segment in self.segments:
            отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
            for от_края in (False, True):
                редица: list = []
                d = WALL_GAP_MM + item.width_mm / 2
                while len(редица) < count and d + item.width_mm / 2 <= segment.length - WALL_GAP_MM:
                    разстояние = segment.length - d if от_края else d
                    centre = segment.at(разстояние, отстъп)
                    footprint = _footprint(item, centre, segment.rotation_deg)
                    if self._на_пода(item, footprint):
                        редица.append(centre)
                        d += item.width_mm
                    elif редица:
                        break          # само непрекъснато
                    else:
                        d += 50.0      # първият търси къде да започне
                if len(редица) >= 2 and (най is None or len(редица) > len(най[1])):
                    най = (segment, редица)
        if най is None:
            return []
        segment, редица = най
        return [self.commit(item, centre, segment.rotation_deg) for centre in редица]

    # Ролите на долните модули, по думите в името. Кухнята не е четири
    # еднакви шкафа — има мивка, чекмеджета и обикновени шкафове.
    РОЛИ = (("мивка", "мивка"), ("чекмеджет", "чекмеджета"), ("за фурна", "фурна"))
    # От ъгъла към хладилника: шкаф (плот до котлоните), котлони, чекмеджета
    # (плот между котлоните и мивката), мивка, шкаф (плот до хладилника),
    # хладилник. Прочетено от хладилника: хладилник → плот → мивка → плот →
    # котлони → плот — работната линия на всяка кухня.
    РЕД_НА_РОЛИТЕ = ("шкаф", "печка", "чекмеджета", "мивка", "шкаф", "шкаф")

    @classmethod
    def _роля(cls, item: Item) -> str:
        изрична = {"sink_base": "мивка", "drawers": "чекмеджета"}.get(getattr(item, "role", None))
        if изрична:
            return изрична
        име = item.name.lower()
        return next((роля for дума, роля in cls.РОЛИ if дума in име), "шкаф")

    def kitchen_set(self, кандидати: list[Item], count: int) -> list[Placement]:
        """Кухненски плот от различни модули на една серия.

        Модулите се нареждат като в истинска кухня: шкаф в ъгъла, мивка,
        до нея чекмеджета (приборите са до мивката), после шкафове. Роля,
        за която в каталога няма модул, се поема от обикновен шкаф.
        Самото нареждане — от ъгъла, модул до модул, само непрекъснато —
        е на `repeat_along_wall`.
        """
        по_роля: dict[str, Item] = {}
        for item in кандидати:
            по_роля.setdefault(self._роля(item), item)
        if not по_роля:
            return []
        резерва = по_роля.get("шкаф") or next(iter(по_роля.values()))
        # Печката и хладилникът са уреди от каталога, не модули на серията.
        # Печката застава между чекмеджетата и шкафа — работната линия е
        # мивка → плот → котлони; хладилникът е висок и отива в края, а
        # край прозореца `_на_пода` не го пуска и редицата тръгва отсреща.
        печка = pick(self.catalogue, "stove", self.style)
        # хладилникът е в цял ръст: 100-литровите под плота (85 см) в каталога са за килер или офис, а не за
        # кухня; ако друг няма, остава най-подходящият от тях
        хладилници = sorted(pick_all(self.catalogue, "fridge", self.style), key=lambda i: i.height_mm < 1500)
        хладилник = хладилници[0] if хладилници else None
        по_роля["печка"] = печка or резерва
        # вградена техника: има ли серията шкаф за фурна, а стилът — фурна и
        # плот за вграждане, котлоните са в плота над фурната, не печка
        if "фурна" in по_роля and pick(self.catalogue, "oven", self.style) \
                and pick(self.catalogue, "hob", self.style):
            по_роля["печка"] = по_роля["фурна"]
        модули = [по_роля.get(роля, резерва) for роля in self.РЕД_НА_РОЛИТЕ[:count]]
        # хладилникът — в края откъм мивката; стената се избира така, че да
        # се побере и той
        if хладилник is not None:
            модули.append(хладилник)
        # всяка роля веднъж — втора мивка е грешка, не кухня
        видяни: set[str] = set()
        for номер, item in enumerate(модули):
            роля = self._роля(item) if item.category == "kitchen_run" else item.category
            if роля not in ("шкаф",) and роля in видяни:
                модули[номер] = резерва
            видяни.add(роля)
        редица = self._редица_модули(модули)
        # Къса стена: редицата спира преди мивката. Без мивка кухня няма —
        # пробва се по-къса редица от най-нужното: котлони, мивка, плот.
        if редица and not any(self._роля(self.catalogue.get(p.item_id)) == "мивка" for p in редица):
            нужни = [по_роля[r] for r in ("печка", "мивка", "чекмеджета", "шкаф") if r in по_роля]
            if хладилник is not None:
                нужни.append(хладилник)
            for p in редица:
                self.uncommit(p)
            редица = self._редица_модули(нужни) or self._редица_модули(модули)
        if редица and хладилник is not None and not any(p.item_id == хладилник.id for p in редица):
            # Хладилник в редицата е по-добре от плот с още един шкаф, а
            # хладилник сам насред друга стена: махат се обикновени шкафове,
            # докато влезе — котлоните и мивката остават.
            segment = self._стена_до(редица[0])
            if segment is not None and not self._хладилник_при(хладилник, редица):
                по_ред = [self.catalogue.get(p.item_id)
                          for p in sorted(редица, key=lambda p: segment.project(p.centre_mm))]
                шкафове = [k for k, i in enumerate(по_ред)
                           if i.category == "kitchen_run" and self._роля(i) == "шкаф"]
                while шкафове and len(по_ред) > 2:
                    del по_ред[шкафове.pop()]          # от края — по-ранните номера остават верни
                    нов = self._най_редица(по_ред + [хладилник])
                    if нов is not None and len(нов[1]) == len(по_ред) + 1:
                        for p in редица:
                            self.uncommit(p)
                        сегмент, места, _ = нов
                        return [self.commit(item, centre, сегмент.rotation_deg) for item, centre in места]
            self._хладилник(хладилник, [p for p in редица if p.item_id != хладилник.id])
        return редица

    def _хладилник_при(self, item: Item, редица: list[Placement]) -> bool:
        """Има ли място за хладилника в края на редицата, на нейната стена."""
        segment = self._стена_до(редица[0])
        if segment is None:
            return False
        позиции = sorted((segment.project(p.centre_mm), self.catalogue.get(p.item_id).width_mm / 2) for p in редица)
        отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
        for d in (позиции[0][0] - позиции[0][1] - item.width_mm / 2,
                  позиции[-1][0] + позиции[-1][1] + item.width_mm / 2):
            if item.width_mm / 2 + WALL_GAP_MM <= d <= segment.length - item.width_mm / 2 - WALL_GAP_MM:
                centre = segment.at(d, отстъп)
                if self._на_пода(item, _footprint(item, centre, segment.rotation_deg), False, centre, segment.rotation_deg):
                    return True
        return False

    def _хладилник(self, item: Item, редица: list[Placement]) -> Placement | None:
        """Хладилникът — в края на редицата откъм мивката (хладилник → плот →
        мивка), ако там има място; иначе в другия край; иначе на най-близката
        свободна стена. Не изпада, само защото отвъд плота е прозорецът."""
        segment = self._стена_до(редица[0])
        мивка = next((p for p in редица if self._роля(self.catalogue.get(p.item_id)) == "мивка"), None)
        краища = []
        if segment is not None:
            позиции = sorted(segment.project(p.centre_mm) for p in редица)
            половин = [self.catalogue.get(p.item_id).width_mm / 2 for p in
                       sorted(редица, key=lambda p: segment.project(p.centre_mm))]
            краища = [позиции[0] - половин[0] - item.width_mm / 2,
                      позиции[-1] + половин[-1] + item.width_mm / 2]
            if мивка is not None:
                при_мивката = segment.project(мивка.centre_mm)
                краища.sort(key=lambda d: abs(d - при_мивката))
            отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
            for d in краища:
                if item.width_mm / 2 + WALL_GAP_MM <= d <= segment.length - item.width_mm / 2 - WALL_GAP_MM:
                    centre = segment.at(d, отстъп)
                    footprint = _footprint(item, centre, segment.rotation_deg)
                    if self._на_пода(item, footprint, False, centre, segment.rotation_deg):
                        return self.commit(item, centre, segment.rotation_deg)
        # на друга стена — възможно най-близо до плота
        return self._най(item, lambda s, c, f: min(f.distance(p.footprint) for p in редица))

    def вграден(self, item: Item, category: str) -> Placement | None:
        """Мивката — в шкафа за мивка, ръбът ѝ на плота.

        Шкафът за мивка има изрез в плота (виж `blender/furniture.py`),
        мивката е по средата му. Ръбът стои на два милиметра над плота,
        коритото е под него — застъпването с шкафа е нарочно (`ВЪТРЕ_В` в
        проверката)."""
        for p in self.placements:
            шкаф = self.catalogue.get(p.item_id)
            if шкаф.category == category and self._роля(шкаф) == "мивка":
                горе = p.elevation_mm + шкаф.height_mm * p.scale_z
                return self.commit(item, p.centre_mm, p.rotation_deg,
                                   elevation=горе + 2.0 - item.height_mm)
        return None

    def зад(self, item: Item, category: str) -> Placement | None:
        """Смесителят — на задния ръб на мивката, чучурът над коритото.

        Основата е в задния край на габарита му (виж строителя). Зад
        мивката плот няма — тя е почти колкото шкафа — затова основата
        стъпва на самия ръб, опряна в задния му край."""
        мивка = self.by_category.get(category)
        if мивка is None:
            return None
        основа = self.catalogue.get(мивка.item_id)
        ъгъл = math.radians(мивка.rotation_deg + 90)
        навътре = (math.cos(ъгъл), math.sin(ъгъл))       # лицето — към стаята
        назад = основа.depth_mm / 2 - item.width_mm / 2
        напред = item.depth_mm / 2 - item.width_mm / 2    # от основата до средата
        отместване = -назад + напред
        centre = (мивка.centre_mm[0] + навътре[0] * отместване,
                  мивка.centre_mm[1] + навътре[1] * отместване)
        горе = мивка.elevation_mm + основа.height_mm * мивка.scale_z
        return self.commit(item, centre, мивка.rotation_deg, elevation=горе)

    def _редица_модули(self, модули: list[Item]) -> list[Placement]:
        """Редица модули по една стена — непрекъсната, от ъгъла или от
        първото място, където започва. Пробват се няколко начала по
        стената и печката на всяко място в редицата: при равна дължина
        печели подредбата, при която мивката е под прозореца, а котлоните —
        не (`_кухненска_оценка`); над котлоните трябва да има стена за
        абсорбатора."""
        най = self._най_редица(модули)
        # котлоните — печката, или шкафът за фурна с плота над нея
        печки = [i for i, item in enumerate(модули) if item.category == "stove"
                 or (item.category == "kitchen_run" and self._роля(item) == "фурна")]
        варианти = []
        # другите места на печката — само ако в обичайния ред е под прозорец
        if печки and най is not None and най[2][1] < 0:
            без = модули[:печки[0]] + модули[печки[0] + 1:]
            краят = len(без) - (1 if без and без[-1].category == "fridge" else 0)
            for място in range(краят + 1):
                вариант = без[:място] + [модули[печки[0]]] + без[място:]
                if вариант != модули:
                    варианти.append(вариант)
        for вариант in варианти:
            тук = self._най_редица(вариант)
            # равностойните — по реда на вариантите: първият е подредбата по роли
            if тук is not None and (най is None or тук[2] > най[2]):
                най = тук
        if най is None:
            return []
        segment, редица, _ = най
        return [self.commit(item, centre, segment.rotation_deg) for item, centre in редица]

    def _най_редица(self, модули: list[Item]) -> tuple | None:
        """Най-добрата редица за точно този ред на модулите, без да я поставя."""
        най: tuple | None = None
        for segment in self.segments:
            for от_края in (False, True):
                начала = [WALL_GAP_MM + 100.0 * k for k in range(int(max(0.0, segment.length) // 100.0) + 1)]
                for старт in начала:
                    редица: list = []
                    d = старт
                    while len(редица) < len(модули):
                        item = модули[len(редица)]
                        if d + item.width_mm > segment.length - WALL_GAP_MM:
                            break
                        среда = d + item.width_mm / 2
                        отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
                        centre = segment.at(segment.length - среда if от_края else среда, отстъп)
                        footprint = _footprint(item, centre, segment.rotation_deg)
                        if not self._на_пода(item, footprint):
                            break          # само непрекъснато
                        редица.append((item, centre))
                        d += item.width_mm
                    if len(редица) >= 2:
                        # по-дълга редица; после — по-добре подредена; после — по-близо до ъгъла.
                        # Котлони под прозореца (оценка < 0) струват един модул: над тях
                        # няма къде да висят абсорбаторът и горните шкафове.
                        подредба = self._кухненска_оценка(segment, редица)
                        оценка = (len(редица) - (подредба < 0), подредба, -старт)
                        if най is None or оценка > най[2]:
                            най = (segment, редица, оценка)
                    if len(редица) == len(модули) and старт > WALL_GAP_MM + 2000.0:
                        break
        return най

    def _кухненска_оценка(self, segment: WallSegment, редица: list) -> int:
        """При равна дължина — подредбата като в истинска кухня: мивката под
        прозореца, котлоните не (над тях е абсорбаторът, а пред прозореца
        мазнината и пламъкът са лоша идея)."""
        оценка = 0
        for item, centre in редица:
            # до самата стена: модулът стои на няколко см от нея, прозорецът е в нея
            над = self._на_отвор(_footprint(item, centre, segment.rotation_deg).buffer(120.0), 950.0, 2100.0, само="window")
            роля = self._роля(item) if item.category == "kitchen_run" else item.category
            if роля in ("stove", "фурна") and над:
                оценка -= 2
            elif роля == "мивка" and над:
                оценка += 1
        return оценка

    ГОРНИ_ДОЛУ_MM = 1420.0   # 60 см над плота — стандартът за горни шкафове

    def uppers_over(self, кандидати: list[Item], category: str) -> list[Placement]:
        """Горни шкафове над долните — без над прозореца и под тавана.

        Над всеки долен модул се пробва най-широкият горен, който се
        побира; над прозорец не се слага нищо, защото ще го затвори. Долу
        на горните отива LED лентата за плота.
        """
        долни = [p for p in self.placements
                 if self.catalogue.get(p.item_id).category == category]
        поставени = []
        for долен in долни:
            # стената зад модула, не страничната в ъгъла: тази, към която
            # гледа гърбът му
            зад = [s for s in self.segments
                   if abs((s.rotation_deg - долен.rotation_deg + 180) % 360 - 180) < 1.0]
            стена = min(зад, key=lambda s: LineString([s.start, s.end]).distance(
                долен.footprint), default=None)
            if стена is None:
                continue
            по_стената = стена.project(долен.centre_mm)
            широк = self.catalogue.get(долен.item_id).width_mm
            # по-тесният горен застава до предишния, не в средата с процеп
            към = 0.0
            if поставени:
                към = math.copysign(1.0, стена.project(поставени[-1].centre_mm) - по_стената)
            готово = False
            for item in sorted(кандидати, key=lambda i: -i.width_mm):
                if готово or item.width_mm > широк + 1:
                    continue
                отстъп = item.depth_mm / 2 + 10.0 + стена.extra
                излишък = (широк - item.width_mm) / 2
                for изместване in dict.fromkeys((към * излишък, 0.0, -към * излишък)):
                    centre = стена.at(по_стената + изместване, отстъп)
                    footprint = _footprint(item, centre, стена.rotation_deg)
                    if self._на_стената(item, footprint, self.ГОРНИ_ДОЛУ_MM):
                        поставени.append(self.commit(item, centre, стена.rotation_deg,
                                                     elevation=self.ГОРНИ_ДОЛУ_MM))
                        готово = True
                        break
        return поставени

    # --- правила: отворената дневна -----------------------------------------

    @property
    def открита(self) -> bool:
        return self.room.polygon.area / 1e6 >= ОТВОРЕНА_ДНЕВНА_M2

    def _дълбочина(self, точка, посока) -> float:
        """Колко има от точката до срещуположната стена по дадена посока."""
        край = (точка[0] + посока[0] * 30000.0, точка[1] + посока[1] * 30000.0)
        пресечено = LineString([точка, край]).intersection(self.room.polygon)
        return пресечено.length if not пресечено.is_empty else 0.0

    def _свободни_участъци(self, segment: WallSegment, долу: float = 0.0, горе: float = 2000.0):
        """Парчетата от стената без врати и прозорци — [(от, до)] в мм."""
        заети = []
        for о in self.openings:
            if о.долу >= горе or о.горе <= долу:
                continue
            проекция = segment.project(о.център)
            if abs(LineString([segment.start, segment.end]).distance(Point(о.център))) > 400.0:
                continue
            половин = о.широчина / 2 + (DOOR_CLEARANCE_MM / 2 if о.вид != "window" else 150.0)
            заети.append((проекция - половин, проекция + половин))
        парчета, начало = [], 0.0
        for от, до in sorted(заети):
            if от > начало:
                парчета.append((начало, min(от, segment.length)))
            начало = max(начало, до)
        if начало < segment.length:
            парчета.append((начало, segment.length))
        return [(a, b) for a, b in парчета if b - a > 0]

    def media_wall(self, item: Item) -> Placement | None:
        """Телевизорът на стената, която оставя място и за трапезария.

        Проектантът не слага телевизора на най-дългата стена, а там, където
        диванът с лице към него оставя другата половина на стаята свободна:
        пробва всяка стена без прозорци и избира онази, зад дивана на която
        остава най-много място."""
        if not self.открита:
            return None
        най_добро = None
        for segment in self.segments:
            for от, до in self._свободни_участъци(segment):
                if до - от < item.width_mm + 1200.0:
                    continue
                d = (от + до) / 2
                отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
                centre = segment.at(d, отстъп)
                footprint = _footprint(item, centre, segment.rotation_deg)
                if not self._на_пода(item, footprint, True, centre, segment.rotation_deg):
                    continue
                дълбоко = self._дълбочина(segment.at(d, 1.0), segment.inward)
                # ламелите в дневната са медийната стена — телевизорът е пред тях
                оценка = (bool(segment.extra), дълбоко, до - от)
                if най_добро is None or оценка > най_добро[0]:
                    най_добро = (оценка, centre, segment.rotation_deg)
        if най_добро is None:
            return None
        return self.commit(item, най_добро[1], най_добро[2])

    def facing(self, item: Item, category: str) -> Placement | None:
        """Диванът с лице към телевизора, на удобно разстояние, в стаята.

        Няма ли телевизор на медийна стена, диванът отива до стена, както
        досега."""
        anchor = self.by_category.get(category)
        if anchor is None:
            return self.against_wall(item)
        база = self.catalogue.get(anchor.item_id)
        ъгъл = math.radians(anchor.rotation_deg)
        напред = (-math.sin(ъгъл), math.cos(ъгъл))
        for разстояние in ГЛЕДАНЕ_MM:
            отдалеч = база.depth_mm / 2 + разстояние + item.depth_mm / 2
            centre = (anchor.centre_mm[0] + напред[0] * отдалеч,
                      anchor.centre_mm[1] + напред[1] * отдалеч)
            rotation = anchor.rotation_deg + 180.0
            footprint = _footprint(item, centre, rotation)
            if self._на_пода(item, footprint, False, centre, rotation):
                return self.commit(item, centre, rotation)
        return self.against_wall(item)

    def opposite_unless_placed(self, item: Item, category: str) -> Placement | None:
        """Телевизорът срещу дивана — ако вече не е на медийната стена."""
        if item.category in self.by_category:
            return self.by_category[item.category]
        return self.opposite(item, category)

    def dining_zone(self, item: Item) -> Placement | None:
        """Трапезната маса в свободната половина на отворената дневна.

        Масата и мястото за столовете от двете ѝ дълги страни трябва да са
        изцяло свободни. От годните места се взима най-далечното от дивана —
        двете зони не се застъпват, а между тях се минава."""
        if not self.открита:
            return None
        диван = self.by_category.get("sofa")
        ниско_x, ниско_y, високо_x, високо_y = self.room.polygon.bounds
        най_добро = None
        for rotation in (0.0, 90.0):
            for x in range(int(ниско_x), int(високо_x), 100):
                for y in range(int(ниско_y), int(високо_y), 100):
                    centre = (x + 50.0, y + 50.0)
                    footprint = _footprint(item, centre, rotation)
                    # столовете са по дългите страни — мястото им е встрани
                    # от тях, а дългата страна може да е и дълбочината
                    w, d = item.width_mm / 2, item.depth_mm / 2
                    if item.width_mm >= item.depth_mm:
                        зона = box(-w - 100, -d - МЯСТО_ЗА_СТОЛ_MM, w + 100, d + МЯСТО_ЗА_СТОЛ_MM)
                    else:
                        зона = box(-w - МЯСТО_ЗА_СТОЛ_MM, -d - 100, w + МЯСТО_ЗА_СТОЛ_MM, d + 100)
                    зона = translate(rotate(зона, rotation, origin=(0, 0)), *centre)
                    if not self.fits(зона) or not self._на_пода(item, footprint) \
                            or not self._проходимо(зона):
                        continue
                    # нито в мебел на пода, нито в завеса пред прозореца
                    if any(зона.intersects(p.footprint) for p in self.placements
                           if (p.elevation_mm == 0.0
                               and self.catalogue.get(p.item_id).category not in FLAT)
                           or self.catalogue.get(p.item_id).category == "curtain"):
                        continue
                    далеч = диван.footprint.distance(зона) if диван else 0.0
                    if най_добро is None or далеч > най_добро[0]:
                        най_добро = (далеч, centre, rotation)
        if най_добро is None:
            return None
        return self.commit(item, най_добро[1], най_добро[2])

    def bed_wall(self, item: Item) -> Placement | None:
        """Леглото с таблата до стена — там, където има място за шкафче
        от двете страни и то не пречи на вратата.

        Най-дългата стена често е точно тази с вратата: леглото заставаше
        до нея и второто нощно шкафче нямаше къде да се сложи. Затова
        първо се пробват плътните стени — без врата в тях; таблата на
        леглото е там, откъдето се вижда вратата, не до нея."""
        шкафче = 520.0

        def с_врата(segment) -> bool:
            линия = LineString([segment.start, segment.end])
            return any(о.вид != "window" and линия.distance(Point(о.център)) < о.лице + 50.0
                       for о in self.openings)

        # облицованата стена е проектирана за таблата (`проектен_участък`):
        # леглото застава по средата на ламелите
        for segment in sorted(self.segments, key=lambda s: (not s.extra, с_врата(s), -s.length)):
            if segment.length < item.width_mm + 2 * шкафче + 2 * WALL_GAP_MM:
                continue
            отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
            около = segment.project(self.cladding.centroid.coords[0]) if segment.extra else None
            for d in self._по_стената(segment, item.width_mm + 2 * шкафче, около):
                centre = segment.at(d, отстъп)
                rotation = segment.rotation_deg
                footprint = _footprint(item, centre, rotation)
                if not self._на_пода(item, footprint, True, centre, rotation):
                    continue
                страни = [segment.at(d + знак * (item.width_mm / 2 + шкафче / 2 + 60.0),
                                     шкафче / 2 + WALL_GAP_MM + segment.extra) for знак in (-1, 1)]
                if all(self.fits(box(x - шкафче / 2, y - шкафче / 2, x + шкафче / 2, y + шкафче / 2))
                       and not self._на_отвор(box(x - шкафче / 2, y - шкафче / 2, x + шкафче / 2,
                                                  y + шкафче / 2), 0.0, 600.0)
                       for x, y in страни):
                    return self.commit(item, centre, rotation)
        return self.against_wall(item)

    def in_front_of(self, item: Item, category: str, distance: float = 450.0) -> Placement | None:
        """Разстоянието е между ръбовете на двете мебели, не между центровете —
        иначе холната маса влиза в дивана."""
        anchor = self.by_category.get(category)
        if anchor is None:
            return None
        anchor_item = self.catalogue.get(anchor.item_id)
        edge_to_edge = (anchor_item.depth_mm + item.depth_mm) / 2
        angle = math.radians(anchor.rotation_deg + 90)
        for gap in (edge_to_edge + distance, edge_to_edge + distance * 0.55,
                    edge_to_edge + distance * 1.6):
            centre = (
                anchor.centre_mm[0] + math.cos(angle) * gap,
                anchor.centre_mm[1] + math.sin(angle) * gap,
            )
            footprint = _footprint(item, centre, anchor.rotation_deg)
            if self.fits(footprint) and self._проходимо(footprint):
                return self.commit(item, centre, anchor.rotation_deg)
        return None

    def opposite(self, item: Item, category: str) -> Placement | None:
        """Срещу нещо друго — телевизорът срещу дивана.

        Стената, която гледа най-право към дивана, и там мястото най-близо
        до срещуположната точка. Ако точно срещу дивана е прозорец,
        телевизорът се плъзга встрани, а не застава пред него.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return self.against_wall(item)
        angle = math.radians(anchor.rotation_deg + 90)
        target = (math.cos(angle), math.sin(angle))
        ranked = sorted(self.segments,
                        key=lambda s: s.inward[0] * target[0] + s.inward[1] * target[1])
        пази = item.category in ДАЛЕЧ_ОТ_ПРОЗОРЕЦ
        for segment in ranked:
            if segment.inward[0] * target[0] + segment.inward[1] * target[1] > -0.3:
                continue        # тази стена не е срещу дивана
            отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
            срещу = segment.project(anchor.centre_mm)
            for d in self._по_стената(segment, item.width_mm, срещу):
                centre = segment.at(d, отстъп)
                footprint = _footprint(item, centre, segment.rotation_deg)
                if self._на_пода(item, footprint, пази):
                    return self.commit(item, centre, segment.rotation_deg)
        return self.against_wall(item)

    def beside(self, item: Item, category: str, sides: int = 2) -> list[Placement]:
        anchor = self.by_category.get(category)
        if anchor is None:
            return []
        angle = math.radians(anchor.rotation_deg)
        base = self.catalogue.get(anchor.item_id)
        # Гърбът на предмета е на линията на гърба на опората: шкафчето е
        # до таблата, масичката — до облегалката. Досега стояха до
        # средата — на метър от стената при легло от два метра.
        назад = (math.sin(angle), -math.cos(angle))
        изравни = base.depth_mm / 2 - item.depth_mm / 2
        placed = []
        for sign in (-1, 1):
            # една страна: първата, която става — досега се пробваше само лявата
            if len(placed) >= sides:
                break
            for gap in (base.width_mm / 2 + item.width_mm / 2 + 80.0,
                        base.width_mm / 2 + item.width_mm / 2 + 300.0, 900.0 + item.width_mm / 2):
                centre = (
                    anchor.centre_mm[0] + math.cos(angle) * gap * sign + назад[0] * изравни,
                    anchor.centre_mm[1] + math.sin(angle) * gap * sign + назад[1] * изравни,
                )
                footprint = _footprint(item, centre, anchor.rotation_deg)
                if self._на_пода(item, footprint):
                    placed.append(self.commit(item, centre, anchor.rotation_deg))
                    break
        return placed

    def corner(self, item: Item) -> Placement | None:
        """Притиска предмета в края на стена — подравнен по нея.

        Първият вариант беше да се завърти към центъра на стаята, но
        завъртян правоъгълник изисква отстояние по половин диагонал в
        двете посоки и ъгълът излиза извън стената. Подравняването по
        стената е и това, което човек прави в действителност.
        """
        for segment in self.segments:
            if segment.length < item.width_mm + 2 * WALL_GAP_MM:
                continue
            отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
            край = WALL_GAP_MM + item.width_mm / 2 + 40.0
            for d in (край, segment.length - край):
                centre = segment.at(d, отстъп)
                footprint = _footprint(item, centre, segment.rotation_deg)
                if self._на_пода(item, footprint):
                    return self.commit(item, centre, segment.rotation_deg)
        # В малко антре всички ъгли са врати. Закачалката пак има място —
        # просто не в ъгъла, а по стената.
        return self.against_wall(item)

    def angled_to(self, item: Item, category: str) -> Placement | None:
        """Кресло, обърнато към седящата група, а не свито в ъгъла.

        Фотьойлът е част от групата: стои отстрани на дивана, изтеглен
        напред и обърнат към него на 45° — така гледа и към дивана, и към
        средата на стаята.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return self.corner(item)
        база = self.catalogue.get(anchor.item_id)
        ъгъл = math.radians(anchor.rotation_deg)
        към_стената = self._към_стената(anchor)
        встрани = база.width_mm / 2 + item.width_mm / 2 + 250.0
        for знак in (1, -1):
            for напред in (база.depth_mm * 0.9, база.depth_mm * 0.5):
                centre = (anchor.centre_mm[0] + math.cos(ъгъл) * встрани * знак
                          - към_стената[0] * напред,
                          anchor.centre_mm[1] + math.sin(ъгъл) * встрани * знак
                          - към_стената[1] * напред)
                въртене = anchor.rotation_deg - 45 * знак
                if self._на_пода(item, _footprint(item, centre, въртене)):
                    return self.commit(item, centre, въртене)
        return self.corner(item)

    def by_table(self, item: Item, category: str) -> Placement | None:
        """Кресло при масичката: от външната ѝ страна (противоположна на масата за кафе), малко напред —
        към телевизора, — и обърнато на 45° към масата, не право.

        «Напред» е посоката от дивана към масата за кафе (към телевизора). Разстоянието до масичката
        се пробва от по-близко към по-далечно; ако нищо не става, креслото е при дивана (`angled_to`)."""
        опора = self.by_category.get(category)
        кафе = self.by_category.get("coffee_table")
        диван = self.by_category.get("sofa")
        if опора is None or кафе is None:
            return self.angled_to(item, "sofa")

        def единичен(v):
            дължина = math.hypot(*v) or 1.0
            return (v[0] / дължина, v[1] / дължина)

        база = self.catalogue.get(опора.item_id)
        навън = единичен((опора.centre_mm[0] - кафе.centre_mm[0], опора.centre_mm[1] - кафе.centre_mm[1]))
        напред = единичен((кафе.centre_mm[0] - диван.centre_mm[0], кафе.centre_mm[1] - диван.centre_mm[1])) \
            if диван is not None else (0.0, 0.0)
        радиус = max(item.width_mm, item.depth_mm) / 2
        радиус_на_масичката = max(база.width_mm, база.depth_mm) / 2
        for изтеглено in (350.0, 250.0, 150.0, 0.0):
            for разстояние in (60.0, 160.0, 280.0):
                centre = (опора.centre_mm[0] + навън[0] * (радиус_на_масичката + радиус + разстояние) + напред[0] * изтеглено,
                          опора.centre_mm[1] + навън[1] * (радиус_на_масичката + радиус + разстояние) + напред[1] * изтеглено)
                # лицето — към масата за кафе, после още 45° към телевизора (по-близо до `напред`)
                към = единичен((кафе.centre_mm[0] - centre[0], кафе.centre_mm[1] - centre[1]))
                най = None
                for знак in (1, -1):
                    a = math.radians(45 * знак)
                    лице = (към[0] * math.cos(a) - към[1] * math.sin(a), към[0] * math.sin(a) + към[1] * math.cos(a))
                    оценка = лице[0] * напред[0] + лице[1] * напред[1]
                    if най is None or оценка > най[0]:
                        най = (оценка, лице)
                лице = най[1]
                въртене = math.degrees(math.atan2(-лице[0], лице[1]))
                if self._на_пода(item, _footprint(item, centre, въртене)):
                    return self.commit(item, centre, въртене)
        return self.angled_to(item, "sofa")

    def centre(self, item: Item) -> Placement | None:
        """По средата на свободното: масата в кухнята — извън работната пътека
        пред плота и уредите, с място за столовете наоколо."""
        свободно = self.room.polygon
        for зона, _ in self.простори:
            свободно = свободно.difference(зона)
        цел = свободно.representative_point() if not свободно.is_empty else self.room.polygon.centroid
        minx, miny, maxx, maxy = self.room.polygon.bounds
        точки = [(minx + i * 100.0, miny + j * 100.0)
                 for i in range(int((maxx - minx) / 100) + 1) for j in range(int((maxy - miny) / 100) + 1)]
        точки.sort(key=lambda т: math.dist(т, (цел.x, цел.y)))
        for т in точки[:400]:
            for ъгъл in (0.0, 90.0):
                footprint = _footprint(item, т, ъгъл)
                # масата с 60 см за столовете около нея
                с_места = footprint.buffer(МЯСТО_ЗА_СТОЛ_MM, join_style="mitre")
                if self._на_пода(item, footprint, False, т, ъгъл) and self._извън_простора(с_места) \
                        and self.room.polygon.contains(с_места):
                    return self.commit(item, т, ъгъл)
        return None

    def around(self, item: Item, category: str, count: int = 4) -> list[Placement]:
        anchor = self.by_category.get(category)
        if anchor is None:
            return []
        anchor_item = self.catalogue.get(anchor.item_id)
        # Дълга маса: по два стола от двете дълги страни, с ръка разстояние
        # между тях — както се сяда на истинска маса за четирима.
        if max(anchor_item.width_mm, anchor_item.depth_mm) >= 1.9 * item.width_mm:
            return self._по_дългите_страни(item, anchor, anchor_item, count)
        placed = []
        for index in range(count):
            ъгъл = math.radians(anchor.rotation_deg + 90 * index)
            половин = (anchor_item.depth_mm if index % 2 == 0 else anchor_item.width_mm) / 2
            radius = половин + item.depth_mm / 2 + 20.0
            centre = (anchor.centre_mm[0] + math.cos(ъгъл + math.pi / 2) * radius,
                      anchor.centre_mm[1] + math.sin(ъгъл + math.pi / 2) * radius)
            rotation = math.degrees(ъгъл) + 180
            footprint = _footprint(item, centre, rotation)
            if self.fits(footprint) and not self._сблъсък(item, footprint, 0.0, item.height_mm) \
                    and self._проходимо(footprint) and self._извън_простора(footprint):
                placed.append(self.commit(item, centre, rotation))
        return placed

    def _извън_простора(self, footprint: Polygon) -> bool:
        """Не стои в работната пътека пред кухнята, пред гардероба, леглото."""
        return all(footprint.intersection(зона).area <= ПРОСТОР_ТЪРПИМОСТ_MM2
                   for зона, чия in self.простори if чия not in ("dining_table",))

    def _по_дългите_страни(self, item: Item, anchor: Placement, база: Item,
                           count: int) -> list[Placement]:
        ъгъл = math.radians(anchor.rotation_deg)
        ширина_ос = (math.cos(ъгъл), math.sin(ъгъл))
        дълбочина_ос = (-math.sin(ъгъл), math.cos(ъгъл))
        # дългата страна е по ширината или по дълбочината на масата
        if база.width_mm >= база.depth_mm:
            дълга, къса, по_дължина, напред, завой = база.width_mm, база.depth_mm, ширина_ос, дълбочина_ос, 0.0
        else:
            дълга, къса, по_дължина, напред, завой = база.depth_mm, база.width_mm, дълбочина_ос, ширина_ос, -90.0
        на_страна = max(1, count // 2)
        стъпка = дълга / на_страна
        placed = []
        for знак in (-1, 1):
            отдалеч = къса / 2 + item.depth_mm / 2 + 20.0
            for i in range(на_страна):
                по = -дълга / 2 + стъпка * (i + 0.5)
                centre = (anchor.centre_mm[0] + по_дължина[0] * по + напред[0] * знак * отдалеч,
                          anchor.centre_mm[1] + по_дължина[1] * по + напред[1] * знак * отдалеч)
                # столът гледа към масата
                rotation = anchor.rotation_deg + завой + (180.0 if знак > 0 else 0.0)
                footprint = _footprint(item, centre, rotation)
                if self.fits(footprint) and not self._сблъсък(item, footprint, 0.0, item.height_mm) \
                        and self._проходимо(footprint) and self._извън_простора(footprint):
                    placed.append(self.commit(item, centre, rotation))
        return placed

    # --- правила: върху, над, под -------------------------------------------

    def on_top_of(self, item: Item, category: str) -> Placement | None:
        """Слага предмета върху друг — телевизора върху шкафа, купата на масата.

        Няколко неща на една плоскост се разминават по дължината ѝ. Дотук
        подносът и купата заставаха в една и съща точка — едното в другото.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return None
        base = self.catalogue.get(anchor.item_id)
        ключ = id(anchor)
        # по дългата страна: холната маса TRAPPEDAL е 50 широка и 100
        # дълбока, и купата не се побираше „встрани" по петдесетте
        по_дълбочина = base.depth_mm > base.width_mm
        ъгъл = math.radians(anchor.rotation_deg + (90 if по_дълбочина else 0))
        дълго = max(base.width_mm, base.depth_mm)
        for опит, дял in enumerate((0.0, -0.28, 0.28, -0.14, 0.14)):
            if опит < self._отгоре.get(ключ, 0):
                continue
            centre = (anchor.centre_mm[0] + math.cos(ъгъл) * дълго * дял,
                      anchor.centre_mm[1] + math.sin(ъгъл) * дълго * дял)
            footprint = _footprint(item, centre, anchor.rotation_deg)
            if not anchor.footprint.buffer(10).contains(footprint):
                continue
            долу = anchor.elevation_mm + base.height_mm * anchor.scale_z
            if self._сблъсък(item, footprint, долу, долу + item.height_mm):
                continue
            self._отгоре[ключ] = опит + 1
            return self.commit(item, centre, anchor.rotation_deg, elevation=долу)
        return None

    def above(self, item: Item, category: str, gap_mm: float = 250.0) -> Placement | None:
        """Окачва предмет над друг — огледалото над мивката.

        Мери се от **горния ръб на мивката**, а не от пода: мивката виси на
        85 см, и огледало „на 25 см над нея" дотук влизаше в самата мивка.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return None
        base = self.catalogue.get(anchor.item_id)
        долу = anchor.elevation_mm + base.height_mm * anchor.scale_z + gap_mm
        segment = self._стена_до(anchor)
        if segment is None:
            return None
        # Огледалото над мивката е за ползване, не украса: виси там, където
        # е мивката, и когато стената е облицована.
        отстъп = item.depth_mm / 2 + 10.0 + segment.extra
        # По-широкото от основата (абсорбатор 60 см над печка 50 см в ъгъла)
        # се плъзга по стената, докато се побере — но остава над нея.
        хлабина = max(0.0, (item.width_mm - base.width_mm) / 2) + 50.0
        по_стената = segment.project(anchor.centre_mm)
        for измест in sorted({0.0, *(k * 25.0 * знак for k in range(1, int(хлабина // 25) + 1) for знак in (1, -1))}, key=abs):
            centre = segment.at(по_стената + измест, отстъп)
            footprint = _footprint(item, centre, segment.rotation_deg)
            if self._на_стената(item, footprint, долу, освен=anchor):
                return self.commit(item, centre, segment.rotation_deg, elevation=долу)
        return None

    def under(self, item: Item, category: str, forward_mm: float = 500.0):
        """Килим под цялата седяща група, не „пред дивана".

        Тръгва изпод предните крака на дивана и стига отвъд холната маса.
        Дългата му страна върви по дивана — пътека, сложена напреко,
        прилича на изтривалка.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return self.centre(item)
        към_стената = self._към_стената(anchor)
        база = self.catalogue.get(anchor.item_id)
        по_дивана = [anchor.rotation_deg, anchor.rotation_deg + 90]
        if item.depth_mm > item.width_mm:
            по_дивана.reverse()
        for навън in (forward_mm, forward_mm / 2, 0.0):
            навътре = база.depth_mm / 2 + навън
            centre = (anchor.centre_mm[0] - към_стената[0] * навътре,
                      anchor.centre_mm[1] - към_стената[1] * навътре)
            for въртене in по_дивана:
                отпечатък = _footprint(item, centre, въртене)
                if self.room.polygon.buffer(-1).contains(отпечатък) and (
                        self.cladding is None or not отпечатък.intersects(self.cladding)):
                    return self.commit(item, centre, въртене)
        return None

    def over(self, item: Item, category: str, ceiling_mm: float) -> Placement | None:
        """Окачва на тавана **над** друг предмет, не в центъра на стаята."""
        anchor = self.by_category.get(category)
        if anchor is None:
            # без трапеза няма и лампа за нея — иначе отива в средата на
            # тавана, до полилея на хола
            return None if category == "dining_table" else self.ceiling(item, ceiling_mm)
        # линейната лампа следва дългата страна на масата
        основа = self.catalogue.get(anchor.item_id)
        дълга = основа.depth_mm > основа.width_mm
        завъртане = anchor.rotation_deg + (90.0 if дълга else 0.0)
        # над трапезата — ниско (75 см над масата), над холната маса и
        # леглото — над главата: кабелът се скъсява, частта над тавана не се вижда
        долу = ceiling_mm - item.height_mm
        if category != "dining_table":
            долу = max(долу, min(ВИСЯЩА_НАД_ГЛАВАТА_MM, ceiling_mm - item.height_mm * 0.35))
        линейна = item.width_mm > 1.5 * item.depth_mm
        дължина = max(основа.width_mm, основа.depth_mm)
        if category == "dining_table" and not линейна and item.width_mm <= 450.0 and дължина >= 1100.0:
            # малките висящи — по две над дългата маса, по оста ѝ
            ъгъл = math.radians(завъртане)
            стъпка = min(дължина * 0.3, 450.0)
            места = [(anchor.centre_mm[0] + math.cos(ъгъл) * знак * стъпка,
                      anchor.centre_mm[1] + math.sin(ъгъл) * знак * стъпка) for знак in (-1, 1)]
            завъртания = [0.0, 0.0]
        else:
            места, завъртания = [anchor.centre_mm], [завъртане if линейна else 0.0]
        # две лампи над две близки маси не се преплитат: тогава — следващата
        for c, r in zip(места, завъртания):
            следа = _footprint(item, c, r)
            for p in self.placements:
                друг = self.catalogue.get(p.item_id)
                if друг.category == "ceiling_lamp" and следа.buffer(100.0).intersects(p.footprint) \
                        and p.elevation_mm < долу + item.height_mm and долу < p.elevation_mm + друг.height_mm:
                    return None
        поставени = [self.commit(item, c, r, elevation=долу) for c, r in zip(места, завъртания)]
        return поставени if len(поставени) > 1 else поставени[0]

    def built_in(self, item: Item, kind: str) -> Placement | None:
        """Фурната — в нишата на шкафа за фурна, лицето ѝ с лицата на
        вратите; котлоните — в изреза на плота над нея, стъклото на плота."""
        шкаф = next((p for p in self.placements
                     if self.catalogue.get(p.item_id).category == "kitchen_run"
                     and self._роля(self.catalogue.get(p.item_id)) == "фурна"), None)
        if шкаф is None:
            return None
        основа = self.catalogue.get(шкаф.item_id)
        ъгъл = math.radians(шкаф.rotation_deg)
        напред = (-math.sin(ъгъл), math.cos(ъгъл))
        горе = шкаф.elevation_mm + основа.height_mm * шкаф.scale_z
        if kind == "фурна":
            изм = основа.depth_mm / 2 - item.depth_mm / 2 - 15.0
            долу = горе - 38.0 - 4.0 - item.height_mm
        else:
            изм = 10.0
            долу = горе - item.height_mm + 4.0          # стъклото е 4 мм над плота
        centre = (шкаф.centre_mm[0] + напред[0] * изм, шкаф.centre_mm[1] + напред[1] * изм)
        return self.commit(item, centre, шкаф.rotation_deg, elevation=долу)

    def track_wall(self, item: Item, ceiling_mm: float) -> Placement | None:
        """Релсата — успоредно на стената, която заслужава светлина: на
        облицованата с ламели, иначе на тази с картина. На 70 см от нея —
        спотовете под 40° осветяват стената от пода до тавана."""
        сегмент, около = None, None
        if self.cladding is not None:
            сегмент = next((s for s in self.segments if s.extra), None)
            if сегмент is not None:
                около = сегмент.project(self.cladding.centroid.coords[0])
        if сегмент is None:
            картина = next((p for p in self.placements
                            if self.catalogue.get(p.item_id).category == "wall_art"), None)
            сегмент = self._стена_до(картина) if картина else None
            if сегмент is not None:
                около = сегмент.project(картина.centre_mm)
        if сегмент is None or сегмент.length < item.width_mm + 300.0:
            return None
        d = min(max(около, item.width_mm / 2 + 150.0), сегмент.length - item.width_mm / 2 - 150.0)
        centre = сегмент.at(d, РЕЛСА_ОТ_СТЕНАТА_MM + сегмент.extra)
        долу = ceiling_mm - item.height_mm
        следа = _footprint(item, centre, сегмент.rotation_deg)
        # не през полилей и не през висяща лампа
        for p in self.placements:
            if self.catalogue.get(p.item_id).category == "ceiling_lamp" and следа.buffer(150.0).intersects(p.footprint):
                return None
        if not self.room.polygon.buffer(-50.0).contains(следа):
            return None
        return self.commit(item, centre, сегмент.rotation_deg, elevation=долу)

    def on_track(self, item: Item, брой: int) -> list[Placement]:
        """Спотовете — по релсата, на равни разстояния, обърнати към стената."""
        релса = self.by_category.get("track")
        if релса is None:
            return []
        основа = self.catalogue.get(релса.item_id)
        ъгъл = math.radians(релса.rotation_deg)
        по_релсата = (math.cos(ъгъл), math.sin(ъгъл))
        out = []
        for к in range(брой):
            t = ((к + 0.5) / брой - 0.5) * основа.width_mm * 0.9
            centre = (релса.centre_mm[0] + по_релсата[0] * t, релса.centre_mm[1] + по_релсата[1] * t)
            # лицето на релсата гледа в стаята; спотът — обратно, към стената
            out.append(self.commit(item, centre, релса.rotation_deg + 180.0,
                                   elevation=релса.elevation_mm - item.height_mm))
        return out

    def ceiling_grid(self, item: Item, ceiling_mm: float) -> list[Placement]:
        """Луни в тавана — колкото трябват, за да стигне стаята нормата.

        Тръгва от правилото на осветителните ръководства: разстояние около
        0,6 от височината на тавана, първата на половин разстояние от
        стената. Така сноповете се застъпват и по пода няма тъмни петна.

        После смята осветеността заедно с вече окачените лампи. Решетките
        се пробват по брой на луните, от най-малкия нагоре, и се взима
        първата, която стига нормата за вида помещение **и** е равномерна
        (U₀ от нормата) — така прави и проектантът. Сгъстяването на твърди
        стъпки прескачаше: в банята от две луни направо на шест.

        Равномерността се смята, а не се налага с разстояние: правилото
        „до 0,75 от тавана" слагаше четири луни в спалня, където полилеят и
        аплиците вече светят и две стигат — стаята излизаше 201 lx при норма
        до 150. По-гъсто от 0,3 от тавана не се слага: там е витрина, не дом.

        Не се слагат точно над полилей или над вече окачена луна (над душа) —
        там светлината вече има.
        """
        from core.lighting import (Източник, данни, източници, поток_на,
                                   средна_и_равномерност)

        настройки = данни()
        норма = настройки["norms"].get(room_kind(self.room.name))
        # Целта е долната граница на нормата: най-малко тела, които я
        # стигат. Повече светлина от нужното е ток и отблясъци.
        цел = норма["min"] if норма else 0.0
        поток, _, _ = поток_на(item, настройки)
        налични = източници(self.catalogue, self.placements, настройки).get(
            self.room.room_id, [])

        ниско_x, ниско_y, високо_x, високо_y = self.room.polygon.bounds
        вътре = self.room.polygon.buffer(-300.0)
        полилеи = [p for p in self.placements
                   if self.catalogue.get(p.item_id).category in ("ceiling_lamp", "downlight")]
        # релсата със спотовете: луна до нея се застъпва с нея (видя се, щом новите
        # мебели в хола преместиха релсата над решетката)
        релси = [p for p in self.placements if self.catalogue.get(p.item_id).category in ("track", "track_spot")]

        широко, дълбоко = високо_x - ниско_x, високо_y - ниско_y

        def решетка(по_x: int, по_y: int) -> list[tuple[float, float]]:
            точки = []
            for i in range(по_x):
                for j in range(по_y):
                    x = ниско_x + (високо_x - ниско_x) * (i + 0.5) / по_x
                    y = ниско_y + (високо_y - ниско_y) * (j + 0.5) / по_y
                    if not вътре.contains(Point(x, y)):
                        continue
                    if any(math.dist((x, y), p.centre_mm) < 700.0 for p in полилеи):
                        continue
                    if any(p.footprint.buffer(250.0).contains(Point(x, y)) for p in релси):
                        continue
                    точки.append((x, y))
            return точки

        def бива(брой: int, размер: float) -> bool:
            return брой == 1 or размер / брой >= 0.3 * ceiling_mm

        # по брой, после по най-квадратната клетка
        решетки = sorted(
            ((nx, ny) for nx in range(1, 12) for ny in range(1, 12)
             if бива(nx, широко) and бива(ny, дълбоко)),
            key=lambda n: (n[0] * n[1],
                           abs(math.log((широко / n[0]) / (дълбоко / n[1])))))
        if not решетки:
            решетки = [(max(1, round(широко / (0.6 * ceiling_mm))),
                        max(1, round(дълбоко / (0.6 * ceiling_mm))))]
        равномерност = норма.get("u0", 0.4) if норма else 0.0
        # стига ли стаята и без луни — полилеят и аплиците може да са
        # достатъчни; тогава в тавана не се пробива нищо
        if цел and налични:
            средна, u0 = средна_и_равномерност(self.room, налични, ceiling_mm)
            if средна >= цел and u0 >= равномерност:
                return []
        точки = []
        for по_x, по_y in решетки:
            точки = решетка(по_x, по_y)
            if not точки:
                continue
            if not цел or not поток:
                break
            пробни = налични + [Източник(x, y, ceiling_mm, поток, "надолу")
                                for x, y in точки]
            средна, u0 = средна_и_равномерност(self.room, пробни, ceiling_mm)
            if средна >= цел and u0 >= равномерност:
                break
        return [self.commit(item, (x, y), 0, elevation=ceiling_mm - item.height_mm)
                for x, y in точки]

    def ceiling(self, item: Item, height_mm: float) -> Placement:
        point = self.room.polygon.representative_point()
        return self.commit(item, (point.x, point.y), 0,
                           elevation=height_mm - item.height_mm)

    # --- правила: по стената ------------------------------------------------

    def _редица(self, item: Item, segment: WallSegment, около: float,
                височина: float, брой: int, разстояние: float = 80.0):
        """Мястото на редица еднакви окачени неща по една стена, или None."""
        отстъп = item.depth_mm / 2 + 10.0 + segment.extra
        долу = височина - item.height_mm / 2
        стъпка = item.width_mm + разстояние
        широчина = брой * item.width_mm + (брой - 1) * разстояние
        for среда in self._по_стената(segment, широчина, около, стъпка=60.0):
            места = []
            for номер in range(брой):
                d = среда + (номер - (брой - 1) / 2) * стъпка
                centre = segment.at(d, отстъп)
                footprint = _footprint(item, centre, segment.rotation_deg)
                if not self._на_стената(item, footprint, долу):
                    break
                места.append(centre)
            if len(места) == брой:
                return места, долу
        return None

    def on_wall(self, item: Item, height_mm: float = 1500.0) -> Placement | None:
        """Окачва на стена, на свободно място — не върху прозорец или врата,
        не в ламелите и не зад мебел, която стига по-високо."""
        for segment in self.segments:
            if segment.extra and item.category in НЕ_НА_АКЦЕНТА:
                continue
            намерено = self._редица(item, segment, segment.length / 2, height_mm, 1)
            if намерено:
                места, долу = намерено
                return self.commit(item, места[0], segment.rotation_deg, elevation=долу)
        return None

    def row_on_wall(self, item: Item, category: str, height_mm: float = 1550.0,
                    count: int = 3) -> list[Placement]:
        """Няколко еднакви неща в редица — триптихът над дивана.

        Редицата отива на стената зад опората, центрирана на нея. Ако тази
        стена е облицована с ламели, картините отиват на най-близката
        гладка стена — ламелите сами са украсата. Ако опората изобщо не
        стои до стена (трапезната маса е в средата), редицата отива на
        най-близката до нея стена. Не се ли побират всички, се сваля броят,
        но не се слагат върху прозорец.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            единична = self.on_wall(item, height_mm)
            return [единична] if единична else []
        до = self._стена_до(anchor)
        кандидати = sorted(self.segments, key=lambda s: LineString(
            [s.start, s.end]).distance(Point(anchor.centre_mm)))
        if до is not None:
            кандидати.remove(до)
            кандидати.insert(0, до)
        функционални = [p.footprint for p in self.placements
                        if self.catalogue.get(p.item_id).category in НАД_НЕГО_НЕ]
        for segment in кандидати:
            if segment.extra and item.category in НЕ_НА_АКЦЕНТА:
                continue
            линия = LineString([segment.start, segment.end])
            if item.category == "wall_art" and any(
                    линия.distance(f) < 100.0 for f in функционални):
                continue       # над кухненския плот идват горни шкафове, не картини
            около = min(max(segment.project(anchor.centre_mm), 0.0), segment.length)
            for брой in range(count, 0, -1):
                намерено = self._редица(item, segment, около, height_mm, брой)
                if намерено:
                    места, долу = намерено
                    return [self.commit(item, c, segment.rotation_deg, elevation=долу)
                            for c in места]
        return []

    def flanking(self, item: Item, category: str, height_mm: float = 1600.0,
                 spread_mm: float = 0.0) -> list[Placement]:
        """Двойка предмети, симетрично отляво и отдясно на друг.

        Аплиците са два или нито един: единият сам изглежда забравен.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return []
        segment = self._стена_до(anchor)
        if segment is None:
            return []
        база = self.catalogue.get(anchor.item_id)
        отстъп = item.depth_mm / 2 + 10.0 + segment.extra
        среда = segment.project(anchor.centre_mm)
        разстояние = spread_mm or (база.width_mm / 2 + 250.0 + item.width_mm / 2)
        долу = height_mm - item.height_mm / 2
        места = []
        for знак in (-1, 1):
            centre = segment.at(среда + знак * разстояние, отстъп)
            footprint = _footprint(item, centre, segment.rotation_deg)
            if not self._на_стената(item, footprint, долу):
                return []
            места.append(centre)
        return [self.commit(item, c, segment.rotation_deg, elevation=долу) for c in места]

    # --- правила: текстил ---------------------------------------------------

    def scatter_on(self, item: Item, category: str, count: int = 3) -> list[Placement]:
        """Възглавници по дивана: облегнати назад, без да влизат една в друга.

        Единият край се оставя свободен за одеялото. Не се ли побират
        всички, отиват колкото се побират — натъпкани, те се сливат в едно.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return []
        база = self.catalogue.get(anchor.item_id)
        ъгъл = math.radians(anchor.rotation_deg)
        към_стената = self._към_стената(anchor)
        назад = max(60.0, база.depth_mm / 2 - 340.0)
        СЕДАЛКА = 450.0
        ПОДЛАКЪТНИК, ЗА_ОДЕЯЛОТО = 180.0, 480.0
        поле = база.width_mm - 2 * ПОДЛАКЪТНИК - ЗА_ОДЕЯЛОТО
        брой = max(1, min(count, int(поле // (item.width_mm * 0.98))))
        стъпка = поле / брой
        placed = []
        for номер in range(брой):
            по_дължина = (-база.width_mm / 2 + ПОДЛАКЪТНИК + стъпка * (номер + 0.5))
            centre = (anchor.centre_mm[0] + math.cos(ъгъл) * по_дължина
                      + към_стената[0] * назад,
                      anchor.centre_mm[1] + math.sin(ъгъл) * по_дължина
                      + към_стената[1] * назад)
            placed.append(self.commit(item, centre, anchor.rotation_deg, elevation=СЕДАЛКА))
        return placed

    def drape_on(self, item: Item, category: str) -> Placement | None:
        """Одеяло, метнато на свободния край на дивана."""
        anchor = self.by_category.get(category)
        if anchor is None:
            return None
        база = self.catalogue.get(anchor.item_id)
        ъгъл = math.radians(anchor.rotation_deg)
        встрани = база.width_mm / 2 - 180.0 - item.width_mm / 2
        centre = (anchor.centre_mm[0] + math.cos(ъгъл) * встрани,
                  anchor.centre_mm[1] + math.sin(ъгъл) * встрани)
        return self.commit(item, centre, anchor.rotation_deg, elevation=470.0)

    def on_window(self, item: Item, ceiling_mm: float,
                  kind: str = "curtain") -> list[Placement]:
        """Закача по един на всеки прозорец в стаята.

        Завесата виси от малко под тавана до пода — освен ако под
        прозореца има мебел. Тогава се **скъсява до перваза**: дълга, тя
        минаваше през шкафа, който стои там. Щората стои в самия отвор и
        не слиза под перваза.

        Завесите са като в проектите: по две крила, дръпнати и събрани от
        двете страни на прозореца, леко влезли в отвора — рамкират го, не
        го затварят (`_дръпнати_завеси`). Само ако встрани няма място,
        крилото виси пред прозореца, както досега.
        """
        placed = []
        for прозорец in [о for о in self.openings if о.вид == "window"]:
            if kind == "curtain":
                крила = self._дръпнати_завеси(item, прозорец, ceiling_mm)
                if крила:
                    placed.extend(крила)
                    continue
            отстояние = прозорец.лице + item.depth_mm / 2 + 40.0
            основа = (прозорец.център[0] + прозорец.навътре[0] * отстояние,
                      прозорец.център[1] + прозорец.навътре[1] * отстояние)
            ъгъл = math.radians(прозорец.въртене)
            if kind == "curtain":
                горе = ceiling_mm - 150.0
                запас = max(0.0, (item.width_mm - прозорец.широчина) / 2 + 100.0)
                отмествания = (0.0, запас, -запас, запас * 2, -запас * 2)
            else:
                горе = прозорец.горе - 20.0
                отмествания = (0.0,)
            for изместване in отмествания:
                centre = (основа[0] + math.cos(ъгъл) * изместване,
                          основа[1] + math.sin(ъгъл) * изместване)
                footprint = _footprint(item, centre, прозорец.въртене)
                if not self.room.polygon.buffer(-1).contains(footprint):
                    continue
                # колко ниско може да слезе, без да влезе в нещо под него
                под = [p for p in self.placements
                       if p.elevation_mm == 0.0
                       and self.catalogue.get(p.item_id).category not in FLAT
                       and footprint.intersection(p.footprint).area > 100.0]
                дъно = max((self.catalogue.get(p.item_id).height_mm * p.scale_z
                            for p in под), default=0.0)
                if kind == "curtain" and not под:
                    # до пода: корнизът се вдига точно колкото е дълга завесата
                    горе = min(ceiling_mm - 150.0, item.height_mm + 10.0)
                    долу = горе - item.height_mm
                elif kind == "curtain":
                    горе = ceiling_mm - 150.0
                    долу = max(дъно + 30.0, прозорец.долу - 60.0)
                else:
                    долу = max(прозорец.долу + 10.0, горе - item.height_mm)
                дължина = горе - долу
                if дължина < (600.0 if kind == "curtain" else 300.0):
                    continue
                if self._сблъсък(item, footprint, долу, горе):
                    continue
                placed.append(self.commit(item, centre, прозорец.въртене, elevation=долу,
                                          scale_z=min(1.0, дължина / item.height_mm)))
                break
        return placed

    def _завеса_до_пода(self, item: Item, footprint: Polygon, прозорец, ceiling_mm: float):
        """(долу, горе) на завесата тук: до пода, или до перваза, ако под нея
        има мебел; None, ако не става."""
        под = [p for p in self.placements
               if p.elevation_mm == 0.0
               and self.catalogue.get(p.item_id).category not in FLAT
               and footprint.intersection(p.footprint).area > 100.0]
        if not под:
            # до пода: корнизът се вдига точно колкото е дълга завесата
            горе = min(ceiling_mm - 150.0, item.height_mm + 10.0)
            return горе - item.height_mm, горе
        дъно = max(self.catalogue.get(p.item_id).height_mm * p.scale_z for p in под)
        долу = max(дъно + 30.0, прозорец.долу - 60.0)
        горе = ceiling_mm - 150.0
        return (долу, горе) if горе - долу >= 600.0 else None

    def _дръпнати_завеси(self, item: Item, прозорец, ceiling_mm: float) -> list[Placement]:
        """Двете крила, дръпнати встрани от прозореца — събрани до
        СЪБРАНА_ЗАВЕСА от ширината си и влезли ЗАСТЪП_MM в отвора. Ако до
        ъгъла няма място, крилото влиза повече в отвора; ако и така не
        става — само едното крило; без нито едно — празен списък."""
        отстояние = прозорец.лице + item.depth_mm / 2 + 40.0
        основа = (прозорец.център[0] + прозорец.навътре[0] * отстояние,
                  прозорец.център[1] + прозорец.навътре[1] * отстояние)
        ъгъл = math.radians(прозорец.въртене)
        ширина = item.width_mm * СЪБРАНА_ЗАВЕСА
        места = []
        for знак in (-1.0, 1.0):
            for навътре in (0.0, 100.0, 200.0, 300.0):
                изм = знак * (прозорец.широчина / 2 + ширина / 2 - ЗАСТЪП_MM - навътре)
                if abs(изм) < ширина / 2:          # двете крила се срещат — вече е затворена
                    break
                centre = (основа[0] + math.cos(ъгъл) * изм, основа[1] + math.sin(ъгъл) * изм)
                footprint = _footprint(item, centre, прозорец.въртене, СЪБРАНА_ЗАВЕСА)
                if not self.room.polygon.buffer(-1).contains(footprint):
                    continue
                височина = self._завеса_до_пода(item, footprint, прозорец, ceiling_mm)
                if височина is None or self._сблъсък(item, footprint, *височина):
                    continue
                if any(footprint.intersects(друг) for _, друг, _ in места):
                    continue
                # дръпнатото крило не застава пред картина, огледало или аплик
                if any(self.catalogue.get(p.item_id).category in ОКАЧЕНИ
                       and footprint.distance(p.footprint) < 150.0 for p in self.placements):
                    continue
                места.append((centre, footprint, височина))
                break
        out = []
        for centre, _, (долу, горе) in места:
            out.append(self.commit(item, centre, прозорец.въртене, elevation=долу,
                                   scale_z=min(1.0, (горе - долу) / item.height_mm),
                                   scale_x=СЪБРАНА_ЗАВЕСА))
        return out

    # --- функционално: вход, проходи, килер, санитария, кухненски кът ------

    @property
    def вход(self) -> tuple[float, float] | None:
        """Точката пред входната врата (към стълбището), ако е в тази стая."""
        for о in self.openings:
            if о.вид != "window" and о.навън:
                return о.в_стаята()
        return None

    def _врати(self) -> list[Отвор]:
        return [о for о in self.openings if о.вид != "window"]

    def _позиции(self, item: Item, стъпка: float = 100.0, сегменти=None):
        """Всички места за предмета с гръб към стена: (стена, център, отпечатък)."""
        for segment in (сегменти if сегменти is not None else self.segments):
            отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
            for d in self._по_стената(segment, item.width_mm, стъпка=стъпка):
                centre = segment.at(d, отстъп)
                yield segment, centre, _footprint(item, centre, segment.rotation_deg)

    def _най(self, item: Item, оценка, сегменти=None, пази: bool = False) -> Placement | None:
        """Най-доброто място до стена по дадена оценка (по-малкото — по-добро)."""
        най = None
        for segment, centre, footprint in self._позиции(item, сегменти=сегменти):
            if not self._на_пода(item, footprint, пази, centre, segment.rotation_deg):
                continue
            с = оценка(segment, centre, footprint)
            if най is None or с < най[0]:
                най = (с, centre, segment)
        if най is None:
            return None
        return self.commit(item, най[1], най[2].rotation_deg)

    def entrance(self, item: Item) -> Placement | None:
        """Входната зона: шкафът за обувки, закачалката, пейката — до стена,
        възможно най-близо до входната врата, но извън вратата и прохода."""
        вход = self.вход or self.room.polygon.representative_point().coords[0]
        return self._най(item, lambda s, c, f: f.distance(Point(вход)))

    def entrance_wall(self, item: Item, height_mm: float = 1450.0) -> Placement | None:
        """Огледалото на входа — на стената, най-близо до входната врата."""
        вход = self.вход
        if вход is None:
            return self.on_wall(item, height_mm)
        най = None
        for segment in self.segments:
            if segment.extra and item.category in НЕ_НА_АКЦЕНТА:
                continue
            намерено = self._редица(item, segment, segment.project(вход), height_mm, 1)
            if not намерено:
                continue
            места, долу = намерено
            d = Point(места[0]).distance(Point(вход))
            if най is None or d < най[0]:
                най = (d, места[0], segment, долу)
        if най is None:
            return None
        _, centre, segment, долу = най
        return self.commit(item, centre, segment.rotation_deg, elevation=долу)

    def runner(self, item: Item) -> Placement | None:
        """Пътека по най-дългата права отсечка на прохода, по средата ѝ."""
        отсечки = []
        for път in self.пътища:
            точки = list(път.coords)
            for a, b in zip(точки, точки[1:]):
                отсечки.append((math.dist(a, b), a, b))
        for дължина, a, b in sorted(отсечки, reverse=True):
            if дължина < item.depth_mm * 0.6:
                break
            ux, uy = (b[0] - a[0]) / дължина, (b[1] - a[1]) / дължина
            ъгъл = math.degrees(math.atan2(-ux, uy))
            среда = дължина / 2
            for изместване in [0.0] + [s * k * 100.0 for k in range(1, 15) for s in (1, -1)]:
                t = среда + изместване
                centre = (a[0] + ux * t, a[1] + uy * t)
                footprint = _footprint(item, centre, ъгъл)
                # тънкият килим може пред вътрешните врати (крилото минава над
                # него), не и пред входната; в мебелите — не
                if not self.room.polygon.contains(footprint.buffer(-1)):
                    continue
                if any(footprint.intersects(p.footprint) for p in self.placements
                       if p.elevation_mm < 1200.0
                       and self.catalogue.get(p.item_id).category not in FLAT):
                    continue
                if any(о.навън and footprint.intersects(Point(о.в_стаята(0.0)).buffer(о.широчина / 2 + 150))
                       for о in self._врати()):
                    continue
                return self.commit(item, centre, ъгъл)
        return None

    def _далеч_от_вратата(self, segment) -> float:
        врати = self._врати()
        if not врати:
            return 0.0
        return min(Point(о.в_стаята()).distance(LineString([segment.start, segment.end])) for о in врати)

    def shelving(self, item: Item, count: int) -> list[Placement]:
        """Стелажите на килера: непрекъсната редица по стената срещу вратата —
        колкото се побират (до ``count``), от ъгъла. Средата остава за
        минаване, вратата — свободна."""
        сегменти = [s for s in self.segments if self._далеч_от_вратата(s) > 200.0]
        return self._редица_по(item, count, сегменти)

    def shelving_side(self, item: Item, count: int) -> list[Placement]:
        """Втората стена на килера — ботуши, почистване, кутии."""
        заети = {id(self._стена_до(p)) for p in self.placements if self._стена_до(p) is not None}
        сегменти = [s for s in sorted(self.segments, key=self._далеч_от_вратата, reverse=True)
                    if id(s) not in заети and self._далеч_от_вратата(s) > 200.0]
        return self._редица_по(item, count, сегменти)

    def _редица_по(self, item: Item, count: int, сегменти) -> list[Placement]:
        най = None
        for segment in сегменти:
            отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
            for от_края in (False, True):
                редица: list = []
                d = WALL_GAP_MM + item.width_mm / 2
                while len(редица) < count and d + item.width_mm / 2 <= segment.length - WALL_GAP_MM:
                    centre = segment.at(segment.length - d if от_края else d, отстъп)
                    footprint = _footprint(item, centre, segment.rotation_deg)
                    if self._на_пода(item, footprint, centre=centre, rotation=segment.rotation_deg):
                        редица.append(centre)
                        d += item.width_mm + 10.0
                    elif редица:
                        break
                    else:
                        d += 50.0
                if редица and (най is None or len(редица) > len(най[1])
                               or (len(редица) == len(най[1]) and segment.length > най[0].length)):
                    най = (segment, редица)
        if най is None:
            return []
        segment, редица = най
        return [self.commit(item, c, segment.rotation_deg) for c in редица]

    def far_corner(self, item: Item) -> Placement | None:
        """В ъгъла, най-далеч от вратите — душът, саксиите на балкона."""
        врати = [Point(о.в_стаята()) for о in self._врати()]
        кандидати = []
        for segment in self.segments:
            отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
            край = WALL_GAP_MM + item.width_mm / 2
            for d in (край, segment.length - край):
                centre = segment.at(d, отстъп)
                footprint = _footprint(item, centre, segment.rotation_deg)
                далеч = min((footprint.distance(в) for в in врати), default=0.0)
                кандидати.append((-далеч, centre, segment, footprint))
        for _, centre, segment, footprint in sorted(кандидати, key=lambda k: k[0]):
            if self._на_пода(item, footprint, False, centre, segment.rotation_deg):
                return self.commit(item, centre, segment.rotation_deg)
        return self.corner(item)

    def fixture(self, item: Item) -> Placement | None:
        """Тоалетната: гръб на стена, с простор отпред и встрани в стаята,
        не срещу вратата — най-далеч от нея."""
        врати = [Point(о.в_стаята()) for о in self._врати()]
        return self._най(item, lambda s, c, f: -min((f.distance(в) for в in врати), default=0.0))

    def vanity(self, item: Item, height_mm: float = 850.0) -> Placement | None:
        """Умивалникът: на стена, на поне 20 см от тоалетната и душа, с 70 см
        свободно отпред; по възможност на стената срещу вратата — първото,
        което се вижда при влизане."""
        санитария = [p.footprint for p in self.placements
                     if self.catalogue.get(p.item_id).category in ("toilet", "shower")]
        врати = [о for о in self._врати()]
        най = None
        for segment in self.segments:
            for около in [segment.length * k / 8 for k in range(1, 8)]:
                намерено = self._редица(item, segment, около, height_mm, 1)
                if not намерено:
                    continue
                места, долу = намерено
                footprint = _footprint(item, места[0], segment.rotation_deg)
                if any(footprint.distance(с) < САНИТАРЕН_ЛУФТ_MM for с in санитария):
                    continue
                пред = LineString([места[0], segment.at(segment.project(места[0]), 700.0)]).buffer(item.width_mm / 2)
                if any(пред.intersection(p.footprint).area > 2000.0 for p in self.placements
                       if p.elevation_mm == 0.0 and self.catalogue.get(p.item_id).category not in FLAT):
                    continue
                # срещу вратата: нормалата на стената гледа към нея
                оценка = 0.0
                for о in врати:
                    към = (о.център[0] - места[0][0], о.център[1] - места[0][1])
                    дълж = math.hypot(*към) or 1.0
                    оценка -= (segment.inward[0] * към[0] + segment.inward[1] * към[1]) / дълж
                if най is None or оценка < най[0]:
                    най = (оценка, места[0], segment, долу)
        if най is None:
            return None
        _, centre, segment, долу = най
        return self.commit(item, centre, segment.rotation_deg, elevation=долу)

    def bathroom_plan(self, ceiling_mm: float) -> list[Placement]:
        """Банята наведнъж — по `BathroomLayoutPlanner`. Не се ли побира
        walk-in душ, стаята се подрежда по `БАНЯ_С_КАБИНА`."""
        from core.bathroom import BathroomLayoutPlanner, Продукти

        планировчик = BathroomLayoutPlanner(
            self.room.polygon, self.openings, self.style, Продукти.от_каталога(self.catalogue, self.style),
            ceiling_mm, [з for з in self.occupied if з is not self.cladding], open_edges=self.room.open_edges)
        план = планировчик.plan()
        self.bath_plan = план
        if план is None:
            furnish_room(self, [(_кандидати(self.catalogue, category, self.style, None, rule, argument),
                                 rule, argument) for category, rule, argument in БАНЯ_С_КАБИНА],
                         ceiling_mm)
            return []
        return [self.commit(e.item, e.centre, e.rotation, e.elevation, зона=e.зона) for e in план.elements]

    def optional_against_wall(self, item: Item, от_m2: float) -> Placement | None:
        """Допълнителна мебел — само в стая над дадената площ."""
        if self.room.polygon.area / 1e6 < от_m2:
            return None
        return self.against_wall(item)

    def wall_table(self, item: Item) -> Placement | None:
        """Кухненски кът: масата — с дългата страна до свободна стена, с два
        стола в краищата ѝ. Работната пътека пред плота остава (простора
        на модулите), вратата — свободна."""
        стол = pick(self.catalogue, "chair", self.style)
        if стол is None:
            return None
        дълга = max(item.width_mm, item.depth_mm)
        къса = min(item.width_mm, item.depth_mm)
        до_стола = дълга / 2 + стол.depth_mm / 2 + 20.0     # в края, до ръба на плота
        врати = [Point(о.в_стаята()) for о in self._врати()]
        най = None
        for segment in self.segments:
            if segment.length < дълга + 2 * стол.depth_mm:
                continue
            ъгъл = segment.rotation_deg + (90.0 if item.depth_mm > item.width_mm else 0.0)
            for d in self._по_стената(segment, дълга + 2 * (стол.depth_mm + 20.0)):
                centre = segment.at(d, къса / 2 + WALL_GAP_MM + segment.extra)
                footprint = _footprint(item, centre, ъгъл)
                if not self._на_пода(item, footprint, False, centre, ъгъл):
                    continue
                столове = []
                for знак in (-1, 1):
                    if столове and self.room.polygon.area / 1e6 < КЪТ_С_ДВА_СТОЛА_ОТ_M2:
                        break                      # в малка кухня — един стол
                    # на оста на масата, в края ѝ
                    място = segment.at(d + знак * до_стола, къса / 2 + WALL_GAP_MM + segment.extra)
                    # лицето на стола — към масата: по стената, обратно на знака
                    към = (-знак * segment.direction[0], -знак * segment.direction[1])
                    ъгъл_стол = math.degrees(math.atan2(-към[0], към[1]))
                    отпечатък = _footprint(стол, място, ъгъл_стол)
                    if not self._на_пода(стол, отпечатък, False):
                        if self.room.polygon.area / 1e6 < КЪТ_С_ДВА_СТОЛА_ОТ_M2:
                            continue               # един стол стига — пробва се другият край
                        break
                    столове.append((място, ъгъл_стол))
                if len(столове) < (2 if self.room.polygon.area / 1e6 >= КЪТ_С_ДВА_СТОЛА_ОТ_M2 else 1):
                    continue
                далеч = min((footprint.distance(в) for в in врати), default=0.0)
                if най is None or -далеч < най[0]:
                    най = (-далеч, centre, ъгъл, столове)
        if най is None:
            return None
        _, centre, ъгъл, столове = най
        маса = self.commit(item, centre, ъгъл)
        for място, ъгъл_стол in столове:
            self.commit(стол, място, ъгъл_стол)
        return маса



def отворен_стелаж(item: Item) -> bool:
    """Отворени рафтове ли са (етажерка, стелаж) — по строителя на модела."""
    import json

    доклад = item.model_path.with_suffix(".json")
    try:
        строител = json.loads(доклад.read_text(encoding="utf-8")).get("builder", "")
    except (OSError, ValueError):
        return False
    return строител == "shelf" or строител.startswith("rack")


def детска(име: str) -> bool:
    """Детската стая е спалня по рецепта, но с детските продукти (`Item.rooms`)."""
    return "детск" in (име or "").lower()


def _кандидати(catalogue: Catalogue, category: str, style: str, sources, rule: str, argument,
               цени: str = "", за_деца: bool = False):
    """Кандидатите за един ред от рецептата, по реда на предпочитание.

    Килимът под седящата група е голям: първо най-големият от стила, после
    по-малките — пътеката 80×200 под диван изглежда забравена.

    Продукт само за детската стая (`rooms: ["kids"]`) не влиза другаде; в
    детската стая той е пръв — после останалите, ако за него няма място."""
    кандидати = pick_all(catalogue, category, style, sources, цени)
    if category == "fridge" and not цени:
        # в кухнята — хладилник в цял ръст; 100-литровите под плота (85 см) са за килер или офис. При бюджет
        # (цени) остава изборът по цена.
        кандидати.sort(key=lambda i: i.height_mm < 1500)
    if category == "armchair":
        # собственикът избра светлокремавото BULLERUP — то е пръв избор, ако е от стила (ONSEVIG излизаше бледо и безформено)
        кандидати.sort(key=lambda i: i.id != "armchair-kreslo-bullerup-svetlokr")
    if category == "floor_lamp":
        # подова лампа е над метър; настолна от 45 см на пода е грешка (PATRIK се водеше „floor_lamp“)
        кандидати = [i for i in кандидати if i.height_mm >= 900]
    if за_деца:
        кандидати.sort(key=lambda i: "kids" not in i.rooms)
    else:
        кандидати = [i for i in кандидати if "kids" not in i.rooms]
    if category == "rug" and rule == "under" and argument == "sofa":
        кандидати.sort(key=lambda i: (style not in i.styles, -i.width_mm * i.depth_mm))
    if rule in ("shelving", "optional_against_wall"):
        # в килера и банята — отворени рафтове, дори от друг стил: скрин с
        # чекмеджета в килера не е организирано съхранение
        кандидати.sort(key=lambda i: not отворен_стелаж(i))
    if category in ("ceiling_lamp", "sconce") and rule in ("over", "flanking"):
        # всяко място — своята лампа: над трапезата висяща или полилей, в
        # хола централна, над леглото плафон; до леглото — за четене
        котва = argument[0] if isinstance(argument, tuple) else argument
        роля = {"dining_table": "dining", "coffee_table": "statement", "bed": "flush" if
                category == "ceiling_lamp" else "bedside", "sofa": "accent"}.get(котва)
        if роля:
            кандидати.sort(key=lambda i: (style not in i.styles, getattr(i, "role", None) != роля))
    if category in ("track", "track_spot"):
        # релсата е модерен елемент: само ако стилът има своя — черна релса
        # в класическата дневна не е резерва, а грешка
        кандидати = [i for i in кандидати if style in i.styles]
    if category == "wall_art" and rule == "row_on_wall":
        # над дивана и леглото — голямото платно на стила, малките рамки после
        кандидати.sort(key=lambda i: (style not in i.styles, -i.width_mm * i.height_mm))
    if rule == "runner":
        # пътеката — дълга и тясна, не квадратен килим
        кандидати.sort(key=lambda i: -max(i.width_mm, i.depth_mm) / min(i.width_mm, i.depth_mm))
    return кандидати


# Видовете, чиято цена не избира продукта: кухнята е една серия (фронтове,
# корпуси, плот) — по-евтин модул от друга серия би бил друга кухня.
БЕЗ_ИЗБОР_ПО_ЦЕНА = ("kitchen_",)


def _евро(item: Item) -> float:
    from core.build3d import to_eur

    if item.product is None or item.product.price is None:
        return 0.0
    return to_eur(item.product.price, item.product.currency)


def pick_all(catalogue: Catalogue, category: str, style: str = "",
             sources: set[str] | None = None, цени: str = "") -> list[Item]:
    """Всички годни продукти за вида, по ред на предпочитание.

    Първо тези от стила, наредени както в `pick`. После — като последна
    възможност — тези от другите стилове: по-добре огледало от
    скандинавския стил над мивката, отколкото никакво.

    `цени` е за бюджета (core/budget.py): „евтино“ — първо по-евтините от
    стила, „скъпо“ — по-скъпите; иначе — по палитрата на стила.
    """
    първи = pick(catalogue, category, style, sources)
    от_стила = [item for item in catalogue.by_category(category, style or None)
                if item.confirmed and item.built and (sources is None or item.source in sources)]
    от_стила.sort(key=lambda item: (в_палитрата(item, style),
                                    0 if item.product.match == "exact" else 1))
    if първи is not None and първи in от_стила:
        от_стила.remove(първи)
        от_стила.insert(0, първи)
    други = [item for item in catalogue.by_category(category, None)
             if item.confirmed and item.built and item not in от_стила
             and (sources is None or item.source in sources)]
    if цени and not category.startswith(БЕЗ_ИЗБОР_ПО_ЦЕНА):
        знак = 1 if цени == "евтино" else -1
        от_стила.sort(key=lambda item: знак * _евро(item))
        други.sort(key=lambda item: знак * _евро(item))
    return от_стила + други


def pick(catalogue: Catalogue, category: str, style: str = "",
         sources: set[str] | None = None) -> Item | None:
    """Кой ред от каталога да се ползва за дадена категория и стил.

    Влизат само **потвърдени** редове: такива, чиято връзка е проверена на
    самата страница и води към продукт с цена (`Item.confirmed`). Ред с
    мъртва връзка не се подрежда последен, а изобщо не се разглежда —
    по-честно е мястото да остане празно, отколкото в апартамента да стои
    предмет, на чийто въпрос „откъде да го купя" няма отговор.

    Между потвърдените предпочита **точния** пред подобния: там продуктът
    е проверен и по вид, и по големина. Подредбата е устойчива, тоест при
    равни печели първият в каталога.

    `sources` ограничава избора до дадени източници на модели — например
    само направените от снимки. Няма ли такъв ред за тази категория,
    мястото остава празно.
    """
    options = catalogue.by_category(category, style or None)
    if sources is not None:
        options = [item for item in options if item.source in sources]
    options = [item for item in options if item.confirmed and item.built]
    if not options:
        return None

    def rank(item: Item) -> tuple[int, int]:
        """Първо по палитрата на стила, после по точността на продукта.

        Палитрата е пред точността нарочно: и двата дивана са истински
        продукти, но само единият върви с килима и възглавниците, а
        стаята се гледа наведнъж.
        """
        return (в_палитрата(item, style), 0 if item.product.match == "exact" else 1)

    return sorted(options, key=rank)[0]


def _приложи(furnisher: RoomFurnisher, item: Item, rule: str, argument,
             ceiling_mm: float):
    """Едно правило за един продукт. Връща поставеното — или нищо."""
    if rule == "against_wall":
        return furnisher.against_wall(item)
    if rule == "repeat_along_wall":
        return furnisher.repeat_along_wall(item, int(argument))
    if rule == "in_front_of":
        return furnisher.in_front_of(item, str(argument))
    if rule == "opposite":
        return furnisher.opposite(item, str(argument))
    if rule == "on_top_of":
        return furnisher.on_top_of(item, str(argument))
    if rule == "beside":
        return furnisher.beside(item, str(argument))
    if rule == "next_to":
        # масичката — до креслото, а ако до него няма място, до дивана
        for опора in (argument if isinstance(argument, tuple) else (argument,)):
            поставено = furnisher.beside(item, str(опора), sides=1)
            if поставено:
                if str(опора) == "coffee_table" and item.category == "side_table":
                    # до масата за кафе масичката е на нейната височина: две маси на различни нива до дивана
                    # изглеждат неподредени. Продуктът си остава с истинските размери; моделът е по-нисък.
                    маса = furnisher.catalogue.get(furnisher.by_category["coffee_table"].item_id)
                    for p in поставено:
                        p.scale_z = min(1.0, max(0.6, маса.height_mm / item.height_mm))
                return поставено
        return None
    if rule == "by_table":
        return furnisher.by_table(item, str(argument))
    if rule == "above":
        if isinstance(argument, tuple):              # („stove“, 650) — на 65 см над котлоните
            над = str(argument[0])
            if над == "stove" and "stove" not in furnisher.by_category and "hob" in furnisher.by_category:
                над = "hob"                          # котлоните са вградени в плота
            return furnisher.above(item, над, float(argument[1]))
        return furnisher.above(item, str(argument))
    if rule == "on_wall":
        return furnisher.on_wall(item, float(argument))
    if rule == "corner":
        return furnisher.corner(item)
    if rule == "centre":
        return furnisher.centre(item)
    if rule == "around":
        return furnisher.around(item, str(argument))
    if rule == "ceiling":
        return furnisher.ceiling(item, ceiling_mm)
    # правилата за композиция
    if rule == "over":
        return furnisher.over(item, str(argument), ceiling_mm)
    if rule == "built_in":
        return furnisher.built_in(item, str(argument))
    if rule == "track_wall":
        return furnisher.track_wall(item, ceiling_mm)
    if rule == "on_track":
        return furnisher.on_track(item, int(argument))
    if rule == "row_on_wall":
        върху, височина, брой = argument
        # голямата картина и комплектът висят сами — редица от три платна
        # 120×90 над дивана е галерия, не хол
        if item.width_mm >= ГОЛЯМА_КАРТИНА_MM or getattr(item, "art", None) is not None:
            брой = 1            # две еднакви картини една до друга са грешка
        return furnisher.row_on_wall(item, върху, височина, брой)
    if rule == "flanking":
        върху, височина = argument
        return furnisher.flanking(item, върху, височина)
    if rule == "scatter_on":
        върху, брой = argument
        return furnisher.scatter_on(item, върху, брой)
    if rule == "drape_on":
        return furnisher.drape_on(item, str(argument))
    if rule == "under":
        return furnisher.under(item, str(argument))
    if rule == "on_window":
        return furnisher.on_window(item, ceiling_mm, str(argument))
    if rule == "angled_to":
        return furnisher.angled_to(item, str(argument))
    if rule == "ceiling_grid":
        return furnisher.ceiling_grid(item, ceiling_mm)
    if rule == "near":
        # до опората, от свободната страна; няма ли място — в ъгъла
        return furnisher.beside(item, str(argument), sides=1) or furnisher.corner(item)
    if rule == "media_wall":
        return furnisher.media_wall(item)
    if rule == "into":
        return furnisher.вграден(item, str(argument))
    if rule == "behind":
        return furnisher.зад(item, str(argument))
    if rule == "facing":
        return furnisher.facing(item, str(argument))
    if rule == "opposite_unless_placed":
        return furnisher.opposite_unless_placed(item, str(argument))
    if rule == "dining_zone":
        return furnisher.dining_zone(item)
    if rule == "bed_wall":
        return furnisher.bed_wall(item)
    if rule == "entrance":
        return furnisher.entrance(item)
    if rule == "entrance_wall":
        return furnisher.entrance_wall(item, float(argument))
    if rule == "runner":
        return furnisher.runner(item)
    if rule == "shelving":
        return furnisher.shelving(item, int(argument))
    if rule == "shelving_side":
        return furnisher.shelving_side(item, int(argument))
    if rule == "far_corner":
        return furnisher.far_corner(item)
    if rule == "fixture":
        return furnisher.fixture(item)
    if rule == "vanity":
        return furnisher.vanity(item, float(argument))
    if rule == "optional_against_wall":
        return furnisher.optional_against_wall(item, float(argument))
    if rule == "wall_table":
        return furnisher.wall_table(item)
    raise ValueError(f"непознато правило {rule!r}")


def furnish_room(furnisher: RoomFurnisher, recipe, ceiling_mm: float = 2700.0) -> None:
    """Прилага правилата за едно помещение върху вече готов мебелировач.

    Всеки ред от рецептата носи продукт или **списък от продукти** по ред
    на предпочитание. Не се ли намери място за първия, се пробва
    следващият: огледало от 180 см не влиза над мивката, 90-сантиметровото
    влиза. Дотук мястото оставаше празно — или предметът влизаше насила.

    Извадено отделно, защото го ползва и разполагането с ИИ: там
    правилото поема предметите, които ИИ не е разположил или чието
    предложение не е минало проверката.
    """
    for кандидати, rule, argument in recipe:
        if rule == "bathroom_plan":
            furnisher.bathroom_plan(ceiling_mm)
            continue
        if кандидати is None:
            continue
        if not isinstance(кандидати, list):
            кандидати = [кандидати]
        # съставните правила искат целия списък: комплектът избира модули
        if rule == "kitchen_set":
            furnisher.kitchen_set(кандидати, int(argument))
            continue
        if rule == "uppers_over":
            furnisher.uppers_over(кандидати, str(argument))
            continue
        if кандидати and кандидати[0].category == "wall_art":
            # втората картина в стаята е друга — вече окачената отива най-отзад
            тук = {p.item_id for p in furnisher.placements}
            кандидати = sorted(кандидати, key=lambda i: i.id in тук)
        for item in кандидати:
            if _приложи(furnisher, item, rule, argument, ceiling_mm):
                break


def room_furnisher(project: Project, room: RoomGeometry, catalogue: Catalogue,
                   style: str = "", облицовки: dict | None = None) -> RoomFurnisher:
    """Мебелировач, който знае отворите, облицовката и тавана на стаята."""
    from core.build3d import cladding_footprints

    if облицовки is None:
        облицовки = cladding_footprints(project)
    отвори = _openings_of(project, room)
    furnisher = RoomFurnisher(room, _blocked_zones(project, room), catalogue, style,
                              _windows_of(project, room), отвори,
                              облицовки.get(room.room_id), project.ceiling_mm)
    ширина = ПРОХОД_MM.get(room_kind(room.name), ПРОХОД_ПО_ПОДРАЗБИРАНЕ_MM)
    врати = [о for о in отвори if о.вид != "window"]
    furnisher.пътища = пътища(room.polygon, врати)
    furnisher.врати_тук = [о.в_стаята(ширина / 2 + 60.0) for о in врати]
    furnisher.ширина_на_прохода = ширина
    return furnisher


def _път(polygon: Polygon, a, b, стъпка: float = 100.0, от_стената: float = 300.0) -> LineString | None:
    """Най-краткият път между две точки в стаята, на поне ``от_стената`` от
    стените — по решетка от 10 см, после изправен. Така пътят завива в
    Г-образното антре, вместо да минава през ъгъла на стената."""
    import heapq

    from shapely.prepared import prep

    вътре = polygon.buffer(-от_стената)
    if вътре.is_empty:
        вътре = polygon.buffer(-100.0)
    if вътре.is_empty:
        return None
    мин_x, мин_y, макс_x, макс_y = polygon.bounds
    nx, ny = int((макс_x - мин_x) / стъпка) + 1, int((макс_y - мин_y) / стъпка) + 1
    свободно = prep(вътре)
    клетка = lambda i, j: (мин_x + i * стъпка, мин_y + j * стъпка)
    годни = {(i, j) for i in range(nx) for j in range(ny) if свободно.contains(Point(клетка(i, j)))}
    if not годни:
        return None

    def най_близка(точка):
        return min(годни, key=lambda к: math.dist(клетка(*к), точка))

    начало, край = най_близка(a), най_близка(b)
    разстояние = {начало: 0.0}
    откъде = {}
    опашка = [(0.0, начало)]
    while опашка:
        d, к = heapq.heappop(опашка)
        if к == край:
            break
        if d > разстояние.get(к, 1e18):
            continue
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                съсед = (к[0] + di, к[1] + dj)
                if (di or dj) and съсед in годни:
                    нова = d + math.hypot(di, dj)
                    if нова < разстояние.get(съсед, 1e18):
                        разстояние[съсед] = нова
                        откъде[съсед] = к
                        heapq.heappush(опашка, (нова, съсед))
    if край not in разстояние:
        return None
    точки = [клетка(*край)]
    к = край
    while к != начало:
        к = откъде[к]
        точки.append(клетка(*к))
    точки = [tuple(b)] + точки[::-1][::-1] + [tuple(a)]
    линия = LineString(точки[::-1])
    return линия.simplify(стъпка * 0.9)


def пътища(polygon: Polygon, врати: list) -> list[LineString]:
    """Пътищата, които трябва да останат свободни: от входната врата (или
    от първата) до всяка друга врата на стаята."""
    if len(врати) < 2:
        return []
    врати = sorted(врати, key=lambda о: not о.навън)
    начало = врати[0].в_стаята(200.0)
    out = []
    for о in врати[1:]:
        път = _път(polygon, начало, о.в_стаята(200.0))
        if път is not None:
            out.append(път)
    return out


def furnish(project: Project, catalogue: Catalogue, style: str = "",
            sources: set[str] | None = None, цени: str = "") -> list[Placement]:
    """Обзавежда целия апартамент в даден стил.

    `sources` ограничава кои модели влизат — ползва се, за да се види
    какво дава само една част от каталога. `цени` („евтино“, „скъпо“)
    подрежда продуктите за всяко място по цена — за бюджета (core/budget.py).
    """
    from core.build3d import cladding_footprints

    облицовки = cladding_footprints(project)
    placements: list[Placement] = []
    # Дневната първа: ако трапезарията е в нея, кухнята не слага втора.
    ред = sorted(detect_rooms(project), key=lambda r: room_kind(r.name) != "living")
    трапезария = False
    окачени: set[str] = set()
    for room in ред:
        recipe = RECIPES.get(room_kind(room.name), [])
        if not recipe:
            continue
        if кухня_в_дневната(room.name):
            # „Дневна и кухня": кухненската редица с уредите първа — тя иска
            # цяла стена, — после дневната в останалото място
            recipe = КУХНЕНСКИ_РЕД + recipe
        if трапезария and room_kind(room.name) == "kitchen":
            recipe = [ред_ for ред_ in recipe
                      if ред_[0] not in ("dining_table", "chair") and ред_[2] != "dining_table"
                      and not (isinstance(ред_[2], tuple) and ред_[2][0] == "dining_table")]
            if room.polygon.area / 1e6 >= КЪТ_ОТ_M2:
                # кът за закуска — след плота и уредите, преди декора на стената
                място = next((i for i, ред_ in enumerate(recipe) if ред_[1] in ("corner", "on_window")),
                             len(recipe))
                recipe = recipe[:място] + КУХНЕНСКИ_КЪТ + recipe[място:]
        furnisher = room_furnisher(project, room, catalogue, style, облицовки)
        редове = []
        for category, rule, argument in recipe:
            кандидати = _кандидати(catalogue, category, style, sources, rule, argument, цени,
                                   за_деца=детска(room.name))
            if category == "wall_art":
                # всяка стая — своя картина: вече окачените отиват най-отзад
                кандидати.sort(key=lambda i: i.id in окачени)
            редове.append((кандидати, rule, argument))
        furnish_room(furnisher, редове, project.ceiling_mm)
        окачени.update(p.item_id for p in furnisher.placements
                       if catalogue.get(p.item_id).category == "wall_art")
        if room_kind(room.name) == "living" and "dining_table" in furnisher.by_category:
            трапезария = True
        placements.extend(furnisher.placements)
    return placements


# --- кухненските прозорци ---------------------------------------------------
# Прозорец в кухня е над плота: первазът му е поне колкото плотът с
# гърбицата (около 95 см). Разчетеният чертеж рядко казва перваза и
# по подразбиране той е 80 см — тогава долните шкафове (82 см) не можеха
# пред прозореца и цялата стена с прозорец оставаше празна: без мивка,
# която в кухнята е точно под прозореца.
КУХНЕНСКИ_ПЕРВАЗ_MM = 950.0


def kitchen_sills(project: Project) -> Project:
    """Прозорците на кухнята — с перваз над плота (горният ръб остава на място)."""
    from shapely.geometry import LineString

    кухни = [r for r in detect_rooms(project) if room_kind(r.name) == "kitchen" or кухня_в_дневната(r.name)]
    if not кухни:
        return project
    отвори = []
    for o in project.openings:
        if o.kind == "window" and o.sill_mm < КУХНЕНСКИ_ПЕРВАЗ_MM:
            стена = project.wall_by_id(o.wall_id)
            линия = LineString([стена.start, стена.end])
            if any(линия.distance(к.polygon) <= стена.thickness_mm / 2 + 50 for к in кухни):
                горе = o.sill_mm + o.height_mm
                if горе - КУХНЕНСКИ_ПЕРВАЗ_MM >= 600:
                    o = o.model_copy(update={"sill_mm": КУХНЕНСКИ_ПЕРВАЗ_MM, "height_mm": горе - КУХНЕНСКИ_ПЕРВАЗ_MM})
        отвори.append(o)
    return project.model_copy(update={"openings": отвори})


# Кухненската редица за стаи „дневна и кухня": плотът, абсорбаторът, горните
# шкафове, мивката и смесителят — без маса и декор (те са от дневната).
КУХНЕНСКИ_РЕД = [ред_ for ред_ in RECIPES["kitchen"]
                 if ред_[0] in ("kitchen_run", "oven", "hob", "hood", "kitchen_upper", "kitchen_sink", "faucet")]
