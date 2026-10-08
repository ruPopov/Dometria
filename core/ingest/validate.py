"""Докладът за модела: колко прилича и колко е точен — с числа, не с думи.

* **dimension_accuracy** — габаритът на готовия GLB срещу обявените
  размери: 1 − най-голямата относителна грешка по трите оси;
* **silhouette_score** — силуетът на модела срещу силуета от снимката на
  равен фон (IoU на двете маски, всяка вписана в квадрат със запазени
  пропорции). Магазините снимат от три четвърти, затова моделът се
  рисува от няколко ъгъла и се взима най-близкият (``best_view``);
* **colour_match** — средният цвят на продукта на снимката срещу този на
  модела (1 − ΔE/100 в Lab);
* **image_similarity** — средното на силуета и цвета. Не е „снимката е
  същата", а груба мярка дали моделът е от същото семейство форми;
* **geometry_warnings** — габарит, начало, стени, висящи парчета.

Без снимка на равен фон силуетът и цветът остават ``None`` — не се
измислят.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import trimesh
from PIL import Image

from core.ingest.normalize import accuracy, geometry_warnings, measure_glb
from core.ingest.record import Validation

# ъгли на изгледите (виж `tools.render_views.render`: при 180° камерата е
# откъм лицето на модела, което в glTF гледа към −Z)
VIEWS = {"front": (180.0, 8.0), "three_quarter": (145.0, 18.0), "three_quarter_left": (215.0, 18.0),
         "side": (90.0, 3.0), "top": (180.0, 89.0)}
PREVIEWS = ("front", "side", "three_quarter")
MASK = 128


def _mesh(path: Path):
    from tools.render_views import load_mesh

    return load_mesh(path)


def _mask_from_render(img: Image.Image) -> np.ndarray:
    a = np.asarray(img.convert("RGB")).astype(int)
    return np.abs(a - 245).max(axis=2) > 6


def _mask_from_cutout(path: str) -> np.ndarray:
    with Image.open(path) as img:
        return np.asarray(img.convert("RGBA"))[:, :, 3] > 127


def _square(mask: np.ndarray) -> np.ndarray:
    """Маската, изрязана до съдържанието и вписана в квадрат със запазени
    пропорции — за да се сравнява форма, не положение и мащаб."""
    ys, xs = np.where(mask)
    if not len(ys):
        return np.zeros((MASK, MASK), bool)
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = crop.shape
    side = max(h, w)
    canvas = np.zeros((side, side), bool)
    canvas[(side - h) // 2:(side - h) // 2 + h, (side - w) // 2:(side - w) // 2 + w] = crop
    return np.asarray(Image.fromarray(canvas.astype(np.uint8) * 255).resize((MASK, MASK))) > 127


def iou(a: np.ndarray, b: np.ndarray) -> float:
    a, b = _square(a), _square(b)
    union = (a | b).sum()
    return round(float((a & b).sum() / union), 3) if union else 0.0


def _lab(rgb) -> np.ndarray:
    c = np.asarray(rgb, float) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]).T
    xyz /= np.array([0.9505, 1.0, 1.089])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


def render_previews(glb: Path, folder: Path, size: int = 480) -> dict[str, str]:
    from tools.render_views import render

    folder.mkdir(parents=True, exist_ok=True)
    mesh = _mesh(glb)
    out = {}
    for name in PREVIEWS:
        az, el = VIEWS[name]
        path = folder / f"{name}.png"
        render(mesh, az, size=size, elevation_deg=el).save(path)
        out[name] = str(path)
    return out


def validate(glb: Path, real_mm, images: list[dict], previews_dir: Path) -> Validation:
    from tools.render_views import render

    m = measure_glb(glb)
    v = Validation(dimension_accuracy=accuracy(real_mm, m["size_mm"]),
                   geometry_warnings=geometry_warnings(m, real_mm))
    v.previews = render_previews(glb, previews_dir)

    cutouts = [i for i in images if i.get("processed")]
    if not cutouts:
        v.geometry_warnings.append("няма снимка на равен фон — силуетът и цветът не се сравняват")
        return v
    mesh = _mesh(glb)
    renders = {name: render(mesh, az, size=MASK * 2, elevation_deg=el) for name, (az, el) in VIEWS.items()}
    best, best_view, best_ref = -1.0, "", None
    for ref in cutouts[:4]:
        photo = _mask_from_cutout(ref["processed"])
        for name, img in renders.items():
            score = iou(_mask_from_render(img), photo)
            if score > best:
                best, best_view, best_ref = score, name, ref
    v.silhouette_score, v.best_view = best, best_view
    # цветът: медианата на пикселите на продукта на снимката и в изгледа
    with Image.open(best_ref["processed"]) as img:
        rgba = np.asarray(img.convert("RGBA"))
    photo_rgb = np.median(rgba[rgba[:, :, 3] > 127][:, :3], axis=0)
    r = np.asarray(renders[best_view].convert("RGB"))
    model_rgb = np.median(r[_mask_from_render(renders[best_view])], axis=0)
    delta = float(np.linalg.norm(_lab(photo_rgb) - _lab(model_rgb)))
    v.colour_match = round(max(0.0, 1.0 - delta / 100.0), 3)
    v.image_similarity = round((v.silhouette_score + v.colour_match) / 2, 3)
    if v.silhouette_score < 0.5:
        v.geometry_warnings.append(f"силуетът прилича слабо на снимката (IoU {v.silhouette_score})")
    return v


def final_confidence(provider_confidence: float, v: Validation) -> float:
    """Увереността в модела: на доставчика × точността на габарита, а ако
    има снимка — и колко прилича силуетът."""
    c = provider_confidence * max(0.0, v.dimension_accuracy or 0.0)
    if v.silhouette_score is not None:
        c *= 0.6 + 0.4 * v.silhouette_score
    return round(c, 3)
