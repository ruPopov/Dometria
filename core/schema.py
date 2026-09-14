"""Модел на данните за апартамент.

Всички дължини са в **милиметри**, в дясна координатна система на плана
(X надясно, Y нагоре). Преобразуването към метри и към Y-up ориентацията
на glTF става чак при експорта в build3d.py.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

Point = tuple[float, float]


class Wall(BaseModel):
    """Стена, зададена чрез осевата си линия и дебелина."""

    id: str
    start: Point
    end: Point
    thickness_mm: float = Field(default=120, gt=0)
    height_mm: float | None = Field(default=None, gt=0)
    exterior: bool = False

    @field_validator("end")
    @classmethod
    def _not_degenerate(cls, end: Point, info) -> Point:
        start = info.data.get("start")
        if start is not None and abs(start[0] - end[0]) < 1 and abs(start[1] - end[1]) < 1:
            raise ValueError("стената е с нулева дължина")
        return end

    @property
    def length_mm(self) -> float:
        (x1, y1), (x2, y2) = self.start, self.end
        return ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5


class Opening(BaseModel):
    """Отвор в стена: врата, прозорец или свободен проход.

    `offset_mm` е разстоянието от `wall.start` до **центъра** на отвора,
    измерено по осевата линия на стената.
    """

    id: str
    kind: Literal["door", "window", "passage"]
    wall_id: str
    offset_mm: float = Field(ge=0)
    width_mm: float = Field(gt=0)
    height_mm: float = Field(gt=0)
    sill_mm: float = Field(default=0, ge=0)

    @property
    def top_mm(self) -> float:
        return self.sill_mm + self.height_mm


class Room(BaseModel):
    """Помещение.

    `marker` е произволна точка вътре в помещението — по нея се намира
    съответният полигон след разпознаването на стаите. `stated_area_m2`
    е площта, изписана върху чертежа; използва се само за валидация.
    """

    id: str
    name: str
    marker: Point
    stated_area_m2: float | None = None


class Project(BaseModel):
    name: str
    ceiling_mm: float = Field(default=2700, gt=0)
    slab_mm: float = Field(default=200, gt=0)
    walls: list[Wall]
    openings: list[Opening] = []
    rooms: list[Room] = []

    def wall_by_id(self, wall_id: str) -> Wall:
        for wall in self.walls:
            if wall.id == wall_id:
                return wall
        raise KeyError(f"няма стена с id {wall_id!r}")

    def openings_of(self, wall_id: str) -> list[Opening]:
        return [o for o in self.openings if o.wall_id == wall_id]

    def wall_height(self, wall: Wall) -> float:
        return wall.height_mm if wall.height_mm is not None else self.ceiling_mm

    @field_validator("openings")
    @classmethod
    def _openings_reference_walls(cls, openings: list[Opening], info) -> list[Opening]:
        wall_ids = {w.id for w in info.data.get("walls", [])}
        for opening in openings:
            if opening.wall_id not in wall_ids:
                raise ValueError(f"отвор {opening.id!r} сочи към несъществуваща стена {opening.wall_id!r}")
        return openings
