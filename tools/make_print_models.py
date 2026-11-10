"""Модели за 3D принтер: апартаментът от чертежа като макет и ключодържател с логото.

Макетът е като архитектурен: стените са срязани на 1,2 м (както „Разрез“ в
огледа), вратите са отвори, под прозорците стената стига до перваза.
Мебелите — по желание — са блокчета по отпечатъка си, до 1 м височина,
за да се четат под стените. Отпред на основата е логото, изпъкнало.

Ключодържателят е знакът на Dometria — къщичката с „d“ — с дупка за
халката; магнитът е същият, без дупка, с гнездо отзад за магнит 10×2 мм.
Логото е от самите SVG пътища (web/assets/brand), не прерисувано.

Всичко е в милиметри на принтера. За две цветни части (основа и лого)
има отделни STL — слайсерът ги слага като една част с два цвята; иначе
смяна на филамента на височината, отпечатана в конзолата.

    python -m tools.make_print_models                       # примерният апартамент, 1:75
    python -m tools.make_print_models --plan out/plans/X/plan.json --scale 100 --no-furniture
"""
from __future__ import annotations

import argparse
import math
import re
from pathlib import Path

import numpy as np
import trimesh
from manifold3d import CrossSection, FillRule, Manifold
from shapely.affinity import affine_transform
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "web" / "assets" / "brand"
OUT = ROOT / "out" / "print"

СРЯЗ_MM = 1200.0           # височината на стените в макета (истински мм)
МЕБЕЛИ_ДО_MM = 1000.0      # мебелите — до тук, за да се четат под стените
ОСНОВА = 2.4               # дебелина на основата (мм на принтера)
РЪБ = 4.0                  # поле около апартамента
ЛЕНТА = 15.0               # лентата отпред с логото
ИЗПЪКНАЛО = 0.8            # колко излиза логото над основата
НАЙ_ТЪНКО = 1.2            # по-тънко от това дюза 0,4 мм не печата чисто


# --- форми → тела ------------------------------------------------------------------

def _пръстени(форма) -> list[np.ndarray]:
    полигони = [форма] if isinstance(форма, Polygon) else list(getattr(форма, "geoms", []))
    out = []
    for p in полигони:
        if p.is_empty or p.area <= 0:
            continue
        out.append(np.asarray(p.exterior.coords[:-1], dtype=float))
        out.extend(np.asarray(i.coords[:-1], dtype=float) for i in p.interiors)
    return out


def тяло(форма, долу: float, горе: float) -> Manifold:
    """Плоската форма (shapely), изтеглена от `долу` до `горе`."""
    пръстени = _пръстени(форма)
    if not пръстени or горе <= долу:
        return Manifold()
    return CrossSection(пръстени, FillRule.EvenOdd).extrude(горе - долу).translate([0, 0, долу])


def запиши(m: Manifold, път: Path) -> Path:
    mesh = m.to_mesh()
    t = trimesh.Trimesh(vertices=np.asarray(mesh.vert_properties)[:, :3], faces=np.asarray(mesh.tri_verts))
    път.parent.mkdir(parents=True, exist_ok=True)
    t.export(път)
    return път


# --- логото от SVG ---------------------------------------------------------------------

ЧИСЛО = r"-?\d*\.?\d+(?:e-?\d+)?"


def _път_към_пръстени(d: str, стъпки: int = 8) -> list[list[tuple[float, float]]]:
    """SVG път (M L H V Q C Z, абсолютни) → затворени пръстени; кривите — на отсечки."""
    токени = re.findall(r"[MLHVQCZmlhvqcz]|" + ЧИСЛО, d)
    пръстени, сега, x, y, команда, i = [], [], 0.0, 0.0, "M", 0

    def число():
        nonlocal i
        i += 1
        return float(токени[i - 1])

    while i < len(токени):
        if re.fullmatch(r"[A-Za-z]", токени[i]):
            команда = токени[i]
            i += 1
            if команда in "Zz":
                if сега:
                    пръстени.append(сега)
                сега = []
                continue
        if команда == "M":
            if сега:
                пръстени.append(сега)
            x, y = число(), число()
            сега = [(x, y)]
            команда = "L"                         # следващите двойки са линии
        elif команда == "L":
            x, y = число(), число()
            сега.append((x, y))
        elif команда == "H":
            x = число()
            сега.append((x, y))
        elif команда == "V":
            y = число()
            сега.append((x, y))
        elif команда == "Q":
            cx, cy, x2, y2 = число(), число(), число(), число()
            for k in range(1, стъпки + 1):
                t = k / стъпки
                сега.append(((1 - t) ** 2 * x + 2 * (1 - t) * t * cx + t * t * x2,
                             (1 - t) ** 2 * y + 2 * (1 - t) * t * cy + t * t * y2))
            x, y = x2, y2
        elif команда == "C":
            c1x, c1y, c2x, c2y, x2, y2 = (число() for _ in range(6))
            for k in range(1, стъпки + 1):
                t = k / стъпки
                сега.append(((1 - t) ** 3 * x + 3 * (1 - t) ** 2 * t * c1x + 3 * (1 - t) * t * t * c2x + t ** 3 * x2,
                             (1 - t) ** 3 * y + 3 * (1 - t) ** 2 * t * c1y + 3 * (1 - t) * t * t * c2y + t ** 3 * y2))
            x, y = x2, y2
        else:
            raise ValueError(f"непознат знак в пътя: {команда}")
    if сега:
        пръстени.append(сега)
    return [п for п in пръстени if len(п) >= 3]


