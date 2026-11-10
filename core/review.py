"""Проверката на разчетения план от човека — преди 3D модела.

Gemini греши: пропусната стена, врата на грешното място, стая без име или с
грешна площ. Затова след разчитането обработката спира на етап „преглед“ и
таблото показва разпознатото върху самия чертеж; човекът поправя, добавя или
трие и чак после потвърждава строежа (server.py).

Файловете в папката на плана:

    input.*          каченият чертеж — не се пипа
    plan-read.json   планът, както го разчете системата — не се пипа
    plan.json        текущият план: в началото копие на plan-read.json, после —
                     каквото човекът е запазил („Запази“ или „Потвърди“)
    review.json      как пикселите на чертежа стават милиметри (mm_per_px,
                     origin_px), бележките и мащабът от разчитането

Пикселите → милиметри както в core/calibrate.Calibration.to_mm:
x_mm = (x_px − ox) · k, y_mm = (oy − y_px) · k — оста Y е обърната.

Тук нищо не се досъздава само: затварянето на пропуски (core/topology.close_gaps)
е минало при разчитането. Изтрита от човека стена не се връща; пипат се само
краищата на стените, които са на по-малко от 2 см от друга стена — за да се
затвори стаята, която човекът очевидно е затворил с мишката.
"""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

from pydantic import ValidationError
from shapely.geometry import LineString, Point

from core.schema import Opening, Project, Room, Wall

ПРИЛЕПВАНЕ_MM = 20.0         # краища на стени по-близо от това се събират в една точка
ПРЕСИЧАНЕ_MM = 1.0           # колко минава краят зад стената, за да се пресекат наистина
МАКС = {"walls": 400, "openings": 400, "rooms": 100}


class ReviewError(ValueError):
    """Планът от таблото не става — съобщението е за човека."""


# --- файловете ------------------------------------------------------------------

def save_reading(folder: Path, project: Project, mm_per_px: float, origin_px: tuple[float, float],
                 warnings: list[str], calibration: dict, image: str) -> None:
    """След разчитането: записва разчетеното (plan-read.json, не се пипа после),
    текущия план (plan.json) и преобразуването пиксели ↔ милиметри."""
    текст = project.model_dump_json(indent=2, exclude_none=True)
    _write(folder / "plan-read.json", текст)
    _write(folder / "plan.json", текст)
    _write(folder / "review.json", json.dumps({
        "image": image, "mm_per_px": mm_per_px, "mm_per_px_read": mm_per_px,
        "origin_px": list(origin_px), "warnings": warnings, "calibration": calibration,
        "edited": False}, ensure_ascii=False, indent=2))


def load(folder: Path) -> dict:
    """Всичко за редактора: чертежът, преобразуването, текущият план и стаите му."""
    сведения = _info(folder)
    project = Project.model_validate_json((folder / "plan.json").read_text(encoding="utf-8"))
    return {"image": сведения["image"], "mm_per_px": сведения["mm_per_px"],
            "mm_per_px_read": сведения.get("mm_per_px_read", сведения["mm_per_px"]),
            "origin_px": сведения["origin_px"], "warnings": сведения.get("warnings", []),
            "calibration": сведения.get("calibration", {}),
            "edited": bool(сведения.get("edited")), "plan": json.loads(project.model_dump_json(exclude_none=True)),
            "check": check(project)}


def save(folder: Path, project: Project, mm_per_px: float | None = None) -> dict:
    """Записва поправения план (само при действие на човека) и връща проверката му."""
    сведения = _info(folder)
    project = normalize(project)
    _write(folder / "plan.json", project.model_dump_json(indent=2, exclude_none=True))
    if mm_per_px is not None:
        сведения["mm_per_px"] = mm_per_px
    сведения["edited"] = True
    _write(folder / "review.json", json.dumps(сведения, ensure_ascii=False, indent=2))
    return {"plan": json.loads(project.model_dump_json(exclude_none=True)), "check": check(project),
            "mm_per_px": сведения["mm_per_px"]}


