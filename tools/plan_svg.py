"""Чертежът на плана като SVG — за сайта.

Същият `plan.json`, от който се строи 3D моделът, нарисуван като
архитектурен чертеж: стените плътно черни, отворите изрязани, прозорците
със стъкло, вратите с крило и дъга, имената и площите на помещенията и
размерни вериги. Нищо не е рисувано на ръка — числата по веригите са
разстоянията между осите на стените, площите са от разпознатите стаи.
Затова чертежът и моделът не могат да се разминат: сменя се планът,
сменя се и чертежът.

    python -m tools.plan_svg samples/demo_apartment/plan.json web/assets/demo-plan.svg
    python -m tools.plan_svg … --accent размери   # стъпка 2 на „Как работи"
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from shapely.geometry import Point
from shapely.ops import unary_union

from core.build3d import opening_footprint
from core.furnish import room_kind
from core.geometry import detect_rooms, wall_joined
from core.schema import Project

ХАРТИЯ = "#ffffff"
СТЕНА = "#1d1c1a"
ПАРАПЕТ = "#8d8984"
ТЪНКО = "#6f6b66"
РАЗМЕР = "#55514c"
СТЪКЛО = "#7f9db3"
АКЦЕНТ = "#d9480f"
ШРИФТ = "Manrope, Inter, 'Segoe UI', Arial, sans-serif"


def _път(геометрия, y_max: float) -> str:
    """Многоъгълник(и) → SVG път; Y се обръща (планът е с Y нагоре)."""
    части = getattr(геометрия, "geoms", [геометрия])
    out = []
    for g in части:
        if g.is_empty or g.geom_type != "Polygon":
            continue
        for пръстен in [g.exterior, *g.interiors]:
            точки = list(пръстен.coords)
            out.append("M" + " L".join(f"{x:.0f},{y_max - y:.0f}" for x, y in точки) + "Z")
    return " ".join(out)


def _ос(стойности: list[float], допуск: float = 60.0) -> list[float]:
    """Сортирани точки на веригата, без почти съвпадащи."""
    out: list[float] = []
    for v in sorted(стойности):
        if not out or v - out[-1] > допуск:
            out.append(v)
    return out


def _метри(мм: float) -> str:
    return f"{мм / 1000:.2f}".replace(".", ",")


def вериги(project: Project) -> dict[str, list[float]]:
    """Точките на размерните вериги по четирите страни.

    Отгоре и отдолу — осите на отвесните стени, които стигат до външната
    стена от тази страна; отляво и отдясно — на водоравните. Крайните
    точки са външните ръбове на апартамента (с балкона)."""
    отвесни = [w for w in project.walls if abs(w.start[0] - w.end[0]) < 1.0]
    водоравни = [w for w in project.walls if abs(w.start[1] - w.end[1]) < 1.0]
    xs = [c for w in project.walls for c in (w.start[0], w.end[0])]
    ys = [c for w in project.walls for c in (w.start[1], w.end[1])]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)

    def горе(w):
        return max(w.start[1], w.end[1])

    def долу(w):
        return min(w.start[1], w.end[1])

    def дясно(w):
        return max(w.start[0], w.end[0])

    def ляво(w):
        return min(w.start[0], w.end[0])

    return {
        "top": _ос([x0, x1] + [w.start[0] for w in отвесни if горе(w) >= y1 - 300]),
        "bottom": _ос([x0, x1] + [w.start[0] for w in отвесни if долу(w) <= y0 + 500]),
        "left": _ос([y0, y1] + [w.start[1] for w in водоравни if ляво(w) <= x0 + 300]),
        "right": _ос([y0, y1] + [w.start[1] for w in водоравни if дясно(w) >= x1 - 300]),
    }


def svg(project: Project, акцент: str | None = None) -> str:
    """Целият чертеж като текст на SVG. ``акцент="размери"`` оцветява
    размерните вериги (стъпката „Мащаб" на сайта)."""
    стаи = detect_rooms(project)
    xs = [c for w in project.walls for c in (w.start[0], w.end[0])]
    ys = [c for w in project.walls for c in (w.start[1], w.end[1])]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    ПОЛЕ = 1750.0
    y_max = y1                       # SVG y = y_max − y
    отвори = [(w, o) for w in project.walls for o in project.openings_of(w.id)]
    изрези = unary_union([opening_footprint(w, o, 0.0) for w, o in отвори]) if отвори else None

    пълни = [w for w in project.walls if project.wall_height(w) >= project.ceiling_mm - 1]
    ниски = [w for w in project.walls if project.wall_height(w) < project.ceiling_mm - 1]
    стени = unary_union([wall_joined(project, w) for w in пълни])
    парапет = unary_union([wall_joined(project, w) for w in ниски]).difference(стени) if ниски else None
    if изрези is not None:
        стени = стени.difference(изрези)

    размер_цвят = АКЦЕНТ if акцент == "размери" else РАЗМЕР
    стена_цвят = "#b9b5af" if акцент == "размери" else СТЕНА
    e = []
    w_px = (x1 - x0) + 2 * ПОЛЕ
    h_px = (y1 - y0) + 2 * ПОЛЕ
    # data-y-max: SVG y = y_max − y — по него огледът слага чертежа точно
    # върху модела (началото на сайта, viewer.html?capture=scrub)
    e.append(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0 - ПОЛЕ:.0f} {-ПОЛЕ:.0f} '
             f'{w_px:.0f} {h_px:.0f}" data-y-max="{y_max:.0f}" role="img" aria-labelledby="t">')
    e.append(f'<title id="t">План: {project.name}</title>')
    e.append(f'<rect x="{x0 - ПОЛЕ:.0f}" y="{-ПОЛЕ:.0f}" width="{w_px:.0f}" height="{h_px:.0f}" '
             f'fill="{ХАРТИЯ}"/>')

    # подът на стаите — едва видим тон, за да се четат като пространства
    for стая in стаи:
        тон = "#f1efec" if room_kind(стая.name) in ("bath", "kitchen", "hall", "storage", "balcony") \
            else "#f7f3ec"
        e.append(f'<path d="{_път(стая.polygon, y_max)}" fill="{тон}"/>')

    e.append(f'<path d="{_път(стени, y_max)}" fill="{стена_цвят}" fill-rule="evenodd"/>')
    if парапет is not None:
        e.append(f'<path d="{_път(парапет, y_max)}" fill="{ПАРАПЕТ}"/>')

    # прозорци: рамка в отвора и две линии стъкло
    for w, o in отвори:
        dx, dy = ((w.end[0] - w.start[0]) / w.length_mm, (w.end[1] - w.start[1]) / w.length_mm)
        nx, ny = -dy, dx
        cx = w.start[0] + dx * o.offset_mm
        cy = w.start[1] + dy * o.offset_mm
        half = o.width_mm / 2
        a = (cx - dx * half, cy - dy * half)
        b = (cx + dx * half, cy + dy * half)
        if o.kind == "window":
            e.append(f'<path d="{_път(opening_footprint(w, o, 0.0), y_max)}" fill="#ffffff" '
                     f'stroke="{ТЪНКО}" stroke-width="18"/>')
            for знак in (-1, 1):
                off = знак * w.thickness_mm * 0.12
                e.append(f'<line x1="{a[0] + nx * off:.0f}" y1="{y_max - (a[1] + ny * off):.0f}" '
                         f'x2="{b[0] + nx * off:.0f}" y2="{y_max - (b[1] + ny * off):.0f}" '
                         f'stroke="{СТЪКЛО}" stroke-width="22"/>')
            continue
        # врата: крило, отворено на 90°, и дъга — към стаята, не към антрето
        страни = []
        for знак in (1, -1):
            проба = Point(cx + nx * знак * (w.thickness_mm / 2 + 300),
                          cy + ny * знак * (w.thickness_mm / 2 + 300))
            стая = next((с for с in стаи if с.polygon.contains(проба)), None)
            страни.append((знак, стая))
        def тежест(item):
            знак, стая = item
            if стая is None:
                return 3                          # навън — вратата не се отваря натам
            вид = room_kind(стая.name)
            return 2 if вид in ("hall", "balcony") else 0
        знак, _ = min(страни, key=тежест)
        if all(с is None for _, с in страни):
            continue
        лице = w.thickness_mm / 2
        панта = (a[0] + nx * знак * лице, a[1] + ny * знак * лице)
        край = (панта[0] + nx * знак * o.width_mm, панта[1] + ny * знак * o.width_mm)
        дъга_край = (b[0] + nx * знак * лице, b[1] + ny * знак * лице)
        # посоката на дъгата (по часовника или обратно) — според знака на векторното произведение
        кръст = (край[0] - панта[0]) * (дъга_край[1] - панта[1]) - (край[1] - панта[1]) * (дъга_край[0] - панта[0])
        sweep = 1 if кръст > 0 else 0
        e.append(f'<line x1="{панта[0]:.0f}" y1="{y_max - панта[1]:.0f}" x2="{край[0]:.0f}" '
                 f'y2="{y_max - край[1]:.0f}" stroke="{СТЕНА}" stroke-width="30"/>')
        e.append(f'<path d="M{край[0]:.0f},{y_max - край[1]:.0f} A{o.width_mm:.0f},{o.width_mm:.0f} 0 0 '
                 f'{sweep} {дъга_край[0]:.0f},{y_max - дъга_край[1]:.0f}" fill="none" '
                 f'stroke="{ТЪНКО}" stroke-width="14" stroke-dasharray="60 40"/>')

    # имена и площи
    for стая in стаи:
        т = стая.polygon.representative_point()
        голям = стая.polygon.area > 7e6
        e.append(f'<text x="{т.x:.0f}" y="{y_max - т.y:.0f}" text-anchor="middle" '
                 f'font-family="{ШРИФТ}" font-size="{300 if голям else 250}" font-weight="700" '
                 f'fill="{СТЕНА}">{стая.name}</text>')
        площ = f"{стая.area_m2:.1f}".replace(".", ",")
        e.append(f'<text x="{т.x:.0f}" y="{y_max - т.y + 340:.0f}" text-anchor="middle" '
                 f'font-family="{ШРИФТ}" font-size="{240 if голям else 210}" fill="{ТЪНКО}">'
                 f'{площ} m²</text>')

    # размерни вериги
    точки = вериги(project)
    def верига(страна: str, стойности: list[float]):
        дебелина = 22 if акцент == "размери" else 14
        шрифт = 250
        if страна in ("top", "bottom"):
            y = (y1 + 750) if страна == "top" else (y0 - 750)
            общо_y = (y1 + 1250) if страна == "top" else (y0 - 1250)
            for стойност, ред in ((стойности, y), ([стойности[0], стойности[-1]], общо_y)):
                sy = y_max - ред
                e.append(f'<line x1="{стойност[0]:.0f}" y1="{sy:.0f}" x2="{стойност[-1]:.0f}" '
                         f'y2="{sy:.0f}" stroke="{размер_цвят}" stroke-width="{дебелина}"/>')
                for v in стойност:
                    e.append(f'<line x1="{v - 90:.0f}" y1="{sy + 90:.0f}" x2="{v + 90:.0f}" '
                             f'y2="{sy - 90:.0f}" stroke="{размер_цвят}" stroke-width="{дебелина * 1.6:.0f}"/>')
                for a_, b_ in zip(стойност, стойност[1:]):
                    if b_ - a_ < 600:
                        continue          # засечката остава; надписът не се събира
                    ляво = sy - 110 if страна == "top" else sy + 300
                    e.append(f'<text x="{(a_ + b_) / 2:.0f}" y="{ляво:.0f}" text-anchor="middle" '
                             f'font-family="{ШРИФТ}" font-size="{шрифт}" fill="{размер_цвят}">'
                             f'{_метри(b_ - a_)} m</text>')
        else:
            x = (x0 - 750) if страна == "left" else (x1 + 750)
            общо_x = (x0 - 1250) if страна == "left" else (x1 + 1250)
            for стойност, ред in ((стойности, x), ([стойности[0], стойности[-1]], общо_x)):
                e.append(f'<line x1="{ред:.0f}" y1="{y_max - стойност[0]:.0f}" x2="{ред:.0f}" '
                         f'y2="{y_max - стойност[-1]:.0f}" stroke="{размер_цвят}" stroke-width="{дебелина}"/>')
                for v in стойност:
                    e.append(f'<line x1="{ред - 90:.0f}" y1="{y_max - v + 90:.0f}" x2="{ред + 90:.0f}" '
                             f'y2="{y_max - v - 90:.0f}" stroke="{размер_цвят}" stroke-width="{дебелина * 1.6:.0f}"/>')
                for a_, b_ in zip(стойност, стойност[1:]):
                    if b_ - a_ < 600:
                        continue
                    tx = ред - 110 if страна == "left" else ред + 110
                    ty = y_max - (a_ + b_) / 2
                    ъгъл = -90 if страна == "left" else 90
                    e.append(f'<text x="{tx:.0f}" y="{ty:.0f}" text-anchor="middle" '
                             f'transform="rotate({ъгъл} {tx:.0f} {ty:.0f})" '
                             f'font-family="{ШРИФТ}" font-size="{шрифт}" fill="{размер_цвят}">'
                             f'{_метри(b_ - a_)} m</text>')
    for страна, стойности in точки.items():
        if len(стойности) >= 2:
            верига(страна, стойности)

    e.append("</svg>")
    return "\n".join(e) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="plan.json → архитектурен чертеж в SVG")
    parser.add_argument("plan", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--accent", choices=("размери",), default=None)
    args = parser.parse_args(argv)
    project = Project.model_validate(json.loads(args.plan.read_text(encoding="utf-8")))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(svg(project, args.accent), encoding="utf-8")
    print(f"Чертеж: {args.out} ({args.out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
