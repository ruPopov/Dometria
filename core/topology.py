"""Затворен план: висящите краища на стените се свързват.

Разчетеният план (от Gemini, от чертеж на ръка, от снимка) често има
малки пропуски: късото парче стена при чупка на фасадата, стена, която
свършва на 30 см от съседната, две парчета по една линия около врата. Тогава
контурът е „отворен“ — стаите не се затварят и нито един маркер не попада
в помещение. Хората виждат затворен план; затова и тук:

1. **висящ край** е край на стена, който не опира в никоя друга стена;
2. два висящи края на до 1,5 м един от друг се свързват:
   * на една линия, един срещу друг — с парче стена и **проход** в него
     (празнината между тях на чертеж е врата или отвор, не стена);
   * иначе (чупка, стъпало) — с плътна стена: права, ако са на една
     хоризонтала/вертикала, или „Г“ — първо напряко на висящата стена,
     после по посоката на другата;
3. останал висящ край се продължава по посоката на стената до първата
   стена напред, ако е на до 1,5 м;
4. стая, чийто маркер остава извън всички стени (тераса или балкон само с
   парапет, надпис извън плана), се прескача с бележка — вместо целият
   план да се провали заради нея.

Всичко е в милиметри, върху ``core.schema.Project``; не иска картинка.
"""
from __future__ import annotations

import math

from shapely.geometry import LineString, Point

from core.schema import Opening, Project, Wall

MAX_GAP_MM = 1500.0          # по-далечни краища не се свързват — там наистина няма стена
MIN_PASSAGE_MM = 450.0       # по-тясна празнина по една линия е просто неточност — плътна стена


def _touches(point, walls, skip, tol) -> bool:
    p = Point(point)
    return any(w is not skip and LineString([w.start, w.end]).distance(p) <= tol for w in walls)


def _dangling(walls: list[Wall]) -> list[tuple[Wall, int]]:
    """(стена, 0 или 1) — краищата, които не опират в друга стена."""
    out = []
    for w in walls:
        tol = max(w.thickness_mm, 60.0)
        for i, point in enumerate((w.start, w.end)):
            if not _touches(point, walls, w, tol):
                out.append((w, i))
    return out


def _direction(w: Wall, end: int) -> tuple[float, float]:
    """Единичен вектор навън от края `end` по оста на стената."""
    (x1, y1), (x2, y2) = w.start, w.end
    d = math.hypot(x2 - x1, y2 - y1) or 1.0
    ux, uy = (x2 - x1) / d, (y2 - y1) / d
    return (ux, uy) if end == 1 else (-ux, -uy)


