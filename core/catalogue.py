"""Каталог: кой 3D модел на какъв истински продукт отговаря.

Разделението е важно и трябва да е ясно при защитата:

* **3D моделите** се строят в Blender по обявените размери на продукта
  (`tools/make_furniture.py`) и лежат в `assets/photo/`.
* **Каталогът** описва истински продукти — име, магазин, връзка, цена и
  откъде са размерите (`size_from`).

Напасването на модела към обявения размер (`fit`):

``stretch``
    По трите оси поотделно, до точните размери на продукта. Строените
    модели и без това съвпадат с тях до няколко процента.
``uniform``
    Пропорционално по ширината — за модел, чиито пропорции не бива да
    се пипат.
``as_built``
    Моделът нарочно е в друго състояние от продавания: одеялото се
    продава разгънато, а на дивана лежи сгънато.

Цената никога не се измисля. Ако не е проверена, стои ``None`` и
приложението показва „провери в магазина" вместо число.
"""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from urllib.parse import quote
from typing import ClassVar, Literal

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
    "kitchen_run", "kitchen_upper", "fridge", "stove", "dining_table", "chair", "bar_stool",
    "kitchen_sink", "faucet", "hood",
    # вградените уреди: фурната в шкафа за фурна, котлоните в плота над нея
    "oven", "hob",
    # електроуредите от магазините (Home Max, 12.11.2026) — в каталога и в огледа се
    # добавят ръчно; обзавеждането още няма рецепта за тях
    "dishwasher", "microwave", "coffee_machine", "dryer", "water_heater",
    "air_conditioner", "heater", "vacuum",
    # санитария
    "toilet", "sink", "shower", "bathtub", "washer", "mirror",
    # банята като стая, не като кабина: шкаф с умивалник, колона, walk-in
    # параван с душ система, лира за хавлии
    "vanity", "bath_cabinet", "shower_screen", "shower_set", "towel_rail", "basin_faucet",
    # антре
    "shoe_rack", "coat_rack",
    # аранжиране: слоят, който отличава обзаведена стая от подредена —
    # възглавници по дивана, одеяло, поднос и купа по масите, аплици по
    # стената. Поотделно са дреболии; заедно правят разликата.
    "cushion", "throw", "tray", "bowl", "sconce",
    # прозорецът също е повърхност: гол, стаята остава недовършена
    "curtain", "blind",
    # вграденото в тавана — луните
    "downlight",
    # релсата под тавана и спотовете по нея — насочени към стената
    "track", "track_spot",
]

# Всички модели се строят в Blender по обявените размери
# (`tools/make_furniture.py`). Папката и представката „photo" са останали
# от името на първия подход — модели, възстановени от снимки, — който
# отпадна; библиотеките Poly Haven и Kenney отпаднаха преди него.
# Видове, създадени от човека при внос (`data/categories.json`): за тях
# няма рецепта на стая, но са истински видове в каталога — със свое име.
CATEGORIES_PATH = ROOT / "data" / "categories.json"
SLUG = __import__("re").compile(r"^[a-z][a-z0-9_]{2,30}$")


def builtin_categories() -> tuple[str, ...]:
    from typing import get_args

    return get_args(Category)


def custom_categories(path: Path | None = None) -> dict[str, dict]:
    path = path or CATEGORIES_PATH
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("categories", {})


def all_categories() -> list[str]:
    return list(builtin_categories()) + [k for k in custom_categories() if k not in builtin_categories()]


def add_category(slug: str, name: str, path: Path | None = None) -> dict:
    """Нов вид — кратко латинско име и име на български."""
    path = path or CATEGORIES_PATH
    slug, name = slug.strip().lower(), name.strip()
    if not SLUG.match(slug):
        raise ValueError("краткото име е с малки латински букви, цифри и _ (напр. buffet_hutch)")
    if not name:
        raise ValueError("дай и име на български")
    if slug in builtin_categories():
        return {"slug": slug, "name": name, "builtin": True}
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"categories": {}}
    data["categories"][slug] = {"name": name, "created_on": date.today().isoformat()}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"slug": slug, "name": name, "builtin": False}


