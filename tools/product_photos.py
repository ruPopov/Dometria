"""Събира всички снимки на един продукт от страницата му в магазина.

Старата тръба взимаше само ``og:image`` — първата снимка, която магазинът
показва. Тя почти винаги е на три четвърти, защото така продуктът изглежда
най-добре в списъка. Тъкмо тази снимка обаче е най-лошата за
възстановяване: моделът излиза с лице под ъгъл.

Затова тук се взима цялата галерия. Изборът кой кадър да се възстановява
става после, по мерките в `core/photo_shape.py`.
"""
from __future__ import annotations

import hashlib
import html as html_module
import io
import json
import pathlib
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")

CACHE = pathlib.Path(__file__).resolve().parent.parent / ".cache" / "photos"

MIN_SIDE = 400          # под това е икона, бутон или лого
MAX_PHOTOS = 12         # галериите понякога повтарят едно и също в 6 размера

SRC_ATTRS = ("src", "data-src", "data-lazy", "data-original", "data-large_image",
             "data-zoom-image", "data-image")
IMG_TAG = re.compile(r"<img\b[^>]*>", re.I)
ATTR = re.compile(r"""(\w[\w:-]*)\s*=\s*["']([^"']*)["']""")
OG_IMAGE = re.compile(r"<meta[^>]+property=[\"']og:image[\"'][^>]*>", re.I)
CONTENT = re.compile(r"content=[\"']([^\"']+)[\"']", re.I)
JSON_IMAGE = re.compile(r'"image"\s*:\s*(\[[^\]]*\]|"[^"]+")')
SKIP = re.compile(r"(logo|icon|sprite|placeholder|banner|payment|flag|avatar|"
                  r"favicon|loader|spinner)", re.I)


@dataclass(frozen=True)
class Photo:
    """Един свален кадър."""

    url: str
    data: bytes
    width: int
    height: int

    @property
    def side(self) -> int:
        return min(self.width, self.height)


def safe_url(url: str) -> str:
    """Кодира интервалите — има магазини със снимки „Sima CAMERA 1.jpg"."""
    parts = urllib.parse.urlsplit(url.strip())
    return urllib.parse.urlunsplit((
        parts.scheme, parts.netloc,
        urllib.parse.quote(parts.path, safe="/%"),
        urllib.parse.quote(parts.query, safe="=&%?"),
        parts.fragment,
    ))


def candidates(html: str, page_url: str) -> list[str]:
    """Всички адреси на снимки от кода на страницата, в разумен ред.

    Първи е ``og:image`` — той със сигурност е на продукта. После идват
    кадрите от галерията, защото там обикновено са другите ъгли.
    """
    found: list[str] = []

    def add(raw: str) -> None:
        if not raw or raw.startswith("data:") or SKIP.search(raw):
            return
        absolute = urllib.parse.urljoin(page_url, "".join(raw.split()))
        if absolute.startswith(("http://", "https://")) and absolute not in found:
            found.append(absolute)

    for tag in OG_IMAGE.findall(html):
        match = CONTENT.search(tag)
        if match:
            add(match.group(1))

    for chunk in JSON_IMAGE.findall(html):
        for raw in re.findall(r'"(https?://[^"]+)"', chunk):
            add(raw)

    for tag in IMG_TAG.findall(html):
        attrs = dict(ATTR.findall(tag))
        if "srcset" in attrs:
            # най-големият вариант е последен в списъка и е най-полезният
            # за възстановяване — затова влиза преди обикновения src
            parts = [piece.strip().split(" ")[0]
                     for piece in attrs["srcset"].split(",")]
            if parts:
                add(parts[-1])
        for name in SRC_ATTRS:
            if name in attrs:
                add(attrs[name])
    return found


def fetch(url: str, timeout: int = 20, limit: int = 8_000_000) -> bytes | None:
    try:
        from core.netguard import open_public        # само адреси в интернет — и при пренасочване

        request = urllib.request.Request(safe_url(url), headers={"User-Agent": UA})
        with open_public(request, timeout) as response:
            return response.read(limit)
    except (urllib.error.URLError, OSError, ValueError):
        return None


def page_html(url: str, timeout: int = 15) -> str:
    raw = fetch(url, timeout=timeout, limit=900_000)
    return raw.decode("utf-8", "ignore") if raw else ""


def download(urls: list[str], want: int = MAX_PHOTOS) -> list[Photo]:
    """Сваля кадрите и отсява малките; спира, щом събере достатъчно."""
    from PIL import Image

    photos: list[Photo] = []
    seen: set[tuple[int, int, int]] = set()
    for url in urls:
        if len(photos) >= want:
            break
        data = fetch(url)
        if not data:
            continue
        try:
            with Image.open(io.BytesIO(data)) as opened:
                opened.load()
                width, height = opened.size
        except Exception:
            continue
        if min(width, height) < MIN_SIDE:
            continue
        signature = (len(data), width, height)     # същият кадър в друг адрес
        if signature in seen:
            continue
        seen.add(signature)
        photos.append(Photo(url, data, width, height))
    return photos


TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
OG_TITLE = re.compile(r"<meta[^>]+property=[\"']og:title[\"'][^>]*>", re.I)


def page_title(html: str) -> str:
    """Заглавието, което страницата обявява за себе си.

    Разкодира се, защото mömax изписва кирилицата като „&#x0422;&#x0420;"
    и без това добри продукти отпадаха.
    """
    for tag in OG_TITLE.findall(html):
        match = CONTENT.search(tag)
        if match:
            return html_module.unescape(match.group(1)).strip()
    match = TITLE.search(html)
    if not match:
        return ""
    return re.sub(r"\s+", " ", html_module.unescape(match.group(1))).strip()


