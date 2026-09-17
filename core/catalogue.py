"""Каталог: кой 3D модел на какъв истински продукт отговаря.

Разделението е важно и трябва да е ясно при защитата:

* **3D моделите** идват от две места. Poly Haven дава фотореалистични
  модели в **истински мащаб** — диванът там наистина е 157 см широк.
  Kenney дава стилизирани, чиито пропорции са условни и наполовина по-
  малки от действителните.
* **Каталогът** описва истински продукти — име, магазин, връзка, цена.

Оттам идват и двата начина на напасване:

``uniform``
    Мащабира се пропорционално по ширината. Ползва се за Poly Haven:
    разтягането по една ос личи веднага върху фотореалистичен модел.
``stretch``
    Мащабира се по трите оси поотделно, до точните размери на продукта.
    Ползва се за схематичните модели, чиито пропорции и без това са
    условни, а габаритът трябва да е верен.

Цената никога не се измисля. Ако не е проверена, стои ``None`` и
приложението показва „провери в магазина" вместо число.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).parent.parent
CATALOGUE_PATH = ROOT / "data" / "catalogue.json"

Size = tuple[float, float, float]      # ширина, дълбочина, височина (mm)

# Категории, които алгоритъмът за обзавеждане разпознава
Category = Literal[
    # дневна
    "sofa", "armchair", "ottoman", "coffee_table", "side_table", "tv", "tv_stand",
    "cabinet", "rug", "floor_lamp", "plant", "plant_small", "vase", "books",
    "wall_art", "ceiling_lamp",
    # спалня
    "bed", "nightstand", "wardrobe", "desk",
    # кухня
    "kitchen_run", "fridge", "stove", "dining_table", "chair", "bar_stool",
    # санитария
    "toilet", "sink", "shower", "bathtub", "washer", "mirror",
    # антре
    "shoe_rack", "coat_rack",
]

SOURCES = {
    "polyhaven": ROOT / "assets" / "polyhaven",
    "kenney": ROOT / "assets" / "furniture",
    # направени от снимката на истинския продукт с tools/photo_to_3d.py
    "generated": ROOT / "assets" / "generated",
}


class Product(BaseModel):
    """Истинският продукт зад модела.

    ``match`` казва доколко силна е връзката:

    ``exact``
        Продуктът е избран нарочно и размерите в реда са неговите. Тогава
        отговорът на „ще се побере ли" важи за самата покупка.
    ``similar``
        Продуктът е предложение — намерен е автоматично по вида и
        големината на предмета. Цената е проверена на страницата му, но
        размерите в реда си остават на 3D модела.
    """

    shop: str = Field(description="Име на магазина, например 'JYSK'")
    url: str = Field(description="Връзка към страницата на продукта")
    price: float | None = Field(default=None, description="Цена; None означава непроверена")
    currency: Literal["BGN", "EUR"] = "BGN"
    checked_on: date | None = Field(default=None, description="Кога е проверена цената")
    match: Literal["exact", "similar"] = "exact"
    image: str | None = Field(default=None, description="Снимка, обявена от магазина")
    name: str | None = Field(default=None, description="Име на продукта, ако се различава")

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


class Option(BaseModel):
    """Един от намерените варианти за този предмет.

    3D моделът е само подобен на истинската мебел, затова не се налага
    един-единствен продукт: показват се няколко потвърдени и човекът
    избира кой наистина прилича.
    """

    name: str
    shop: str
    url: str
    price: float
    currency: Literal["BGN", "EUR"] = "BGN"
    image: str | None = None
    checked_on: date | None = None
    product_page: bool = Field(
        default=False, description="Води ли към самия продукт, или към списък"
    )

    @field_validator("url")
    @classmethod
    def _http_only(cls, url: str) -> str:
        if not url.startswith("https://"):
            raise ValueError(f"връзката трябва да е https: {url!r}")
        return url

    @property
    def price_label(self) -> str:
        amount = f"{self.price:.2f}".rstrip("0").rstrip(".")
        return f"{amount} {'лв.' if self.currency == 'BGN' else '€'}"


class Item(BaseModel):
    """Един ред от каталога."""

    id: str
    name: str
    category: Category
    model: str = Field(description="'polyhaven:Sofa_01' или 'kenney:toilet'")
    natural_mm: Size = Field(description="Габарит на самия файл; вади се с tools.measure_models")
    size_mm: Size | None = Field(
        default=None, description="Размери на истинския продукт; None = ползва се естественият"
    )
    fit: Literal["uniform", "stretch"] = "uniform"
    model_yaw_deg: int = Field(
        default=0, description="Завъртане на самия файл, за да легне ширината по X; "
                               "вади се с tools.measure_models"
    )
    front_yaw_deg: int = Field(
        default=0,
        description="Поправка, за да гледа лицето на модела към -Z. Моделите от "
                    "снимки излизат под ъгъл, защото магазините снимат на три "
                    "четвърти; ъгълът идва от tools.model_front или от преглед "
                    "по изгледите и се пази с tools.review_models",
    )
    library_model: str | None = Field(
        default=None,
        description="Библиотечният модел, който стоеше тук преди модела от снимка — "
                    "пази се, за да може негодното възстановяване да се върне назад",
    )
    photo_ok: bool | None = Field(
        default=None,
        description="Минал ли е моделът от снимка преглед: None = още непрегледан",
    )
    photo_note: str = Field(default="", description="Защо е приет или отхвърлен")
    styles: list[str] = Field(default_factory=list)
    product: Product | None = None
    options: list[Option] = Field(
        default_factory=list, description="Другите потвърдени варианти за същия предмет"
    )
    tint: str | None = Field(
        default=None, description="Пребоядисване на схематичен модел, например '#c8c3ba'"
    )
    note: str = ""

    @field_validator("natural_mm", "size_mm")
    @classmethod
    def _positive(cls, size: Size | None) -> Size | None:
        if size is not None and any(value <= 0 for value in size):
            raise ValueError(f"размерите трябва да са положителни: {size}")
        return size

    @model_validator(mode="after")
    def _known_source(self):
        source = self.model.partition(":")[0]
        if source not in SOURCES:
            raise ValueError(f"непознат източник {source!r} в {self.model!r}")
        return self

    # --- къде е файлът ----------------------------------------------------

    @property
    def source(self) -> str:
        return self.model.partition(":")[0]

    @property
    def model_path(self) -> Path:
        name = self.model.partition(":")[2]
        if self.source == "polyhaven":
            folder = SOURCES["polyhaven"] / name
            found = sorted(folder.glob("*.gltf")) or sorted(folder.glob("*.glb"))
            if not found:
                raise FileNotFoundError(f"няма модел в {folder}")
            return found[0]
        return SOURCES[self.source] / f"{name}.glb"

    @property
    def model_url(self) -> str:
        """Пътят, по който viewer-ът зарежда модела — спрямо изходната папка."""
        return "assets/" + str(self.model_path.relative_to(ROOT / "assets")).replace("\\", "/")

    # --- напасване към размерите на продукта ------------------------------

    @property
    def target_mm(self) -> Size:
        return self.size_mm or self.natural_mm

    @property
    def scale(self) -> Size:
        """Коефициентите по трите оси, с които моделът се свежда до целта."""
        natural, target = self.natural_mm, self.target_mm
        if self.fit == "uniform":
            factor = target[0] / natural[0]
            return (factor, factor, factor)
        return tuple(t / n for t, n in zip(target, natural))

    @property
    def approximate(self) -> bool:
        """Личи ли, че моделът е разтеглен, за да стане на продукта.

        Когато коефициентите по трите оси се разминават чувствително,
        предметът вече не изглежда като себе си и това трябва да се каже:
        габаритът е верен, видът — приблизителен.
        """
        scale = self.scale
        return max(scale) / min(scale) > 1.15

    @property
    def footprint_mm(self) -> Size:
        """Колко място наистина заема след мащабирането.

        При ``uniform`` целта и действителният габарит се разминават по
        дълбочина и височина — разполагането трябва да смята с реалното,
        иначе мебелите се застъпват.
        """
        return tuple(n * s for n, s in zip(self.natural_mm, self.scale))

    @property
    def width_mm(self) -> float:
        return self.footprint_mm[0]

    @property
    def depth_mm(self) -> float:
        return self.footprint_mm[1]

    @property
    def height_mm(self) -> float:
        return self.footprint_mm[2]


class Catalogue(BaseModel):
    items: list[Item]

    def by_category(self, category: str, style: str | None = None) -> list[Item]:
        found = [i for i in self.items if i.category == category]
        if style is None:
            return found
        return [i for i in found if not i.styles or style in i.styles]

    def get(self, item_id: str) -> Item:
        for item in self.items:
            if item.id == item_id:
                return item
        raise KeyError(f"няма продукт с id {item_id!r}")

    @property
    def styles(self) -> list[str]:
        names = {style for item in self.items for style in item.styles}
        return sorted(names)

    def missing_models(self) -> list[Item]:
        out = []
        for item in self.items:
            try:
                if not item.model_path.exists():
                    out.append(item)
            except FileNotFoundError:
                out.append(item)
        return out

    def unpriced(self) -> list[Item]:
        return [i for i in self.items if i.product is None or i.product.price is None]


def load(path: Path = CATALOGUE_PATH) -> Catalogue:
    return Catalogue.model_validate(json.loads(path.read_text(encoding="utf-8")))


def patch_item(item_id: str, changes: dict, remove: tuple[str, ...] = (),
               path: Path = CATALOGUE_PATH) -> None:
    """Променя един ред в каталога, без да пипа останалите.

    Два инструмента пишат в този файл: единият търси продукти, другият
    прави модели от снимките им. Когато всеки държи свой препис в паметта
    и записва целия файл, този, който запише втори, заличава чуждата
    работа — така изчезнаха вече направените модели.

    Затова файлът се прочита наново непосредствено преди записа и се
    сменят само подадените полета.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    for item in data["items"]:
        if item["id"] == item_id:
            item.update(changes)
            for field in remove:
                item.pop(field, None)
            break
    else:
        raise KeyError(f"няма ред с id {item_id!r}")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