def reset(folder: Path) -> dict:
    """„Върни разчетеното“ — plan.json отново е копие на plan-read.json."""
    сведения = _info(folder)
    shutil.copyfile(folder / "plan-read.json", folder / "plan.json")
    сведения["mm_per_px"] = сведения.get("mm_per_px_read", сведения["mm_per_px"])
    сведения["edited"] = False
    _write(folder / "review.json", json.dumps(сведения, ensure_ascii=False, indent=2))
    return load(folder)


def warnings_and_calibration(folder: Path) -> tuple[list[str], dict]:
    """За резултата след строежа — бележките и мащабът от разчитането."""
    сведения = _info(folder)
    return list(сведения.get("warnings", [])), dict(сведения.get("calibration", {}))


def _info(folder: Path) -> dict:
    try:
        return json.loads((folder / "review.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ReviewError("този план няма разчитане за проверка") from None


def _write(path: Path, text: str) -> None:
    временен = path.with_suffix(path.suffix + ".tmp")
    временен.write_text(text, encoding="utf-8")
    временен.replace(path)


# --- планът от таблото ------------------------------------------------------------

def parse(data: object, name: str) -> Project:
    """JSON от редактора → Project; грешките са на езика на човека."""
    if not isinstance(data, dict):
        raise ReviewError("лош план")
    for ключ, предел in МАКС.items():
        стойност = data.get(ключ, [])
        if not isinstance(стойност, list):
            raise ReviewError("лош план")
        if len(стойност) > предел:
            raise ReviewError(f"твърде много елементи в плана ({ключ} > {предел})")
    if not data.get("walls"):
        raise ReviewError("Планът няма нито една стена.")
    try:
        ceiling = float(data.get("ceiling_mm") or 2700)
    except (TypeError, ValueError):
        raise ReviewError("лоша височина на тавана") from None
    if not 2000 <= ceiling <= 6000:
        raise ReviewError("височината на тавана трябва да е между 2000 и 6000 mm")
    try:
        walls = [Wall(id=_id(w.get("id")), start=_point(w.get("start")), end=_point(w.get("end")),
                      thickness_mm=_number(w.get("thickness_mm", 120), 40, 800, "дебелината на стена"),
                      exterior=bool(w.get("exterior", False)))
                 for w in data["walls"]]
        rooms = [Room(id=_id(r.get("id")), name=_name(r.get("name")), marker=_point(r.get("marker")),
                      stated_area_m2=(None if r.get("stated_area_m2") in (None, "")
                                      else _number(r.get("stated_area_m2"), 0.5, 1000, "площта на стая")))
                 for r in data.get("rooms", [])]
        openings = [Opening(id=_id(o.get("id")), kind=o.get("kind"), wall_id=_id(o.get("wall_id")),
                            offset_mm=_number(o.get("offset_mm"), 0, 100_000, "мястото на отвор"),
                            width_mm=_number(o.get("width_mm"), 300, 6000, "ширината на отвор"),
                            height_mm=_number(o.get("height_mm"), 300, 3000, "височината на отвор"),
                            sill_mm=_number(o.get("sill_mm", 0), 0, 2000, "перваза на прозорец"))
                    for o in data.get("openings", [])]
    except AttributeError:
        raise ReviewError("лош план") from None
    except ValidationError as error:
        raise ReviewError(_first_error(error)) from None
    for вид, списък in (("стени", walls), ("отвори", openings), ("помещения", rooms)):
        ids = [x.id for x in списък]
        if len(ids) != len(set(ids)):
            raise ReviewError(f"повтарящ се номер сред {вид}")
    try:
        return Project(name=name, ceiling_mm=ceiling, walls=walls, openings=openings, rooms=rooms)
    except ValidationError as error:
        raise ReviewError(_first_error(error)) from None


def _id(value) -> str:
    текст = str(value or "").strip()
    if not (1 <= len(текст) <= 24) or not all(c.isalnum() or c in "-_" for c in текст):
        raise ReviewError("лош номер на елемент")
    return текст


def _name(value) -> str:
    текст = " ".join(str(value or "").split())
    if not текст:
        raise ReviewError("Всяко помещение трябва да има име.")
    if len(текст) > 60:
        raise ReviewError("Името на помещение е до 60 знака.")
    return текст


def _number(value, low: float, high: float, what: str) -> float:
    try:
        число = float(value)
    except (TypeError, ValueError):
        raise ReviewError(f"{what} трябва да е число") from None
    if not math.isfinite(число) or not low <= число <= high:
        raise ReviewError(f"{what} трябва да е между {low:g} и {high:g}")
    return round(число, 1)


def _point(value) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ReviewError("лоша точка в плана")
    x, y = (_number(v, -1_000_000, 1_000_000, "координата") for v in value)
    return (x, y)


def _first_error(error: ValidationError) -> str:
    съобщение = error.errors()[0].get("msg", "лош план")
    return съобщение.removeprefix("Value error, ")


# --- краищата на стените ------------------------------------------------------------

def normalize(project: Project, tol: float = ПРИЛЕПВАНЕ_MM) -> Project:
    """Краищата, които човекът е сложил „до“ друга стена, стават наистина там.

    * краища на различни стени на по-малко от ``tol`` един от друг — една точка;
    * край на по-малко от ``tol`` от средата на друга стена (Т-образна среща) —
      проектира се върху нея и минава ПРЕСИЧАНЕ_MM зад оста, за да се пресекат
      линиите (иначе стаята остава отворена с половин милиметър).

    Мястото на отворите се пази: ако началото на стената се премести, отместването
    им се поправя със същото разстояние по стената."""
    walls = [list(map(list, (w.start, w.end))) for w in project.walls]
    # 1. близките краища — в една точка (средната им)
    краища = [(i, j) for i in range(len(walls)) for j in (0, 1)]
    видяни: set = set()
    for i, j in краища:
        if (i, j) in видяни:
            continue
        група = [(a, b) for a, b in краища
                 if (a, b) not in видяни and math.dist(walls[a][b], walls[i][j]) <= tol]
        if len(група) > 1:
            cx = sum(walls[a][b][0] for a, b in група) / len(група)
            cy = sum(walls[a][b][1] for a, b in група) / len(група)
            for a, b in група:
                walls[a][b] = [round(cx, 1), round(cy, 1)]
        видяни.update(група)
    # 2. край до средата на друга стена — върху нея и малко зад нея
    for i, wall in enumerate(walls):
        for j in (0, 1):
            p = Point(wall[j])
            if any(math.dist(wall[j], other[k]) <= tol for n, other in enumerate(walls) if n != i for k in (0, 1)):
                continue
            for n, other in enumerate(walls):
                if n == i:
                    continue
                линия = LineString(other)
                if линия.length < 1 or линия.distance(p) > tol:
                    continue
                стъпка = линия.project(p)
                if стъпка <= tol or стъпка >= линия.length - tol:
                    continue
                върху = линия.interpolate(стъпка)
                друг = wall[1 - j]
                dx, dy = върху.x - друг[0], върху.y - друг[1]
                дължина = math.hypot(dx, dy)
                if дължина < 1:
                    continue
                wall[j] = [round(върху.x + dx / дължина * ПРЕСИЧАНЕ_MM, 1),
                           round(върху.y + dy / дължина * ПРЕСИЧАНЕ_MM, 1)]
                break
    нови_стени, отместване, махнати = [], {}, set()
    for стара, (start, end) in zip(project.walls, walls):
        if math.dist(start, end) < 1:
            махнати.add(стара.id)
            continue
        нова = стара.model_copy(update={"start": tuple(start), "end": tuple(end)})
        (x1, y1), (x2, y2) = стара.start, стара.end
        дължина = math.hypot(x2 - x1, y2 - y1) or 1.0
        посока = ((x2 - x1) / дължина, (y2 - y1) / дължина)
        отместване[стара.id] = (стара.start[0] - start[0]) * посока[0] + (стара.start[1] - start[1]) * посока[1]
        нови_стени.append(нова)
    отвори = [o.model_copy(update={"offset_mm": round(max(0.0, o.offset_mm + отместване.get(o.wall_id, 0.0)), 1)})
              for o in project.openings if o.wall_id not in махнати]
    return project.model_copy(update={"walls": нови_стени, "openings": отвори})


# --- проверката ------------------------------------------------------------------------

def check(project: Project) -> dict:
    """Какво става от плана: стаите с площта им и всичко, което пречи на строежа.

    За разлика от core.geometry.detect_rooms не спира на първата незатворена
    стая — казва за всяка какво ѝ е, за да може човекът да ги поправи наведнъж."""
    from core.geometry import _largest_part, _split_shared, centerline_faces, wall_solid
    from core.topology import _dangling

    проблеми: list[dict] = []
    стаи: list[dict] = []
    try:
        лица = _split_shared(centerline_faces(project), project.rooms)
        твърдо = wall_solid(project)
    except Exception:                      # счупена геометрия — казва се, не се срива
        лица, твърдо = [], None
        проблеми.append({"kind": "geometry", "text": "Стените се застъпват така, че стаите не могат да се изчислят."})
    for room in project.rooms:
        запис = {"id": room.id, "name": room.name, "stated_area_m2": room.stated_area_m2,
                 "area_m2": None, "polygon": None, "error": None}
        лице = next((f for f in лица if f.contains(Point(room.marker))), None)
        if лице is None:
            запис["error"] = "open"
            проблеми.append({"kind": "room", "id": room.id,
                             "text": f"„{room.name}“ не е затворено от стени — добавете липсващата стена "
                                     "или преместете точката на помещението вътре в него."})
        else:
            чисто = _largest_part(лице.difference(твърдо)) if твърдо is not None else None
            if чисто is None:
                запис["error"] = "solid"
                проблеми.append({"kind": "room", "id": room.id,
                                 "text": f"„{room.name}“ остава без светла площ — стените се застъпват."})
            else:
                запис["area_m2"] = round(чисто.area / 1e6, 2)
                запис["polygon"] = [[round(x, 1), round(y, 1)] for x, y in чисто.exterior.coords]
        стаи.append(запис)
    for стая in (s for s in стаи if s["area_m2"]):
        for друга in (s for s in стаи if s is not стая and s["polygon"] and s["area_m2"]):
            if стая["polygon"] == друга["polygon"] and стая["id"] < друга["id"]:
                проблеми.append({"kind": "room", "id": друга["id"],
                                 "text": f"„{стая['name']}“ и „{друга['name']}“ са в едно и също помещение "
                                         "— изтрийте едното или добавете стената между тях."})
    стени = {w.id: w for w in project.walls}
    for o in project.openings:
        стена = стени[o.wall_id]
        if o.offset_mm - o.width_mm / 2 < -1 or o.offset_mm + o.width_mm / 2 > стена.length_mm + 1:
            проблеми.append({"kind": "opening", "id": o.id,
                             "text": "Отвор излиза извън стената си — преместете го или го стеснете."})
    if not project.rooms:
        проблеми.append({"kind": "plan", "text": "Няма нито едно помещение — добавете поне едно."})
    висящи = [list(стена.end if край else стена.start) for стена, край in _dangling(project.walls)]
    return {"ok": not проблеми, "rooms": стаи, "problems": проблеми, "dangling": висящи,
            "area_m2": round(sum(s["area_m2"] or 0 for s in стаи), 2)}