def _навиване(точка, пръстен) -> int:
    """Колко пъти пръстенът обикаля точката (+ в едната посока, − в другата)."""
    x, y = точка
    n = 0
    for (x1, y1), (x2, y2) in zip(пръстен, пръстен[1:] + пръстен[:1]):
        страна = (x2 - x1) * (y - y1) - (x - x1) * (y2 - y1)
        if y1 <= y < y2 and страна > 0:
            n += 1
        elif y2 <= y < y1 and страна < 0:
            n -= 1
    return n


def _форма(d: str, матрица) -> Polygon | MultiPolygon:
    """Пътят като форма — по ненулевото правило, както шрифтовете: границите
    на всички пръстени делят равнината на лица; лице е плътно, ако пръстените
    го обикалят ненулев брой пъти. Окото на „d“ застъпва стъблото — там
    сборът е 1 и стъблото остава цяло; „e“ е един пръстен, който се допира
    до себе си — броенето го приема, проверката за валидност — не."""
    from shapely.ops import polygonize

    пръстени = [п for п in _път_към_пръстени(d) if len(п) >= 3]
    if not пръстени:
        return Polygon()
    граници = unary_union([LineString(list(п) + [п[0]]) for п in пръстени])
    плътни = [лице for лице in polygonize(граници)
              if sum(_навиване(лице.representative_point().coords[0], п) for п in пръстени)]
    return affine_transform(unary_union(плътни).buffer(0), матрица)


def лого(файл: str = "dometria-logo-dark.svg") -> dict:
    """Частите на логото като форми в координатите на SVG (y надолу):
    къщичката (с ръба на щриха), буквата „d“ в нея и надписът."""
    текст = (BRAND / файл).read_text(encoding="utf-8")
    части = {"къща": Polygon(), "d": Polygon(), "надпис": Polygon()}
    # трансформациите са само translate/scale, вложени — пазим стека
    стек, матрица = [], [1, 0, 0, 1, 0, 0]
    for таг in re.finditer(r"<(/?)(g|path)\b([^>]*?)(/?)>", текст):
        затваря, име, атрибути, сам = таг.groups()
        if име == "g" and затваря:
            матрица = стек.pop()
            continue
        if име == "g":
            стек.append(матрица)
            м = list(матрица)
            for вид, стойности in re.findall(r"(translate|scale)\(([^)]*)\)", атрибути):
                ч = [float(v) for v in re.findall(ЧИСЛО, стойности)]
                if вид == "translate":
                    м = [м[0], м[1], м[2], м[3], м[0] * ч[0] + м[4], м[3] * (ч[1] if len(ч) > 1 else 0) + м[5]]
                else:
                    sx, sy = ч[0], ч[1] if len(ч) > 1 else ч[0]
                    м = [м[0] * sx, 0, 0, м[3] * sy, м[4], м[5]]
            матрица = м
            continue
        d = re.search(r'\sd="([^"]+)"', атрибути).group(1)
        форма = _форма(d, матрица)
        щрих = re.search(r'stroke-width="([\d.]+)"', атрибути)
        if щрих:                                  # къщичката: щрихът я закръгля и уголемява
            форма = форма.buffer(float(щрих.group(1)) / 2 * матрица[0], join_style=1, quad_segs=16)
            части["къща"] = части["къща"].union(форма)
        elif части["къща"].contains(форма.centroid):          # буквата е в къщичката
            части["d"] = части["d"].union(форма)
        else:
            части["надпис"] = части["надпис"].union(форма)
    return части


