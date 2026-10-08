"""Суров план — това, което моделът за разпознаване връща от чертежа.

Разликата спрямо ``core.schema.Project`` е съществена: тук всичко
геометрично е в **пиксели на изображението**, защото моделът вижда само
картинка. Числата, прочетени като текст (размерни вериги, площи), са в
истински мерни единици. Превръщането на едното в другото е работа на
``core.plan_reader``.

Класовете тук са **и схемата, която се подава на модела**. Затова има две
ограничения, научени от практиката:

* точките са обекти с ``x`` и ``y``, а не кортежи — Gemini не приема
  масиви с фиксирана дължина (``prefixItems``), а и именуваните полета
  намаляват шанса моделът да размени двете координати;
* няма ограничения като ``gt=0`` — те стават ``exclusiveMinimum``, което
  също се отхвърля. Проверките живеят в кода, не в схемата.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Px(BaseModel):
    """Точка в пиксели на изображението. Y расте надолу, както в картинките."""

    x: float = Field(description="Хоризонтална координата в пиксели, отляво надясно")
    y: float = Field(description="Вертикална координата в пиксели, отгоре надолу")

    def as_tuple(self) -> tuple[float, float]:
        return (self.x, self.y)


class RawMeasurement(BaseModel):
    """Размерна верига, прочетена от чертежа."""

    start_px: Px = Field(description="Начало на размерната линия")
    end_px: Px = Field(description="Край на размерната линия")
    stated_mm: float = Field(description="Числото, изписано над линията, в милиметри")
    label: str = Field(default="", description="Текстът както е прочетен, например '3200'")


class RawWall(BaseModel):
    id: str = Field(description="Кратък уникален код, например 'W1'")
    start_px: Px = Field(description="Начало на осевата линия на стената")
    end_px: Px = Field(description="Край на осевата линия на стената")
    thickness_mm: float | None = Field(
        default=None, description="Дебелина в милиметри, ако е четима от чертежа"
    )
    exterior: bool = Field(default=False, description="Външна (носеща) стена ли е")


class RawOpening(BaseModel):
    """Отвор в стена. Двата края се дават в пиксели, за да може ширината да
    се измери от чертежа, когато не е изписана като число."""

    id: str = Field(description="Кратък уникален код, например 'D1' или 'P1'")
    kind: Literal["door", "window", "passage"] = Field(
        description="Врата, прозорец или свободен проход без врата"
    )
    wall_id: str = Field(description="id на стената, в която е отворът")
    start_px: Px = Field(description="Единият край на отвора върху стената")
    end_px: Px = Field(description="Другият край на отвора върху стената")
    width_mm: float | None = Field(
        default=None, description="Ширина в милиметри — само ако е ИЗПИСАНА на чертежа"
    )
    height_mm: float | None = Field(default=None, description="Височина в милиметри, ако е изписана")
    sill_mm: float | None = Field(
        default=None, description="Височина на перваза над пода; 0 за врата"
    )


class RawRoom(BaseModel):
    id: str = Field(description="Кратък уникален код, например 'R1'")
    name: str = Field(description="Име на помещението както е изписано, например 'Кухня'")
    marker_px: Px = Field(description="Точка ВЪТРЕ в помещението, далеч от стените")
    stated_area_m2: float | None = Field(
        default=None, description="Площта, изписана в помещението, в квадратни метри"
    )
    stated_size_m: list[float] = Field(
        default_factory=list,
        description="Ако в помещението са изписани размери като '6,5 × 4,5 м' — двете числа в метри; иначе празно",
    )


class RawPlan(BaseModel):
    """Пълният отговор на модела за едно изображение на чертеж."""

    measurements: list[RawMeasurement] = Field(
        default_factory=list,
        description="Всички четими размерни вериги; колкото повече, толкова по-точен е мащабът",
    )
    walls: list[RawWall] = Field(description="Всички стени, като осеви линии")
    openings: list[RawOpening] = Field(default_factory=list, description="Врати, прозорци, проходи")
    rooms: list[RawRoom] = Field(default_factory=list, description="Помещенията с имената им")
    ceiling_mm: float | None = Field(
        default=None, description="Височина на тавана в милиметри, ако е указана на чертежа"
    )
    notes: str = Field(default="", description="Какво е останало неясно или нечетимо")
