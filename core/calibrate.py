"""Калибриране на мащаба: от пиксели на чертежа към милиметри.

Моделът за разпознаване връща координати в **пиксели** плюс размерните
надписи, които е прочел („3200", „1450"…). Всеки надпис е едно наблюдение:
две точки върху чертежа и обявеното разстояние между тях.

Търси се едно число — колко милиметра се падат на пиксел. Наивното
решение (вземи първия надпис и раздели) е чупливо: достатъчен е един
сгрешен надпис и целият апартамент излиза с грешен размер. Затова:

1. **груба оценка** — медианата на отделните отношения; медианата не се
   влияе от единични грешки, за разлика от средното;
2. **изхвърляне на извънредните** — наблюденията, които се отклоняват от
   медианата с повече от ``tolerance``, отпадат;
3. **най-малки квадрати** върху останалите — минимизира се
   ``Σ (обявено_i − s · пиксели_i)²``, откъдето ``s = Σ(о_i·п_i) / Σ(п_i²)``.

Третата стъпка тежи дългите размери повече от късите, което е правилно:
верига от 6 метра носи повече информация за мащаба от отвор от 70 см.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field

Point = tuple[float, float]


@dataclass(frozen=True)
class Measurement:
    """Един размерен надпис от чертежа."""

    start_px: Point
    end_px: Point
    stated_mm: float
    label: str = ""

    @property
    def pixels(self) -> float:
        (x1, y1), (x2, y2) = self.start_px, self.end_px
        return math.hypot(x2 - x1, y2 - y1)

    @property
    def ratio(self) -> float:
        """Милиметри на пиксел според само това наблюдение."""
        if self.pixels <= 0:
            raise ValueError(f"размер {self.label or self.stated_mm!r} е с нулева дължина в пиксели")
        return self.stated_mm / self.pixels


@dataclass
class Calibration:
    mm_per_px: float
    used: list[Measurement] = field(default_factory=list)
    rejected: list[Measurement] = field(default_factory=list)
    method: str = "least_squares"

    @property
    def residuals_mm(self) -> list[float]:
        """Разлика между обявения и пресметнатия размер, за всяко използвано наблюдение."""
        return [m.pixels * self.mm_per_px - m.stated_mm for m in self.used]

    @property
    def rms_error_pct(self) -> float:
        """Средноквадратична относителна грешка — мярка за качеството на чертежа."""
        if not self.used:
            return 0.0
        errors = [r / m.stated_mm for r, m in zip(self.residuals_mm, self.used)]
        return math.sqrt(sum(e * e for e in errors) / len(errors)) * 100.0

    @property
    def max_error_pct(self) -> float:
        if not self.used:
            return 0.0
        return max(abs(r / m.stated_mm) for r, m in zip(self.residuals_mm, self.used)) * 100.0

    def to_mm(self, point_px: Point, origin_px: Point = (0.0, 0.0)) -> Point:
        """Пикселна точка → милиметри, с обръщане на оста Y.

        В изображенията Y расте надолу, а на плана — нагоре.
        """
        return (
            (point_px[0] - origin_px[0]) * self.mm_per_px,
            (origin_px[1] - point_px[1]) * self.mm_per_px,
        )


def calibrate(measurements: list[Measurement], tolerance: float = 0.15) -> Calibration:
    """Определя мащаба от размерните надписи.

    ``tolerance`` е допустимото относително отклонение от медианата,
    преди наблюдението да бъде изхвърлено (0.15 = 15 %).
    """
    usable = [m for m in measurements if m.pixels > 0 and m.stated_mm > 0]
    if not usable:
        raise ValueError("няма нито един използваем размер за калибриране")

    if len(usable) == 1:
        return Calibration(mm_per_px=usable[0].ratio, used=usable, method="single")

    median = statistics.median(m.ratio for m in usable)
    used = [m for m in usable if abs(m.ratio - median) / median <= tolerance]
    rejected = [m for m in usable if m not in used]

    if not used:  # всички са разпръснати — връщаме медианата, по-безопасно е
        return Calibration(mm_per_px=median, used=usable, method="median_fallback")

    numerator = sum(m.stated_mm * m.pixels for m in used)
    denominator = sum(m.pixels * m.pixels for m in used)
    return Calibration(mm_per_px=numerator / denominator, used=used, rejected=rejected)


def calibrate_from_area(pixel_area: float, known_area_m2: float) -> Calibration:
    """Резервен вариант: мащаб от известна квадратура.

    Ползва се, когато на чертежа няма четими размерни вериги, но
    потребителят знае площта. Площта расте с квадрата на мащаба, затова
    коефициентът е корен.
    """
    if pixel_area <= 0 or known_area_m2 <= 0:
        raise ValueError("площта трябва да е положителна")
    return Calibration(
        mm_per_px=math.sqrt(known_area_m2 * 1_000_000.0 / pixel_area),
        method="from_area",
    )
