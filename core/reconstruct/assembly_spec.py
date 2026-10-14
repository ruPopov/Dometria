"""Предметът като сглобка от части — без вид, без шаблон.

Видът („диван", „шкаф") трябва на Dometria за подреждането — кое къде
отива в стаята — но не и за формата. Формата е от каквото е предметът:

    AssemblySpec
    └── части — всяка с форма, място, размер, цвят и материал
        box          кутия (плоча, крак, рамка, плот)
        rounded_box  кутия със заоблени ръбове (тапицирано тяло, облегалка)
        soft_box     мека възглавница (седалка, облегалка, възглавница)
        cylinder     цилиндър (кръгъл крак, стойка, кръгла маса)
        cone         пресечен конус (абажур, конусовиден крак)
        sphere       сфера/елипсоид (топка, лампа, дръжка)
        case         корпус с лица отпред — редове и клетки: врати, стъклени
                     и огледални врати, чекмеджета, отворени рафтове (същото
                     като в `case_spec`)
        band         извита плоча с дебелина: средната ѝ линия отстрани
                     (y, z), изтеглена по ширината — S-кресло, конзолен стол,
                     извита облегалка
        profile      затворен контур отстрани (y, z), изтеглен по ширината
        tube         тръба по път (x, y, z) — метална рамка, извит крак
        body         плътно извито тяло: контурът отстрани (y, z), отгоре (x, y)
                     и по желание отпред (x, z) — пресечени и заоблени
                     (`core.reconstruct.assembly.body_mesh`): керамика (тоалетна,
                     мивка, вана), заоблени тапицирани тела, табуретки, лампи

Точките на band/profile/tube са дялове 0..1 от кутията на частта.

Координатите са на предмета, в мм: x — отляво надясно, гледано отпред
(0 … ширина); y — отзад напред (0 = гърбът, дълбочина = лицето); z — от
пода (долният край на частта). Местата са на центъра по x и y.

Gemini описва предмета така, Blender го сглобява, Gemini-съдия сравнява
снимката с модела и поправя описанието. Видът се определя отделно — от
човека, при одобрението.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr

from core.reconstruct.case_spec import Row

Material = Literal["wood", "painted", "fabric", "velvet", "boucle", "linen", "leather", "metal", "glass",
                   "mirror", "ceramic", "stone", "plastic", "rattan"]


class Part(BaseModel):
    name: str = Field(description="какво е: седалка, лява облегалка, крак отпред вляво, плот…")
    shape: Literal["box", "rounded_box", "soft_box", "cylinder", "cone", "sphere", "case", "band", "profile", "tube",
                   "body"]
    x_mm: float = Field(description="центърът по ширината, от левия край (гледано отпред)")
    y_mm: float = Field(description="центърът по дълбочината, от гърба (0) към лицето")
    z_mm: float = Field(description="долният край на частта, от пода")
    w_mm: float = Field(ge=1, description="ширина")
    d_mm: float = Field(ge=1, description="дълбочина")
    h_mm: float = Field(ge=1, description="височина")
    rotate_deg: float = Field(0, description="завъртане около отвесната ос")
    tilt_deg: float = Field(0, description="наклон назад (облегалка, възглавница)")
    taper: float = Field(1.0, ge=0.05, le=3, description="горе/долу за конус и стесняващ се крак")
    colour: str = Field(description="#rrggbb, както изглежда на снимката")
    material: Material
    rows: list[Row] = Field(default_factory=list, description="само за case: лицата отпред")
    points: list[list[float]] = Field(default_factory=list, description=(
        "band: средната линия [y, z]; profile: затвореният контур [y, z]; tube: пътят [x, y, z] — "
        "дялове 0..1 от кутията на частта (x: 0 ляво → 1 дясно; y: 0 гръб → 1 лице; z: 0 долу → 1 горе)"))
    thickness_mm: float = Field(0, ge=0, description="band: дебелината на плочата; tube: диаметърът")
    top_points: list[list[float]] = Field(default_factory=list, description=(
        "само за body: затвореният контур ОТГОРЕ [x, y] — дялове 0..1 (x: 0 ляво → 1 дясно; y: 0 гръб → 1 лице)"))
    front_points: list[list[float]] = Field(default_factory=list, description=(
        "само за body, по желание: затвореният контур ОТПРЕД [x, z] — дялове 0..1 (z: 0 долу → 1 горе)"))


class AssemblySpec(BaseModel):
    summary: str = Field(description="какво е предметът, с думи — за човека")
    suggested_category: str = Field("", description="предложение за вид — само справка, формата не зависи от него")
    parts: list[Part]
    reasoning: str = ""
    confidence: float = Field(0.5, ge=0, le=1)
    # как описанието е вписано в обявения габарит — не от Gemini
    _fit: dict = PrivateAttr(default_factory=dict)


class AssemblyDifference(BaseModel):
    aspect: str
    reference: str
    generated: str
    severity: Literal["minor", "major"]


class AssemblyJudgement(BaseModel):
    # първо се описва формата на снимките и на модела, после се оценява —
    # иначе съдията харесва модела, преди да е погледнал профила
    photo_shape: str = Field("", description="формата на истинския продукт по снимките: профил отстрани, извивки, дупки, крака, части")
    model_shape: str = Field("", description="формата на модела по изгледите, със същите думи")
    score: float = Field(ge=0, le=1, description="колко моделът е СЪЩИЯТ предмет като на снимката")
    differences: list[AssemblyDifference]
    corrected: AssemblySpec | None = None
