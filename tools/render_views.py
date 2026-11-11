"""Прави изгледи на 3D модел, за да може ИИ да ги разгледа.

Няма OpenGL в тази машина, затова рендерът е свой: проекция, Z-буфер и
плоско засенчване с numpy. За 24 000 стени отнема части от секундата, а
проектът не получава нова зависимост — за олимпиада това е плюс.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image

BACKGROUND = 245
LIGHT = np.array([0.4, 0.75, 0.5])      # отгоре и малко отпред
LIGHT = LIGHT / np.linalg.norm(LIGHT)


def camera_basis(azimuth_deg: float, elevation_deg: float = 18.0):
    """Единични вектори надясно, нагоре и назад за камерата."""
    az, el = math.radians(azimuth_deg), math.radians(elevation_deg)
    # посока от камерата към предмета
    forward = np.array([-math.sin(az) * math.cos(el), -math.sin(el), -math.cos(az) * math.cos(el)])
    forward /= np.linalg.norm(forward)
    right = np.cross(np.array([0.0, 1.0, 0.0]), -forward)
    right /= np.linalg.norm(right)
    up = np.cross(-forward, right)
    return right, up, forward


def face_colours(mesh) -> np.ndarray:
    """Цвят на всяка стена: от стените, иначе от върховете, иначе сиво.

    Досега се четяха само цветовете по върхове. Слятата сцена ги няма —
    цветът ѝ е по стени — и целият модел излизаше в 170,170,170.
    """
    visual = getattr(mesh, "visual", None)
    if visual is not None:
        for вземи in (lambda: np.asarray(visual.face_colors),
                      lambda: np.asarray(visual.to_color().face_colors)):
            try:
                по_стени = вземи()
            except Exception:                              # noqa: BLE001
                continue
            if len(по_стени) == len(mesh.faces):
                return по_стени[:, :3].astype(float)
        try:
            по_върхове = np.asarray(visual.to_color().vertex_colors)[:, :3]
            if len(по_върхове) == len(mesh.vertices):
                return по_върхове[mesh.faces].mean(axis=1).astype(float)
        except Exception:                                  # noqa: BLE001
            pass
    return np.full((len(mesh.faces), 3), 170.0)


def материален_цвят(геометрия):
    """Основният цвят на материала ѝ като uint8 RGBA, или None."""
    материал = getattr(getattr(геометрия, "visual", None), "material", None)
    # glTF не записва цвета, когато е бял (1, 1, 1 по подразбиране), а
    # `main_color` тогава дава сиво — белият бюфет излизаше тъмносив и
    # съдията четеше „сив корпус“
    if материал is not None and type(материал).__name__ == "PBRMaterial" \
            and getattr(материал, "baseColorFactor", None) is None \
            and getattr(материал, "baseColorTexture", None) is None:
        return np.array([255, 255, 255, 255], np.uint8)
    for поле in ("baseColorFactor", "main_color", "diffuse"):
        стойност = getattr(материал, поле, None)
        if стойност is None:
            continue
        цвят = np.asarray(стойност, dtype=float).ravel()
        if цвят.max() <= 1.001:            # някои материали пишат 0..1
            цвят = цвят * 255.0
        if поле == "baseColorFactor":
            # glTF пази цвета линеен; на екрана (и пред съдията) е sRGB —
            # иначе всеки модел излиза по-тъмен, сивият диван — черен
            л = цвят[:3] / 255.0
            цвят[:3] = np.where(л <= 0.0031308, л * 12.92, 1.055 * л ** (1 / 2.4) - 0.055) * 255.0
        if цвят.size == 3:
            цвят = np.append(цвят, 255.0)
        return цвят[:4].round().clip(0, 255).astype(np.uint8)
    return None


def load_mesh(path):
    """GLB като една мрежа с цветовете на материалите — за рендера."""
    сцена = trimesh.load(path, process=False)
    return с_цветовете_на_материалите(сцена) if hasattr(сцена, "geometry") else сцена


def с_цветовете_на_материалите(сцена):
    """Слива сцената в една мрежа, но пази цвета на всеки материал.

    `Scene.to_geometry()` слепва геометриите и материалите им се губят —
    `face_colours` връщаше 170,170,170 за целия модел. Преглеждах моделите
    точно през този рендер и четях от него „скринът е сив", когато си беше
    бял: рендерът показваше само форма.

    Цветът се пише като uint8. `ColorVisuals` чете числата с плаваща
    запетая като 0..1 и всичко над единица става бяло.
    """
    части = []
    for възел in сцена.graph.nodes_geometry:
        преобразуване, име = сцена.graph[възел]
        геометрия = сцена.geometry[име].copy()
        геометрия.apply_transform(преобразуване)
        изглед = сцена.geometry[име].visual
        if getattr(getattr(изглед, "material", None), "baseColorTexture", None) is not None \
                and getattr(изглед, "uv", None) is not None:
            # модел с текстура (от снимките, от Tripo): цветът на всеки връх се взима
            # от нея — иначе целият излиза в цвета на материала (бял или тъмносив)
            try:
                геометрия.visual = геометрия.visual.to_color()
                части.append(геометрия)
                continue
            except Exception:                              # noqa: BLE001
                pass
        цвят = материален_цвят(сцена.geometry[име])
        if цвят is not None:
            геометрия.visual = trimesh.visual.ColorVisuals(
                геометрия,
                face_colors=np.tile(цвят, (len(геометрия.faces), 1)))
        части.append(геометрия)
    return trimesh.util.concatenate(части) if части else сцена.to_geometry()


def render(mesh, azimuth_deg: float, size: int = 360, elevation_deg: float = 18.0,
           разсеяна: float = 0.55, контури_mm: float = 0.0, маска: bool = False):
    """Един изглед: azimuth 0° гледа предмета отпред, тоест откъм −Z.
    ``маска=True`` връща само силуета (bool) — за сравнение със снимка.

    ``контури_mm`` > 0 чертае тъмна линия там, където дълбочината скача с
    повече от толкова милиметра — стъпалото между рамката и вратите, което
    на снимката е сянка, а при плоско засенчване изобщо не личи."""
    right, up, forward = camera_basis(azimuth_deg, elevation_deg)
    points = np.asarray(mesh.vertices, dtype=float)
    centre = (mesh.bounds[0] + mesh.bounds[1]) / 2
    local = points - centre

    # координати в равнината на екрана и дълбочина
    sx = local @ right
    sy = local @ up
    depth = local @ forward

    span = max(sx.max() - sx.min(), sy.max() - sy.min()) or 1.0
    scale = (size * 0.82) / span
    px = (sx * scale + size / 2).astype(np.int32)
    py = (size / 2 - sy * scale).astype(np.int32)

    normals = np.asarray(mesh.face_normals, dtype=float)
    # Разсеяната съставка беше 0.25 и всяка неосветена стена падаше на
    # четвърт от цвета си. Формата личеше, но цветът — не, а листът за
    # сверка се гледа тъкмо за цвета.
    shade = (np.clip(np.abs(normals @ LIGHT), 0.0, 1.0) * (1.0 - разсеяна)
             + разсеяна)
    colours = face_colours(mesh) * shade[:, None]

    image = np.full((size, size, 3), BACKGROUND, dtype=np.float32)
    zbuffer = np.full((size, size), np.inf, dtype=np.float32)

    faces = np.asarray(mesh.faces)
    order = np.argsort(-depth[faces].mean(axis=1))      # отдалечените първи
    for index in order:
        a, b, c = faces[index]
        fill_triangle(image, zbuffer,
                      (px[a], py[a], depth[a]), (px[b], py[b], depth[b]),
                      (px[c], py[c], depth[c]), colours[index])
    if маска:
        # силуетът от геометрията, не от цвета: бял предмет на светъл фон
        # иначе се слива с фона
        return np.isfinite(zbuffer)
    if контури_mm > 0:
        # само хоризонталните стъпала (скок по височина): отвесните фуги
        # между вратите не трябват и се бъркат с дръжки
        z = np.where(np.isfinite(zbuffer), zbuffer, np.nan)
        dz = np.abs(np.diff(z, axis=0, prepend=np.nan))
        скок = (np.nan_to_num(dz, nan=0.0) > контури_mm / 1000.0) & np.isfinite(zbuffer)
        image[скок] *= 0.55
    return Image.fromarray(np.clip(image, 0, 255).astype(np.uint8))


def fill_triangle(image, zbuffer, p0, p1, p2, colour) -> None:
    """Запълва един триъгълник с проверка по дълбочина."""
    size = image.shape[0]
    xs = [p0[0], p1[0], p2[0]]
    ys = [p0[1], p1[1], p2[1]]
    x0, x1 = max(min(xs), 0), min(max(xs) + 1, size)
    y0, y1 = max(min(ys), 0), min(max(ys) + 1, size)
    if x0 >= x1 or y0 >= y1:
        return

    ax, ay = p0[0], p0[1]
    bx, by = p1[0], p1[1]
    cx, cy = p2[0], p2[1]
    area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    if area == 0:
        return

    yy, xx = np.mgrid[y0:y1, x0:x1]
    w0 = ((bx - ax) * (yy - ay) - (by - ay) * (xx - ax)) / area
    w1 = ((cx - bx) * (yy - by) - (cy - by) * (xx - bx)) / area
    inside = (w0 >= 0) & (w1 >= 0) & (w0 + w1 <= 1)
    if not inside.any():
        return

    # Дълбочина по барицентрични тегла. `w0` е теглото на **третия** връх,
    # `w1` — на първия; остатъкът е на втория. Тук p0 и p1 бяха разменени
    # и дълбочината излизаше накриво. По равни стени грешката е малка, но
    # между две близки успоредни повърхности — врата на три милиметра пред
    # корпуса — печелеше ту едната, ту другата и по лицето на гардероба
    # минаваха назъбени триъгълници.
    depth = p1[2] + (p0[2] - p1[2]) * w1 + (p2[2] - p1[2]) * w0
    patch = zbuffer[y0:y1, x0:x1]
    nearer = inside & (depth < patch)
    if not nearer.any():
        return
    patch[nearer] = depth[nearer]
    image[y0:y1, x0:x1][nearer] = colour


def contact_sheet(mesh, angles=(0, 45, 90, 135, 180, 225, 270, 315),
                  size: int = 300, label: bool = True) -> Image.Image:
    """Всички изгледи в един ред с надписи — така ИИ ги сравнява наведнъж."""
    from PIL import ImageDraw, ImageFont

    # вграденият шрифт на PIL няма кирилица и надписите излизат квадратчета
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)
    except OSError:
        font = ImageFont.load_default()

    views = [render(mesh, angle, size=size) for angle in angles]
    strip = Image.new("RGB", (size * len(views), size + (26 if label else 0)), (255, 255, 255))
    for index, view in enumerate(views):
        strip.paste(view, (index * size, 0))
    if label:
        draw = ImageDraw.Draw(strip)
        for index, angle in enumerate(angles):
            draw.text((index * size + 8, size + 5), f"изглед {index + 1} ({angle}°)",
                      fill=(20, 20, 20), font=font)
    return strip


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Прави изгледи на модел")
    parser.add_argument("model", type=Path)
    parser.add_argument("-o", "--out", type=Path, default=Path("views.png"))
    parser.add_argument("--size", type=int, default=300)
    args = parser.parse_args(argv)

    mesh = trimesh.load(args.model, force="mesh")
    contact_sheet(mesh, size=args.size).save(args.out)
    print(f"  {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
