"""Снимките на продукта: само полезните, по веднъж, в най-голям размер.

Откъде, по ред на доверие:

1. ``image`` от JSON-LD на продукта — магазинът сам ги е посочил;
2. ``og:image``;
3. галерията на страницата (``<img>``, ``srcset``, ``data-src``…).

Отпадат: икони, лога, банери, плащания (`tools.product_photos.SKIP`),
всичко под `MIN_SIDE` пиксела, кадрите на „свързани продукти" (извън
галерията на продукта те обикновено са в малък размер и отпадат по
размера), и повторенията — едно и също изображение в шест размера се
познава по нормализирания адрес и по отпечатъка (dHash) на картинката.

Всяка снимка се описва: ``product`` — продуктът на равен фон (packshot),
от който може да се извади силует; ``lifestyle`` — снимка в обзаведена
стая. Коя е „отпред" и коя „отстрани" не се гадае: първата от JSON-LD е
основната, останалите — ``additional``.
"""
from __future__ import annotations

import hashlib
import io
import re
import time
import urllib.parse
from dataclasses import asdict, dataclass
from pathlib import Path

from tools.product_photos import ATTR, IMG_TAG, SKIP, SRC_ATTRS, fetch

MIN_SIDE = 400
MAX_IMAGES = 8
IMAGE_DELAY_S = 0.7

# сегменти за размер в адреса: /640/640/, -300x300, _thumb, ?w=200
SIZE_BITS = re.compile(r"(/\d{2,4}/\d{2,4}/)|([-_]\d{2,4}x\d{2,4})|([-_](thumb|small|medium|large|xl)\b)|"
                       r"([?&](w|h|width|height|size|quality|q)=\d+)", re.I)
NUMS = re.compile(r"(\d{3,4})")


@dataclass
class ImageRef:
    image_url: str
    width: int = 0
    height: int = 0
    type: str = "unknown"          # product | lifestyle
    view: str = "additional"       # primary | additional
    source: str = ""               # json_ld | og_image | gallery | browser
    path: str = ""                 # свалено копие (source/)
    processed: str = ""            # изрязан силует (processed/)
    dhash: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def _key(url: str) -> str:
    """Адресът без частите за размер — шестте варианта на един кадър
    стават един ключ."""
    parts = urllib.parse.urlparse(url)
    return SIZE_BITS.sub("/", parts.netloc + parts.path).lower()


def _declared_size(url: str) -> int:
    nums = [int(n) for n in NUMS.findall(urllib.parse.urlparse(url).path + urllib.parse.urlparse(url).query)]
    return max(nums) if nums else 0


def collect_urls(html: str, page_url: str, json_ld_images: list[str]) -> list[tuple[str, str]]:
    """(адрес, източник) — без повторения, от най-големия вариант."""
    raw: list[tuple[str, str]] = []

    def add(url: str, source: str) -> None:
        if not url or url.startswith("data:") or SKIP.search(url):
            return
        absolute = urllib.parse.urljoin(page_url, "".join(url.split()))
        if absolute.startswith(("http://", "https://")):
            raw.append((absolute, source))

    for url in json_ld_images:
        add(url, "json_ld")
    for tag in re.findall(r"<meta[^>]+property=[\"']og:image(?::secure_url)?[\"'][^>]*>", html, re.I):
        found = re.search(r"content=[\"']([^\"']+)", tag)
        if found:
            add(found.group(1), "og_image")
    for tag in IMG_TAG.findall(html):
        attrs = dict(ATTR.findall(tag))
        if "srcset" in attrs:
            parts = [p.strip().split(" ")[0] for p in attrs["srcset"].split(",") if p.strip()]
            if parts:
                add(parts[-1], "gallery")
        for name in SRC_ATTRS:
            if name in attrs:
                add(attrs[name], "gallery")

    by_key: dict[str, tuple[str, str]] = {}
    order: list[str] = []
    for url, source in raw:
        k = _key(url)
        if k not in by_key:
            by_key[k] = (url, source)
            order.append(k)
        elif _declared_size(url) > _declared_size(by_key[k][0]):
            by_key[k] = (url, by_key[k][1])       # по-голям вариант, източникът остава първият
    return [by_key[k] for k in order]


