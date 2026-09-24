"""Намира страници на продукти през търсачките на самите магазини.

Досега продуктите се търсеха с Gemini и Google Search. Това работи, но
зависи от платена заявка, а кредитът свърши. Магазините обаче имат
собствено търсене и адресите му вече са проверени в `data/shops.json`.
Оттам нататък всичко е четене на страници:

1. отваря се търсенето на магазина с българската дума за вида;
2. от резултата се вадят връзките, които приличат на страница на продукт;
3. всяка се отваря и се проверява, че **е** страница на продукт, че носи
   цена и че заглавието ѝ е на конкретна вещ, а не на раздел.

Нищо не се измисля: името, цената и адресът излизат от самата страница.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from dataclasses import dataclass, asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.dims import dims_from_name                     # noqa: E402
from core.shops import load as load_shops                # noqa: E402
from tools.find_products import is_product_page               # noqa: E402
from tools.product_photos import page_html, page_title   # noqa: E402

HREF = re.compile(r'href=["\']([^"\']+)["\']', re.I)
DECLARED_PRODUCT = re.compile(r'"@type"\s*:\s*"Product"', re.I)

# Цената се взима оттам, откъдето магазинът сам я обявява за Google, а не
# от кой да е ред на страницата: иначе излиза 1.00 лв. от вноска или от
# броя мнения. Реда: JSON-LD, микроданни, og.
PRICE_PATTERNS = (
    re.compile(r'"price"\s*:\s*"?([0-9]+(?:[.,][0-9]{1,2})?)"?', re.I),
    re.compile(r'itemprop=["\']price["\'][^>]*content=["\']([0-9]+(?:[.,][0-9]{1,2})?)', re.I),
    re.compile(r'content=["\']([0-9]+(?:[.,][0-9]{1,2})?)["\'][^>]*itemprop=["\']price["\']', re.I),
    re.compile(r'property=["\']product:price:amount["\'][^>]*content=["\']([0-9]+(?:[.,][0-9]{1,2})?)', re.I),
)
CURRENCY_PATTERN = re.compile(
    r'"priceCurrency"\s*:\s*"([A-Z]{3})"|itemprop=["\']priceCurrency["\'][^>]*content=["\']([A-Z]{3})',
    re.I)
MAX_DECLARED = 2        # страница на продукт обявява един; разделът — четиридесет

# Връзки, които водят към кошница, вход, филтри — не към продукт
NOT_PRODUCT = re.compile(
    r"(/cart|/basket|/login|/account|/wishlist|/compare|/blog|/help|/contact|"
    r"[?&](sort|page|filter|q=|s=)|javascript:|mailto:|\.(?:jpg|png|css|js)$)", re.I)

# Белези, че връзката е на продукт: повечето магазини ги слагат в пътя
LOOKS_PRODUCT = re.compile(r"(/product|/pd/|/p/|/produkt|/artikul|-p-\d|/\d{5,})", re.I)


@dataclass
class Found:
    """Един намерен продукт."""

    shop: str
    url: str
    title: str
    price: float | None
    currency: str
    dims_mm: list[float] | None


def links(html: str, base: str) -> list[str]:
    """Връзките от резултата, които приличат на страница на продукт."""
    seen: list[str] = []
    for raw in HREF.findall(html):
        if NOT_PRODUCT.search(raw):
            continue
        absolute = urllib.parse.urljoin(base, raw.strip())
        if not absolute.startswith("http"):
            continue
        if not LOOKS_PRODUCT.search(urllib.parse.urlsplit(absolute).path):
            continue
        absolute = absolute.split("#")[0]
        if absolute not in seen:
            seen.append(absolute)
    return seen


def declared_price(html: str) -> tuple[float | None, str]:
    """Цената и валутата, както магазинът ги обявява в кода на страницата."""
    for pattern in PRICE_PATTERNS:
        found = pattern.search(html)
        if found:
            value = float(found.group(1).replace(",", "."))
            if value >= 1.0:
                match = CURRENCY_PATTERN.search(html)
                currency = ""
                if match:
                    currency = (match.group(1) or match.group(2) or "").upper()
                return value, currency or ("BGN" if "лв" in html.lower() else "EUR")
    return None, ""


def single_product(html: str, limit: int = MAX_DECLARED) -> bool:
    """Един продукт ли обявява страницата, или цял раздел.

    Мерено: страницата на креслото обявява един ``"@type":"Product"``, а
    „Дивани под 450 €" при Виденов — четиридесет. Заглавието и цената не
    стигат, защото разделът има и двете.

    ``limit`` е строг при търсене, където адресът е непознат и грешката
    струва зле избран продукт. При проверка на вече известен адрес се
    разхлабва: JYSK обявява шест продукта на страницата на дивана, защото
    показва и свързаните с него.
    """
    return len(DECLARED_PRODUCT.findall(html)) <= limit


def relates(title: str, term: str) -> bool:
    """Намереното от търсения вид ли е.

    Търсенето на някои магазини не се съобразява с думата: Praktiker
    връщаше един и същ винтоверт за „легло", „килим" и „тоалетна чиния".
    Затова заглавието трябва да носи думите от самото търсене. Сравнява се
    по начало на думата, за да минават и членуваните форми.

    При търсене от две и повече думи се искат **поне две** съвпадения.
    Една не стига: на „холна маса" се върна „ХОЛНА ГАРНИТУРА НОЕЛ", защото
    „холна" съвпада. Прилагателното е общо, съществителното казва вещта.
    """
    lowered = title.lower()
    words = [word for word in re.findall(r"[А-Яа-яA-Za-z]{4,}", term.lower())]
    if not words:
        return True
    hits = sum(1 for word in words if word[:5] in lowered)
    return hits >= (2 if len(words) >= 2 else 1)


def looks_specific(title: str) -> bool:
    """Заглавието на конкретна вещ ли е, или на цял раздел.

    Разделите се казват „Дивани", „Големи килими", „Вази" — кратко и в
    множествено число. Страницата на продукт носи марка, модел или
    размери.
    """
    if len(title) < 12:
        return False
    return bool(re.search(r"[A-Za-z0-9]{3,}", title) or dims_from_name(title))


def inspect(url: str, shop: str, term: str = "") -> Found | None:
    """Отваря страницата и проверява, че е на продукт с цена, от този вид."""
    html = page_html(url)
    if not html or not is_product_page(html) or not single_product(html):
        return None
    title = page_title(html)
    if not looks_specific(title):
        return None
    if term and not relates(title, term):
        return None
    price, currency = declared_price(html)
    if price is None:
        return None
    return Found(shop=shop, url=url, title=title, price=price,
                 currency=currency, dims_mm=list(dims_from_name(title) or []) or None)


def search(term: str, shop, want: int = 3, look_at: int = 12) -> list[Found]:
    """Търси в един магазин и връща проверените попадения."""
    html = page_html(shop.url_for(term))
    if not html:
        return []
    found: list[Found] = []
    for url in links(html, shop.url_for(term))[:look_at]:
        row = inspect(url, shop.id, term)
        if row is not None:
            found.append(row)
            if len(found) >= want:
                break
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Намира продукти през търсенето на магазините")
    parser.add_argument("term", help="българската дума, например „двойно легло“")
    parser.add_argument("--shops", nargs="*", default=None, help="кои магазини (id)")
    parser.add_argument("--want", type=int, default=3, help="колко попадения от магазин")
    parser.add_argument("--out", type=Path, default=None, help="къде да запише намереното")
    args = parser.parse_args(argv)

    shops = load_shops()
    chosen = [shop for shop in shops.shops
              if not args.shops or shop.id in args.shops]

    rows: list[Found] = []
    for shop in chosen:
        hits = search(args.term, shop, args.want)
        print(f"  {shop.name:18s} {len(hits)} попадения")
        for row in hits:
            money = f"{row.price:.2f} {row.currency}" if row.price else "без цена"
            print(f"      {money:>14s}  {row.title[:56]}")
            print(f"      {row.url[:96]}")
        rows.extend(hits)

    if args.out and rows:
        args.out.write_text(json.dumps([asdict(row) for row in rows],
                                       ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        print(f"\nЗаписани {len(rows)} реда в {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
