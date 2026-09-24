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
        ("side_table", "next_to", "armchair"),
        ("cabinet", "against_wall", None),
        ("vase", "on_top_of", "cabinet"),
        ("plant", "corner", None),
        ("floor_lamp", "corner", None),
        ("wall_art", "row_on_wall", ("sofa", 1550.0, 3)),
        ("sconce", "flanking", ("sofa", 1650.0)),
        ("curtain", "on_window", "curtain"),
        ("ceiling_lamp", "over", "coffee_table"),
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
    ],
    "kitchen": [
        ("kitchen_run", "repeat_along_wall", 4),
        ("stove", "against_wall", None),
        ("fridge", "against_wall", None),
        ("dining_table", "centre", None),
        ("chair", "around", "dining_table"),
        ("bowl", "on_top_of", "dining_table"),
        ("plant_small", "corner", None),
        ("wall_art", "row_on_wall", ("dining_table", 1550.0, 2)),
        ("blind", "on_window", "blind"),
        ("ceiling_lamp", "over", "dining_table"),
    ],
    "hall": [
        ("shoe_rack", "against_wall", None),
        ("coat_rack", "corner", None),
        ("rug", "under", "shoe_rack"),
        ("plant_small", "corner", None),
        ("mirror", "on_wall", 1450),
        ("tray", "on_top_of", "shoe_rack"),
        ("ceiling_lamp", "ceiling", None),
    ],
    "bath": [
        ("toilet", "against_wall", None),
        ("sink", "on_wall", 850),
        ("mirror", "above", "sink"),
        ("shower", "corner", None),
        ("washer", "against_wall", None),
        ("blind", "on_window", "blind"),
        ("sconce", "flanking", ("sink", 1700.0)),
        ("ceiling_lamp", "ceiling", None),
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


def _windows_of(project: Project, room: RoomGeometry) -> list[dict]:
    """Прозорците на това помещение: къде са, колко са широки и докъде стигат.

    Завесата и щората не се разполагат „до стена" — те се закачат на
    конкретен отвор. Затова мебелировачът трябва да ги знае поименно, а
    не само да знае къде са стените.
    """
    намерени = []
    for opening in project.openings:
        if opening.kind != "window":
            continue
        wall = project.wall_by_id(opening.wall_id)
        (x1, y1), (x2, y2) = wall.start, wall.end
        length = wall.length_mm
        dx, dy = (x2 - x1) / length, (y2 - y1) / length
        centre = (x1 + dx * opening.offset_mm, y1 + dy * opening.offset_mm)
        # навътре е онзи от двата перпендикуляра, който пада в стаята
        for нормала in ((-dy, dx), (dy, -dx)):
            проба = Point(centre[0] + нормала[0] * 300, centre[1] + нормала[1] * 300)
            if room.polygon.contains(проба):
                намерени.append({
                    "centre": centre,
                    "inward": нормала,
                    "rotation": math.degrees(math.atan2(dy, dx)),
                    "width": opening.width_mm,
                    "head": opening.sill_mm + opening.height_mm,
                    # центърът на отвора лежи на осевата линия на стената,
                    # а стаята започва половин дебелина навътре
                    "лице": wall.thickness_mm / 2,
                })
                break
    return намерени


@dataclass
class WallSegment:
    start: tuple[float, float]
    end: tuple[float, float]
    inward: tuple[float, float]   # единична нормала навътре в стаята

    @property
    def length(self) -> float:
        return math.dist(self.start, self.end)

    @property
    def midpoint(self) -> tuple[float, float]:
        return ((self.start[0] + self.end[0]) / 2, (self.start[1] + self.end[1]) / 2)

    @property
    def rotation_deg(self) -> float:
        """Ъгъл, при който лицето (+Y) сочи по вътрешната нормала."""
        return math.degrees(math.atan2(self.inward[1], self.inward[0])) - 90.0

    def point_at(self, fraction: float) -> tuple[float, float]:
        return (
            self.start[0] + (self.end[0] - self.start[0]) * fraction,
            self.start[1] + (self.end[1] - self.start[1]) * fraction,
        )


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

class RoomFurnisher:
    """Мебелира едно помещение, като помни какво вече е заето."""

    def __init__(self, room: RoomGeometry, blocked: list[Polygon], catalogue: Catalogue,
                 style: str = "", windows: list[dict] | None = None):
        self.room = room
        self.catalogue = catalogue
        self.style = style
        self.windows = windows or []
        self.occupied: list[Polygon] = list(blocked)
        self.segments = wall_segments(room.polygon)
        self.placements: list[Placement] = []
        self.by_category: dict[str, Placement] = {}

    def fits(self, footprint: Polygon) -> bool:
        if not self.room.polygon.contains(footprint.buffer(-1)):
            return False
        return not any(footprint.intersects(other) for other in self.occupied)

    def commit(self, item: Item, centre, rotation, elevation=0.0) -> Placement:
        rotation = (rotation + 180) % 360 - 180   # -180..180, без 360°
        footprint = _footprint(item, centre, rotation)
        placement = Placement(item.id, self.room.room_id, self.style,
                              centre, rotation, elevation, footprint)
        self.placements.append(placement)
        self.by_category.setdefault(item.category, placement)
        if elevation == 0.0 and item.category not in FLAT:
            self.occupied.append(footprint)
        return placement

    # --- правила ---------------------------------------------------------

    def against_wall(self, item: Item) -> Placement | None:
        """Гърбът на предмета ляга на най-дългата стена, която го побира."""
        for segment in self.segments:
            if segment.length < item.width_mm + 2 * WALL_GAP_MM:
                continue
            offset = item.depth_mm / 2 + WALL_GAP_MM
            for fraction in (0.5, 0.3, 0.7, 0.18, 0.82):
                base = segment.point_at(fraction)
                centre = (
                    base[0] + segment.inward[0] * offset,
                    base[1] + segment.inward[1] * offset,
                )
                footprint = _footprint(item, centre, segment.rotation_deg)
                if self.fits(footprint):
                    return self.commit(item, centre, segment.rotation_deg)
        return None

    def repeat_along_wall(self, item: Item, count: int) -> list[Placement]:
        """Редица еднакви модули — кухненският блок."""
        placed = []
        for segment in self.segments:
            usable = segment.length - 2 * WALL_GAP_MM
            fit = min(count, int(usable // item.width_mm))
            if fit < 2:
                continue
            offset = item.depth_mm / 2 + WALL_GAP_MM
            span = fit * item.width_mm
            start = (segment.length - span) / 2
            for index in range(fit):
                along = (start + item.width_mm * (index + 0.5)) / segment.length
                base = segment.point_at(along)
                centre = (
                    base[0] + segment.inward[0] * offset,
                    base[1] + segment.inward[1] * offset,
                )
                if self.fits(_footprint(item, centre, segment.rotation_deg)):
                    placed.append(self.commit(item, centre, segment.rotation_deg))
            if placed:
                return placed
        return placed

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
        """Срещу нещо друго — телевизорът срещу дивана."""
        anchor = self.by_category.get(category)
        if anchor is None:
            return self.against_wall(item)
        angle = math.radians(anchor.rotation_deg + 90)
        target = (math.cos(angle), math.sin(angle))
        # стената, чиято нормала сочи най-обратно на посоката на дивана
        ranked = sorted(
            self.segments,
            key=lambda s: s.inward[0] * target[0] + s.inward[1] * target[1],
        )
        for segment in ranked:
            if segment.length < item.width_mm + 2 * WALL_GAP_MM:
                continue
            offset = item.depth_mm / 2 + WALL_GAP_MM
            centre = (
                segment.midpoint[0] + segment.inward[0] * offset,
                segment.midpoint[1] + segment.inward[1] * offset,
            )
            if self.fits(_footprint(item, centre, segment.rotation_deg)):
                return self.commit(item, centre, segment.rotation_deg)
        return None

    def beside(self, item: Item, category: str, sides: int = 2) -> list[Placement]:
        anchor = self.by_category.get(category)
        if anchor is None:
            return []
        angle = math.radians(anchor.rotation_deg)
        placed = []
        for sign in (-1, 1)[:sides]:
            gap = 900.0 + item.width_mm / 2
            centre = (
                anchor.centre_mm[0] + math.cos(angle) * gap * sign,
                anchor.centre_mm[1] + math.sin(angle) * gap * sign,
            )
            if self.fits(_footprint(item, centre, anchor.rotation_deg)):
                placed.append(self.commit(item, centre, anchor.rotation_deg))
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
            offset = item.depth_mm / 2 + WALL_GAP_MM
            edge = (WALL_GAP_MM + item.width_mm / 2) / segment.length
            for fraction in (edge, 1 - edge):
                base = segment.point_at(fraction)
                centre = (base[0] + segment.inward[0] * offset,
                          base[1] + segment.inward[1] * offset)
                if self.fits(_footprint(item, centre, segment.rotation_deg)):
                    return self.commit(item, centre, segment.rotation_deg)
        return None

    def on_top_of(self, item: Item, category: str) -> Placement | None:
        """Слага предмета върху друг — телевизора върху шкафа.

        Телевизорът, опрян на стената, изглежда сякаш виси на нея. На
        практика стои върху нещо, затова тръгва от шкафа: ако такъв няма,
        пада обратно към стената.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return self.against_wall(item)
        base = self.catalogue.get(anchor.item_id)
        return self.commit(item, anchor.centre_mm, anchor.rotation_deg,
                           elevation=base.height_mm)

    def above(self, item: Item, category: str, gap_mm: float = 250.0) -> Placement | None:
        """Окачва предмет над друг — огледалото над мивката."""
        anchor = self.by_category.get(category)
        if anchor is None:
            return None
        base = self.catalogue.get(anchor.item_id)
        return self.commit(item, anchor.centre_mm, anchor.rotation_deg,
                           elevation=base.height_mm + gap_mm)

    def on_wall(self, item: Item, height_mm: float = 1500.0) -> Placement | None:
        """Окачва на стена: центърът на предмета застава на дадена височина.

        Не заема под, затова не пречи на мебелите — но все пак се проверява
        дали стената е достатъчно дълга, за да не излезе картината зад ъгъла.
        """
        for segment in self.segments:
            if segment.length < item.width_mm + 2 * WALL_GAP_MM:
                continue
            offset = item.depth_mm / 2 + 10.0
            base = segment.midpoint
            centre = (base[0] + segment.inward[0] * offset,
                      base[1] + segment.inward[1] * offset)
            if self.room.polygon.contains(_footprint(item, centre, segment.rotation_deg)):
                return self.commit(item, centre, segment.rotation_deg,
                                   elevation=max(0.0, height_mm - item.height_mm / 2))
        return None

    # --- композиция ------------------------------------------------------
    #
    # Дотук всяко правило слагаше по един предмет на разумно място.
    # Разликата между подредена и обзаведена стая обаче не е в местата, а
    # в **групите**: килимът лежи под цялата седяща група, полилеят виси
    # над масата, картините са три и правят една композиция, аплиците са
    # два и са симетрични, възглавниците са няколко. Оттук нататък са
    # правилата, които работят с групи.

    def _към_стената(self, anchor: Placement) -> tuple[float, float]:
        """Единичен вектор от предмета към стената, до която той стои.

        Посоката „навътре в стаята" не се пази в разположението, но се
        възстановява: от двата перпендикуляра на стената верният е онзи,
        който сочи към вътрешността. Обратният му води до стената.
        """
        ъгъл = math.radians(anchor.rotation_deg)
        перпендикуляр = (-math.sin(ъгъл), math.cos(ъгъл))
        вътре = self.room.polygon.representative_point()
        към_центъра = (вътре.x - anchor.centre_mm[0], вътре.y - anchor.centre_mm[1])
        знак = 1.0 if (перпендикуляр[0] * към_центъра[0]
                       + перпендикуляр[1] * към_центъра[1]) >= 0 else -1.0
        return (-перпендикуляр[0] * знак, -перпендикуляр[1] * знак)

    def over(self, item: Item, category: str, ceiling_mm: float) -> Placement | None:
        """Окачва на тавана **над** друг предмет, не в центъра на стаята.

        Полилеят над холната маса е това, което прави седящата група
        група. Увиснал в средата на помещението, той не се отнася до
        нищо.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return self.ceiling(item, ceiling_mm)
        return self.commit(item, anchor.centre_mm, 0,
                           elevation=ceiling_mm - item.height_mm)

    def row_on_wall(self, item: Item, category: str, height_mm: float = 1550.0,
                    count: int = 3) -> list[Placement]:
        """Няколко еднакви неща в редица по стената зад друг предмет.

        Триптихът над дивана е една композиция, не три картини. Затова се
        мерят от центъра на дивана и се раздалечават на равни стъпки — а
        не всяка си търси място самостоятелно.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            единична = self.on_wall(item, height_mm)
            return [единична] if единична else []
        ъгъл = math.radians(anchor.rotation_deg)
        към_стената = self._към_стената(anchor)
        база = self.catalogue.get(anchor.item_id)
        отстъп = база.depth_mm / 2 + item.depth_mm / 2
        стъпка = item.width_mm + 60.0
        placed = []
        for номер in range(count):
            дял = номер - (count - 1) / 2
            centre = (anchor.centre_mm[0] + math.cos(ъгъл) * стъпка * дял
                      + към_стената[0] * отстъп,
                      anchor.centre_mm[1] + math.sin(ъгъл) * стъпка * дял
                      + към_стената[1] * отстъп)
            placed.append(self.commit(item, centre, anchor.rotation_deg,
                                      elevation=height_mm - item.height_mm / 2))
        return placed

    def flanking(self, item: Item, category: str, height_mm: float = 1600.0,
                 spread_mm: float = 0.0) -> list[Placement]:
        """Двойка предмети, симетрично отляво и отдясно на друг.

        Аплиците са два. Един аплик изглежда като забравен.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return []
        база = self.catalogue.get(anchor.item_id)
        ъгъл = math.radians(anchor.rotation_deg)
        към_стената = self._към_стената(anchor)
        отстъп = база.depth_mm / 2 + item.depth_mm / 2
        разстояние = spread_mm or (база.width_mm / 2 + 320.0)
        placed = []
        for знак in (-1, 1):
            centre = (anchor.centre_mm[0] + math.cos(ъгъл) * разстояние * знак
                      + към_стената[0] * отстъп,
                      anchor.centre_mm[1] + math.sin(ъгъл) * разстояние * знак
                      + към_стената[1] * отстъп)
            placed.append(self.commit(item, centre, anchor.rotation_deg,
                                      elevation=height_mm - item.height_mm / 2))
        return placed

    def scatter_on(self, item: Item, category: str, count: int = 3) -> list[Placement]:
        """Възглавници по дивана: облегнати назад, разпределени по дължина."""
        anchor = self.by_category.get(category)
        if anchor is None:
            return []
        база = self.catalogue.get(anchor.item_id)
        ъгъл = math.radians(anchor.rotation_deg)
        към_стената = self._към_стената(anchor)
        # Възглавницата лежи **пред** облегалката, върху седалката. Мерена
        # само от средата на дивана, тя потъваше в облегалката и не се
        # виждаше. Облегалката на нашия диван е дълбока към 34 см — оттам
        # е отстъпът.
        назад = max(60.0, база.depth_mm / 2 - 340.0)
        СЕДАЛКА = 450.0
        поле = база.width_mm - item.width_mm - 360.0
        placed = []
        for номер in range(count):
            дял = 0.0 if count == 1 else (номер / (count - 1) - 0.5)
            centre = (anchor.centre_mm[0] + math.cos(ъгъл) * поле * дял
                      + към_стената[0] * назад,
                      anchor.centre_mm[1] + math.sin(ъгъл) * поле * дял
                      + към_стената[1] * назад)
            placed.append(self.commit(item, centre, anchor.rotation_deg,
                                      elevation=СЕДАЛКА))
        return placed

    def angled_to(self, item: Item, category: str) -> Placement | None:
        """Кресло, обърнато към седящата група, а не свито в ъгъла.

        Дотук креслото ходеше в `corner` и заставаше в най-далечния край
        на стаята — предмет сам за себе си. Фотьойлът обаче е част от
        групата: стои отстрани на дивана, изтеглен напред и обърнат към
        него, така че двете седалки да се гледат.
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
                # 45°, не 90°: така креслото гледа и към дивана, и към
                # средата на стаята. Обърнато напречно, то сочи към
                # стената и стаята се разпада на две.
                въртене = anchor.rotation_deg - 45 * знак
                if self.fits(_footprint(item, centre, въртене)):
                    return self.commit(item, centre, въртене)
        return self.corner(item)

    def drape_on(self, item: Item, category: str) -> Placement | None:
        """Одеяло, метнато на единия край на дивана."""
        anchor = self.by_category.get(category)
        if anchor is None:
            return None
        база = self.catalogue.get(anchor.item_id)
        ъгъл = math.radians(anchor.rotation_deg)
        встрани = база.width_mm / 2 - item.width_mm / 2 - 120.0
        centre = (anchor.centre_mm[0] + math.cos(ъгъл) * встрани,
                  anchor.centre_mm[1] + math.sin(ъгъл) * встрани)
        return self.commit(item, centre, anchor.rotation_deg, elevation=470.0)

    def under(self, item: Item, category: str, forward_mm: float = 500.0):
        """Килим под цялата седяща група, не „пред дивана".

        Килимът е онова, което държи групата заедно: тръгва изпод
        предните крака на дивана и стига отвъд холната маса. Затова се
        мери от дивана и се изтегля навътре в стаята.
        """
        anchor = self.by_category.get(category)
        if anchor is None:
            return self.centre(item)
        към_стената = self._към_стената(anchor)
        база = self.catalogue.get(anchor.item_id)
        # Пробва се от най-изтеглено към най-прибрано: в тесен коридор
        # килимът не може да излезе колкото в хол, но и там има място,
        # ако застане плътно под мебелта.
        for навън in (forward_mm, forward_mm / 2, 0.0):
            навътре = база.depth_mm / 2 + навън
            centre = (anchor.centre_mm[0] - към_стената[0] * навътре,
                      anchor.centre_mm[1] - към_стената[1] * навътре)
            for въртене in (anchor.rotation_deg, anchor.rotation_deg + 90):
                отпечатък = _footprint(item, centre, въртене)
                if self.room.polygon.buffer(-1).contains(отпечатък):
                    return self.commit(item, centre, въртене)
        return None

    def on_window(self, item: Item, ceiling_mm: float,
                  kind: str = "curtain") -> list[Placement]:
        """Закача по един на всеки прозорец в стаята.

        Завесата виси от малко под тавана до пода и застава пред отвора;
        щората стои в самия отвор, под горния му ръб. Затова височината
        не е една и съща за двете, а се мери от различно място.
        """
        placed = []
        for прозорец in self.windows:
            отстояние = прозорец["лице"] + item.depth_mm / 2 + 40.0
            основа = (прозорец["centre"][0] + прозорец["inward"][0] * отстояние,
                      прозорец["centre"][1] + прозорец["inward"][1] * отстояние)
            ако_завеса = kind == "curtain"
            горе = (ceiling_mm - 150.0) if ако_завеса else прозорец["head"]
            elevation = max(0.0, горе - item.height_mm)

            # Прозорец до ъгъла: центрирана на него, завесата минава през
            # стената. Плъзга се по стената, докато влезе — точно както
            # виси и в действителност, изтеглена встрани от отвора.
            ъгъл = math.radians(прозорец["rotation"])
            запас = max(0.0, (item.width_mm - прозорец["width"]) / 2 + 100.0)
            for изместване in (0.0, запас, -запас, запас * 2, -запас * 2):
                centre = (основа[0] + math.cos(ъгъл) * изместване,
                          основа[1] + math.sin(ъгъл) * изместване)
                if self.room.polygon.buffer(-1).contains(
                        _footprint(item, centre, прозорец["rotation"])):
                    placed.append(self.commit(item, centre, прозорец["rotation"],
                                              elevation=elevation))
                    break
        return placed

    def centre(self, item: Item) -> Placement | None:
        point = self.room.polygon.representative_point()
        if self.fits(_footprint(item, (point.x, point.y), 0)):
            return self.commit(item, (point.x, point.y), 0)
        return None

    def ceiling(self, item: Item, height_mm: float) -> Placement:
        point = self.room.polygon.representative_point()
        return self.commit(item, (point.x, point.y), 0,
                           elevation=height_mm - item.height_mm)

    def around(self, item: Item, category: str, count: int = 4) -> list[Placement]:
        anchor = self.by_category.get(category)
        if anchor is None:
            return []
        anchor_item = self.catalogue.get(anchor.item_id)
        placed = []
        radius = max(anchor_item.width_mm, anchor_item.depth_mm) / 2 + item.depth_mm / 2 + 60
        for index in range(count):
            angle = math.radians(90 * index)
            centre = (anchor.centre_mm[0] + math.cos(angle) * radius,
                      anchor.centre_mm[1] + math.sin(angle) * radius)
            rotation = math.degrees(angle) + 90
            if self.fits(_footprint(item, centre, rotation)):
                placed.append(self.commit(item, centre, rotation))
        return placed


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


def furnish_room(furnisher: RoomFurnisher, recipe, ceiling_mm: float = 2700.0) -> None:
    """Прилага правилата за едно помещение върху вече готов мебелировач.

    Извадено отделно, защото го ползва и разполагането с ИИ: там
    правилото поема предметите, които ИИ не е разположил или чието
    предложение не е минало проверката.
    """
    for item, rule, argument in recipe:
        if item is None:
            continue
        if rule == "against_wall":
            furnisher.against_wall(item)
        elif rule == "repeat_along_wall":
            furnisher.repeat_along_wall(item, int(argument))
        elif rule == "in_front_of":
            furnisher.in_front_of(item, str(argument))
        elif rule == "opposite":
            furnisher.opposite(item, str(argument))
        elif rule == "on_top_of":
            furnisher.on_top_of(item, str(argument))
        elif rule == "beside":
            furnisher.beside(item, str(argument))
        elif rule == "next_to":
            furnisher.beside(item, str(argument), sides=1)
        elif rule == "above":
            furnisher.above(item, str(argument))
        elif rule == "on_wall":
            furnisher.on_wall(item, float(argument))
        elif rule == "corner":
            furnisher.corner(item)
        elif rule == "centre":
            furnisher.centre(item)
        elif rule == "around":
            furnisher.around(item, str(argument))
        elif rule == "ceiling":
            furnisher.ceiling(item, ceiling_mm)
        # правилата за композиция
        elif rule == "over":
            furnisher.over(item, str(argument), ceiling_mm)
        elif rule == "row_on_wall":
            върху, височина, брой = argument
            furnisher.row_on_wall(item, върху, височина, брой)
        elif rule == "flanking":
            върху, височина = argument
            furnisher.flanking(item, върху, височина)
        elif rule == "scatter_on":
            върху, брой = argument
            furnisher.scatter_on(item, върху, брой)
        elif rule == "drape_on":
            furnisher.drape_on(item, str(argument))
        elif rule == "under":
            furnisher.under(item, str(argument))
        elif rule == "on_window":
            furnisher.on_window(item, ceiling_mm, str(argument))
        elif rule == "angled_to":
            furnisher.angled_to(item, str(argument))


def furnish(project: Project, catalogue: Catalogue, style: str = "",
            sources: set[str] | None = None) -> list[Placement]:
    """Обзавежда целия апартамент в даден стил.

    `sources` ограничава кои модели влизат — ползва се, за да се види
    какво дава само една част от каталога.
    """
    placements: list[Placement] = []
    for room in detect_rooms(project):
        recipe = RECIPES.get(room_kind(room.name), [])
        if not recipe:
            continue
        furnisher = RoomFurnisher(room, _blocked_zones(project, room), catalogue,
                                  style, _windows_of(project, room))
        furnish_room(
            furnisher,
            [(pick(catalogue, category, style, sources), rule, argument)
             for category, rule, argument in recipe],
            project.ceiling_mm,
        )
        placements.extend(furnisher.placements)
    return placements
