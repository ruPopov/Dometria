"""Рисува ``plan.json`` като архитектурен чертеж.

Нужен е за измерване на точността: от известен план се прави картинка,
картинката се подава на модела и се сравнява какво е разчел с това, което
знаем, че е вярно. Така качеството на разпознаването се мери с числа,
върху материал, за който истината е известна предварително.

Чертежът е нарочно опростен — стени, отвори, размерни вериги и имена на
помещенията, без щриховки и мебели.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from core.build3d import opening_footprint
from core.geometry import detect_rooms, wall_rectangle
from core.schema import Project, Wall

FONT_PATH = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
FONT_BOLD = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")

PAPER = (255, 255, 255)
WALL = (36, 36, 36)
THIN = (120, 120, 120)
DIM = (60, 60, 60)
GLASS = (90, 130, 170)


@dataclass
class Sheet:
    """Преобразуване милиметри → пиксели и обратно."""

    px_per_mm: float
    origin_mm: tuple[float, float]   # кой mm-ов ъгъл пада в (margin, height-margin)
    height_px: int
    margin: int

    def to_px(self, point_mm) -> tuple[float, float]:
        x = self.margin + (point_mm[0] - self.origin_mm[0]) * self.px_per_mm
        y = self.height_px - self.margin - (point_mm[1] - self.origin_mm[1]) * self.px_per_mm
        return (x, y)

    @property
    def mm_per_px(self) -> float:
        return 1.0 / self.px_per_mm


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_PATH
    if path.exists():
        return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def _plan_bounds(project: Project) -> tuple[float, float, float, float]:
    xs = [c for w in project.walls for c in (w.start[0], w.end[0])]
    ys = [c for w in project.walls for c in (w.start[1], w.end[1])]
    return min(xs), min(ys), max(xs), max(ys)


def _dimension(draw, sheet: Sheet, wall: Wall, offset_mm: float, font) -> None:
    """Размерна верига успоредно на стената, изнесена навън на ``offset_mm``."""
    (x1, y1), (x2, y2) = wall.start, wall.end
    length = wall.length_mm
    # единична нормала (завъртане на посоката на 90°)
    nx, ny = -(y2 - y1) / length, (x2 - x1) / length
    shift = (nx * offset_mm, ny * offset_mm)

    start = sheet.to_px((x1 + shift[0], y1 + shift[1]))
    end = sheet.to_px((x2 + shift[0], y2 + shift[1]))
    draw.line([start, end], fill=DIM, width=1)

    # изнасящи чертички в двата края
    for base, tip in ((wall.start, start), (wall.end, end)):
        draw.line([sheet.to_px(base), tip], fill=THIN, width=1)

    # засечки под 45°
    for point in (start, end):
        draw.line([(point[0] - 4, point[1] + 4), (point[0] + 4, point[1] - 4)], fill=DIM, width=1)

    label = f"{length:.0f}"
    middle = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
    box = draw.textbbox((0, 0), label, font=font)
    width, height = box[2] - box[0], box[3] - box[1]
    position = (middle[0] - width / 2, middle[1] - height - 4)
    draw.rectangle(
        [position[0] - 3, position[1] - 2, position[0] + width + 3, position[1] + height + 3],
        fill=PAPER,
    )
    draw.text(position, label, font=font, fill=DIM)


def render(project: Project, out_path: Path, px_per_mm: float = 0.08, margin: int = 90) -> Path:
    """Рисува плана и връща пътя до PNG файла."""
    min_x, min_y, max_x, max_y = _plan_bounds(project)
    width = int((max_x - min_x) * px_per_mm) + 2 * margin
    height = int((max_y - min_y) * px_per_mm) + 2 * margin
    sheet = Sheet(px_per_mm, (min_x, min_y), height, margin)

    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)

    # --- стени -----------------------------------------------------------
    for wall in project.walls:
        polygon = [sheet.to_px(p) for p in wall_rectangle(wall).exterior.coords]
        draw.polygon(polygon, fill=WALL)

    # --- отвори: изрязват се от стените ----------------------------------
    for opening in project.openings:
        wall = project.wall_by_id(opening.wall_id)
        footprint = opening_footprint(wall, opening, margin=0.0)
        draw.polygon([sheet.to_px(p) for p in footprint.exterior.coords], fill=PAPER)
        if opening.kind == "window":
            # прозорецът се бележи с линия по средата на отвора
            centre = opening_footprint(wall, opening, margin=-wall.thickness_mm / 2 + 15)
            draw.polygon([sheet.to_px(p) for p in centre.exterior.coords], fill=GLASS)
        else:
            # вратата — с тънка рамка около отвора
            draw.polygon(
                [sheet.to_px(p) for p in footprint.exterior.coords], outline=THIN, width=1
            )

    # --- размерни вериги по външните стени -------------------------------
    font_dim = _font(15)
    for wall in project.walls:
        if wall.exterior:
            _dimension(draw, sheet, wall, offset_mm=-620, font=font_dim)

    # --- имена и площи ---------------------------------------------------
    font_name = _font(17, bold=True)
    font_area = _font(14)
    for room in detect_rooms(project):
        point = room.polygon.representative_point()
        centre = sheet.to_px((point.x, point.y))
        draw.text(centre, room.name, font=font_name, fill=WALL, anchor="ms")
        draw.text(
            (centre[0], centre[1] + 18),
            f"{room.area_m2:.2f} m²".replace(".", ","),
            font=font_area, fill=THIN, anchor="ms",
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(out_path)
    return out_path


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Рисува plan.json като чертеж (PNG)")
    parser.add_argument("plan", type=Path)
    parser.add_argument("-o", "--out", type=Path, default=Path("out/plan-render.png"))
    parser.add_argument("--px-per-mm", type=float, default=0.08)
    args = parser.parse_args(argv)

    project = Project.model_validate(json.loads(args.plan.read_text(encoding="utf-8")))
    path = render(project, args.out, args.px_per_mm)
    size = Image.open(path).size
    print(f"Чертеж: {path}  ({size[0]}×{size[1]} px, {1/args.px_per_mm:.1f} mm на пиксел)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
