"""Разполагане на мебелите с Gemini, проверено с геометрия.

Правилата в `core/furnish.py` са надеждни, но глупави: слагат предмета до
първата стена, в която се вписва. ИИ вижда цялото помещение наведнъж —
къде са вратите, откъде влиза човек, кое срещу кое стои — и може да
подреди дневната смислено.

Затова тук ИИ **предлага**, а кодът **проверява**: всяко предложение се
вписва в истинската светла площ, не бива да застъпва вече поставена
мебел, нито зоната пред вратата. Отхвърленото предложение отстъпва на
правилото за същия предмет, така че резултатът никога не е по-лош от
детерминистичния, а обяснението на ИИ се пази за протокола.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from pydantic import BaseModel, Field
from shapely.geometry import Point

from core.catalogue import Catalogue
from core.furnish import (RECIPES, Placement, RoomFurnisher, _blocked_zones,
                          _footprint, furnish_room, pick, room_kind)
from core.geometry import detect_rooms
from core.schema import Project

# --- какво иска и какво връща ИИ -----------------------------------------


class AiPlacement(BaseModel):
    item_id: str = Field(description="id на предмета от подадения списък")
    x_mm: float = Field(description="център по X в милиметри, в координатите на чертежа")
    y_mm: float = Field(description="център по Y в милиметри")
    facing_deg: float = Field(
        description="накъде гледа лицето: 0 = към +Y, 90 = към -X, 180 = към -Y, 270 = към +X"
    )
    reason: str = Field(description="едно кратко изречение на български защо там")


class AiRoomLayout(BaseModel):
    room_id: str
    placements: list[AiPlacement]


class AiLayout(BaseModel):
    rooms: list[AiRoomLayout]


PROMPT = """Ти подреждаш мебели в апартамент. Работиш в милиметри, в
координатите на чертежа: X расте надясно, Y расте нагоре.

За всяко помещение получаваш:
- ъглите на светлата площ (вътре в стените),
- вратите и прозорците с центъра и широчината им,
- списък с предметите, които трябва да влязат, с размерите на стъпката им
  (широчина по лицето × дълбочина).

Върни за всеки предмет център и накъде гледа лицето му. Спазвай:
1. Целият предмет да е в светлата площ, с поне 20 мм луфт до стените.
2. Никакви застъпвания между предметите.
3. Пред всяка врата остава свободна ивица от поне 800 мм.
4. Диванът, креслото и столовете гледат навътре в стаята, не в стената.
5. Телевизорът стои срещу дивана, а холната маса — между тях.
6. Гардеробът, скринът и рафтовете опират с гърба си в стена.
7. Леглото опира с таблата в стена, с проход от поне 600 мм от едната страна.
8. Трапезните столове са около масата, обърнати към нея.

