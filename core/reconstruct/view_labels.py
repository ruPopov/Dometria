"""Кой изглед е коя снимка — по Gemini, не по пропорциите.

Пропорциите на силуета мамят при всичко, което не е кутия: профилът на
извито кресло отстрани запълва 38 % от правоъгълника си и правилото
„рядка форма — друг предмет“ го изхвърляше, а снимката под ъгъл минаваше
за изглед отстрани. Gemini гледа всички снимки наведнъж и казва за всяка:
отпред, отзад, отстрани (и накъде гледа лицето), под ъгъл, отгоре,
отблизо, в стая, друг предмет. Отговорът е кеширан. Без Gemini остава
геометричното разпознаване (`views.classify`).
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from core.reconstruct.views import ViewInfo, background_plain, load_rgb

PROMPT = """Снимките са от страницата на един продукт в магазин, номерирани 0, 1, 2… в
реда, в който са дадени. За всяка кажи какво показва:
front — продуктът отпред, цял; back — отзад, цял; side — точно отстрани (профил), цял;
three_quarter — под ъгъл; top — отгоре; detail — отблизо или отрязан; room — в стая/интериор;
drawing — чертеж или схема с размери (линии, не снимка); other_product — друг предмет
(аксесоар, комплект, мостра на плат).
studio — дали продуктът е изрязан на чист равен фон, без стая, стени, под или други предмети.
facing — само за side: на коя страна на кадъра (left/right) е ПРЕДНАТА част на продукта —
откъдето се сяда, отваря или ползва; облегалката или гърбът са на другата страна. За
другите — none.
whole — дали целият продукт е в кадъра. Продуктът: """


class ViewLabel(BaseModel):
    index: int
    view: Literal["front", "back", "side", "three_quarter", "top", "detail", "room", "drawing", "other_product"]
    facing: Literal["left", "right", "none"] = Field("none", description="само за side")
    whole: bool = True
    studio: bool = True


class ViewLabels(BaseModel):
    labels: list[ViewLabel]


KIND = {"front": "front", "back": "back", "side": "side", "three_quarter": "three_quarter", "top": "top",
        "detail": "detail", "room": "context", "drawing": "drawing", "other_product": "accessory"}


def label_views(name: str, views: list[ViewInfo], provider=None, cache_dir: Path | None = None) -> list[ViewInfo]:
    """Видовете от Gemini върху геометричните; при грешка — геометричните."""
    from core.reconstruct.case import _ask

    if not views:
        return views
    imgs = [Path(v.path).read_bytes() for v in views[:12]]
    answer = _ask([PROMPT + name, *imgs], ViewLabels, ["views-v3", PROMPT, name, *imgs], provider, cache_dir)
    out = list(views)
    for lab in ViewLabels.model_validate({"labels": answer["labels"]}).labels:
        if not 0 <= lab.index < len(out):
            continue
        v = out[lab.index]
        kind = KIND[lab.view]
        # мери се само цял продукт на равен фон
        if kind in ("front", "back", "side", "three_quarter", "top"):
            if not lab.whole:
                kind = "detail"
            elif not lab.studio or background_plain(load_rgb(v.path, 400)) < 0.6:
                kind = "context"          # бели стени минават за равен фон — Gemini вижда стаята
        if kind != v.kind:
            v.reasons.append(f"Gemini: {lab.view}" + (f", лицето — {lab.facing}" if lab.view == "side" else "")
                             + f" (по пропорциите беше {v.kind})")
        else:
            v.reasons.append(f"Gemini потвърждава: {lab.view}")
        v.kind = kind
        v.facing = lab.facing if lab.view == "side" else ""
    return out


class Choice(BaseModel):
    reasoning: str = ""
    choice: Literal["A", "B"]


FACING = """Първата снимка е истинският продукт. A и B са два 3D модела на същата форма,
единият обърнат отпред-назад (гледани от едни и същи ъгли). Кой от двата е обърнат като
продукта на снимката — с предната част (откъдето се сяда, отваря или ползва) към същата
страна? Сравнявай къде е облегалката/гърбът и къде е предната част."""


def ask_facing(photo: Path, image_a: bytes, image_b: bytes, provider=None, cache_dir: Path | None = None) -> str:
    """„A“ или „B“ — коя от двете обърнати версии е като снимката."""
    from core.reconstruct.case import _ask

    parts = [FACING, Path(photo).read_bytes(), "A:", image_a, "B:", image_b]
    answer = _ask(parts, Choice, ["facing-v1", *parts], provider, cache_dir)
    return answer["choice"]
