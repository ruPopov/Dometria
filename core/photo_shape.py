"""Мерки върху снимка на продукт: кое е предметът и колко фронтално е снет.

Възстановяването от една снимка излиза така, както обективът вижда
предмета. Затова изборът на снимка е най-важната стъпка: подадена
фронтална снимка дава модел с лице напред **по построение** и няма какво
да се гадае. Магазините слагат първо снимка на три четвърти, а
фронталната обикновено е втора или трета в галерията.

Тук няма ИИ — само мерки върху силуета:

* `cut_out` намира предмета, като разпознава фона по ъглите на снимката;
* `symmetry` мери колко съвпада силуетът със своето огледало — мебелите са
  симетрични отпред-назад, тоест най-симетричният силует е фронталният;
* `frontality` събира симетрията с това колко от кадъра заема предметът.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

BACKGROUND_TOLERANCE = 26      # колко да се отклони пикселът, за да е още фон
MIN_COVERAGE = 0.04            # под това в кадъра няма предмет, а лого


@dataclass(frozen=True)
class ShapeMetrics:
    """Какво се вижда на снимката."""

    coverage: float            # каква част от кадъра заема предметът
    symmetry: float            # 0..1 съвпадение със огледалния силует
    aspect: float              # широчина / височина на силуета
    edge_touch: float          # каква част от ръба на кадъра е заета
    width_px: int
    height_px: int

    @property
    def cropped(self) -> bool:
        """Близък план: предметът е отрязан от рамката на кадъра.

        Галериите слагат и снимки на плата или на детайл от дръжката.
        Такъв кадър може да е идеално симетричен и пак да е негоден —
        познава се по това, че силуетът опира едновременно в няколко ръба.
        """
        return self.edge_touch > 0.5

    @property
    def frontality(self) -> float:
        """Оценка за фронталност: симетрията тежи, кадрирането помага.

        Малкият предмет в голям кадър се вади като „по-симетричен", защото
        силуетът е тесен — затова покритието влиза с малка тежест. Отрязан
        кадър се изключва изцяло.
        """
        if self.coverage < MIN_COVERAGE or self.cropped:
            return 0.0
        return round(self.symmetry * 0.85 + min(self.coverage, 0.9) * 0.15, 4)


def cut_out(image: np.ndarray) -> np.ndarray:
    """Маска на предмета: True там, където не е фон.

    Фонът се познава по четирите ъгъла — в магазинските снимки той е
    равномерен, но не винаги бял: Видеди слага светлосиво, JYSK почти бяло.
    """
    if image.ndim == 2:
        image = np.repeat(image[:, :, None], 3, axis=2)
    pixels = image[:, :, :3].astype(np.int16)
    height, width = pixels.shape[:2]

    patch = max(2, min(height, width) // 40)
    corners = np.concatenate([
        pixels[:patch, :patch].reshape(-1, 3),
        pixels[:patch, -patch:].reshape(-1, 3),
        pixels[-patch:, :patch].reshape(-1, 3),
        pixels[-patch:, -patch:].reshape(-1, 3),
    ])
    background = np.median(corners, axis=0)

    distance = np.abs(pixels - background).max(axis=2)
    mask = distance > BACKGROUND_TOLERANCE
    return largest_blob(mask)


def largest_blob(mask: np.ndarray) -> np.ndarray:
    """Оставя само най-голямото свързано петно — реже водни знаци и надписи."""
    from scipy import ndimage

    labels, count = ndimage.label(mask)
    if count <= 1:
        return mask
    sizes = ndimage.sum(mask, labels, range(1, count + 1))
    return labels == (int(np.argmax(sizes)) + 1)


def symmetry(mask: np.ndarray) -> float:
    """Съвпадение на силуета с огледалния му образ около собствената ос.

    Оста е през центъра на тежестта по хоризонтала, а не през средата на
    кадъра — иначе изместеният в кадъра предмет се брои за несиметричен.
    """
    if not mask.any():
        return 0.0
    columns = mask.sum(axis=0).astype(float)
    axis = float((columns * np.arange(len(columns))).sum() / columns.sum())

    span = int(min(axis, len(columns) - 1 - axis))
    if span < 2:
        return 0.0
    centre = int(round(axis))
    left = mask[:, centre - span:centre]
    right = mask[:, centre + 1:centre + 1 + span][:, ::-1]
    width = min(left.shape[1], right.shape[1])
    if width < 2:
        return 0.0
    left, right = left[:, -width:], right[:, -width:]

    union = (left | right).sum()
    return round(float((left & right).sum() / union), 4) if union else 0.0


def measure(image: np.ndarray) -> ShapeMetrics:
    """Всички мерки за една снимка."""
    mask = cut_out(image)
    rows = np.where(mask.any(axis=1))[0]
    columns = np.where(mask.any(axis=0))[0]
    if not len(rows) or not len(columns):
        return ShapeMetrics(0.0, 0.0, 0.0, 0.0, 0, 0)

    height = int(rows[-1] - rows[0] + 1)
    width = int(columns[-1] - columns[0] + 1)
    border = np.concatenate([mask[0], mask[-1], mask[:, 0], mask[:, -1]])
    return ShapeMetrics(
        coverage=round(float(mask.sum() / mask.size), 4),
        symmetry=symmetry(mask[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]),
        aspect=round(width / height, 3) if height else 0.0,
        edge_touch=round(float(border.mean()), 4),
        width_px=width,
        height_px=height,
    )


SAME_PRODUCT = 0.35     # измерено: чужд продукт дава под 0.20, същият — над 0.45


def colour_signature(image: np.ndarray, bins: int = 8) -> np.ndarray | None:
    """Цветови отпечатък на предмета — фонът не участва.

    Служи, за да се разпознае дали два кадъра са на един и същ продукт.
    Магазините слагат на страницата и „подобни артикули", а някои адреси
    в каталога водят към цял списък, не към един продукт; тогава
    галерията е смесена и без тази проверка се възстановява чужда вещ.
    Точно така на реда за ваза попадна рамкирана картина.
    """
    mask = cut_out(image)
    if image.ndim == 2:
        image = np.repeat(image[:, :, None], 3, axis=2)
    pixels = image[mask][:, :3]
    if not len(pixels):
        return None
    histogram, _ = np.histogramdd(pixels, bins=(bins,) * 3, range=((0, 256),) * 3)
    total = histogram.sum()
    return histogram / total if total else None


def same_product(one: np.ndarray, other: np.ndarray) -> float:
    """Колко си приличат по цвят предметите на два кадъра: 0..1.

    Измерено върху JYSK: други кадри на същото кресло дават 0.46–0.95, а
    кадри на чужди продукти от страница-списък — 0.06–0.20.
    """
    first, second = colour_signature(one), colour_signature(other)
    if first is None or second is None:
        return 0.0
    return round(float(np.minimum(first, second).sum()), 4)
