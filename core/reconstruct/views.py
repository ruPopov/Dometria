"""Изгледите: коя снимка какво показва и дали става за геометрия.

Магазинът дава осем снимки, но не осем изгледа на продукта: на ODDER те
са гардеробът отпред (два пъти, с различно плъзнати врати), отворен,
огледалото отблизо, дръжката отблизо, лостът отвътре, стаята — и
комплект **закачалки**. Досега силуетът се сравняваше с първата „снимка на
равен фон", а тя можеше да са закачалките.

Всяка снимка тук получава вид, с причината за него:

``front``       продуктът отпред, на равен фон — от нея се мери;
``front_open``  отпред, но с отворени врати — вижда се вътрешността;
``three_quarter`` / ``side``  под ъгъл или отстрани (по пропорциите);
``detail``      отблизо — продуктът излиза извън кадъра;
``accessory``   друг предмет (редки, тънки форми, чужд цвят);
``context``     не е на равен фон — в стая или толкова отблизо, че продуктът
                запълва кадъра; не се мери (двете не се различават надеждно).

Пропорциите се сравняват с **истинските** размери: предмет 179 × 201 см
отпред е висок колкото широк; отстрани (62 × 201) — три пъти по-висок.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage


@dataclass
class ViewInfo:
    path: str
    kind: str
    aspect: float = 0.0            # ширина / височина на силуета
    fill: float = 0.0              # колко от правоъгълника на силуета е продукт
    body_share: float = 0.0        # колко от силуета е в основния цвят
    reasons: list[str] = field(default_factory=list)
    facing: str = ""               # отстрани: накъде гледа лицето на продукта в кадъра (left/right)

    def as_dict(self) -> dict:
        return asdict(self)


def load_rgb(path: str | Path, max_side: int = 900) -> np.ndarray:
    img = Image.open(path).convert("RGB")
    k = max_side / max(img.size)
    if k < 1:
        img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    return np.asarray(img).astype(np.float32) / 255.0


def hsv(a: np.ndarray) -> np.ndarray:
    mx, mn = a.max(axis=2), a.min(axis=2)
    d = mx - mn + 1e-6
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    h = np.where(mx == r, (g - b) / d % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60.0
    s = np.where(mx > 0, (mx - mn) / (mx + 1e-6), 0)
    return np.dstack([h, s, mx])


def lab(a: np.ndarray) -> np.ndarray:
    c = np.where(a > 0.04045, ((a + 0.055) / 1.055) ** 2.4, a / 12.92)
    xyz = c @ np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]).T
    xyz = xyz / np.array([0.9505, 1.0, 1.089])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.dstack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])])


def background_plain(a: np.ndarray) -> float:
    """Колко от рамката на кадъра е равен фон (0..1): светъл — или тъмен
    студиен (бялата тоалетна на Bauhaus е на черен фон; преди минаваше за
    „в стая“ и не се мереше). Магазините изрязват плътно отгоре и отдолу,
    затова се гледат и само страните."""
    def дял(px):
        s = hsv(px[None])[0]
        светъл = float(((s[:, 2] > 0.8) & (s[:, 1] < 0.12)).mean())
        тъмен = float(((s[:, 2] < 0.16) & (np.abs(px - np.median(px, axis=0)).max(axis=1) < 0.06)).mean())
        return max(светъл, тъмен)
    return max(дял(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])),
               дял(np.concatenate([a[:, 0], a[:, -1]])))


def product_mask(a: np.ndarray) -> np.ndarray:
    """Продуктът на равен фон: фонът е светлото и безцветно, свързано с
    краищата (заедно с меките сенки на пода); дупките вътре — огледалото,
    бялата вътрешност — са продукт."""
    s = hsv(a)
    фон_цвят = np.median(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]), axis=0)
    близо = (np.abs(a - фон_цвят).max(axis=2) < 0.09) | ((s[..., 2] > 0.86) & (s[..., 1] < 0.08))
    labels, _ = ndimage.label(близо)
    edge = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))) - {0}
    фон = np.isin(labels, list(edge))
    mask = ndimage.binary_fill_holes(~фон)
    mask = ndimage.binary_opening(mask, iterations=2)
    # само най-голямото тяло — сянка или етикет встрани не са продуктът
    labels, n = ndimage.label(mask)
    if n > 1:
        sizes = ndimage.sum(mask, labels, range(1, n + 1))
        mask = labels == (int(np.argmax(sizes)) + 1)
    return mask


def studio_mask(a: np.ndarray) -> np.ndarray:
    """Продуктът на студиен фон, и когато е бял на бял фон: фонът се пълни от
    краищата само през гладки места (без ръб) в цвета му. Белият шкаф на
    JYSK е на 0,02 от фона — по цвят се слива, но контурът му спира
    пълненето. Без ръб (мека сянка на пода) пълненето минава — тя е фон."""
    сиво = a.mean(axis=2)
    ръб = ndimage.gaussian_gradient_magnitude(сиво, 1.0)
    фон_цвят = np.median(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]), axis=0)
    s = hsv(a)
    близо = (np.abs(a - фон_цвят).max(axis=2) < 0.09) | ((s[..., 2] > 0.86) & (s[..., 1] < 0.08))
    # прагът — по шума на самия фон (краищата на кадъра), не твърд
    краища = np.concatenate([ръб[0], ръб[-1], ръб[:, 0], ръб[:, -1]])
    гладко = ръб < max(0.012, 3.0 * float(np.median(краища)))
    labels, _ = ndimage.label(близо & гладко)
    edge = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))) - {0}
    фон = np.isin(labels, list(edge))
    # ръбовете на самия фон (шум, преливане) — към съседния фон, ако са тънки
    # (с подложка: затварянето иначе изяжда краищата на кадъра и тесните
    # ивици фон спират да ги докосват — и стават „дупки“, запълнени като продукт)
    фон = ndimage.binary_closing(np.pad(фон, 3, mode="edge"), iterations=2)[3:-3, 3:-3] & близо
    mask = ndimage.binary_fill_holes(~фон)
    mask = ndimage.binary_opening(mask, iterations=2)
    labels, n = ndimage.label(mask)
    if n > 1:
        sizes = ndimage.sum(mask, labels, range(1, n + 1))
        mask = labels == (int(np.argmax(sizes)) + 1)
    return mask


def mask_with_holes(a: np.ndarray, holes: bool = True) -> np.ndarray:
    """Силуетът с истинските дупки: затворените области във фона (примката
    под седалката на извито кресло, пролуката между краката) не са продукт.
    Отпред дупки не се търсят (`holes=False`): огледало и стъкло там
    отразяват фона и изглеждат като дупка — а отстрани профилът ги няма.
    `product_mask` ги запълва — там дупка в гардероба е огледало. Дупка е
    само област точно в цвета на фона и не по-малка от 0,2 % от силуета."""
    mask = product_mask(a)
    по_ръба = studio_mask(a)
    if mask.sum() < 0.8 * по_ръба.sum() and по_ръба.mean() < 0.97:      # не целият кадър
        # бял предмет на бял фон: по цвят се губи, по ръба — не; дупки тук
        # не се търсят — бялата вътрешност не се различава от фона
        return по_ръба
    if not holes:
        return mask
    фон_цвят = np.median(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]), axis=0)
    фон = (np.abs(a - фон_цвят).max(axis=2) < 0.06) & mask
    фон = ndimage.binary_opening(фон, iterations=2)
    labels, n = ndimage.label(фон)
    if n:
        sizes = ndimage.sum(фон, labels, range(1, n + 1))
        големи = [i + 1 for i, s_ in enumerate(sizes) if s_ >= 0.002 * mask.sum()]
        mask = mask & ~np.isin(labels, големи)
    return mask


def outline_only(mask: np.ndarray) -> bool:
    """Маска само от контури — чертеж, не снимка: запълнено, тялото е
    повече от двойно по-голямо. Такъв силует не се мери."""
    пълно = ndimage.binary_fill_holes(mask).sum()
    return bool(пълно and mask.sum() / пълно < 0.5)


def palette(a: np.ndarray, mask: np.ndarray, k: int = 6) -> list[tuple[np.ndarray, float]]:
    """Основните цветове в силуета (sRGB 0..1) с дяла им — k-средни в Lab."""
    px = a[mask]
    if len(px) > 20000:
        px = px[np.random.default_rng(0).choice(len(px), 20000, replace=False)]
    L = lab(px[None])[0]
    центрове = L[np.linspace(0, len(L) - 1, k).astype(int)]
    for _ in range(12):
        близък = np.argmin(((L[:, None] - центрове[None]) ** 2).sum(-1), axis=1)
        for j in range(k):
            if (близък == j).any():
                центрове[j] = L[близък == j].mean(0)
    out = []
    for j in range(k):
        дял = float((близък == j).mean())
        if дял > 0:
            out.append((np.median(px[близък == j], axis=0), дял))
    return sorted(out, key=lambda c: -c[1])


def crop(mask: np.ndarray) -> np.ndarray:
    ys, xs = np.where(mask)
    if not len(ys):
        return mask
    return mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def shape_iou(a: np.ndarray, b: np.ndarray, n: int = 256) -> float:
    """IoU на формата: двете маски, изрязани до съдържанието и разпънати до
    един квадрат. Пропорциите са от истинските размери; тук се сравнява
    контурът — профил, дупки, крака — не перспективата на снимката."""
    def норм(m):
        c = crop(m)
        if not c.size or not c.any():
            return np.zeros((n, n), bool)
        return np.asarray(Image.fromarray(c.astype(np.uint8) * 255).resize((n, n), Image.BILINEAR)) > 127
    x, y = норм(a), норм(b)
    union = (x | y).sum()
    return round(float((x & y).sum() / union), 3) if union else 0.0


def body_colour(a: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Основният цвят: най-честият цвят в силуета (не средното — огледалото
    и дръжките иначе го разреждат)."""
    px = a[mask]
    q = np.clip((px * 15).astype(int), 0, 14)
    keys = q[:, 0] * 225 + q[:, 1] * 15 + q[:, 2]
    top = np.bincount(keys).argmax()
    return np.median(px[keys == top], axis=0)


