"""Видът на продукта — решение от няколко гласа, с Gemini при съмнение.

Видът не е етикет: той **избира шаблона на геометрията**. „Огледало“ пуска
строителя на огледало (рамка и стъкло), „гардероб“ — анализа на врати,
огледало и дръжки и строителя на гардероб. Сгрешен вид дава сгрешен
модел, колкото и точни да са размерите и снимките — така „Гардероб ODDER
179x201 **с огледало**“ излезе кутия-огледало 179 × 62 × 201 см.

Затова видът се решава от гласове:

``name``          първата дума за вид в заглавието (0.9)
``json_ld``       категорията, обявена от магазина (0.8)
``breadcrumbs``   пътеката на раздела (0.7)
``gemini``        Gemini вижда заглавието, описанието, размерите и основната
                  снимка и казва вида, подвида и конструкцията (броя врати,
                  огледало, чекмеджета, дръжки)

и проверка на **правдоподобността**: огледало, дълбоко 62 см, няма;
гардероб, висок 40 см — също. Невъзможният глас губи.

Gemini се пита само при съмнение — името съдържа два вида, гласовете се
разминават, размерите не пасват или правило няма — и отговорът се пази
в кеша (безплатният слой има дневен лимит). Без ключ или при грешка
решението остава на правилата, с бележка.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, Field

from core.catalogue import Category
from core.ingest.categories import RULES, ДВОЙНИЦИ, detect_category

# Правдоподобни габарити по вид, мм: (ширина, дълбочина, височина) мин–макс.
# Широки граници — само за невъзможното, не за необичайното.
ГАБАРИТИ: dict[str, tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = {
    "wardrobe": ((400, 4000), (300, 800), (1200, 2700)),
    "mirror": ((150, 2200), (5, 120), (150, 2200)),
    "cabinet": ((250, 3000), (200, 700), (300, 2400)),
    "bath_cabinet": ((200, 800), (150, 500), (500, 2100)),
    "vanity": ((350, 1800), (300, 650), (150, 950)),
    "sofa": ((1000, 4000), (600, 2000), (550, 1200)),
    "armchair": ((500, 1200), (500, 1200), (500, 1300)),
    "chair": ((350, 800), (350, 800), (650, 1200)),
    "bed": ((800, 2400), (1800, 2500), (200, 1600)),
    "nightstand": ((250, 800), (250, 600), (300, 850)),
    "dining_table": ((600, 3000), (600, 1400), (650, 800)),
    "coffee_table": ((350, 1600), (350, 1200), (250, 600)),
    "side_table": ((250, 800), (250, 800), (300, 800)),
    "desk": ((600, 2200), (250, 900), (650, 1250)),
    "tv_stand": ((600, 3000), (250, 600), (250, 900)),
    "bathtub": ((1200, 2200), (600, 1000), (380, 750)),
    "sink": ((300, 1300), (250, 650), (60, 900)),
    "toilet": ((300, 450), (450, 800), (650, 1000)),
    "ceiling_lamp": ((80, 1500), (80, 1500), (40, 1500)),
    "floor_lamp": ((150, 900), (150, 900), (900, 2200)),
    "shoe_rack": ((300, 1500), (150, 500), (150, 1600)),
    "rug": ((400, 4000), (400, 4000), (2, 40)),
}

MODEL_CATEGORIES = tuple(get_args(Category))


class GeminiType(BaseModel):
    """Какво Gemini казва за продукта — схемата на отговора."""

    category: Literal[MODEL_CATEGORIES]  # type: ignore[valid-type]
    subtype: str = Field(description="напр. sliding_wardrobe, hinged_wardrobe, 3_seat_sofa, pendant_lamp")
    reasoning: str = Field(description="едно изречение — по какво личи видът")
    doors: int | None = Field(default=None, description="брой врати, ако има")
    door_type: Literal["sliding", "hinged", "none", "unknown"] = "unknown"
    mirror: bool | None = None
    mirror_door: int | None = Field(default=None, description="на коя врата е огледалото, отляво, от 1")
    drawers: int | None = None
    handles: int | None = None
    confidence: float = Field(ge=0, le=1)


PROMPT = """Ти си каталогизатор на мебели за приложение за 3D обзавеждане.
По заглавието, описанието, размерите и снимката кажи какъв ПРЕДМЕТ е
продуктът — главния предмет, не аксесоара или детайла в него. Пример:
„Гардероб с огледало" е гардероб (огледалото е на вратата му), „Шкаф с
умивалник" е шкаф за баня (vanity), „Тоалетка с огледало" е бюро/тоалетка.
Избери category само от позволените стойности. Опиши конструкцията, която
се вижда на снимката: брой врати, плъзгащи или на панти, огледало и на коя
врата (отляво, от 1), чекмеджета, дръжки. Каквото не се вижда — null.
Размерите са ширина × дълбочина × височина в мм и са верни."""


@dataclass
class Vote:
    source: str
    category: str | None
    confidence: float
    note: str = ""


@dataclass
class TypeDecision:
    category: str | None
    source: str
    confidence: float
    votes: list[Vote] = field(default_factory=list)
    ambiguous_words: list[str] = field(default_factory=list)
    implausible: list[str] = field(default_factory=list)
    gemini: dict | None = None
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def plausible(category: str | None, size_mm) -> tuple[bool, str]:
    """Може ли предмет от този вид да е с тези размери."""
    if not category or not size_mm or category not in ГАБАРИТИ:
        return True, ""
    for (lo, hi), v, ос in zip(ГАБАРИТИ[category], size_mm, ("ширина", "дълбочина", "височина")):
        if v and not (lo <= v <= hi):
            return False, f"{category} с {ос} {v:.0f} мм (възможни {lo:.0f}–{hi:.0f})"
    return True, ""


def words_in_name(name: str) -> list[tuple[int, str, str]]:
    """Всички думи за вид в заглавието: (място, дума, вид), по ред."""
    текст = name.lower()
    found = []
    for дума, категория in RULES:
        m = re.search(rf"(?<![\w]){re.escape(дума)}", текст) or \
            re.search(rf"(?<![\w]){re.escape(дума)}", name.translate(ДВОЙНИЦИ).lower())
        if m:
            found.append((m.start(), дума, категория))
    return sorted(found)


# основният модел на проекта, после по-леките — при претоварване (503)
РЕЗЕРВНИ_МОДЕЛИ = ("gemini-3.7-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite")


def _providers():
    import os

    from providers.base import get_provider

    основен = os.environ.get("ARCHISTUDIO_MODEL", "gemini-3.8-flash")
    for model in (основен, *РЕЗЕРВНИ_МОДЕЛИ):
        yield model, get_provider("google", model=model)


def ask_gemini(name: str, description: str, size_mm, image: Path | None,
               provider=None, cache_dir: Path | None = None) -> dict:
    """Видът и конструкцията според Gemini — с кеш по входа."""
    from providers.base import Cache

    payload = json.dumps({"заглавие": name, "описание": (description or "")[:800],
                          "размери_мм": list(size_mm) if size_mm else None}, ensure_ascii=False)
    img = image.read_bytes() if image and image.exists() else b""
    cache = Cache(cache_dir) if cache_dir else Cache()
    key = cache.key("product-type-v1", payload, img)
    if (hit := cache.get(key)) is not None:
        return hit | {"cached": True}
    parts: list = [PROMPT, payload] + ([img] if img else [])
    import time

    доставчици = [("подаден", provider)] if provider is not None else _providers()
    raw, model, последна = None, "", None
    for model, доставчик in доставчици:
        for опит in range(2):
            try:
                raw = доставчик.ask(parts, GeminiType, temperature=0.0)
                break
            except Exception as error:      # претоварване (503) и лимит в минута минават с време
                последна = error
                if not getattr(error, "temporary", False):
                    raise
                time.sleep(3 * (опит + 1))
        if raw is not None:
            break
    if raw is None:
        raise последна or RuntimeError("Gemini не отговори")
    answer = GeminiType.model_validate_json(raw).model_dump() | {"model": model}
    cache.put(key, answer)
    return answer | {"cached": False}


def decide(name: str, breadcrumbs: list[str] | None = None, declared: str = "", size_mm=None,
           description: str = "", image: Path | None = None, use_gemini: bool | None = None,
           provider=None, cache_dir: Path | None = None) -> TypeDecision:
    """Видът — от гласовете, с Gemini при съмнение (или винаги, ако ``use_gemini``)."""
    votes: list[Vote] = []
    by_name, _, _ = detect_category(name)
    votes.append(Vote("name", by_name, 0.9 if by_name else 0.0, "първата дума за вид в заглавието"))
    if declared:
        c, _, _ = detect_category("", None, declared)
        votes.append(Vote("json_ld", c, 0.8 if c else 0.0, declared[:60]))
    if breadcrumbs:
        c, _, _ = detect_category("", breadcrumbs)
        votes.append(Vote("breadcrumbs", c, 0.7 if c else 0.0, " / ".join(breadcrumbs)[-60:]))

    думи = words_in_name(name)
    видове_в_името = list(dict.fromkeys(k for _, _, k in думи))
    decision = TypeDecision(None, "", 0.0, votes, ambiguous_words=[d for _, d, _ in думи] if len(видове_в_името) > 1 else [])
    for v in votes:
        ok, why = plausible(v.category, size_mm)
        if not ok:
            v.confidence *= 0.2
            decision.implausible.append(why)

    дадени = [v for v in votes if v.category]
    несъгласие = len({v.category for v in дадени}) > 1
    съмнение = (not дадени or несъгласие or bool(decision.implausible)
                or len(видове_в_името) > 1)
    if use_gemini is None:
        use_gemini = съмнение
    if use_gemini:
        try:
            g = ask_gemini(name, description, size_mm, image, provider, cache_dir)
            decision.gemini = g
            ok, why = plausible(g["category"], size_mm)
            votes.append(Vote("gemini", g["category"], float(g["confidence"]) * (1.0 if ok else 0.2),
                              g.get("reasoning", "")[:140] + (" (кеш)" if g.get("cached") else "")))
            if not ok:
                decision.implausible.append(why)
        except Exception as error:          # без ключ, квота, мрежа — остават правилата
            decision.notes.append(f"Gemini не отговори ({type(error).__name__}: {str(error)[:120]}) — "
                                  f"решава правилото")

    # сбор на увереностите по вид; печели най-силният
    сбор: dict[str, float] = {}
    for v in votes:
        if v.category:
            сбор[v.category] = сбор.get(v.category, 0.0) + v.confidence
    if not сбор:
        decision.notes.append("видът не е разпознат — избери го")
        return decision
    най = max(сбор, key=сбор.get)
    общо = sum(сбор.values())
    decision.category = най
    decision.confidence = round(сбор[най] / общо * max(v.confidence for v in votes if v.category == най), 3)
    decision.source = "+".join(v.source for v in votes if v.category == най)
    причини = [f"в името има няколко вида ({', '.join(видове_в_името)})" if len(видове_в_името) > 1 else "",
               "гласовете се разминават" if несъгласие else "", "; ".join(filter(None, decision.implausible))]
    if съмнение and any(причини):                # без празно „съмнение: “ — само с причината
        decision.notes.append("съмнение: " + "; ".join(filter(None, причини)))
    return decision


def structure_hints(decision: TypeDecision) -> dict:
    """Конструкцията по Gemini — като глас за анализа на снимките."""
    g = decision.gemini or {}
    out = {}
    for k in ("doors", "door_type", "mirror", "mirror_door", "drawers", "handles"):
        v = g.get(k)
        if v is not None and v != "unknown":
            out[k] = v
    return out
