"""Изрязване на предмета от снимка — за TRELLIS, когато магазинът няма снимка на
равен фон (диванът е в стая, до масата и килима).

Фонът се маха с rembg (модел isnet-general-use, на процесора на сървъра — снимките
не излизат навън). Ако човекът е очертал предмета, се работи само в правоъгълника
(с малко поле): тогава „най-забележимото“ е точно този предмет, а не масата до него.
Остава най-голямото свързано парче и онези, които са поне 15 % от него (краката на
стола са отделни петна в маската, но са част от предмета).

Изходът е PNG с прозрачен фон, отрязан до предмета. TRELLIS, получил снимка с
прозрачност, ползва нея и не гадае сам какво е предметът.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

МОДЕЛ = "isnet-general-use"
ПОЛЕ = 0.04                 # колко около правоъгълника на човека да се вземе (дял от страната)
НАЙ_МАЛКО, НАЙ_МНОГО = 0.03, 0.97   # каква част от изрязаното може да е предметът
_сесия = None
_ключ = threading.RLock()


class CutoutError(ValueError):
    pass


def _rembg():
    global _сесия
    with _ключ:
        if _сесия is None:
            from rembg import new_session

            _сесия = new_session(МОДЕЛ)
        return _сесия


def _маска(img) -> np.ndarray:
    from rembg import remove

    with _ключ:                                   # onnxruntime е бърз и сам по нишки; едно по едно пази паметта
        out = remove(img, session=_rembg(), only_mask=True, post_process_mask=True)
    return np.asarray(out.convert("L")) > 127


def _чисто(маска: np.ndarray) -> np.ndarray:
    from scipy import ndimage

    етикети, n = ndimage.label(маска)
    if n == 0:
        return маска
    размери = ndimage.sum(маска, етикети, range(1, n + 1))
    пази = [i + 1 for i, s in enumerate(размери) if s >= 0.15 * размери.max()]
    return ndimage.binary_fill_holes(np.isin(етикети, пази))


def cut(src: Path, out: Path, box: tuple[float, float, float, float] | None = None, pad: int = 12) -> dict:
    """box — (x0, y0, x1, y1) като дял от ширината и височината (0–1), или None за
    цялата снимка. Записва RGBA PNG в `out` и връща {"path", "share", "size"}."""
    from PIL import Image

    img = Image.open(src).convert("RGB")
    w, h = img.size
    if box:
        x0, y0, x1, y1 = (float(v) for v in box)
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1) or (x1 - x0) * (y1 - y0) < 0.01:
            raise CutoutError("очертай предмета — правоъгълникът е твърде малък или извън снимката")
        mx, my = ПОЛЕ * (x1 - x0), ПОЛЕ * (y1 - y0)
        l, t = int(max(0, x0 - mx) * w), int(max(0, y0 - my) * h)
        r, b = int(min(1, x1 + mx) * w), int(min(1, y1 + my) * h)
    else:
        l, t, r, b = 0, 0, w, h
    парче = img.crop((l, t, r, b))
    маска = _маска(парче)
    if box:                                       # извън очертаното на човека нищо не остава
        вътре = np.zeros_like(маска)
        bx0, by0 = int(x0 * w) - l, int(y0 * h) - t
        bx1, by1 = int(x1 * w) - l, int(y1 * h) - t
        вътре[max(0, by0):by1, max(0, bx0):bx1] = True
        маска &= вътре
    маска = _чисто(маска)
    дял = float(маска.mean())
    if дял < НАЙ_МАЛКО:
        raise CutoutError("не намерих предмет — очертай го по-плътно")
    if дял > НАЙ_МНОГО:
        raise CutoutError("фонът не се отдели от предмета — очертай само предмета")
    ys, xs = np.where(маска)
    y0_, y1_ = max(0, ys.min() - pad), min(маска.shape[0], ys.max() + pad + 1)
    x0_, x1_ = max(0, xs.min() - pad), min(маска.shape[1], xs.max() + pad + 1)
    rgba = np.dstack([np.asarray(парче), (маска * 255).astype(np.uint8)])[y0_:y1_, x0_:x1_]
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, "RGBA").save(out, optimize=True)
    return {"path": str(out), "share": round(дял, 3), "size": [int(x1_ - x0_), int(y1_ - y0_)]}


def _равен_фон(a: np.ndarray, праг: int = 8) -> np.ndarray | None:
    """Снимка на равен фон (packshot): фонът е един тон по краищата — всичко,
    свързано с краищата и близо до него, е фон. Хваща и бял скрин на почти бял
    фон, където моделите (rembg, а и самият TRELLIS) не намират предмета и
    TRELLIS „опича“ сянката — черен модел. None, ако фонът не е равен."""
    from scipy import ndimage

    краища = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]).astype(np.int16)
    фон = np.median(краища, axis=0)
    if np.mean(np.abs(краища - фон).max(axis=1) < праг) < 0.9:          # краищата не са един тон
        return None
    близо = np.abs(a.astype(np.int16) - фон).max(axis=2) < праг
    етикети, _ = ndimage.label(близо)
    по_края = set(np.unique(np.concatenate([етикети[0], етикети[-1], етикети[:, 0], етикети[:, -1]]))) - {0}
    return ndimage.binary_opening(~np.isin(етикети, list(по_края)), iterations=2)


def for_trellis(src: Path, out: Path, pad: int = 12) -> dict:
    """Снимката за TRELLIS с прозрачен фон: при равен фон — по тона на фона,
    иначе — rembg. Така TRELLIS не гадае сам кое е предметът."""
    from PIL import Image

    img = Image.open(src).convert("RGB")
    a = np.asarray(img)
    маска = _равен_фон(a)
    if маска is None or not (НАЙ_МАЛКО <= маска.mean() <= НАЙ_МНОГО):
        return cut(src, out, None, pad) | {"how": "rembg"}
    маска = _чисто(маска)
    ys, xs = np.where(маска)
    y0, y1 = max(0, ys.min() - pad), min(маска.shape[0], ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(маска.shape[1], xs.max() + pad + 1)
    rgba = np.dstack([a, (маска * 255).astype(np.uint8)])[y0:y1, x0:x1]
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba, "RGBA").save(out, optimize=True)
    return {"path": str(out), "share": round(float(маска.mean()), 3), "size": [int(x1 - x0), int(y1 - y0)], "how": "равен фон"}
