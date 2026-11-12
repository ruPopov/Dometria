"""Записът на внесен продукт — един файл на продукт, историята е в него.

::

    products/
        <id>/
            product.json      ← ProductRecord
            source/           ← снимките, както са свалени от магазина
            processed/        ← изрязаните силуети (PNG с прозрачност)
            model/            ← product.glb (+ .lod1.glb) и доклад
            previews/         ← изгледите на модела: отпред, отстрани, 3/4
            candidates/<cid>/ ← модели от външен генератор за сравнение (Tripo):
                                raw.glb, model.glb (+LOD), previews/, tripo.json

Папката `products/` не влиза в репото: снимките са на магазина.
В каталога (`data/catalogue.json`) влиза само одобреното — редът и
моделът, построен от нас, в `assets/photo/`.

Статусите вървят напред, с история кой, кога и защо:
DISCOVERED → EXTRACTED → GENERATING → GENERATED → VALIDATED → APPROVED,
а при грешка — FAILED (и REJECTED, ако човекът откаже).
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent.parent
PRODUCTS = ROOT / "products"
ID = re.compile(r"^[a-z0-9][a-z0-9_-]{2,80}$")

Status = Literal["DISCOVERED", "EXTRACTED", "GENERATING", "GENERATED", "VALIDATED",
                 "APPROVED", "FAILED", "REJECTED"]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Dimensions(BaseModel):
    width_mm: float | None = None
    depth_mm: float | None = None
    height_mm: float | None = None
    unit: str = "mm"
    source: str = ""                  # json_ld | product_specifications | … | user
    confidence: float = 0.0
    verified: bool = False            # потвърдени (от страницата с висока увереност или от човек)
    missing: list[str] = []
    notes: list[str] = []
    candidates: list[dict] = []
    parts: list[dict] = []            # комплект: частите му, отдолу нагоре

    @property
    def size(self) -> tuple[float, float, float] | None:
        if None in (self.width_mm, self.depth_mm, self.height_mm):
            return None
        return (self.width_mm, self.depth_mm, self.height_mm)


class ModelInfo(BaseModel):
    format: str = "glb"
    path: str = ""
    lod1: str = ""
    lod2: str = ""
    provider: str = ""
    method: str = ""                  # procedural | multi_view | single_image | manual
    kind: str = ""                    # procedural_representation | reconstruction
    builder: str = ""
    parts: int = 0
    model_confidence: float = 0.0
    generated_mm: list[float] = []    # габаритът, както го даде доставчикът
    final_mm: list[float] = []        # след мащабирането до истинските размери
    scale_correction: list[float] = []
    faces: int = 0
    notes: list[str] = []
    # възстановяване по снимки: параметрите, откъде е всеки, изгледите
    params: dict = {}
    evidence: dict = {}
    views: list[dict] = []
    iterations: int = 0


class Validation(BaseModel):
    dimension_accuracy: float | None = None     # 1 − най-голямата относителна грешка
    silhouette_score: float | None = None       # IoU на силуета със снимката на равен фон
    best_view: str = ""
    image_similarity: float | None = None       # силует и цвят заедно
    colour_match: float | None = None
    geometry_warnings: list[str] = []
    previews: dict[str, str] = {}
    # еталон / модел / разлика по точки и увереност по части
    checks: list[dict] = []
    confidences: dict = {}
    review_required: bool = False


class Event(BaseModel):
    status: str
    at: str
    note: str = ""


class Candidate(BaseModel):
    """Модел от външен генератор за сравнение (`core/ingest/candidates.py`).
    Не е основният модел и не влиза в каталога, докато човек не го избере."""
    id: str
    generator: str = ""               # tripo_multiview
    label: str = ""
    model_version: str = ""           # TRIPO_MODEL по време на заявката
    task_id: str = ""
    # uploading | creating | queued | running | downloading | waiting_blender | normalizing
    # | ready | failed | timeout | unknown (не е ясно дали задачата е създадена)
    status: str = ""
    progress: int = 0
    images: list[dict] = []           # изпратените: path, key (front/left/back/right), view, kind, recognized_by, sha1
    skipped: list[dict] = []          # неизпратените и защо
    turn: int = 0                     # завъртането на лицето при нормализирането, °
    raw_path: str = ""                # GLB, както е свален от генератора
    credits_consumed: float | None = None
    tripo_created_at: str = ""
    tripo_completed_at: str = ""
    model: ModelInfo | None = None    # след нормализирането
    validation: Validation | None = None
    error: str = ""
    error_kind: str = ""
    created_at: str = Field(default_factory=now)
    updated_at: str = Field(default_factory=now)
    history: list[Event] = []

    def event(self, status: str, note: str = "") -> None:
        self.updated_at = now()
        self.history.append(Event(status=status, at=self.updated_at, note=note))


class ProductRecord(BaseModel):
    id: str
    name: str = ""
    brand: str = ""
    store: str = ""
    category: str | None = None
    category_source: str = ""
    category_confidence: float = 0.0
    price: float | None = None
    currency: str = ""
    price_source: str = ""            # json_ld | meta | html | user
    sku: str = ""
    mpn: str = ""
    gtin: str = ""
    availability: str = ""
    description: str = ""
    breadcrumbs: list[str] = []
    declared_category: str = ""
    type_decision: dict = {}          # как е решен видът: гласове, съмнения, Gemini
    dimensions: Dimensions = Field(default_factory=Dimensions)
    materials: list[dict] = []
    color: dict = {}
    specs: dict = {}                  # таблицата със спецификации от страницата, цялата
    features: dict = {}               # числата и материалите по части от нея (core.ingest.features)
    variants: list[dict] = []         # вариантите на продукта (цвят, размер) — за сведение
    page_read_at: str = ""            # кога страницата е четена с галерията и спецификациите; празно — стар запис
    source_url: str
    images: list[dict] = []
    model: ModelInfo | None = None
    validation: Validation | None = None
    status: Status = "DISCOVERED"
    error: str = ""
    warnings: list[str] = []
    styles: list[str] = []
    overrides: dict = {}              # поправките на човека по параметрите на модела
    view_analysis: dict = {}          # какво показва всяка снимка (за кандидатите от Tripo)
    candidates: list[Candidate] = []  # модели от външен генератор за сравнение
    catalogue_id: str | None = None
    replaces: str = ""                # ред от каталога, чийто 3D модел този запис сменя (Dometria Studio)
    history: list[Event] = []
    created_at: str = Field(default_factory=now)
    updated_at: str = Field(default_factory=now)

    @property
    def dimensions_verified(self) -> bool:
        return self.dimensions.verified and self.dimensions.size is not None

    @property
    def folder(self) -> Path:
        return PRODUCTS / self.id

    def mark(self, status: str, note: str = "") -> None:
        self.status = status  # type: ignore[assignment]
        self.updated_at = now()
        self.history.append(Event(status=status, at=self.updated_at, note=note))

    def save(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "product.json"
        tmp = path.with_suffix(".json.tmp")
        data = self.model_dump()
        data["dimensions_verified"] = self.dimensions_verified
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, product_id: str) -> "ProductRecord":
        if not ID.match(product_id):
            raise KeyError(product_id)
        data = json.loads((PRODUCTS / product_id / "product.json").read_text(encoding="utf-8"))
        data.pop("dimensions_verified", None)
        return cls.model_validate(data)

    def summary(self) -> dict:
        return {"id": self.id, "url": self.source_url, "name": self.name, "store": self.store,
                "category": self.category, "status": self.status, "date": self.created_at,
                "model_status": (self.model.method if self.model and self.model.path else "няма модел"),
                "confidence": self.model.model_confidence if self.model else None,
                "catalogue_id": self.catalogue_id,
                "replaces": self.replaces,
                "error": (self.error or "")[:240],
                "candidate": ({"status": self.candidates[-1].status, "generator": self.candidates[-1].generator,
                               "progress": self.candidates[-1].progress, "error": (self.candidates[-1].error or "")[:240]}
                              if self.candidates else None),
                "image": next((i.get("processed") or i.get("path") or "" for i in self.images if i.get("view") == "primary"),
                              self.images[0].get("processed") or self.images[0].get("path") or "" if self.images else ""),
                "image_url": next((i.get("image_url", "") for i in self.images if i.get("view") == "primary"),
                                  self.images[0].get("image_url", "") if self.images else "")}


def history() -> list[dict]:
    """Всички внесени продукти — най-новите първи."""
    out = []
    for path in PRODUCTS.glob("*/product.json"):
        try:
            out.append(ProductRecord.load(path.parent.name).summary())
        except (KeyError, ValueError, OSError):
            continue
    return sorted(out, key=lambda r: r["date"], reverse=True)
