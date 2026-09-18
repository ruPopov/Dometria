"""Изправяне и мерене на мрежа, дошла от възстановяване по снимка.

Трите неща, които се объркаха при първия опит, са отделени тук, за да са
проверими всяко само за себе си:

* `stand_up` — от координатите на TripoSR (Z нагоре) към тези на glTF (Y);
* `level` — плотът да легне **хоризонтално**. Магазините снимат отгоре и
  под ъгъл, затова възстановяването излиза наклонено; точно това се
  виждаше като „крив" предмет и не се лекува с въртене около отвесната ос;
* `back_side` — накъде е гърбът. Ползва се само за избор между две
  посоки, защото кадърът вече е фронтален и оста е позната.

Нищо тук не завърта модела около отвесната ос: закотвеното въртене
разваля габаритния куб и предметът застава накриво спрямо своя габарит.
"""
from __future__ import annotations

import math

import numpy as np
import trimesh

LEVEL_LIMIT_DEG = 12.0      # над това наклонът е грешка на възстановяването
FLAT_NORMAL = 0.88          # колко отвесна да е нормалата, за да е „плот"


def stand_up(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """От координатите на TripoSR към тези на glTF: Y нагоре, лице по -Z.

    Два четвърт оборота, и двата безопасни за закотвяне — при 90° и 180°
    габаритният куб остава точен, само широчината и дълбочината си сменят
    местата:

    * −90° около X: TripoSR работи със Z нагоре, glTF иска Y;
    * −90° около Y: оста на обектива се пада по X, а трябва по Z. Измерено
      върху креслото на JYSK: гърбът излизаше на 0.4°, тоест по +X, при
      сила на сигнала 0.201.
    """
    mesh.apply_transform(trimesh.transformations.rotation_matrix(
        math.radians(-90), [1, 0, 0]))
    mesh.apply_transform(trimesh.transformations.rotation_matrix(
        math.radians(-90), [0, 1, 0]))
    return mesh


def top_normal(mesh: trimesh.Trimesh) -> np.ndarray | None:
    """Средната нормала на горната равна повърхност, претеглена по площ.

    Търси се в горната трета, защото там е плотът на масата, седалката на
    стола и горният капак на шкафа.
    """
    low, high = mesh.bounds
    centres, areas = mesh.triangles_center, mesh.area_faces
    normals = mesh.face_normals

    high_enough = centres[:, 1] > low[1] + 0.66 * (high[1] - low[1])
    upward = normals[:, 1] > FLAT_NORMAL
    chosen = high_enough & upward
    if chosen.sum() < 8 or areas[chosen].sum() <= 0:
        return None

    weight = areas[chosen] / areas[chosen].sum()
    mean = (normals[chosen] * weight[:, None]).sum(axis=0)
    length = np.linalg.norm(mean)
    return mean / length if length else None


def level(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, float]:
    """Изправя наклона, така че плотът да е хоризонтален.

    Връща мрежата и ъгъла, с който е изправена. Завъртането е около
    хоризонтална ос, тоест не мени накъде гледа предметът.
    """
    normal = top_normal(mesh)
    if normal is None:
        return mesh, 0.0

    up = np.array([0.0, 1.0, 0.0])
    angle = math.degrees(math.acos(float(np.clip(normal @ up, -1.0, 1.0))))
    if angle < 0.5:
        return mesh, 0.0

    axis = np.cross(normal, up)
    if np.linalg.norm(axis) < 1e-9:
        return mesh, 0.0
    mesh.apply_transform(trimesh.transformations.rotation_matrix(
        math.radians(angle), axis / np.linalg.norm(axis), mesh.centroid))
    return mesh, round(angle, 2)


def tilt_deg(mesh: trimesh.Trimesh) -> float:
    """Колко е наклонен плотът спрямо хоризонтала."""
    normal = top_normal(mesh)
    if normal is None:
        return 0.0
    return round(math.degrees(math.acos(float(np.clip(normal[1], -1.0, 1.0)))), 2)


def back_side(mesh: trimesh.Trimesh) -> tuple[float, float]:
    """Накъде е гърбът: ъгъл в равнината XZ и сила на сигнала.

    Мери се по центровете на стените в горната половина, претеглени по
    площ — облегалката е плътна и висока, седалката отпред е отворена.
    По площ, а не по върхове: опростяването на мрежата размества върховете
    и мярката се променя.
    """
    low, high = mesh.bounds
    centres, areas = mesh.triangles_center, mesh.area_faces
    top = centres[:, 1] > low[1] + 0.55 * (high[1] - low[1])
    if top.sum() < 20 or areas[top].sum() <= 0:
        return 0.0, 0.0

    weight = areas[top] / areas[top].sum()
    middle = (low + high) / 2
    size = np.maximum(high - low, 1e-9)
    dx = ((centres[top, 0] * weight).sum() - middle[0]) / size[0]
    dz = ((centres[top, 2] * weight).sum() - middle[2]) / size[2]
    return round(math.degrees(math.atan2(dz, dx)), 1), round(math.hypot(dx, dz), 4)


def turn_to_front(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, bool]:
    """Обръща модела с лице към -Z, ако е с гърба напред.

    Върти се **само на 180°** — при такъв ъгъл габаритният куб остава
    точен. Произволен ъгъл го надува и предметът застава накриво спрямо
    своя габарит; точно това счупи първия опит. Произволен ъгъл тук не е
    нужен, защото кадърът е избран фронтален.
    """
    if faces_camera(mesh):
        return mesh, False
    mesh.apply_transform(trimesh.transformations.rotation_matrix(
        math.radians(180), [0, 1, 0]))
    return mesh, True


def faces_camera(mesh: trimesh.Trimesh) -> bool:
    """Лицето към -Z ли е, или към +Z.

    Кадърът е избран фронтален, тоест оста отпред-назад съвпада с оста на
    обектива и остава само изборът между две посоки. Сила под 0.12 значи
    симетричен предмет — там посоката е без значение.
    """
    angle, strength = back_side(mesh)
    if strength < 0.12:
        return True
    return math.cos(math.radians(angle - 90)) > 0     # гърбът е към +Z


def face_outward(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Обръща стените навън, ако мрежата е излязла наопаки.

    Отрицателен обем значи обратна навивка: браузърът показва вътрешността
    и мебелта изглежда като безформена топка.
    """
    if mesh.volume < 0:
        mesh.invert()
    return mesh


def biggest_part(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Оставя най-голямото парче — възстановяването ражда откъснати късчета."""
    parts = mesh.split(only_watertight=False)
    return max(parts, key=lambda part: len(part.faces)) if len(parts) > 1 else mesh


def smooth(mesh: trimesh.Trimesh, iterations: int = 12) -> trimesh.Trimesh:
    """Заглажда грапавината, без да мени силуета."""
    if iterations:
        trimesh.smoothing.filter_taubin(mesh, iterations=iterations)
    return mesh


def simplify(mesh: trimesh.Trimesh, target: int = 24_000) -> tuple[trimesh.Trimesh, int]:
    """Смъква стените до разумен за браузър брой, пазейки цветовете.

    Опростяването изхвърля цветовете на върховете, затова всеки нов връх
    взима цвета на най-близкия стар.
    """
    before = len(mesh.faces)
    if before <= target:
        return mesh, before
    try:
        smaller = mesh.simplify_quadric_decimation(face_count=target)
    except Exception:
        return mesh, before

    try:
        from scipy.spatial import cKDTree

        colours = mesh.visual.vertex_colors
        if colours is not None and len(colours) == len(mesh.vertices):
            _, nearest = cKDTree(mesh.vertices).query(smaller.vertices)
            smaller.visual.vertex_colors = colours[nearest]
    except Exception:
        pass
    return smaller, before


def extents_mm(mesh: trimesh.Trimesh, height_mm: float) -> tuple[float, float, float]:
    """Габаритът в милиметри, ако предметът е висок `height_mm`.

    Възстановяването е без мащаб; истинската височина идва от магазина.
    """
    size = mesh.bounds[1] - mesh.bounds[0]
    scale = height_mm / size[1] if size[1] else 1.0
    return (round(float(size[0] * scale), 1), round(float(size[2] * scale), 1),
            round(float(height_mm), 1))


def top_pieces(mesh: trimesh.Trimesh, share: float = 0.12,
               grid: int = 48, speck: float = 0.08) -> int:
    """На колко отделни части се разпада горният край на предмета.

    Възстановяването от една снимка понякога разцепва облегалката на две
    тънки перки. Отпред силуетът е верен и проверката по снимката не го
    хваща — разпадът се вижда само отстрани. А мебелта има една
    облегалка: диван, кресло, легло, шкаф, лампа — всички са с една
    плътна част горе.

    Мери се по отпечатъка в равнината XZ на най-горния слой; дребните
    петънца под `speck` от най-голямото се пренебрегват като шум.
    """
    from scipy import ndimage

    low, high = mesh.bounds
    height = high[1] - low[1]
    if height <= 0:
        return 0

    centres = mesh.triangles_center
    top = centres[centres[:, 1] > high[1] - share * height]
    if len(top) < 20:
        return 0

    span = np.maximum(high - low, 1e-9)
    xs = np.clip(((top[:, 0] - low[0]) / span[0] * (grid - 1)).astype(int), 0, grid - 1)
    zs = np.clip(((top[:, 2] - low[2]) / span[2] * (grid - 1)).astype(int), 0, grid - 1)
    footprint = np.zeros((grid, grid), bool)
    footprint[xs, zs] = True

    labels, count = ndimage.label(footprint)
    if count <= 1:
        return int(count)
    sizes = ndimage.sum(footprint, labels, range(1, count + 1))
    return int((sizes >= sizes.max() * speck).sum())