def distinctive(name: str) -> list[str]:
    """Отличителните думи от името: модел, марка, код.

    Българските магазини пишат „Ваза TOMMY Ø26xВ44 см" — думата „ваза" я
    има на всяка страница от раздела, а „TOMMY" е само на тази. Затова се
    гледат латинските късове, а щом ги няма — по-дългите кирилски думи.

    Късът трябва да има поне три букви: „60x90" е размер, не марка, а
    заради него добра картина отпадаше.
    """
    latin = [word for word in re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]{2,}", name)
             if sum(character.isalpha() for character in word) >= 3]
    if latin:
        return latin
    return [word for word in re.findall(r"[А-Яа-яЁё]{5,}", name)]


def matches(title: str, name: str) -> bool:
    """Заглавието носи ли отличителна дума от името на продукта."""
    words = distinctive(name)
    if not words:
        return True
    lowered = title.lower()
    return any(word.lower() in lowered for word in words)


def page_is_for(html: str, name: str) -> bool:
    """Тази страница ли е на този продукт.

    Страницата-списък носи същите белези като продуктовата — и цена, и
    schema.org — но заглавието ѝ е на категорията: „Вази", не „Ваза
    TOMMY". Точно оттам на реда за ваза попадна рамкирана картина.
    """
    return matches(page_title(html), name)


def cache_dir(page_url: str) -> pathlib.Path:
    return CACHE / hashlib.sha256(page_url.encode("utf-8")).hexdigest()[:20]


def cached(page_url: str) -> tuple[list[Photo], str] | None:
    """Свалените кадри от предишно пускане.

    Магазините спират да отговарят, ако ги питаш по няколко пъти в час:
    eMAG върна празна страница на третото пускане. Кешът пази и тях, и
    времето, и прави резултата повторим.
    """
    folder = cache_dir(page_url)
    index = folder / "index.json"
    if not index.exists():
        return None
    try:
        rows = json.loads(index.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if isinstance(rows, dict):          # нов запис: с присъда за страницата
        meta, rows = rows, rows.get("photos", [])
    else:
        meta = {}
    photos = []
    for row in rows:
        data = folder / row["file"]
        if data.exists():
            photos.append(Photo(row["url"], data.read_bytes(), row["width"], row["height"]))
    if not photos:
        return None
    return photos, meta.get("title", "")


def remember(page_url: str, photos: list[Photo], title: str = "") -> None:
    """Пази кадрите и заглавието на страницата.

    Заглавието влиза в кеша, за да може проверката „този продукт ли е"
    да се прави и при следващо пускане — иначе кешът заобикаля
    проверките, които плащаме с толкова труд.
    """
    folder = cache_dir(page_url)
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for index, photo in enumerate(photos):
        name = f"{index:02d}.img"
        (folder / name).write_bytes(photo.data)
        rows.append({"url": photo.url, "file": name,
                     "width": photo.width, "height": photo.height})
    (folder / "index.json").write_text(
        json.dumps({"title": title, "photos": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")


def photos_of(page_url: str, want: int = MAX_PHOTOS,
              only_product_page: bool = True, name: str = "",
              use_cache: bool = True) -> tuple[list[Photo], str]:
    """Кадрите от страницата, ако тя е на **един** продукт.

    На страница-списък галерията е смесена и дори обявеният ``og:image``
    е чужд: редът за ваза TOMMY взе оттам рамкирана картина „LE BLEU",
    защото адресът водеше към списъка с вази, не към самата ваза.
    """
    from tools.find_products import is_product_page

    if use_cache:
        stored = cached(page_url)
        if stored is not None:
            photos, title = stored
            if name and title and not matches(title, name):
                return [], f"страницата е на друго: „{title[:40]}“"
            return photos[:want], "от кеша"

    html = page_html(page_url)
    if not html:
        return [], "страницата не се отвори"
    if only_product_page and not is_product_page(html):
        return [], "адресът не е на продукт"
    if name and not page_is_for(html, name):
        return [], f"страницата е на друго: „{page_title(html)[:40]}“"

    photos = download(candidates(html, page_url), want)
    if not photos:
        return [], "няма достатъчно големи кадри"
    remember(page_url, photos, page_title(html))
    return photos, "свалени"


def main(argv: list[str] | None = None) -> int:
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Сваля всички снимки на продукт")
    parser.add_argument("url")
    parser.add_argument("-o", "--out", type=Path, default=None,
                        help="папка, в която да се запишат кадрите")
    args = parser.parse_args(argv)

    photos = photos_of(args.url)
    if not photos:
        print("Няма намерени снимки.")
        return 1

    import numpy as np
    from PIL import Image

    from core.photo_shape import measure

    print(f"{len(photos)} кадъра:\n")
    for index, photo in enumerate(photos, start=1):
        with Image.open(io.BytesIO(photo.data)) as opened:
            array = np.asarray(opened.convert("RGB"))
        metrics = measure(array)
        print(f"  {index:2d}. {photo.width}×{photo.height}  "
              f"покритие {metrics.coverage:5.2f}  симетрия {metrics.symmetry:5.3f}  "
              f"фронталност {metrics.frontality:5.3f}")
        print(f"      {photo.url[:96]}")
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / f"{index:02d}.jpg").write_bytes(photo.data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
