"""Стените — проверени по самата картинка на чертежа.

Gemini вижда чертежа добре като цяло, но в пиксели греши по малко: на
скица вратите са *празнини* между парчета стена и моделът ги слага в
празнината, а не върху стената; краят на стена спира 50 px по-рано;
вратата е на грешното място по стената. Тогава стаите остават „отворени“
една към друга и при разпознаването се сливат.

Как се чертае план (общоприетите знаци в архитектурния чертеж):

* **стена** — дебела линия; или запълнена („плътна“, както на скица и в
  повечето чертежи за продажба), или две успоредни тънки линии („куха“,
  както в CAD), понякога с щриховка между тях;
* **прозорец** — стената прекъсва, а на мястото ѝ, по дължината на
  отвора, минават 1–3 тънки успоредни линии (рамка, стъкло, перваз);
  при куха стена — лицата продължават и между тях има още линии;
  в краищата му често има къси напречни черти;
* **врата** — празнина в стената, а встрани от нея крилото (права черта,
  дълга колкото вратата) и дъгата на отваряне (четвърт окръжност); често
  и тънка линия през отвора (прагът) — затова дъгата се търси първа:
  с дъга е врата, дори в отвора да има линии;
* **проход** — празнина без нищо.

Затова всяко напречно сечение по линията на стената се разпознава като
*стена*, *стъкло* (тънки линии по дължината — прозорец) или *празно*, а
празнините се проверяват за дъга на врата:

1. видът на стените (плътни или кухи) и дебелината им — от картинката;
2. линията на стената се донамества до средата ѝ;
3. парчетата по една линия (с празнини до 2,6 м) стават една стена;
   участъците „стъкло“ стават прозорци, празните — врати (с дъга) или
   проходи; отвор на Gemini се премества в участъка, който му съответства —
   врата никога не отива в прозорец;
4. краищата на стените се допират до перпендикулярната стена.

Ако картинката е с нисък контраст или стената не се вижда ясно, нищо не
се пипа — остава прочетеното от Gemini. Всичко е в пиксели на
изображението, преди мащаба (``core.plan_reader``).
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from core.rawplan import Px, RawOpening, RawPlan, RawWall

MAX_GAP_MM = 2600.0          # по-голяма празнина по една линия не е отвор
MIN_GAP_MM = 450.0           # по-малък участък е шум (текст, кръстосване, черта)
AXIS_TOLERANCE = 0.04        # наклон, под който стената се смята за права
DOOR_ARC = 0.8               # колко от дъгата трябва да се вижда непрекъснато, за да е врата

EMPTY, WALL, GLASS = 0, 1, 2
ДУМА = {"window": "прозорец", "door": "врата", "passage": "проход"}


@dataclass
class _Seg:
    wall: RawWall
    horizontal: bool
    line: float              # y за хоризонтална, x за вертикална
    a: float                 # начало по оста
    b: float                 # край по оста
    openings: list[RawOpening] = field(default_factory=list)


def _axis(w: RawWall) -> bool | None:
    dx, dy = w.end_px.x - w.start_px.x, w.end_px.y - w.start_px.y
    if abs(dy) <= AXIS_TOLERANCE * abs(dx):
        return True
    if abs(dx) <= AXIS_TOLERANCE * abs(dy):
        return False
    return None


def _runs(mask: np.ndarray, value) -> list[tuple[int, int]]:
    runs, start = [], None
    for i, v in enumerate(list(mask) + [None]):
        if v == value and start is None:
            start = i
        elif v != value and start is not None:
            runs.append((start, i))
            start = None
    return runs


class _Image:
    def __init__(self, path: Path):
        from PIL import Image

        grey = np.asarray(Image.open(path).convert("L"), dtype=np.float32)
        self.h, self.w = grey.shape
        bg, ink = np.percentile(grey, 90), np.percentile(grey, 1)
        self.contrast = float(bg - ink)
        self.dark = grey < (bg + ink) / 2
        self.style = "solid"
        self.t = 0.0

    def section(self, horizontal: bool, line: float, pos: int, half: int) -> np.ndarray:
        """Напречното сечение на линията в точка `pos` по оста (±half)."""
        lo, hi = int(round(line)) - half, int(round(line)) + half + 1
        if horizontal:
            if not 0 <= pos < self.w or lo < 0 or hi > self.h:
                return np.zeros(0, bool)
            return self.dark[lo:hi, pos]
        if not 0 <= pos < self.h or lo < 0 or hi > self.w:
            return np.zeros(0, bool)
        return self.dark[pos, lo:hi]

    def dark_near(self, horizontal: bool, along: float, across: float, r: int = 2) -> bool:
        x, y = (along, across) if horizontal else (across, along)
        x0, y0 = int(round(x)), int(round(y))
        if not (r <= x0 < self.w - r and r <= y0 < self.h - r):
            return False
        return bool(self.dark[y0 - r:y0 + r + 1, x0 - r:x0 + r + 1].any())

    # --- какъв е видът на стените и колко са дебели ---
    def measure(self, horizontal: bool, line: float, pos: int, reach: int = 24) -> tuple[str, float] | None:
        column = self.section(horizontal, line, pos, reach)
        if not column.size:
            return None
        runs = _runs(column, True)
        centre = reach
        for a, b in runs:                                # плътна: тъмното минава през средата
            if a - 2 <= centre < b + 2 and b - a >= 3:
                return "solid", float(b - a)
        left = [r for r in runs if r[1] <= centre]
        right = [r for r in runs if r[0] > centre]
        if left and right:                               # куха: по една тънка линия от двете страни
            l, r = left[-1], right[0]
            if l[1] - l[0] <= 4 and r[1] - r[0] <= 4 and 4 <= r[1] - l[0] <= 2 * reach - 4:
                return "hollow", float(r[1] - l[0])
        return None

    # --- всяко сечение: стена, стъкло или празно ---
    def kind(self, column: np.ndarray) -> int:
        runs = _runs(column, True)
        if not runs:
            return EMPTY
        n, t = len(column), self.t
        longest = max(b - a for a, b in runs)
        thin = max(2, 0.45 * t) if self.style == "solid" else 4
        if self.style == "solid":
            if longest >= 0.6 * t:
                return WALL
            return GLASS if all(b - a <= thin for a, b in runs) else WALL
        # куха стена: две лица в краищата — стена; още линии между тях — стъкло
        if longest >= 0.6 * t:
            return WALL                                  # запълнено парче (колона, щриховка)
        at_edges = len(runs) == 2 and runs[0][0] <= 0.35 * n and runs[1][1] >= 0.65 * n
        return WALL if at_edges else GLASS

    def labels(self, horizontal: bool, line: float, lo: int, hi: int) -> np.ndarray:
        half = int(round(self.t / 2)) + 2
        out = np.zeros(max(hi - lo, 0), np.int8)
        for i, pos in enumerate(range(lo, hi)):
            column = self.section(horizontal, line, pos, half)
            out[i] = self.kind(column) if column.size else EMPTY
        return out

    def door_arc(self, horizontal: bool, line: float, a: float, b: float) -> float:
        """Колко непрекъсната е дъгата на отваряне (0–1).

        Пантата е в единия край на празнината, дъгата — от едната страна на
        стената. Центърът ѝ е на оста на стената или на лицето ѝ (при
        дебели стени дъгата тръгва от лицето), а радиусът — около
        широчината на празнината (0,75–1,1 от нея: празнината се мери с
        касата). Брои се най-дългият непрекъснат участък от дъгата:
        надпис или размерна линия до прозорец дават разпилени точки, не дъга,
        а точка се брои само ако около нея е светло — дъгата е тънка линия."""
        w = b - a
        if w <= 0:
            return 0.0
        ъгли = [math.radians(20 + 2.5 * i) for i in range(27)]            # 20°…85°
        best = 0.0
        for hinge, other in ((a, b), (b, a)):
            посока = 1 if other > hinge else -1
            for side in (-1, 1):
                for лице in (0.0, self.t / 2):
                    for мащаб in (0.75, 0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1):
                        r = w * мащаб
                        поред = най = 0
                        for q in ъгли:
                            точка = lambda rr, rad: self.dark_near(
                                horizontal, hinge + посока * rr * math.cos(q), line + side * (лице + rr * math.sin(q)), rad)
                            # тънка линия: тъмно на дъгата, а на 6 px навътре или навън — светло
                            # (надпис или размерна линия до прозорец са петно, не дъга)
                            if точка(r, 2) and not (точка(r - 6, 1) and точка(r + 6, 1)):
                                поред += 1
                                най = max(най, поред)
                            else:
                                поред = 0
                        best = max(best, най / len(ъгли))
                        if best >= 0.999:
                            return best
        return best


def _clean(labels: np.ndarray, t: float, min_gap: int) -> np.ndarray:
    """Шумът по линията: къси черти (напречни линии, крило на врата, текст)
    и къси прекъсвания се сливат със съседите си."""
    out = labels.copy()

    def neighbours(a, b):
        return (out[a - 1] if a > 0 else None), (out[b] if b < len(out) else None)

    for a, b in _runs(out, WALL):                       # къса „стена“ — напречна черта, крило
        if b - a < max(2, t):
            left, right = neighbours(a, b)
            out[a:b] = GLASS if GLASS in (left, right) else EMPTY if EMPTY in (left, right) else WALL
    for a, b in _runs(out, GLASS):                      # късо „стъкло“ — текст, размерна черта
        if b - a < min_gap:
            left, right = neighbours(a, b)
            out[a:b] = EMPTY if EMPTY in (left, right) else WALL
    for a, b in _runs(out, EMPTY):                      # късо прекъсване на стена — шум
        if b - a < min_gap and a > 0 and b < len(out):
            left, right = neighbours(a, b)
            if left == right:
                out[a:b] = left
    return out


def _px_per_mm(raw: RawPlan) -> float | None:
    ratios = [abs(complex(m.end_px.x - m.start_px.x, m.end_px.y - m.start_px.y)) / m.stated_mm
              for m in raw.measurements if m.stated_mm > 0]
    return statistics.median(ratios) if ratios else None


def trace_walls(raw: RawPlan, image_path: Path) -> tuple[RawPlan, list[str]]:
    """Уточнява стените и отворите по изображението. Връща (план, бележки)."""
    from core.topology import straighten

    raw, изправени = straighten(raw)      # на ръка: почти правите стени — прави
    img = _Image(Path(image_path))
    if img.contrast < 80:
        return raw, ([f"{изправени} стени, начертани под лек наклон, са изправени"] if изправени else [])

    segs: list[_Seg] = []
    others: list[RawWall] = []
    for w in raw.walls:
        horizontal = _axis(w)
        if horizontal is None:
            others.append(w)
            continue
        if horizontal:
            line, (a, b) = (w.start_px.y + w.end_px.y) / 2, sorted((w.start_px.x, w.end_px.x))
        else:
            line, (a, b) = (w.start_px.x + w.end_px.x) / 2, sorted((w.start_px.y, w.end_px.y))
        segs.append(_Seg(w, horizontal, line, a, b))
    if not segs:
        return raw, []

    # --- 1. видът и дебелината на стените ---
    samples = {"solid": [], "hollow": []}
    for s in segs:
        for k in range(1, 8):
            pos = int(round(s.a + (s.b - s.a) * (0.2 + 0.6 * k / 8)))
            m = img.measure(s.horizontal, s.line, pos)
            if m:
                samples[m[0]].append(m[1])
    img.style = max(samples, key=lambda k: len(samples[k]))
    if len(samples[img.style]) < 5:
        return raw, []
    img.t = float(statistics.median(samples[img.style]))
    thickness = img.t
    if not 2 <= thickness <= 40:
        return raw, []

    scale = _px_per_mm(raw)
    span = max(img.w, img.h)
    max_gap = MAX_GAP_MM * scale if scale else 0.2 * span
    min_gap = max(2 * thickness, MIN_GAP_MM * scale if scale else 0.025 * span)
    reach = int(max(6, 1.5 * thickness))

    # --- 2. линията — в средата на стената ---
    for s in segs:
        lo, hi = int(s.a + 0.1 * (s.b - s.a)), int(s.b - 0.1 * (s.b - s.a))
        if hi - lo < 4:
            continue
        cover = {d: float((img.labels(s.horizontal, s.line + d, lo, hi) == WALL).mean()) for d in range(-reach, reach + 1)}
        top = max(cover.values())
        if top < 0.5:
            continue
        best = [d for d, c in cover.items() if c >= 0.9 * top]
        s.line += (min(best) + max(best)) / 2

    by_wall = {s.wall.id: s for s in segs}
    for o in raw.openings:
        if o.wall_id in by_wall:
            by_wall[o.wall_id].openings.append(o)

    notes: list[str] = []
    new_walls: list[RawWall] = []
    new_openings: list[RawOpening] = [o for o in raw.openings if o.wall_id not in by_wall]
    added = 0
    arcs_seen = False                    # чертае ли този чертеж вратите с дъга
    bare: list[int] = []                 # празнини без дъга, станали врати по подразбиране

    # --- 3. парчетата по една линия → една стена с отвори ---
    groups: list[list[_Seg]] = []
    for s in sorted(segs, key=lambda s: (s.horizontal, s.line, s.a)):
        for g in groups:
            if g[0].horizontal == s.horizontal and abs(g[0].line - s.line) <= thickness \
                    and s.a - max(x.b for x in g) <= max_gap:
                g.append(s)
                break
        else:
            groups.append([s])

    def point(horizontal, line, pos):
        return Px(x=pos, y=line) if horizontal else Px(x=line, y=pos)

    for g in groups:
        horizontal = g[0].horizontal
        line = statistics.mean(s.line for s in g)
        a, b = min(s.a for s in g), max(s.b for s in g)
        lo, hi = int(a - 2 * thickness), int(b + 2 * thickness) + 1
        labels = _clean(img.labels(horizontal, line, lo, hi), thickness, int(min_gap))
        openings = [o for s in g for o in s.openings]
        first = g[0].wall
        drawn = [(x, y) for x, y in _runs(labels != EMPTY, True)]
        if not drawn:
            new_walls += [s.wall for s in g]
            new_openings += openings
            continue
        start, end = lo + drawn[0][0], lo + drawn[-1][1]
        solid = int((labels[drawn[0][0]:drawn[-1][1]] == WALL).sum())
        claimed = sum(s.b - s.a for s in g)
        if solid < 0.4 * claimed or end - start < 0.5 * (b - a):
            new_walls += [s.wall for s in g]             # картинката не потвърждава — не се пипа
            new_openings += openings
            continue

        merged = RawWall(id=first.id, start_px=point(horizontal, line, start), end_px=point(horizontal, line, end),
                         thickness_mm=first.thickness_mm, exterior=any(s.wall.exterior for s in g))
        new_walls.append(merged)
        if len(g) > 1:
            notes.append(f"стени {', '.join(s.wall.id for s in g)} са една стена с отвори — слети в {first.id}")

        # участъците по стената, които не са стена: прозорци (стъкло) и празнини
        parts = [(GLASS, lo + x, lo + y) for x, y in _runs(labels, GLASS)] + \
                [(EMPTY, lo + x, lo + y) for x, y in _runs(labels, EMPTY)]
        parts = sorted((k, x, y) for k, x, y in parts if x >= start and y <= end)
        centre = lambda o: ((o.start_px.x + o.end_px.x) / 2) if horizontal else ((o.start_px.y + o.end_px.y) / 2)
        free = list(openings)
        placed: dict[int, RawOpening] = {}
        # първо — отвор, който вече е (почти) в участъка
        for i, (k, x, y) in enumerate(parts):
            near = [o for o in free if x - thickness <= centre(o) <= y + thickness]
            if near:
                o = min(near, key=lambda o: abs(centre(o) - (x + y) / 2))
                placed[i] = o
                free.remove(o)
        # после — най-близката свободна врата/проход, сбъркана по мястото; само в празнина
        for i, (k, x, y) in enumerate(parts):
            if i in placed or k != EMPTY:
                continue
            near = [o for o in free if o.kind != "window" and abs(centre(o) - (x + y) / 2) <= max(2 * (y - x), max_gap / 2)]
            if near:
                o = min(near, key=lambda o: abs(centre(o) - (x + y) / 2))
                notes.append(f"отвор {o.id} преместен в празнината на стена {first.id}")
                placed[i] = o
                free.remove(o)

        for i, (k, x, y) in enumerate(parts):
            o = placed.get(i)
            # Първо дъгата: врата често има и тънка линия през отвора (прагът,
            # лицето на стената) — без дъгата щеше да изглежда като прозорец.
            arc = img.door_arc(horizontal, line, x, y)
            if arc >= DOOR_ARC:
                kind = "door"                            # дъга на отваряне — врата
                arcs_seen = True
            elif k == GLASS:
                kind = "window"                          # тънки линии в стената, без дъга — прозорец
            elif o is not None:
                kind = o.kind
            elif merged.exterior:
                kind = "window"
            else:
                kind = "door" if not scale or (y - x) / scale <= 1300 else "passage"
            if o is None:
                added += 1
                if k == EMPTY and kind == "door" and arc < DOOR_ARC:
                    bare.append(len(new_openings))
                o = RawOpening(id=f"G{added}", kind=kind, wall_id=first.id, start_px=point(horizontal, line, x),
                               end_px=point(horizontal, line, y), sill_mm=0.0 if kind != "window" else None)
                notes.append(f"{ДУМА[kind]} {o.id} в стена {first.id} — намерен по чертежа"
                             + (" (дъга на врата)" if arc >= DOOR_ARC else " (стъкло в стената)" if k == GLASS else ""))
            else:
                if kind != o.kind:
                    причина = "дъга на отваряне" if arc >= DOOR_ARC else "тънки линии в стената"
                    notes.append(f"отвор {o.id}: по чертежа е {ДУМА[kind]}, не {ДУМА[o.kind]} ({причина})")
                o = o.model_copy(update={"kind": kind, "wall_id": first.id, "start_px": point(horizontal, line, x),
                                         "end_px": point(horizontal, line, y),
                                         "sill_mm": 0.0 if kind != "window" else (o.sill_mm if o.kind == "window" else None)})
            new_openings.append(o)
        # останалите: прозорецът остава (може да е нарисуван само с линия по лицето);
        # врата върху плътна стена — в чертежа няма празнина, маха се
        for o in free:
            c = int(centre(o)) - lo
            if o.kind == "window" or not (0 <= c < len(labels)) or not (labels[max(c - 2, 0):c + 3] == WALL).all():
                new_openings.append(o.model_copy(update={"wall_id": first.id}))
            else:
                notes.append(f"отвор {o.id} е върху плътна стена — няма празнина в чертежа, махнат")

    # Празнина без дъга: на скица вратите се чертаят така и тя е врата; но ако
    # чертежът показва дъгите на вратите, празнина без дъга е проход.
    if arcs_seen:
        for i in bare:
            o = new_openings[i]
            new_openings[i] = o.model_copy(update={"kind": "passage"})
            notes = [n.replace(f"врата {o.id} ", f"проход {o.id} ") for n in notes]

    # --- 4. краищата — до перпендикулярната стена ---
    straight = [(w, _axis(w)) for w in new_walls]
    snapped = []
    for w, horizontal in straight:
        if horizontal is None:
            snapped.append(w)
            continue
        ends = []
        for p in (w.start_px, w.end_px):
            along, across = (p.x, p.y) if horizontal else (p.y, p.x)
            best = None
            for v, vh in straight:
                if vh is None or vh == horizontal or v is w:
                    continue
                v_line = (v.start_px.y + v.end_px.y) / 2 if vh else (v.start_px.x + v.end_px.x) / 2
                v_lo, v_hi = sorted((v.start_px.x, v.end_px.x) if vh else (v.start_px.y, v.end_px.y))
                if abs(v_line - along) <= 2 * thickness and v_lo - 2 * thickness <= across <= v_hi + 2 * thickness:
                    if best is None or abs(v_line - along) < abs(best - along):
                        best = v_line
            along = best if best is not None else along
            ends.append(Px(x=along, y=across) if horizontal else Px(x=across, y=along))
        snapped.append(w.model_copy(update={"start_px": ends[0], "end_px": ends[1]}))

    if изправени:
        notes.insert(0, f"{изправени} стени, начертани под лек наклон, са изправени")
    plan = raw.model_copy(update={"walls": snapped + others, "openings": new_openings})
    if img.style == "hollow":
        notes.insert(0, "стените на чертежа са кухи (по две линии) — прозорците са линиите между тях")
    return plan, notes
