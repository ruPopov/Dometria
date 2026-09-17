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
    id: str
    name: str
    spec: str = ""
    note: str = ""
    product: MaterialProduct | None = None

    def cost(self, area_m2: float) -> float | None:
        """Колко струва настилката за дадена площ."""
        if self.product is None:
            return None
        return round(self.product.price_per_m2 * area_m2, 2)


class Materials(BaseModel):
    floors: list[Floor]

    def get(self, floor_id: str) -> Floor:
        for floor in self.floors:
            if floor.id == floor_id:
                return floor
        raise KeyError(f"няма настилка с id {floor_id!r}")


def load(path: Path = MATERIALS_PATH) -> Materials:
    return Materials.model_validate(json.loads(path.read_text(encoding="utf-8")))


def for_viewer(materials: Materials, area_m2: float) -> list[dict]:
    """Списъкът, който viewer-ът показва в падащото меню за подовете."""
    out = []
    for floor in materials.floors:
        product = floor.product
        out.append({
            "id": floor.id,
            "name": floor.name,
            "spec": floor.spec,
            "note": floor.note,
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