def _dhash(img) -> str:
    small = img.convert("L").resize((9, 8))
    px = list(small.tobytes())
    bits = "".join("1" if px[r * 9 + c] > px[r * 9 + c + 1] else "0" for r in range(8) for c in range(8))
    return f"{int(bits, 2):016x}"


def _hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def background_is_plain(img) -> bool:
    """Packshot ли е: ъглите и краищата са един светъл, равен тон."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    точки = [rgb.getpixel((int(x * (w - 1)), int(y * (h - 1))))
             for x, y in ((0, 0), (1, 0), (0, 1), (1, 1), (0.5, 0), (0.5, 1), (0, 0.5), (1, 0.5))]
    средно = [sum(p[i] for p in точки) / len(точки) for i in range(3)]
    разлика = max(max(abs(p[i] - средно[i]) for i in range(3)) for p in точки)
    return разлика < 18 and min(средно) > 200


def download_images(refs: list[tuple[str, str]], folder: Path, limit: int = MAX_IMAGES) -> list[ImageRef]:
    """Сваля, отсява малките и повторенията, описва всяка."""
    from PIL import Image, ImageOps

    folder.mkdir(parents=True, exist_ok=True)
    out: list[ImageRef] = []
    for url, source in refs:
        if len(out) >= limit:
            break
        if not url.startswith("file://"):
            time.sleep(IMAGE_DELAY_S)          # снимките са от същия магазин — без бързане
        data = fetch(url)
        if not data:
            continue
        try:
            img = Image.open(io.BytesIO(data))
            img = ImageOps.exif_transpose(img)
            img.load()
        except Exception:
            continue
        w, h = img.size
        if min(w, h) < MIN_SIDE:
            continue
        d = _dhash(img)
        if any(_hamming(d, o.dhash) <= 5 for o in out):
            continue
        name = f"{len(out):02d}-{hashlib.sha1(url.encode()).hexdigest()[:8]}.jpg"
        img.convert("RGB").save(folder / name, "JPEG", quality=92)
        out.append(ImageRef(url, w, h, "product" if background_is_plain(img) else "lifestyle",
                            "additional", source, str(folder / name), "", d))
    if out:
        # основната: първата на равен фон, иначе първата изобщо
        основна = next((o for o in out if o.type == "product"), out[0])
        основна.view = "primary"
    return out


def cut_out(ref: ImageRef, folder: Path, pad: int = 12) -> str:
    """Packshot → PNG с прозрачен фон, изрязан до продукта. Фонът се
    намира с наводнение от краищата (цвят близо до ъглите); пропорциите
    не се пипат. Снимка в стая не се изрязва — там фонът не е равен."""
    if ref.type != "product" or not ref.path:
        return ""
    import numpy as np
    from PIL import Image
    from scipy import ndimage

    img = Image.open(ref.path).convert("RGB")
    a = np.asarray(img).astype(np.int16)
    фон = np.median(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]), axis=0)
    близо = np.abs(a - фон).max(axis=2) < 22
    етикети, _ = ndimage.label(близо)
    краища = set(np.unique(np.concatenate([етикети[0], етикети[-1], етикети[:, 0], етикети[:, -1]]))) - {0}
    маска_фон = np.isin(етикети, list(краища))
    продукт = ~маска_фон
    продукт = ndimage.binary_opening(продукт, iterations=2)
    if продукт.sum() < 0.01 * продукт.size:
        return ""
    ys, xs = np.where(продукт)
    y0, y1 = max(0, ys.min() - pad), min(a.shape[0], ys.max() + pad)
    x0, x1 = max(0, xs.min() - pad), min(a.shape[1], xs.max() + pad)
    rgba = np.dstack([np.asarray(img), (продукт * 255).astype(np.uint8)])[y0:y1, x0:x1]
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / (Path(ref.path).stem + ".png")
    Image.fromarray(rgba, "RGBA").save(out)
    return str(out)