def close_gaps(project: Project) -> tuple[Project, list[str]]:
    walls = list(project.walls)
    openings = list(project.openings)
    notes: list[str] = []
    n = 0

    def нова(a, b, like: list[Wall]) -> Wall:
        nonlocal n
        n += 1
        return Wall(id=f"GAP{n}", start=tuple(a), end=tuple(b),
                    thickness_mm=min(w.thickness_mm for w in like),
                    exterior=all(w.exterior for w in like))

    # --- 2. двойки висящи краища ---
    висящи = _dangling(walls)
    used: set[int] = set()
    двойки = []
    for i, (wa, ea) in enumerate(висящи):
        for j, (wb, eb) in enumerate(висящи[i + 1:], start=i + 1):
            if wa is wb:
                continue
            pa, pb = (wa.start, wa.end)[ea], (wb.start, wb.end)[eb]
            d = math.dist(pa, pb)
            if d <= MAX_GAP_MM:
                двойки.append((d, i, j))
    for d, i, j in sorted(двойки):
        if i in used or j in used:
            continue
        used |= {i, j}
        (wa, ea), (wb, eb) = висящи[i], висящи[j]
        pa, pb = (wa.start, wa.end)[ea], (wb.start, wb.end)[eb]
        da, db = _direction(wa, ea), _direction(wb, eb)
        vx, vy = pb[0] - pa[0], pb[1] - pa[1]
        tol = max(wa.thickness_mm, wb.thickness_mm, 60.0)
        една_линия = (da[0] * db[0] + da[1] * db[1] < -0.98          # гледат се една друга
                      and vx * da[0] + vy * da[1] > 0                  # другата е напред
                      and abs(vx * da[1] - vy * da[0]) <= tol)         # почти на една линия
        вертикална = lambda d: abs(d[1]) > 0.98
        хоризонтална = lambda d: abs(d[0]) > 0.98
        if една_линия and d >= MIN_PASSAGE_MM:
            # една срещу друга по една линия: празнината е отвор — стена с проход
            w = нова(pa, pb, [wa, wb])
            walls.append(w)
            openings.append(Opening(id=f"{w.id}_P", kind="passage", wall_id=w.id, offset_mm=d / 2,
                                    width_mm=max(d - 2.0, 1.0), height_mm=2100.0, sill_mm=0.0))
            notes.append(f"стени {wa.id} и {wb.id} — свързани с проход {d / 1000:.2f} м")
        elif една_линия or abs(vx) < 1.0 or abs(vy) < 1.0 or not (
                (вертикална(da) or хоризонтална(da)) and (вертикална(db) or хоризонтална(db))):
            walls.append(нова(pa, pb, [wa, wb]))
            notes.append(f"стени {wa.id} и {wb.id} — затворена празнина {d / 1000:.2f} м")
        else:
            # чупка: перпендикулярни — до пресечката на двете линии; успоредни
            # (стъпало във фасадата) — напряко до линията на другата, после по нея
            if вертикална(da) and хоризонтална(db):
                corner = (pa[0], pb[1])
            elif хоризонтална(da) and вертикална(db):
                corner = (pb[0], pa[1])
            elif вертикална(da):
                corner = (pb[0], pa[1])
            else:
                corner = (pa[0], pb[1])
            for a_, b_ in ((pa, corner), (corner, pb)):
                if math.dist(a_, b_) > 1.0:
                    walls.append(нова(a_, b_, [wa, wb]))
            notes.append(f"стени {wa.id} и {wb.id} — свързани при чупка на стената")

    # --- 3. останалите висящи — напред до първата стена ---
    for k, (w, end) in enumerate(висящи):
        if k in used:
            continue
        p = (w.start, w.end)[end]
        if _touches(p, walls, w, max(w.thickness_mm, 60.0)):
            continue
        ux, uy = _direction(w, end)
        лъч = LineString([p, (p[0] + ux * MAX_GAP_MM, p[1] + uy * MAX_GAP_MM)])
        best = None
        for other in walls:
            if other is w:
                continue
            hit = лъч.intersection(LineString([other.start, other.end]))
            if hit.is_empty or hit.geom_type != "Point":
                continue
            dist = math.dist(p, (hit.x, hit.y))
            if dist > 1.0 and (best is None or dist < best[0]):
                best = (dist, (hit.x, hit.y))
        if best:
            walls.append(нова(p, best[1], [w]))
            notes.append(f"стена {w.id} — продължена {best[0] / 1000:.2f} м до съседната")

    if not notes:
        return project, []
    return project.model_copy(update={"walls": walls, "openings": openings}), notes


def drop_outside_rooms(project: Project) -> tuple[Project, list[str]]:
    """Стаите, чийто маркер е извън всички стени — без тях, с бележка."""
    from core.geometry import centerline_faces

    faces = centerline_faces(project)
    вътре, бележки = [], []
    for room in project.rooms:
        if any(f.contains(Point(room.marker)) for f in faces):
            вътре.append(room)
        else:
            бележки.append(f"„{room.name}“ е извън стените (тераса или балкон само с парапет?) — не е построено")
    if not бележки:
        return project, []
    return project.model_copy(update={"rooms": вътре}), бележки


STRAIGHTEN_DEG = 7.0         # чертеж на ръка: стена до 7° от хоризонтала/вертикала е права


def straighten(raw):
    """Стени, начертани на ръка „почти“ хоризонтално или вертикално, стават
    точно такива (около средата си). Истински наклонените (над 7°) — не."""
    стени, промени = [], 0
    for w in raw.walls:
        a, b = w.start_px, w.end_px
        dx, dy = b.x - a.x, b.y - a.y
        if dx == 0 and dy == 0:
            стени.append(w)
            continue
        ъгъл = math.degrees(math.atan2(abs(dy), abs(dx)))
        if 0 < ъгъл <= STRAIGHTEN_DEG:
            y = (a.y + b.y) / 2
            w = w.model_copy(update={"start_px": a.model_copy(update={"y": y}), "end_px": b.model_copy(update={"y": y})})
            промени += 1
        elif 90 - STRAIGHTEN_DEG <= ъгъл < 90:
            x = (a.x + b.x) / 2
            w = w.model_copy(update={"start_px": a.model_copy(update={"x": x}), "end_px": b.model_copy(update={"x": x})})
            промени += 1
        стени.append(w)
    return (raw.model_copy(update={"walls": стени}) if промени else raw), промени
