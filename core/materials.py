"""Настилки и връзката им с истински продукти.

Мебелите се описват в ``core.catalogue``, а подовите покрития — тук.
Разделението е нарочно: настилката се купува на квадратен метър, а не на
брой, затова и сметката ѝ се прави по друг начин — площта идва от
разпознатия план.

Както и при мебелите, цена не се измисля. Настилка без проверен продукт
се показва, но без число.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

MATERIALS_PATH = Path(__file__).parent.parent / "data" / "materials.json"


class MaterialProduct(BaseModel):
    shop: str
    url: str
    name: str = ""
    price_per_m2: float = Field(gt=0)
    currency: Literal["BGN", "EUR"] = "BGN"
    checked_on: date | None = None

    @field_validator("url")
    @classmethod
    def _http_only(cls, url: str) -> str:
        if not url.startswith("https://"):
            raise ValueError(f"връзката трябва да е https: {url!r}")
        return url

    @property
    def symbol(self) -> str:
        return "лв." if self.currency == "BGN" else "€"


class Floor(BaseModel):
    """Покритие, което се купува на квадратен метър.

    Ползва се и за подовете, и за стенните облицовки: и двете се мерят по
    площ, а не по брой. ``kind`` казва на огледа какво да покаже —
    „slats" иска и летвите над плоскостта, „paint" не иска нищо.
    """

    id: str
    name: str
    spec: str = ""
    note: str = ""
    kind: Literal["floor", "paint", "slats", "panel", "stone", "tile_wall", "tile_floor"] = "floor"
    colour: str = ""
    product: MaterialProduct | None = None
    # плочките на банята: за кои стилове, размер на плочката и вид на
    # повърхността (за текстурата в огледа)
    styles: list[str] = []
    tile_mm: tuple[float, float] | None = None
    look: str = ""
    # повърхността — колко лъщи в огледа: гланцът отразява стаята, матът — не
    finish: Literal["", "matte", "satin", "gloss"] = ""

    def cost(self, area_m2: float) -> float | None:
        """Колко струва настилката за дадена площ."""
        if self.product is None:
            return None
        return round(self.product.price_per_m2 * area_m2, 2)


class Materials(BaseModel):
    floors: list[Floor]
    walls: list[Floor] = []
    # плочките на банята — по стил, стени и под
    bath: list[Floor] = []

    def get(self, floor_id: str) -> Floor:
        for floor in self.floors:
            if floor.id == floor_id:
                return floor
        raise KeyError(f"няма настилка с id {floor_id!r}")


def load(path: Path = MATERIALS_PATH) -> Materials:
    return Materials.model_validate(json.loads(path.read_text(encoding="utf-8")))


def for_viewer(materials: Materials, area_m2: float,
               which: str = "floors") -> list[dict]:
    """Списъкът, който огледът показва в падащото меню.

    ``which`` избира дали са настилките за пода, или облицовките за
    стената — сметката и на двете е цена по площ.
    """
    out = []
    for floor in getattr(materials, which):
        product = floor.product
        out.append({
            "id": floor.id,
            "name": floor.name,
            "spec": floor.spec,
            "note": floor.note,
            "kind": floor.kind,
            "colour": floor.colour,
            "look": floor.look,
            "finish": floor.finish,
            # мраморните настилки са от текстурата на плочката (120×60), не от своя
            "texture": текстура_за(floor) if floor.look or floor.tile_mm else floor.id,
            "product": None if product is None else {
                "shop": product.shop,
                "url": product.url,
                "name": product.name,
                "price_per_m2": product.price_per_m2,
                "currency": product.currency,
                "symbol": product.symbol,
                "checked_on": product.checked_on.isoformat() if product.checked_on else None,
                "total": floor.cost(area_m2),
                "total_eur": None if floor.cost(area_m2) is None else round(
                    floor.cost(area_m2) / (1.95583 if product.currency == "BGN" else 1.0), 2
                ),
            },
        })
    return out


# Плочките се купуват с резерв за рязане — стандартът е 10 %.
РЕЗЕРВ_ПЛОЧКИ = 1.10


def текстура_за(плочка: Floor) -> str:
    """Коя текстура на огледа носи плочката: мрамор голям формат, камък
    90×30 или гранитогрес 60×60."""
    if плочка.look == "marble":
        return "marble-120x60"
    if плочка.tile_mm and max(плочка.tile_mm) / min(плочка.tile_mm) >= 2.5:
        return "stone-90x30"
    return "tiles"


def _плочка_за_огледа(плочка: Floor | None, площ: float) -> dict | None:
    """Плочката с цената за площта и 10 % резерв — за огледа."""
    if плочка is None:
        return None
    product = плочка.product
    return {
        "id": плочка.id, "name": плочка.name, "spec": плочка.spec, "colour": плочка.colour,
        "look": плочка.look, "finish": плочка.finish, "tile_mm": плочка.tile_mm, "texture": текстура_за(плочка),
        "area_m2": площ,
        "product": None if product is None else {
            "shop": product.shop, "url": product.url, "name": product.name,
            "price_per_m2": product.price_per_m2, "currency": product.currency,
            "symbol": product.symbol,
            "checked_on": product.checked_on.isoformat() if product.checked_on else None,
            "total": round(product.price_per_m2 * площ * РЕЗЕРВ_ПЛОЧКИ, 2),
        },
    }


def backsplash_for_viewer(materials: Materials, panels: list[dict], style: str) -> dict:
    """Гърбът на кухнята: участъците (в glTF) и плочката — стенната плочка на
    банята в същия стил, както в проектите, с цената за площта."""
    площ = round(sum(((p["b"][0] - p["a"][0]) ** 2 + (p["b"][1] - p["a"][1]) ** 2) ** 0.5
                     * (p["top"] - p["bottom"]) for p in panels), 2)
    плочка = next((f for f in materials.bath if f.kind == "tile_wall" and style in f.styles), None)
    return {"panels": panels, "area_m2": площ,
            "tile": _плочка_за_огледа(плочка, площ) if panels else None}


def bath_for_viewer(materials: Materials, areas: dict[str, dict[str, float]],
                    styles: list[str]) -> dict:
    """Плочките на всяка баня по стил: една за стените, една за пода, с
    цената за площта (стените без отворите) и 10 % резерв."""
    ред = _плочка_за_огледа

    out = {}
    for room_id, площи in areas.items():
        по_стил = {}
        for style in styles:
            стени = next((f for f in materials.bath if f.kind == "tile_wall" and style in f.styles), None)
            под = next((f for f in materials.bath if f.kind == "tile_floor" and style in f.styles), None)
            по_стил[style] = {"wall": ред(стени, площи["walls"]), "floor": ред(под, площи["floor"])}
        out[room_id] = {"area_m2": площи, "reserve": РЕЗЕРВ_ПЛОЧКИ, "styles": по_стил}
    return out
