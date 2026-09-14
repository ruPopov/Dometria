"""Каталог: кой 3D модел на какъв истински продукт отговаря.

Разделението е важно и трябва да е ясно при защитата:

* **3D моделите** са схематични, CC0, от Kenney Furniture Kit. Те показват
  разположение и габарит, не са копия на конкретни мебели.
* **Каталогът** описва истински продукти — име, магазин, връзка, цена и
  реални размери. Моделът се мащабира до размерите на продукта, така че
  въпросът „ще се побере ли" получава честен отговор.

Затова цената никога не се измисля. Ако не е проверена, стои ``None`` и
приложението показва „провери в магазина" вместо число.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

CATALOGUE_PATH = Path(__file__).parent.parent / "data" / "catalogue.json"
MODELS_DIR = Path(__file__).parent.parent / "assets" / "furniture"

# Категории, които алгоритъмът за обзавеждане разпознава
Category = Literal[
    "sofa", "armchair", "coffee_table", "tv", "rug", "floor_lamp", "plant",
    "bed", "nightstand", "wardrobe", "desk",
    "kitchen_run", "fridge", "dining_table", "chair", "ceiling_lamp",
    "toilet", "sink", "shower", "bathtub", "washer", "mirror",
    "shoe_rack", "coat_rack",
]


class Product(BaseModel):
    """Истинският продукт зад модела."""

    shop: str = Field(description="Име на магазина, например 'JYSK'")
    url: str = Field(description="Връзка към страницата на продукта")
    price: float | None = Field(default=None, description="Цена; None означава непроверена")
    currency: Literal["BGN", "EUR"] = "BGN"
    checked_on: date | None = Field(default=None, description="Кога е проверена цената")

    @field_validator("url")
    @classmethod
    def _http_only(cls, url: str) -> str:
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"връзката трябва да е http(s): {url!r}")
        return url

    @property
    def price_label(self) -> str:
        if self.price is None:
            return "провери в магазина"
        amount = f"{self.price:.2f}".rstrip("0").rstrip(".")
        return f"{amount} {'лв.' if self.currency == 'BGN' else '€'}"


class Item(BaseModel):
    """Един ред от каталога."""

    id: str
    name: str
    category: Category
    model: str = Field(description="Име на .glb файл в assets/furniture, без разширението")
    size_mm: tuple[float, float, float] = Field(
        description="Реални размери на продукта: ширина, дълбочина, височина"
    )
    product: Product | None = Field(
        default=None, description="Истинският продукт; None = още не е избран"
    )
    note: str = ""

    @field_validator("size_mm")
    @classmethod
    def _positive(cls, size: tuple[float, float, float]) -> tuple[float, float, float]:
        if any(value <= 0 for value in size):
            raise ValueError(f"размерите трябва да са положителни: {size}")
        return size

    @property
    def model_path(self) -> Path:
        return MODELS_DIR / f"{self.model}.glb"

    @property
    def width_mm(self) -> float:
        return self.size_mm[0]

    @property
    def depth_mm(self) -> float:
        return self.size_mm[1]

    @property
    def height_mm(self) -> float:
        return self.size_mm[2]


class Catalogue(BaseModel):
    items: list[Item]

    def by_category(self, category: str) -> list[Item]:
        return [item for item in self.items if item.category == category]

    def get(self, item_id: str) -> Item:
        for item in self.items:
            if item.id == item_id:
                return item
        raise KeyError(f"няма продукт с id {item_id!r}")

    def missing_models(self) -> list[Item]:
        """Редове, чийто 3D модел липсва на диска."""
        return [item for item in self.items if not item.model_path.exists()]

    def unpriced(self) -> list[Item]:
        return [i for i in self.items if i.product is None or i.product.price is None]


def load(path: Path = CATALOGUE_PATH) -> Catalogue:
    return Catalogue.model_validate(json.loads(path.read_text(encoding="utf-8")))
