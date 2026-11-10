"""Формата от силуетите на снимките — без вид и без описание.

Снимка точно отпред дава силуета в равнината ширина × височина, снимка
точно отстрани — в дълбочина × височина. Предметът е вътре и в двата:
тялото, което остава, щом пресечеш изтеглените силуети, е **обвивката по
силуетите** (visual hull). За тапицирани и извити неща — кресло с
S-профил, диван, табуретка, лампа — това е самата форма, премерена, а не
налучкана от части; за шкаф губи вдлъбнатините (отворени рафтове), затова
се сравнява със сглобката и печели по-доброто (`core.reconstruct.assembly`).

Силуетите се разпъват до истинските размери (перспективата на снимката
не ги прави по-верни), пресичат се в решетка от около 180 клетки по
най-дългата ос, повърхността се вади с marching cubes и се заглажда.
Дупките остават дупки: примката под седалката, пролуката между краката.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from core.reconstruct.views import crop, load_rgb, mask_with_holes

CELLS = 220


def silhouette(path: str | Path, kind: str, facing: str = "") -> np.ndarray:
    """Маската за обвивката, изрязана до продукта и обърната така, че:
    отпред — колоните са отляво надясно, гледано отпред; отстрани — от
    гърба (колона 0) към лицето."""
    m = mask_with_holes(load_rgb(path, 700), holes=kind == "side")
    if kind in ("front", "back"):
        # светла ивица по ръба на седалката не е процеп — затваря се само
        # тънкото хоризонтално, отвесните пролуки между краката остават
        m = ndimage.binary_closing(m, structure=np.ones((7, 1), bool))
    m = crop(m)
    if kind == "back" or (kind == "side" and facing == "left"):
        m = m[:, ::-1]
    return m


def _resample(mask: np.ndarray, cols: int, rows: int) -> np.ndarray:
    """Маската като числа 0..1 в решетка cols × rows, ред 0 — подът."""
    img = Image.fromarray(mask.astype(np.uint8) * 255).resize((cols, rows), Image.BILINEAR)
    return (np.asarray(img).astype(np.float32) / 255.0)[::-1]


def occupancy(size_mm, front: np.ndarray | None = None, side: np.ndarray | None = None,
              back: np.ndarray | None = None, cells: int = CELLS, top: np.ndarray | None = None):
    """Решетката [x, y, z] със заетостта 0..1 и стъпките ѝ в мм. `top` —
    силуетът отгоре [ред от гърба към лицето, колона отляво надясно]."""
    W, D, H = size_mm
    step = max(W, D, H) / cells
    nx, ny, nz = (max(8, round(v / step)) for v in (W, D, H))
    обем = np.ones((nx, ny, nz), np.float32)
    for m in (front, back):
        if m is not None:
            F = _resample(m, nx, nz)                     # [z, x]
            обем = np.minimum(обем, F.T[:, None, :])
    if side is not None:
        S = _resample(side, ny, nz)                      # [z, y]
        обем = np.minimum(обем, S.T[None, :, :])
    if top is not None:
        T = np.asarray(Image.fromarray(top.astype(np.uint8) * 255).resize((nx, ny), Image.BILINEAR),
                       dtype=np.float32) / 255.0       # [y, x], без обръщане — ред 0 е гърбът
        обем = np.minimum(обем, T.T[:, :, None])
    return обем, (W / nx, D / ny, H / nz)


def visual_hull(size_mm, front: np.ndarray | None = None, side: np.ndarray | None = None,
                back: np.ndarray | None = None, cells: int = CELLS, top: np.ndarray | None = None):
    """Обвивката в координатите на продукта, мм: x отляво надясно (гледано
    отпред), y от гърба към лицето, z от пода."""
    import trimesh
    from skimage.measure import marching_cubes

    обем, стъпки = occupancy(size_mm, front, side, back, cells, top)
    # по-силно заглаждане — иначе пресечените силуети (особено с изгледа отгоре)
    # дават стъпала по решетката, които рендерът чертае като концентрични линии
    обем = ndimage.gaussian_filter(np.pad(обем, 3), 1.2)
    verts, faces, _, _ = marching_cubes(обем, 0.5, spacing=стъпки)
    verts -= np.array(стъпки) * 3
    mesh = trimesh.Trimesh(verts, faces, process=True)
    # само тялото: трохи от шума по ръба на маската не са продукт
    части = mesh.split(only_watertight=False)
    if len(части) > 1:
        голям = max(p.volume if p.is_volume else 0.0 for p in части) or 1.0
        mesh = trimesh.util.concatenate([p for p in части if (p.volume if p.is_volume else 0.0) >= 0.02 * голям]
                                        or [max(части, key=lambda p: len(p.faces))])
    trimesh.smoothing.filter_taubin(mesh, iterations=20)
    return mesh


def top_mask(mesh_gltf, size_mm, cells: int = 240) -> np.ndarray:
    """Силуетът отгоре на модел в координатите на огледа (glTF, м): всеки
    триъгълник, проектиран на пода. Ред 0 — гърбът, колона 0 — левият край,
    гледано отпред (x = W/2 − X, y = D/2 − Z)."""
    from PIL import ImageDraw

    W, D, _ = size_mm
    nx = max(16, round(cells * W / max(W, D)))
    ny = max(16, round(cells * D / max(W, D)))
    v = np.asarray(mesh_gltf.vertices, dtype=float)
    колони = (W / 2 - v[:, 0] * 1000.0) / W * (nx - 1)
    редове = (D / 2 - v[:, 2] * 1000.0) / D * (ny - 1)
    img = Image.new("L", (nx, ny), 0)
    draw = ImageDraw.Draw(img)
    for f in np.asarray(mesh_gltf.faces):
        draw.polygon([(float(колони[i]), float(редове[i])) for i in f], fill=255)
    return np.asarray(img) > 127


def write_for_blender(mesh, size_mm, path: Path) -> Path:
    """В координатите на Blender, в метри: лицето към +Y, отляво на снимката
    → +X (както при всички строители: X = W/2 − x)."""
    W, D, _ = size_mm
    m = mesh.copy()
    T = np.diag([-0.001, 0.001, 0.001, 1.0])
    T[0, 3], T[1, 3] = W / 2 * 0.001, -D / 2 * 0.001
    m.apply_transform(T)                  # огледалното по x обръща и стените — trimesh ги оправя
    path.parent.mkdir(parents=True, exist_ok=True)
    m.export(path)
    return path


def to_gltf(mesh, size_mm):
    """От координатите на продукта (мм) към тези на огледа (glTF, м):
    X = W/2 − x, нагоре — z, напред (−Z е лицето) — D/2 − y."""
    W, D, _ = size_mm
    m = mesh.copy()
    T = np.array([[-0.001, 0, 0, W / 2 * 0.001], [0, 0, 0.001, 0], [0, -0.001, 0, D / 2 * 0.001], [0, 0, 0, 1]])
    m.apply_transform(T)
    return m


def three_quarter_iou(mesh_gltf, photo_mask: np.ndarray) -> float:
    """Колко силуетът под ъгъл прилича на снимката под ъгъл — от двете
    предни страни (снимката може да е отляво или отдясно)."""
    from tools.render_views import render
    from core.reconstruct.views import shape_iou

    най = 0.0
    for az in (148.0, 212.0):
        най = max(най, shape_iou(photo_mask, render(mesh_gltf, az, size=420, elevation_deg=14.0, маска=True)))
    return най


def choose_facing(size_mm, side_photo_mask: np.ndarray, three_quarter_mask: np.ndarray,
                  front: np.ndarray | None = None, back: np.ndarray | None = None) -> tuple[str, dict]:
    """Накъде гледа лицето на снимката отстрани („right“ — надясно): двете
    посоки се строят грубо и се сравняват със снимката под ъгъл."""
    оценки = {}
    for посока, маска in (("right", side_photo_mask), ("left", side_photo_mask[:, ::-1])):
        пробна = visual_hull(size_mm, front, маска, back, cells=90)
        оценки[посока] = round(three_quarter_iou(to_gltf(пробна, size_mm), three_quarter_mask), 3)
    return max(оценки, key=оценки.get), оценки
