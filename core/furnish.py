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
    "living": [
        ("sofa", "against_wall", None),
        ("tv_stand", "opposite", "sofa"),
        ("tv", "on_top_of", "tv_stand"),
        ("rug", "in_front_of", "sofa"),
        ("coffee_table", "in_front_of", "sofa"),
        ("vase", "on_top_of", "coffee_table"),
        ("cabinet", "against_wall", None),
        ("books", "on_top_of", "cabinet"),
        ("armchair", "corner", None),
        ("side_table", "next_to", "armchair"),
        ("ottoman", "next_to", "sofa"),
        ("floor_lamp", "corner", None),
        ("plant", "corner", None),
        ("wall_art", "on_wall", 1500),
        ("ceiling_lamp", "ceiling", None),
    ],
    "bedroom": [
        ("bed", "against_wall", None),
        ("nightstand", "beside", "bed"),
        ("plant_small", "on_top_of", "nightstand"),
        ("wardrobe", "against_wall", None),
        ("desk", "against_wall", None),
        ("cabinet", "against_wall", None),
        ("wall_art", "on_wall", 1500),
        ("ceiling_lamp", "ceiling", None),
    ],
    "kitchen": [
        ("kitchen_run", "repeat_along_wall", 4),
        ("stove", "against_wall", None),
        ("fridge", "against_wall", None),
        ("dining_table", "centre", None),
        ("chair", "around", "dining_table"),
        ("plant_small", "corner", None),
        ("wall_art", "on_wall", 1500),
        ("ceiling_lamp", "ceiling", None),
    ],
    "hall": [
        ("shoe_rack", "against_wall", None),
        ("coat_rack", "corner", None),
        ("plant_small", "corner", None),
        ("mirror", "on_wall", 1450),
        ("ceiling_lamp", "ceiling", None),
    ],
    "bath": [
        ("toilet", "against_wall", None),
        ("sink", "against_wall", None),
        ("mirror", "above", "sink"),
        ("shower", "corner", None),
        ("washer", "against_wall", None),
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
                 style: str = ""):
        self.room = room
        self.catalogue = catalogue
        self.style = style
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

    Предпочита ред с **проверена цена**, за да излиза сметката с реални
    числа. Подредбата е устойчива, тоест при равни печели първият в
    каталога.

    `sources` ограничава избора до дадени източници на модели — например
    само направените от снимки. Няма ли такъв ред за тази категория,
    мястото остава празно.
    """
    options = catalogue.by_category(category, style or None)
    if sources is not None:
        options = [item for item in options if item.source in sources]
    if not options:
        return None

    def rank(item: Item) -> int:
        return 0 if item.product is not None and item.product.price is not None else 1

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
        furnisher = RoomFurnisher(room, _blocked_zones(project, room), catalogue, style)
        furnish_room(
            furnisher,
            [(pick(catalogue, category, style, sources), rule, argument)
             for category, rule, argument in recipe],
            project.ceiling_mm,
        )
        placements.extend(furnisher.placements)
    return placements
