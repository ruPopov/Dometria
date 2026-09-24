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


# --- разпознаване на типа помещение по име -------------------------------

ROOM_KINDS = {
    "дневна": "living", "хол": "living", "всекидневна": "living",
    "спалня": "bedroom", "детска": "bedroom",
    "кухня": "kitchen", "трапезария": "kitchen",
    "антре": "hall", "коридор": "hall", "прихожая": "hall", "вестибюл": "hall",
    "санузел": "bath", "баня": "bath", "тоалетна": "bath", "wc": "bath",
}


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
        ("sofa", "against_wall", None),
        ("rug", "under", "sofa"),
        ("coffee_table", "in_front_of", "sofa"),
        ("cushion", "scatter_on", ("sofa", 4)),
        ("throw", "drape_on", "sofa"),
        ("tray", "on_top_of", "coffee_table"),
        ("bowl", "on_top_of", "coffee_table"),
        ("tv_stand", "opposite", "sofa"),
        ("tv", "on_top_of", "tv_stand"),
        ("armchair", "angled_to", "sofa"),
        ("side_table", "next_to", ("armchair", "sofa")),
        ("cabinet", "against_wall", None),
        ("vase", "on_top_of", "cabinet"),
        ("plant", "corner", None),
        ("floor_lamp", "corner", None),
        ("wall_art", "row_on_wall", ("sofa", 1550.0, 3)),
        ("sconce", "flanking", ("sofa", 1650.0)),
        ("curtain", "on_window", "curtain"),
        ("ceiling_lamp", "over", "coffee_table"),
        ("downlight", "ceiling_grid", None),
    ],
    "bedroom": [
        ("bed", "against_wall", None),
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
        ("kitchen_run", "kitchen_set", 5),
        ("kitchen_upper", "uppers_over", "kitchen_run"),
        ("stove", "against_wall", None),
        ("fridge", "against_wall", None),
        ("dining_table", "centre", None),
        ("chair", "around", "dining_table"),
        ("bowl", "on_top_of", "dining_table"),
        ("plant_small", "corner", None),
        ("wall_art", "row_on_wall", ("dining_table", 1550.0, 2)),
        ("blind", "on_window", "blind"),
        ("ceiling_lamp", "over", "dining_table"),
        ("downlight", "ceiling_grid", None),
    ],
    "hall": [
        ("shoe_rack", "against_wall", None),
        ("coat_rack", "corner", None),
        ("rug", "under", "shoe_rack"),
        ("plant_small", "corner", None),
        ("mirror", "on_wall", 1450),
        ("tray", "on_top_of", "shoe_rack"),
        ("downlight", "ceiling_grid", None),
    ],
    "bath": [
        ("toilet", "against_wall", None),
        ("sink", "on_wall", 850),
        ("mirror", "above", "sink"),
        ("shower", "corner", None),
        ("washer", "against_wall", None),
        ("blind", "on_window", "blind"),
        ("sconce", "flanking", ("sink", 1700.0)),
        ("downlight", "ceiling_grid", None),
    ],
}


# --- геометрични помощници ------------------------------------------------

def _footprint(item: Item, centre: tuple[float, float], rotation_deg: float) -> Polygon:
    """Правоъгълникът, който предметът заема в план."""
    half_w, half_d = item.width_mm / 2, item.depth_mm / 2
    rectangle = box(-half_w, -half_d, half_w, half_d)
    return translate(rotate(rectangle, rotation_deg, origin=(0, 0)), *centre)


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


def _openings_of(project: Project, room: RoomGeometry) -> list[Отвор]:
    """Всички отвори по стените на това помещение."""
    from core.build3d import CUT_MARGIN_MM, opening_footprint

    намерени = []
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
                намерени.append(Отвор(
                    вид=opening.kind,
                    зона=opening_footprint(wall, opening, CUT_MARGIN_MM + 300.0),
                    долу=долу, горе=долу + opening.height_mm,
                    център=centre, навътре=нормала,
                    въртене=math.degrees(math.atan2(dy, dx)),
                    широчина=opening.width_mm, лице=wall.thickness_mm / 2))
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