Пиши `reason` на български, кратко."""


@dataclass
class LayoutReport:
    """Колко предмета е разположил ИИ и какво е отпаднало."""

    from_ai: int = 0
    from_rules: int = 0
    rejected: list[tuple[str, str]] = None      # (предмет, защо)

    def __post_init__(self):
        if self.rejected is None:
            self.rejected = []

    @property
    def total(self) -> int:
        return self.from_ai + self.from_rules


# --- описание на помещението за ИИ ---------------------------------------


def room_brief(project: Project, room, items) -> dict:
    """Помещението и предметите в него, както ги вижда ИИ."""
    corners = [
        {"x_mm": round(x), "y_mm": round(y)}
        for x, y in list(room.polygon.exterior.coords)[:-1]
    ]
    openings = []
    for opening in project.openings:
        wall = project.wall_by_id(opening.wall_id)
        (x1, y1), (x2, y2) = wall.start, wall.end
        length = wall.length_mm or 1.0
        dx, dy = (x2 - x1) / length, (y2 - y1) / length
        cx, cy = x1 + dx * opening.offset_mm, y1 + dy * opening.offset_mm
        if room.polygon.buffer(400).contains(Point(cx, cy)):
            openings.append({"вид": "врата" if opening.kind != "window" else "прозорец",
                             "x_mm": round(cx), "y_mm": round(cy),
                             "широчина_mm": round(opening.width_mm)})
    return {
        "room_id": room.room_id,
        "име": room.name,
        "площ_m2": round(room.area_m2, 2),
        "ъгли": corners,
        "отвори": openings,
        "предмети": [
            {
                "item_id": item.id,
                "какво": item.name,
                "вид": item.category,
                "широчина_mm": round(item.footprint_mm[0]),
                "дълбочина_mm": round(item.footprint_mm[1]),
                "височина_mm": round(item.target_mm[2]),
            }
            for item in items
        ],
    }


def items_for(catalogue: Catalogue, room, style: str):
    """Предметите по рецептата за това помещение, без повторенията."""
    chosen, seen = [], set()
    for category, rule, argument in RECIPES.get(room_kind(room.name), []):
        item = pick(catalogue, category, style)
        if item is None or item.id in seen:
            continue
        seen.add(item.id)
        chosen.append((item, rule, argument))
    return chosen


def allowance(rule: str, argument) -> int:
    """По колко броя от един предмет има право да сложи ИИ.

    Столовете влизат по няколко — правилото ги повтаря само. Всичко
    останало е по един, за да не напълни ИИ стаята с дивани.
    """
    if rule in ("repeat_along_wall", "around"):
        try:
            return max(1, int(argument))
        except (TypeError, ValueError):
            return 4
    return 1


# --- същината -------------------------------------------------------------


def plan_layout(provider, project: Project, catalogue: Catalogue, style: str = "",
                cache=None) -> tuple[list[Placement], LayoutReport]:
    """Пита ИИ къде да застанат мебелите и проверява всяко предложение."""
    placements: list[Placement] = []
    report = LayoutReport()

    for room in detect_rooms(project):
        recipe = items_for(catalogue, room, style)
        if not recipe:
            continue
        furnisher = RoomFurnisher(room, _blocked_zones(project, room), catalogue, style)
        brief = room_brief(project, room, [item for item, _, _ in recipe])
        proposals = _ask(provider, brief, cache)

        limits = {item.id: allowance(rule, argument) for item, rule, argument in recipe}
        counts: dict[str, int] = {}
        for proposal in proposals:
            item = _item_of(catalogue, proposal.item_id, recipe)
            if item is None:
                report.rejected.append((proposal.item_id, "непознат предмет в отговора"))
                continue
            if counts.get(item.id, 0) >= limits[item.id]:
                report.rejected.append((item.id, "повече броеве, отколкото е предвидено"))
                continue
            centre = (proposal.x_mm, proposal.y_mm)
            rotation = proposal.facing_deg
            if not furnisher.fits(_footprint(item, centre, rotation)):
                report.rejected.append((item.id, "не се вписва — излиза или застъпва"))
                continue
            furnisher.commit(item, centre, rotation)
            counts[item.id] = counts.get(item.id, 0) + 1
            report.from_ai += 1

        # каквото ИИ не е разположил, го слага правилото
        rest = [(item, rule, argument) for item, rule, argument in recipe
                if not counts.get(item.id)]
        before = len(furnisher.placements)
        furnish_room(furnisher, rest, project.ceiling_mm)
        report.from_rules += len(furnisher.placements) - before

        placements.extend(furnisher.placements)
    return placements, report


def _item_of(catalogue: Catalogue, item_id: str, recipe):
    for item, _, _ in recipe:
        if item.id == item_id:
            return item
    return None


def _ask(provider, brief: dict, cache) -> list[AiPlacement]:
    """Едно запитване за едно помещение, с кеш — заявките се плащат."""
    payload = json.dumps(brief, ensure_ascii=False, sort_keys=True)
    key = None
    if cache is not None:
        key = cache.key("layout", provider.model, payload)
        stored = cache.get(key)
        if stored is not None:
            return [AiPlacement.model_validate(row) for row in stored["placements"]]

    answer = provider.ask([PROMPT, payload], AiRoomLayout, temperature=0.2)
    layout = AiRoomLayout.model_validate_json(answer)
    if cache is not None and key is not None:
        cache.put(key, {"placements": [p.model_dump() for p in layout.placements]})
    return layout.placements