def classify(path: str | Path, real_mm, primary_body: np.ndarray | None = None) -> ViewInfo:
    """Видът на една снимка и защо."""
    w, d, h = real_mm
    a = load_rgb(path)
    info = ViewInfo(str(path), "context")
    plain = background_plain(a)
    if plain < 0.6:
        info.reasons.append(f"не е на равен фон ({plain:.0%} от рамката) — стая или кадър отблизо; не се мери")
        return info
    mask = product_mask(a)
    if mask.sum() < 0.03 * mask.size:
        info.kind = "accessory"
        info.reasons.append("почти нищо на кадъра")
        return info
    ys, xs = np.where(mask)
    bw, bh = int(np.ptp(xs)) + 1, int(np.ptp(ys)) + 1
    info.aspect = round(bw / bh, 3)
    info.fill = round(float(mask.sum() / (bw * bh)), 3)
    body = body_colour(a, mask)
    L = lab(a)
    body_lab = lab(body[None, None])[0, 0]
    info.body_share = round(float((np.linalg.norm(L[mask] - body_lab, axis=1) < 16).mean()), 3)
    докосва = [ys.min() <= 2, ys.max() >= a.shape[0] - 3, xs.min() <= 2, xs.max() >= a.shape[1] - 3]
    if primary_body is not None:
        # в цвета на продукта: отвореният гардероб още има рамката си,
        # закачалките — нищо
        свой = float((np.linalg.norm(L[mask] - lab(primary_body[None, None])[0, 0], axis=1) < 18).mean())
        if свой < 0.05:
            info.kind = "accessory"
            info.reasons.append(f"само {свой:.0%} от силуета е в цвета на продукта — друг предмет")
            return info
    if info.fill < 0.45:
        info.kind = "accessory"
        info.reasons.append(f"рядка форма (запълва {info.fill:.0%}) — не е този продукт")
        return info
    отпред, отстрани = w / h, d / h
    цял = abs(info.aspect - отпред) <= 0.18 * отпред or abs(info.aspect - отстрани) <= 0.25 * отстрани
    # плътно изрязан кадър докосва горе и долу; отблизо — излиза и встрани
    if (докосва[2] or докосва[3]) and sum(докосва) >= 2 and not цял:
        info.kind = "detail"
        info.reasons.append("продуктът излиза извън кадъра — отблизо")
        return info
    if abs(info.aspect - отпред) <= 0.18 * отпред:
        if info.body_share < 0.45:
            info.kind = "front_open"
            info.reasons.append(f"пропорции отпред ({info.aspect} ≈ {отпред:.2f}), "
                                f"но основният цвят е само {info.body_share:.0%} — отворен")
        else:
            info.kind = "front"
            info.reasons.append(f"пропорции отпред ({info.aspect} ≈ {отпред:.2f})")
        return info
    if abs(info.aspect - отстрани) <= 0.25 * отстрани:
        info.kind = "side"
        info.reasons.append(f"пропорции отстрани ({info.aspect} ≈ {отстрани:.2f})")
        return info
    if отстрани < info.aspect < (w + d) / h * 1.1:
        info.kind = "three_quarter"
        info.reasons.append(f"между отпред и отстрани ({info.aspect})")
        return info
    info.kind = "detail"
    info.reasons.append(f"пропорциите ({info.aspect}) не са на целия продукт")
    return info


def classify_all(paths: list[str], real_mm) -> list[ViewInfo]:
    """Всички снимки; основният цвят се взима от първия изглед отпред."""
    first = [classify(p, real_mm) for p in paths]
    primary = next((v for v in first if v.kind == "front"), None)
    if primary is None:
        return first
    a = load_rgb(primary.path)
    body = body_colour(a, product_mask(a))
    return [classify(p, real_mm, body) for p in paths]