SOURCES = {
    "photo": ROOT / "assets" / "photo",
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
    ``dead``
        Връзката е проверена и вече не води към този продукт. Редът не
        влиза в апартамента, но адресът се пази, за да може да се провери
        пак — магазините връщат продукти.

    Оценката не се пише на ръка, а излиза от `tools/verify.py`, който
    чете самата страница.
    """

    shop: str = Field(description="Име на магазина, например 'JYSK'")
    url: str = Field(description="Връзка към страницата на продукта")
    price: float | None = Field(default=None, description="Цена; None означава непроверена")
    currency: Literal["BGN", "EUR"] = "BGN"
    checked_on: date | None = Field(default=None, description="Кога е проверена цената")
    match: Literal["exact", "similar", "dead"] = "exact"
    image: str | None = Field(default=None, description="Снимка, обявена от магазина")
    name: str | None = Field(default=None, description="Име на продукта, ако се различава")

    @field_validator("url")
    @classmethod
    def _http_only(cls, url: str) -> str:
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"връзката трябва да е http(s): {url!r}")
        return url

    @property
    def google_url(self) -> str:
        """Търсене на същия продукт в Google Shopping.

        Втори път към вещта, до връзката на магазина. Името е онова от
        самата страница, така че търсенето е за този продукт, а не за
        вида му. Не се пази във файла — извежда се.
        """
        return "https://www.google.com/search?tbm=shop&q=" + quote(self.name or "", safe="")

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


class Art(BaseModel):
    """Какво е нарисувано на картината — прочетено от снимката на продукта.

    Изображението е на художника и магазина; моделът не го копира, а го
    представя по вид: жанр и палитра, по които огледът рисува своя
    картина (`viewer/materials.js`). Рамката и броят са от името."""

    genre: Literal["brush", "eucalyptus", "pampas", "flower", "landscape", "jetty",
                   "monstera", "shapes"]
    palette: list[str] = Field(min_length=3, max_length=6,
                               description="фон, тъмно, средно, акцент, светло — '#rrggbb'")
    frame: Literal["frame", "canvas"] = "frame"
    pieces: int = Field(default=1, ge=1, le=6)

    @field_validator("palette")
    @classmethod
    def _hex(cls, palette: list[str]) -> list[str]:
        for colour in palette:
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
                raise ValueError(f"цветът трябва да е #rrggbb: {colour!r}")
        return palette


class Item(BaseModel):
    """Един ред от каталога."""

    id: str
    name: str
    # вграден вид (`Category`) или създаден от човека (`data/categories.json`)
    category: str
    model: str = Field(description="'photo:<id>' — файлът assets/photo/<id>.glb")
    natural_mm: Size = Field(description="Габарит на самия файл; вади се с tools.measure_models")
    size_mm: Size | None = Field(
        default=None, description="Размери на истинския продукт; None = ползва се естественият"
    )
    # Откъде са размерите: `core.specs.ПРОИЗХОД` — таблицата на магазина,
    # описанието му, името или оценка. Огледът го казва до размерите.
    # „ръчно" — въведени или поправени от човек при вноса (`core.ingest`)
    size_from: Literal["страница", "описание", "име", "оценка", "ръчно"] | None = None
    # „as_built" е за предмети, чийто модел нарочно не е с обявения
    # размер: одеялото се продава разгънато 130×170, а на дивана лежи
    # сгънато. Разтеглен до обявеното, то покрива половин хол.
    fit: Literal["uniform", "stretch", "as_built"] = "uniform"
    model_yaw_deg: int = Field(
        default=0, description="Завъртане на самия файл, за да легне ширината по X"
    )
    styles: list[str] = Field(default_factory=list)
    # Само за тези помещения (засега „kids“ — детската стая, по името ѝ).
    # Празно — където подхожда видът: детското легло 90×200 не е за
    # спалнята на възрастните, а бюрото VANDBORG става и за двете.
    rooms: list[Literal["kids"]] = Field(default_factory=list)
    # Скрит от човек в Dometria Studio: редът и моделът остават, но предметът
    # не се показва в каталога и не влиза в обзавеждането (виж `confirmed`).
    hidden: bool = False
    product: Product | None = None
    options: list[Option] = Field(
        default_factory=list, description="Другите потвърдени варианти за същия предмет"
    )
    tint: str | None = Field(
        default=None, description="Пребоядисване на схематичен модел, например '#c8c3ba'"
    )
    note: str = ""
    # Светлината на осветителното тяло, както я обявява магазинът.
    # Лампа, продавана без крушка, няма поток — тогава се смята с крушката,
    # която отива на цокъла ѝ (`data/lighting.json`), и това се казва.
    lumens: float | None = Field(default=None, gt=0)
    kelvin: int | None = Field(default=None, ge=1500, le=10000)
    socket: str | None = None
    watts: float | None = Field(default=None, gt=0)
    # само за картините: жанр, палитра, рамка и брой части
    art: Art | None = None
    # за кое място е лампата: над трапезата, централна в хола, до тавана в
    # спалнята, за четене до леглото, украса до дивана
    # кухненските модули: шкафът, в който е мивката, и този с чекмеджета —
    # когато серията не ги назовава така (Parma: „с две врати“, „с чекмедже“)
    role: Literal["dining", "statement", "flush", "bedside", "accent",
                  "sink_base", "drawers"] | None = None

    @field_validator("category")
    @classmethod
    def _known_category(cls, value: str) -> str:
        if value not in builtin_categories() and value not in custom_categories():
            raise ValueError(f"непознат вид {value!r} — създай го при вноса")
        return value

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

    @property
    def confirmed(self) -> bool:
        """Има ли този ред истински продукт, който може да се купи.

        Непотвърденият ред не влиза в апартамента: по-честно е мястото да
        остане празно, отколкото в него да стои предмет, на чийто въпрос
        „откъде да го купя" няма отговор.
        """
        return (not self.hidden
                and self.product is not None
                and self.product.price is not None
                and self.product.match in {"exact", "similar"})

    @property
    def google_url(self) -> str | None:
        """Търсенето в Google за този предмет.

        Името от страницата на магазина е по-точно, но докато го няма,
        върши работа и името на реда. Без продукт няма и търсене.
        """
        if self.product is None:
            return None
        if self.product.name:
            return self.product.google_url
        return "https://www.google.com/search?tbm=shop&q=" + quote(self.name, safe="")

    # --- къде е файлът ----------------------------------------------------

    @property
    def source(self) -> str:
        return self.model.partition(":")[0]

    @property
    def model_path(self) -> Path:
        name = self.model.partition(":")[2]
        return SOURCES[self.source] / f"{name}.glb"

    @property
    def built(self) -> bool:
        """Построен ли е моделът. Нов ред от `add_product` още няма файл —
        не влиза в апартамента, докато `make_furniture` не го построи."""
        return self.model_path.exists()

    @property
    def model_url(self) -> str:
        """Пътят, по който viewer-ът зарежда модела — спрямо изходната папка."""
        return "assets/" + str(self.model_path.relative_to(ROOT / "assets")).replace("\\", "/")

    @property
    def lod1_path(self) -> Path:
        """Опростеният модел за отдалеч — до основния, ако моделът е тежък."""
        return self.model_path.with_suffix(".lod1.glb")

    @property
    def lod1_url(self) -> str | None:
        if not self.lod1_path.exists():
            return None
        return "assets/" + str(self.lod1_path.relative_to(ROOT / "assets")).replace("\\", "/")

    # --- напасване към размерите на продукта ------------------------------

    @property
    def target_mm(self) -> Size:
        return self.size_mm or self.natural_mm

    @property
    def scale(self) -> Size:
        """Коефициентите по трите оси, с които моделът се свежда до целта."""
        natural, target = self.natural_mm, self.target_mm
        if self.fit == "as_built":
            return (1.0, 1.0, 1.0)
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

    ОБЩ_СТИЛ: ClassVar[str] = "общ"

    @property
    def styles(self) -> list[str]:
        """Стиловете, които каталогът може да построи.

        Ред без обявен стил влиза във всеки стил (виж `by_category`).
        Затова каталог, в който никой не обявява стил, пак има какво да
        обзаведе — един общ. Без това строежът връщаше нула предмета при
        напълно годен каталог.
        """
        names = {style for item in self.items for style in item.styles}
        return sorted(names) if names else [self.ОБЩ_СТИЛ]

    def missing_models(self) -> list[Item]:
        return [item for item in self.items if not item.built]

    def unpriced(self) -> list[Item]:
        return [i for i in self.items if i.product is None or i.product.price is None]

    def unconfirmed(self) -> list[Item]:
        """Редовете, които няма да влязат в апартамента."""
        return [i for i in self.items if not i.confirmed]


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
    сменят само подадените полета — под заключване, защото и между
    четенето и записа другият инструмент може да влезе.
    """
    with _заключен(path):
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data["items"]:
            if item["id"] == item_id:
                item.update(changes)
                for field in remove:
                    item.pop(field, None)
                break
        else:
            raise KeyError(f"няма ред с id {item_id!r}")
        временен = path.with_suffix(".json.tmp")
        временен.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        временен.replace(path)          # или целият нов файл, или старият


def append_item(row: dict, path: Path = CATALOGUE_PATH) -> None:
    """Добавя нов ред — под същото заключване като `patch_item`. Редът се
    проверява по схемата, преди да влезе; същото id не се допуска."""
    Item.model_validate(row)
    with _заключен(path):
        data = json.loads(path.read_text(encoding="utf-8"))
        if any(item["id"] == row["id"] for item in data["items"]):
            raise KeyError(f"вече има ред с id {row['id']!r}")
        data["items"].append(row)
        временен = path.with_suffix(".json.tmp")
        временен.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        временен.replace(path)


def remove_item(item_id: str, path: Path = CATALOGUE_PATH) -> dict:
    """Маха един ред — под същото заключване. Връща махнатия ред, за да
    може да се прибере при изтритите (Dometria Studio)."""
    with _заключен(path):
        data = json.loads(path.read_text(encoding="utf-8"))
        ред = next((item for item in data["items"] if item["id"] == item_id), None)
        if ред is None:
            raise KeyError(f"няма ред с id {item_id!r}")
        data["items"].remove(ред)
        временен = path.with_suffix(".json.tmp")
        временен.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        временен.replace(path)
        return ред


@contextmanager
def _заключен(path: Path):
    """Изключителен достъп до файла между процеси (на Linux и macOS)."""
    try:
        import fcntl
    except ImportError:                 # Windows: без заключване, както досега
        yield
        return
    with open(path.with_suffix(".lock"), "w") as ключ:
        fcntl.flock(ключ, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(ключ, fcntl.LOCK_UN)