def _в_мм(форма, широко_mm: float, център=(0.0, 0.0)):
    """SVG форма → мм на принтера: ширина, център, обърнато y (отгоре се чете правилно)."""
    x0, y0, x1, y1 = форма.bounds
    k = широко_mm / (x1 - x0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return lambda f: affine_transform(f, [k, 0, 0, -k, център[0] - k * cx, център[1] + k * cy])


# --- макетът ------------------------------------------------------------------------------

def макет(plan: Path, мащаб: float, мебели: str | None):
    from core.geometry import outer_boundary, wall_joined
    from core.schema import Project

    project = Project.model_validate_json(plan.read_text(encoding="utf-8"))
    k = 1 / мащаб
    # както в огледа (и в кукленската къща): x и y на чертежа без обръщане —
    # обърнато y правеше апартамента огледален
    към = lambda f: affine_transform(f, [k, 0, 0, k, 0, 0])

    стени = unary_union([wall_joined(project, w) for w in project.walls])
    врати, прозорци = [], []
    по_id = {w.id: w for w in project.walls}
    for о in project.openings:
        w = по_id.get(о.wall_id)
        if w is None:
            continue
        дълж = math.dist(w.start, w.end)
        ux, uy = (w.end[0] - w.start[0]) / дълж, (w.end[1] - w.start[1]) / дълж
        a = (w.start[0] + ux * (о.offset_mm - о.width_mm / 2), w.start[1] + uy * (о.offset_mm - о.width_mm / 2))
        b = (w.start[0] + ux * (о.offset_mm + о.width_mm / 2), w.start[1] + uy * (о.offset_mm + о.width_mm / 2))
        отвор = LineString([a, b]).buffer(w.thickness_mm / 2 + 20, cap_style=2)
        if о.kind == "window" and о.sill_mm < СРЯЗ_MM:
            прозорци.append((отвор, о.sill_mm))
        elif о.kind != "window":
            врати.append(отвор)
    височина = СРЯЗ_MM * k
    цели = стени.difference(unary_union(врати + [п for п, _ in прозорци]))
    тела = [тяло(към(цели), ОСНОВА, ОСНОВА + височина)]
    for отвор, перваз in прозорци:
        тела.append(тяло(към(стени.intersection(отвор)), ОСНОВА, ОСНОВА + перваз * k))

    if мебели:
        тела.extend(_мебели(project, мебели, към, k))

    # основата: правоъгълник около апартамента, с лента отпред за логото
    x0, y0, x1, y1 = към(outer_boundary(project)).bounds
    основа = box(x0 - РЪБ, y0 - РЪБ - ЛЕНТА, x1 + РЪБ, y1 + РЪБ)
    основа = основа.buffer(-3, join_style=2).buffer(3, join_style=1)      # заоблени ъгли
    тела.append(тяло(основа, 0, ОСНОВА))
    апартамент = _сбор(тела)

    части = лого()
    цяло = unary_union([части["къща"], части["надпис"]])
    центр = ((x0 + x1) / 2, y0 - РЪБ / 2 - ЛЕНТА / 2)
    широко = min(x1 - x0 - 10, 70.0)
    към_мм = _в_мм(цяло, широко, центр)
    # къщичката с изрязано „d“ и надписът — изпъкнали над лентата
    знак = unary_union([към_мм(части["къща"]).difference(към_мм(части["d"]).buffer(0.15)),
                        към_мм(части["надпис"])])
    лого_тяло = тяло(знак, ОСНОВА - 0.01, ОСНОВА + ИЗПЪКНАЛО)
    размер = (x1 - x0 + 2 * РЪБ, y1 - y0 + 2 * РЪБ + ЛЕНТА)
    return апартамент, лого_тяло, размер


def _сбор(тела: list[Manifold]) -> Manifold:
    out = Manifold()
    for t in тела:
        out = out + t
    return out


ПРОПУСНИ = {"rug", "curtain", "blind", "wall_art", "mirror", "sconce", "track", "track_spot", "ceiling_lamp",
            "downlight", "shower_screen", "towel_rail", "cushion", "throw", "tray", "bowl", "vase", "books",
            "kitchen_upper", "hood", "faucet", "basin_faucet", "shower_set", "coat_rack"}


def _мебели(project, стил: str, към, k: float) -> list[Manifold]:
    """Мебелите като блокчета: само стъпилите на пода, без тънките (паравани, огледала)."""
    from core.catalogue import load
    from core.furnish import furnish

    catalogue = load()
    out = []
    for p in furnish(project, catalogue, стил):
        item = catalogue.get(p.item_id)
        if item.category in ПРОПУСНИ or p.elevation_mm > 50 or p.footprint is None:
            continue
        височина = min(item.height_mm * p.scale_z, МЕБЕЛИ_ДО_MM)
        if височина < 200:
            continue
        форма = към(p.footprint).buffer(-0.15).buffer(0.15)           # без косъмчета
        кутия = форма.minimum_rotated_rectangle
        if форма.is_empty or min(_страни(кутия)) < НАЙ_ТЪНКО:
            continue
        out.append(тяло(форма, ОСНОВА, ОСНОВА + височина * k))
    return out


def _страни(четириъгълник) -> list[float]:
    т = list(четириъгълник.exterior.coords)
    return [math.dist(т[0], т[1]), math.dist(т[1], т[2])]


# --- ключодържател и магнит ------------------------------------------------------------------

def знак(широко: float = 40.0, дебело: float = 3.0, дупка: bool = True):
    """Къщичката с „d“: основата и буквата (изпъкнала) като отделни тела."""
    части = лого("dometria-mark.svg")
    към_мм = _в_мм(части["къща"], широко)
    къща = към_мм(части["къща"])
    if дупка:
        # дупката — в покрива, над буквата; в SVG е в (50, 31)
        x0, y0, x1, y1 = части["къща"].bounds
        k = широко / (x1 - x0)
        център = (k * (50 - (x0 + x1) / 2), -k * (31 - (y0 + y1) / 2))
        къща = къща.difference(Point(център).buffer(2.4, quad_segs=24))
    основа = тяло(къща, 0, дебело)
    буква = тяло(към_мм(части["d"]), дебело - 0.01, дебело + ИЗПЪКНАЛО)
    return основа, буква


def магнит(широко: float = 40.0, дебело: float = 4.0, магнит_d: float = 10.2, магнит_h: float = 2.2):
    основа, буква = знак(широко, дебело, дупка=False)
    гнездо = тяло(Point(0, -2.0).buffer(магнит_d / 2, quad_segs=32), -0.01, магнит_h)
    return основа - гнездо, буква


# ------------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="STL за 3D принтер: макет на апартамента и ключодържател")
    parser.add_argument("--plan", type=Path, default=ROOT / "samples" / "demo_apartment" / "plan.json")
    parser.add_argument("--scale", type=float, default=75.0, help="мащаб 1:N (75 → 12,5 м стават 166 мм)")
    parser.add_argument("--style", default="modern", help="стилът на мебелите в макета")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    файлове = []
    за_мащаба = f"1-{args.scale:g}"
    апартамент, лого_тяло, размер = макет(args.plan, args.scale, None)
    файлове += [запиши(апартамент + лого_тяло, args.out / f"apartament-{за_мащаба}.stl"),
                запиши(апартамент, args.out / f"apartament-{за_мащаба}-osnova.stl"),
                запиши(лого_тяло, args.out / f"apartament-{за_мащаба}-logo.stl")]
    с_мебели, лого_тяло, _ = макет(args.plan, args.scale, args.style)
    файлове.append(запиши(с_мебели + лого_тяло, args.out / f"apartament-{за_мащаба}-s-mebeli.stl"))
    print(f"макет 1:{args.scale:g}: {размер[0]:.0f} × {размер[1]:.0f} мм, стени {ОСНОВА + СРЯЗ_MM / args.scale:.1f} мм;"
          f" логото — от {ОСНОВА:.1f} мм (смяна на цвета там)")

    основа, буква = знак()
    файлове += [запиши(основа + буква, args.out / "klyuchodarzhatel.stl"),
                запиши(основа, args.out / "klyuchodarzhatel-osnova.stl"),
                запиши(буква, args.out / "klyuchodarzhatel-d.stl")]
    основа, буква = магнит()
    файлове += [запиши(основа + буква, args.out / "magnit.stl")]
    print("ключодържател 40 мм, 3 мм + буквата 0,8 мм (смяна на цвета на 3,0 мм); магнит — гнездо 10×2 мм отзад")
    for f in файлове:
        mesh = trimesh.load(f)
        print(f"  {f.relative_to(ROOT) if f.is_relative_to(ROOT) else f}: {mesh.bounds[1][0] - mesh.bounds[0][0]:.1f} × "
              f"{mesh.bounds[1][1] - mesh.bounds[0][1]:.1f} × {mesh.bounds[1][2] - mesh.bounds[0][2]:.1f} мм, "
              f"затворен={mesh.is_watertight}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
