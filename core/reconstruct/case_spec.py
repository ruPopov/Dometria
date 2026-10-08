"""Описание на корпусна мебел — този продукт, не шаблон.

Шаблонът („cabinet" → шкаф с две врати) губи всичко, което не пасва на
него: бюфетът MARKSKEL с надстройка, стъклени врати с летви, отворени
рафтове и чекмеджета излизаше кутия с две врати. Тук продуктът се
**описва** — от Gemini по снимките и текста или от човек — и общият
строител (`blender/furniture.py` → `корпус_по_описание`) строи каквото е
описано:

    CaseSpec
    ├── основа: цокъл / крака / крачета / нищо, височина, вид на краката
    ├── нива отдолу нагоре (бюфет, надстройка…) — всяко с ширина,
    │   дълбочина и височина, плот с издадена част, корниз
    │   └── редове отгоре надолу (дял от височината)
    │       └── клетки отляво надясно (дял от ширината)
    │           врата | стъклена врата | огледална врата | чекмедже |
    │           отворено | панел — с дръжка, панти, стъкла, рафтове, стил
    └── цветове: тяло, лица, плот (акцент), дръжки, вътрешност

Същата схема е и отговорът, който се иска от Gemini, и параметрите на
строителя, и това, което човекът поправя.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FrontKind = Literal["door", "glass_door", "mirror_door", "drawer", "open", "panel"]


class Cell(BaseModel):
    width_frac: float = Field(ge=0.02, le=1.0, description="дял от вътрешната ширина на нивото; сборът в реда е 1")
    kind: FrontKind
    hinge: Literal["left", "right", "none"] = Field("none", description="панти на вратата: отляво/отдясно")
    handle: Literal["knob", "bar", "cup", "recessed", "none"] = "knob"
    handle_pos: Literal["top", "middle", "bottom"] = Field(
        "middle", description="къде по височината на лицето е дръжката")
    panes_cols: int = Field(1, ge=1, le=6, description="стъклото на стъклена врата — колони от летви")
    panes_rows: int = Field(1, ge=1, le=8, description="стъклото на стъклена врата — редове от летви")
    shelves: int = Field(0, ge=0, le=8, description="рафтове, които се виждат (зад стъклото или отворено)")
    style: Literal["flat", "shaker", "beadboard", "framed"] = Field(
        "flat", description="лицето: гладко, с рамка (шейкър), с отвесни канали (ламперия), с профилна рамка")


class Row(BaseModel):
    height_frac: float = Field(ge=0.03, le=1.0, description="дял от вътрешната височина на нивото; сборът е 1")
    cells: list[Cell]


class Tier(BaseModel):
    label: str = Field(description="напр. бюфет, надстройка, корпус")
    width_mm: float
    depth_mm: float
    height_mm: float = Field(description="височината на нивото без основата")
    top_overhang_mm: float = Field(0, ge=0, le=80, description="колко плотът излиза пред и встрани")
    top_thickness_mm: float = Field(18, ge=12, le=60)
    top_colour: Literal["body", "front", "accent"] = "body"
    cornice: bool = Field(False, description="профилиран корниз горе")
    rows: list[Row]


class CaseSpec(BaseModel):
    subtype: str = Field(description="напр. buffet_with_hutch, sideboard, dresser, glass_cabinet")
    base: Literal["plinth", "legs", "feet", "none"] = "plinth"
    base_height_mm: float = Field(80, ge=0, le=400)
    leg_style: Literal["tapered", "square", "round", "metal", "none"] = "none"
    tiers: list[Tier] = Field(description="отдолу нагоре")
    body_colour: str = Field(description="#rrggbb — корпусът")
    front_colour: str = Field(description="#rrggbb — вратите и чекмеджетата")
    accent_colour: str = Field(description="#rrggbb — плот или друг акцент (напр. дъб)")
    handle_colour: str = Field("#6b5a45", description="#rrggbb")
    interior_colour: str = Field("#e9e5dc", description="#rrggbb — вътрешността и гърбът")
    body_material: Literal["painted", "wood", "metal"] = "painted"
    accent_material: Literal["painted", "wood", "stone", "metal"] = "wood"
    reasoning: str = ""
    confidence: float = Field(0.5, ge=0, le=1)


class Difference(BaseModel):
    aspect: str = Field(description="какво се различава: врати, чекмеджета, стъкло, дръжки, пропорции, цвят…")
    reference: str = Field(description="какво е на снимката")
    generated: str = Field(description="какво е в модела")
    severity: Literal["minor", "major"]


class Judgement(BaseModel):
    score: float = Field(ge=0, le=1, description="колко моделът е СЪЩИЯТ продукт като на снимката")
    differences: list[Difference]
    corrected: CaseSpec | None = Field(None, description="поправеното описание, ако има големи разлики")