def wall_segments(polygon: Polygon) -> list[WallSegment]:
    """Стените на помещението, подредени от най-дългата надолу."""
    coords = list(polygon.exterior.coords)
    segments = []
    for start, end in zip(coords, coords[1:]):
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

# Окачват се на стената: за тях отворите са пречка, а подът — не.
ОКАЧЕНИ = {"wall_art", "mirror", "sconce"}
# Ламелите сами са украсата. Картина върху тях е грешка на вкуса; аплиците
# обаче стоят точно там — така е и на снимката, от която тръгна всичко.
НЕ_НА_АКЦЕНТА = {"wall_art", "mirror"}
# Телевизор срещу прозореца е отблясък през целия ден.
ДАЛЕЧ_ОТ_ПРОЗОРЕЦ = {"tv_stand"}
# Лежат в габарита на мебелта, върху седалката ѝ — застъпването е нарочно.
ВЪРХУ_СЕДАЛКА = {"cushion": {"sofa", "bed", "armchair"},
                 "throw": {"sofa", "bed", "armchair"}}
ПЕРВАЗ_ТЪРПИМОСТ_MM = 20.0   # мебел до перваза не затваря прозореца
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
        self.segments = wall_segments(room.polygon)
        for segment in self.segments:
            if cladding is not None and LineString(
                    [segment.start, segment.end]).distance(cladding) < 5.0:
                segment.extra = ОБЛИЦОВКА_ДЕБЕЛИНА_MM
        self.placements: list[Placement] = []
        self.by_category: dict[str, Placement] = {}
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

    def _на_пода(self, item: Item, footprint: Polygon, пази_прозорци: bool = False) -> bool:
        """Става ли за мебел на пода тук.

        Пред прозорец може само мебел, по-ниска от перваза — иначе го
        затваря. Телевизорът не може изобщо.
        """
        if not self.fits(footprint):
            return False
        if пази_прозорци:
            return not self._на_отвор(footprint, 0.0, 10_000.0, само="window")
        return not self._на_отвор(footprint, 0.0, item.height_mm, само="window")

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
        return not self._сблъсък(item, footprint, долу, горе, освен)

    # --- помощни ------------------------------------------------------------

    def commit(self, item: Item, centre, rotation, elevation=0.0,
               scale_z: float = 1.0) -> Placement:
        rotation = (rotation + 180) % 360 - 180   # -180..180, без 360°
        footprint = _footprint(item, centre, rotation)
        placement = Placement(item.id, self.room.room_id, self.style,
                              centre, rotation, elevation, footprint, scale_z)
        self.placements.append(placement)
        self.by_category.setdefault(item.category, placement)
        if elevation == 0.0 and item.category not in FLAT:
            self.occupied.append(footprint)
        return placement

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
                if self._на_пода(item, footprint, пази):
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
    РОЛИ = (("мивка", "мивка"), ("чекмеджет", "чекмеджета"))
    РЕД_НА_РОЛИТЕ = ("шкаф", "мивка", "чекмеджета", "шкаф", "шкаф", "шкаф")

    @classmethod
    def _роля(cls, item: Item) -> str:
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
        модули = [по_роля.get(роля, резерва) for роля in self.РЕД_НА_РОЛИТЕ[:count]]
        # всяка роля веднъж — втора мивка е грешка, не кухня
        видяни: set[str] = set()
        for номер, item in enumerate(модули):
            роля = self._роля(item)
            if роля != "шкаф" and роля in видяни:
                модули[номер] = резерва
            видяни.add(роля)
        return self._редица_модули(модули)

    def _редица_модули(self, модули: list[Item]) -> list[Placement]:
        най: tuple[WallSegment, list] | None = None
        for segment in self.segments:
            for от_края in (False, True):
                редица: list = []
                d = WALL_GAP_MM
                начало = True
                while len(редица) < len(модули):
                    item = модули[len(редица)]
                    if d + item.width_mm > segment.length - WALL_GAP_MM:
                        break
                    среда = d + item.width_mm / 2
                    отстъп = item.depth_mm / 2 + WALL_GAP_MM + segment.extra
                    centre = segment.at(segment.length - среда if от_края else среда, отстъп)
                    footprint = _footprint(item, centre, segment.rotation_deg)
                    if self._на_пода(item, footprint):
                        редица.append((item, centre))
                        d += item.width_mm
                        начало = False
                    elif not начало:
                        break          # само непрекъснато
                    else:
                        d += 50.0      # първият търси къде да започне
                if len(редица) >= 2 and (най is None or len(редица) > len(най[1])):
                    най = (segment, редица)
        if най is None:
            return []
        segment, редица = най
        return [self.commit(item, centre, segment.rotation_deg) for item, centre in редица]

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
            if self.fits(_footprint(item, centre, anchor.rotation_deg)):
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
        placed = []
        for sign in (-1, 1)[:sides]:
            for gap in (base.width_mm / 2 + item.width_mm / 2 + 80.0,
                        base.width_mm / 2 + item.width_mm / 2 + 300.0, 900.0 + item.width_mm / 2):
                centre = (
                    anchor.centre_mm[0] + math.cos(angle) * gap * sign,
                    anchor.centre_mm[1] + math.sin(angle) * gap * sign,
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

    def centre(self, item: Item) -> Placement | None:
        point = self.room.polygon.representative_point()
        if self.fits(_footprint(item, (point.x, point.y), 0)):
            return self.commit(item, (point.x, point.y), 0)
        return None

    def around(self, item: Item, category: str, count: int = 4) -> list[Placement]:
        anchor = self.by_category.get(category)
        if anchor is None:
            return []
        anchor_item = self.catalogue.get(anchor.item_id)
        placed = []
        for index in range(count):
            ъгъл = math.radians(anchor.rotation_deg + 90 * index)
            половин = (anchor_item.depth_mm if index % 2 == 0 else anchor_item.width_mm) / 2
            radius = половин + item.depth_mm / 2 + 20.0
            centre = (anchor.centre_mm[0] + math.cos(ъгъл + math.pi / 2) * radius,
                      anchor.centre_mm[1] + math.sin(ъгъл + math.pi / 2) * radius)
            rotation = math.degrees(ъгъл) + 180
            footprint = _footprint(item, centre, rotation)
            if self.fits(footprint) and not self._сблъсък(item, footprint, 0.0, item.height_mm):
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
        if segment.extra and item.category in НЕ_НА_АКЦЕНТА:
            return None
        отстъп = item.depth_mm / 2 + 10.0 + segment.extra
        centre = segment.at(segment.project(anchor.centre_mm), отстъп)
        footprint = _footprint(item, centre, segment.rotation_deg)
        if not self._на_стената(item, footprint, долу, освен=anchor):
            return None
        return self.commit(item, centre, segment.rotation_deg, elevation=долу)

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
            return self.ceiling(item, ceiling_mm)
        return self.commit(item, anchor.centre_mm, 0,
                           elevation=ceiling_mm - item.height_mm)

    def ceiling_grid(self, item: Item, ceiling_mm: float) -> list[Placement]:
        """Луни в тавана — колкото трябват, за да стигне стаята нормата.

        Тръгва от правилото на осветителните ръководства: разстояние около
        0,6 от височината на тавана, първата на половин разстояние от
        стената. Така сноповете се застъпват и по пода няма тъмни петна.

        После смята осветеността заедно с вече окачените лампи. Решетките
        се пробват по брой на луните, от най-малкия нагоре, и се взима
        първата, която стига нормата за вида помещение — така прави и
        проектантът. Сгъстяването на твърди стъпки прескачаше: в банята от
        две луни направо на шест. Разстоянието остава между 0,3 и 0,75
        от тавана — по-рядко са петна, по-гъсто е витрина, не дом.

        Не се слагат точно над полилей — там светлината вече има.
        """
        from core.lighting import (Източник, данни, източници, поток_на,
                                   средна_за)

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
                   if self.catalogue.get(p.item_id).category == "ceiling_lamp"]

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
                    точки.append((x, y))
            return точки

        def бива(брой: int, размер: float) -> bool:
            return (размер / брой <= 0.75 * ceiling_mm
                    and (брой == 1 or размер / брой >= 0.3 * ceiling_mm))

        # по брой, после по най-квадратната клетка
        решетки = sorted(
            ((nx, ny) for nx in range(1, 12) for ny in range(1, 12)
             if бива(nx, широко) and бива(ny, дълбоко)),
            key=lambda n: (n[0] * n[1],
                           abs(math.log((широко / n[0]) / (дълбоко / n[1])))))
        if not решетки:
            решетки = [(max(1, round(широко / (0.6 * ceiling_mm))),
                        max(1, round(дълбоко / (0.6 * ceiling_mm))))]
        точки = []
        for по_x, по_y in решетки:
            точки = решетка(по_x, по_y)
            if not точки:
                continue
            if not цел or not поток:
                break
            пробни = налични + [Източник(x, y, ceiling_mm, поток, "надолу")
                                for x, y in точки]
            if средна_за(self.room, пробни, ceiling_mm) >= цел:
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
        """
        placed = []
        for прозорец in [о for о in self.openings if о.вид == "window"]:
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


def pick_all(catalogue: Catalogue, category: str, style: str = "",
             sources: set[str] | None = None) -> list[Item]:
    """Всички годни продукти за вида, по ред на предпочитание.

    Първо тези от стила, наредени както в `pick`. После — като последна
    възможност — тези от другите стилове: по-добре огледало от
    скандинавския стил над мивката, отколкото никакво.
    """
    първи = pick(catalogue, category, style, sources)
    от_стила = [item for item in catalogue.by_category(category, style or None)
                if item.confirmed and (sources is None or item.source in sources)]
    от_стила.sort(key=lambda item: (в_палитрата(item, style),
                                    0 if item.product.match == "exact" else 1))
    if първи is not None and първи in от_стила:
        от_стила.remove(първи)
        от_стила.insert(0, първи)
    други = [item for item in catalogue.by_category(category, None)
             if item.confirmed and item not in от_стила
             and (sources is None or item.source in sources)]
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
    options = [item for item in options if item.confirmed]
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
                return поставено
        return None
    if rule == "above":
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
    if rule == "row_on_wall":
        върху, височина, брой = argument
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
        for item in кандидати:
            if _приложи(furnisher, item, rule, argument, ceiling_mm):
                break


def room_furnisher(project: Project, room: RoomGeometry, catalogue: Catalogue,
                   style: str = "", облицовки: dict | None = None) -> RoomFurnisher:
    """Мебелировач, който знае отворите, облицовката и тавана на стаята."""
    from core.build3d import cladding_footprints

    if облицовки is None:
        облицовки = cladding_footprints(project)
    return RoomFurnisher(room, _blocked_zones(project, room), catalogue, style,
                         _windows_of(project, room), _openings_of(project, room),
                         облицовки.get(room.room_id), project.ceiling_mm)


def furnish(project: Project, catalogue: Catalogue, style: str = "",
            sources: set[str] | None = None) -> list[Placement]:
    """Обзавежда целия апартамент в даден стил.

    `sources` ограничава кои модели влизат — ползва се, за да се види
    какво дава само една част от каталога.
    """
    from core.build3d import cladding_footprints

    облицовки = cladding_footprints(project)
    placements: list[Placement] = []
    for room in detect_rooms(project):
        recipe = RECIPES.get(room_kind(room.name), [])
        if not recipe:
            continue
        furnisher = room_furnisher(project, room, catalogue, style, облицовки)
        furnish_room(
            furnisher,
            [(pick_all(catalogue, category, style, sources), rule, argument)
             for category, rule, argument in recipe],
            project.ceiling_mm,
        )
        placements.extend(furnisher.placements)
    return placements
