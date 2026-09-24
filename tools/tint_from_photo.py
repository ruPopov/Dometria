"""Пребоядисва библиотечния модел в цвета на истинския продукт.

Моделът на Poly Haven е син диван. Продуктът, към който води връзката, е
сив. Досега това се виждаше и нищо не го обясняваше: едно и също място в
апартамента показваше една вещ, а водеше към друга.

Цветът е най-евтиното голямо поправяне. Формата на дивана е форма на
диван — окото ѝ прощава. Цветът не прощава.

Как се смята
------------
Снимката на продукта се отрязва от фона (`core.photo_shape.cut_out`) и от
останалите пиксели се взима **медианата**, не средното: средното тегли
към блясъка и сянката, медианата дава плата.

После идва разликата между двата вида модели:

* **Схематичните** (Kenney) нямат текстура. Там цветът просто се слага.
* **Фотореалистичните** (Poly Haven) имат. three.js **умножава** цвета на
  материала по текстурата, тоест сив цвят върху синя текстура дава тъмно
  синьо, не сиво. Затова се слага не желаният цвят, а **частното** му с
  този на текстурата: щом браузърът умножи, излиза желаното.

Умножението става в линейно пространство, затова и частното се смята там,
а после се връща в sRGB.

Границата на подхода
--------------------
Умножението може само да **потъмнява**. Щом продуктът е по-светъл от
текстурата, частното излиза над едно, реже се до бяло и записването му не
би направило нищо. Това не е рядък случай: моделите на Poly Haven са
заснети тъмни — диванът `sofa_02` има средна текстура #150f07. Такъв ред
се пропуска и причината се казва, вместо в каталога да влезе стойност,
която не променя нищо.

Изсветляването иска пребоядисване на самата текстура и записване на нов
модел — друга работа, не тази.
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.catalogue import load, patch_item             # noqa: E402
from core.photo_shape import cut_out                    # noqa: E402
from tools.product_photos import photos_of              # noqa: E402

# Блясъкът и сянката не са цвят на плата — извън тези граници не се броят
DARKEST, BRIGHTEST = 0.04, 0.95

# Под толкова видими пиксела снимката не казва нищо за цвета
MIN_PIXELS = 2000

# Частно над това е на практика бяло: цветът не би променил нищо видимо
NO_OP_ABOVE = 0.93

# Колко рязане се търпи. Режат ли се каналите различно, се мени не само
# светлината, а и тонът: телевизорът излизаше розов, защото червеното се
# опря в тавана, а зеленото не.
CLIP_TOLERANCE = 1.15


def srgb_to_linear(value: np.ndarray) -> np.ndarray:
    value = np.clip(value, 0.0, 1.0)
    return np.where(value <= 0.04045, value / 12.92, ((value + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(value: np.ndarray) -> np.ndarray:
    value = np.clip(value, 0.0, 1.0)
    return np.where(value <= 0.0031308, value * 12.92,
                    1.055 * value ** (1 / 2.4) - 0.055)


def as_hex(linear: np.ndarray) -> str:
    return "#" + "".join(f"{round(c * 255):02x}" for c in linear_to_srgb(linear))


def photo_colour(image: np.ndarray) -> tuple[np.ndarray, int]:
    """Цветът на продукта от снимката му, в линейно пространство."""
    mask = cut_out(image)
    pixels = image[mask][:, :3].astype(np.float32) / 255.0 if mask.any() else None
    if pixels is None or len(pixels) < MIN_PIXELS:
        return np.zeros(3), 0 if pixels is None else len(pixels)

    brightness = pixels.mean(axis=1)
    keep = (brightness > DARKEST) & (brightness < BRIGHTEST)
    if keep.sum() >= MIN_PIXELS // 4:
        pixels = pixels[keep]
    return srgb_to_linear(np.median(pixels, axis=0)), len(pixels)


def sample_texture(texture, uv: np.ndarray) -> np.ndarray:
    """Текселите точно там, където моделът наистина ползва текстурата.

    Средното по целия атлас беше грешка и си личеше: атласът е голям, а
    предметът заема част от него — останалото е празно и почти черно.
    Така цветът на дивана излизаше #170f08 и частното се режеше до бяло,
    тоест пребоядисването не правеше нищо.

    Затова се взимат проби по UV координатите на самите върхове. В glTF
    началото на текстурата е горе вляво, затова редът е ``(1 − v)``.
    """
    pixels = np.asarray(texture.convert("RGB"), dtype=np.float32) / 255.0
    height, width = pixels.shape[:2]
    columns = np.clip((uv[:, 0] % 1.0) * (width - 1), 0, width - 1).astype(int)
    rows = np.clip((1.0 - uv[:, 1] % 1.0) * (height - 1), 0, height - 1).astype(int)
    return pixels[rows, columns]


def model_colour(item) -> np.ndarray | None:
    """Цветът на самия модел, претеглен по площ, в линейно пространство.

    ``None`` значи, че моделът няма текстура — тогава цветът се слага
    направо, без частно.
    """
    import trimesh

    loaded = trimesh.load(item.model_path, process=False)
    parts = loaded.geometry.values() if hasattr(loaded, "geometry") else [loaded]

    total, weighted = 0.0, np.zeros(3)
    for part in parts:
        visual = getattr(part, "visual", None)
        texture = getattr(getattr(visual, "material", None), "baseColorTexture", None)
        uv = getattr(visual, "uv", None)
        if texture is None or uv is None or not len(uv):
            continue
        # медиана, не средно: и тук блясъкът в текстурата тегли нагоре
        colour = np.median(sample_texture(texture, np.asarray(uv, dtype=float)), axis=0)
        area = float(part.area) or 1.0
        weighted += srgb_to_linear(colour) * area
        total += area
    return weighted / total if total else None


@dataclass(frozen=True)
class TintReport:
    item_id: str
    tint: str | None
    product: str        # цветът на продукта, както се вижда
    model: str          # цветът на модела
    clipped: bool
    why: str


def tint_for(item, product_linear: np.ndarray) -> tuple[str | None, bool, str]:
    """Какъв цвят да се запише по реда, и дали е трябвало да се реже."""
    model = model_colour(item)
    if model is None:
        # схематичен модел без текстура: цветът се слага направо
        return as_hex(product_linear), False, "схематичен модел, цветът се слага направо"

    safe = np.maximum(model, 1e-4)
    ratio = product_linear / safe
    if float(np.min(ratio)) > NO_OP_ABOVE:
        return (None, True,
                "моделът е по-тъмен от продукта — умножението не изсветлява")
    if float(np.max(ratio)) > CLIP_TOLERANCE:
        return (None, True,
                "рязането би сменило тона, не само светлината")
    return (as_hex(np.clip(ratio, 0.0, 1.0)), bool(np.any(ratio > 1.0)),
            "текстурата се умножава, затова се записва частното")


def one_item(item) -> TintReport | None:
    if item.product is None or not item.product.url:
        return None
    if item.source == "photo":
        # моделът вече е направен от снимката на продукта — цветът му е негов
        return TintReport(item.id, None, "", "", False, "моделът е от самата снимка")

    photos, why = photos_of(item.product.url, name=item.name)
    if not photos:
        return TintReport(item.id, None, "", "", False, why)

    from PIL import Image
    import io

    image = np.asarray(Image.open(io.BytesIO(photos[0].data)).convert("RGB"))
    product, seen = photo_colour(image)
    if not seen:
        return TintReport(item.id, None, "", "", False, "продуктът не се отделя от фона")

    model = model_colour(item)
    tint, clipped, why = tint_for(item, product)
    return TintReport(item.id, tint, as_hex(product),
                      as_hex(model) if model is not None else "без текстура",
                      clipped, why)


def без_полза(report: TintReport) -> bool:
    return report.tint is None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Пребоядисва моделите в цвета на истинския продукт")
    parser.add_argument("--only", nargs="*", default=None)
    parser.add_argument("--categories", nargs="*", default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    catalogue = load()
    rows = [i for i in catalogue.items if i.product is not None and i.source != "photo"]
    if args.only:
        rows = [i for i in rows if i.id in args.only]
    if args.categories:
        rows = [i for i in rows if i.category in args.categories]
    if args.limit:
        rows = rows[:args.limit]

    print(f"{len(rows)} реда:\n")
    written = 0
    for item in rows:
        report = one_item(item)
        if report is None:
            continue
        if report.tint is None:
            print(f"  {item.id:30s} —        {report.why[:48]}")
            continue
        рязан = " (рязан)" if report.clipped else ""
        print(f"  {item.id:30s} продукт {report.product}  модел {report.model}"
              f"  →  {report.tint}{рязан}")
        if args.write:
            patch_item(item.id, {"tint": report.tint})
            written += 1

    print(f"\nПребоядисани: {written}." if args.write
          else "\nВ каталога не е записано нищо — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
