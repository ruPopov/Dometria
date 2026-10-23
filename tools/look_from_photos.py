"""Как изглежда продуктът — прочетено от снимките му (Gemini, платеният ключ).

Генераторът (`tools/make_furniture.py`) строи формата по вида и по размерите
от магазина. Името обаче не казва всичко: бюрото VANDBORG е на бяла метална
рамка с кръстачка, KNABSTRUP — на странични панели, етажерката SKALS е с
кубични отделения 2×2 на крачета, леглото BILLUND — с плътна основа и
чекмеджета отдолу, шкафът OLDEKROG — бял, с дървени лица. Тук Gemini
**гледа** истинските снимки и описва тези неща с думи от затворен списък и с
цветове; не рисува нищо. Снимките в стая и отблизо отделя сам и не ги ползва
за формата.

    python -m tools.look_from_photos --only desk-byuro-vandborg-60x12 --write

Записва `assets/photo/<id>.look.json`; `make_furniture` го чете при строене.
Отпечатва и колко токена и долара е струвало.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MODELS = ROOT / "assets" / "photo"
МОДЕЛ = "gemini-3.8-flash"
# долари за милион токена (платеният слой, до 31.12.2026; „мисленето“ е изход)
ЦЕНА = {"gemini-3.8-flash": (0.75, 3.75)}
НАЙ_МНОГО_СНИМКИ = 8
СТРАНА_PX = 768                # по-малко токени, детайлите на мебел се виждат


class Снимка(BaseModel):
    index: int
    kind: Literal["product_plain", "detail", "room", "other"] = Field(
        description="product_plain: the whole product on a plain/studio background; detail: close-up; "
                    "room: in a furnished room; other: a different object or an accessory")


class Вид(BaseModel):
    photos: list[Снимка]
    body_colour: str = Field(description="main visible surface colour as #rrggbb, sampled from product_plain photos")
    body_material: Literal["wood", "painted", "gloss", "fabric", "metal", "glass", "other"]
    front_colour: str | None = Field(None, description="#rrggbb of drawer/door fronts if they differ from the body")
    front_material: Literal["wood", "painted", "gloss", "fabric", "metal", "glass", "other"] | None = None
    top_colour: str | None = Field(None, description="#rrggbb of a table/desk top if it differs from the body")
    frame_colour: str | None = Field(None, description="#rrggbb of legs or the frame")
    base: Literal["wooden_legs", "metal_legs", "metal_frame_x_brace", "side_panels", "plinth",
                  "solid_to_floor", "none"] = Field(
        description="what the product stands on: wooden_legs; metal_legs (thin metal legs, no brace); "
                    "metal_frame_x_brace (metal frame with a diagonal X brace); side_panels (two solid side "
                    "boards down to the floor); plinth (recessed base); solid_to_floor (the body itself "
                    "reaches the floor); none")
    leg_height_mm: int | None = Field(None, description="visible leg height in mm, if it has legs")
    drawers: int = Field(0, description="number of drawers (count them on the photos)")
    drawer_place: Literal["front", "under_bed", "none"] = "none"
    grid_cols: int = Field(0, description="open compartments: number of columns (0 if not a compartment shelf)")
    grid_rows: int = Field(0, description="open compartments: number of rows (0 if not a compartment shelf)")
    headboard: Literal["none", "plain", "slatted", "upholstered", "with_slots"] | None = None
    confidence: float = Field(description="0..1 — how sure you are about the description")
    notes: str = Field("", description="one short sentence: anything important the fields do not cover")


ВЪПРОС = """You are shown the photos from a shop's product page.
Product: {name}
Kind in our catalogue: {category}
Real overall size from the shop (width × depth × height): {w:.0f} × {d:.0f} × {h:.0f} mm

1. Classify every photo (index = order shown, from 0).
2. Describe ONLY what you see on the product_plain photos — do not guess what is not visible.
   Colours: the true colour of the surface as #rrggbb (as it looks in daylight, not the shadow).
   Count drawers and open compartments exactly. Say what the product stands on.
Answer with the JSON schema."""


def _малка(data: bytes) -> bytes:
    from PIL import Image

    im = Image.open(io.BytesIO(data)).convert("RGB")
    im.thumbnail((СТРАНА_PX, СТРАНА_PX))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return out.getvalue()


def прочети(item, доставчик) -> Вид:
    from tools.product_photos import photos_of

    снимки, защо = photos_of(item.product.url, want=НАЙ_МНОГО_СНИМКИ)
    if not снимки:
        raise ValueError(f"няма снимки: {защо}")
    w, d, h = item.size_mm
    части: list = []
    for номер, снимка in enumerate(снимки):
        части += [f"Photo {номер}:", _малка(снимка.data)]
    части.append(ВЪПРОС.format(name=item.name, category=item.category, w=w, d=d, h=h))
    return Вид.model_validate_json(доставчик.ask(части, Вид, temperature=0.0))


def main(argv: list[str] | None = None) -> int:
    from google.genai import models as gm

    from core.catalogue import load
    from providers.base import get_provider, load_dotenv

    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="+", required=True, help="кои редове (id)")
    parser.add_argument("--write", action="store_true", help="записва .look.json до модела")
    args = parser.parse_args(argv)

    load_dotenv()
    ключ = os.environ.get("GEMINI_API_KEY_PAID")
    if not ключ:
        print("няма GEMINI_API_KEY_PAID в .env")
        return 1
    доставчик = get_provider("google", model=МОДЕЛ, api_key=ключ, thinking="medium")

    употреба = defaultdict(int)
    оригинал = gm.Models.generate_content

    def с_броене(self, *a, **k):
        отговор = оригинал(self, *a, **k)
        u = отговор.usage_metadata
        употреба["вход"] += u.prompt_token_count or 0
        употреба["изход"] += (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)
        употреба["заявки"] += 1
        return отговор

    gm.Models.generate_content = с_броене
    каталог = {i.id: i for i in load().items}
    for ид in args.only:
        item = каталог[ид]
        вид = прочети(item, доставчик)
        print(f"  {ид}: {вид.base}, тяло {вид.body_colour} ({вид.body_material})"
              f"{', лица ' + вид.front_colour if вид.front_colour else ''}"
              f"{', рамка ' + вид.frame_colour if вид.frame_colour else ''}"
              f", чекмеджета {вид.drawers} ({вид.drawer_place})"
              f"{f', отделения {вид.grid_cols}×{вид.grid_rows}' if вид.grid_cols else ''}"
              f"{', табла ' + вид.headboard if вид.headboard else ''} · сигурност {вид.confidence:.0%}"
              f"\n      снимки: {', '.join(s.kind for s in вид.photos)}  ·  {вид.notes}")
        if args.write:
            (MODELS / f"{ид}.look.json").write_text(
                json.dumps({"model": МОДЕЛ, **вид.model_dump()}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
    вход, изход = ЦЕНА[МОДЕЛ]
    долари = употреба["вход"] / 1e6 * вход + употреба["изход"] / 1e6 * изход
    print(f"\n{употреба['заявки']} заявки · {употреба['вход']} токена вход, {употреба['изход']} изход "
          f"(с мисленето) · ${долари:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
