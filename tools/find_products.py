"""Намира истински продукти за редовете от каталога, които още нямат такъв.

Работи на три стъпки и третата е най-важната:

1. **Търсене.** Gemini търси в интернет (Google Search grounding) продукт
   от нужната категория и с подходящ размер, в български магазин.
2. **Разрешаване на адреса.** Моделът връща пренасочвания през Google;
   те се проследяват до истинската продуктова страница.
3. **Проверка.** Страницата се изтегля и в текста ѝ се търси цената,
   която моделът е казал. Ако я няма — редът се отхвърля.

Третата стъпка е причината изобщо да се доверим на този инструмент.
Езиков модел може да сгреши цена, но не може да накара чуждата страница
да я съдържа. Записва се само проверено.

    python -m tools.find_products --only sofa chair --limit 2
    python -m tools.find_products --dry-run
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent.parent
CATALOGUE = ROOT / "data" / "catalogue.json"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0 Safari/537.36")
MODEL = "gemini-3.5-flash"


@dataclass
class Candidate:
    name: str
    shop: str
    price: float
    currency: str
    url: str


# Магазинът се определя от домейна на потвърдената страница, а не от това,
# което моделът е казал. Иначе излиза ред от рода на "ИКЕА · jysk.bg":
# цената случайно се е намерила на чужда страница.
DOMAIN_NAMES = {
    "jysk.bg": "JYSK",
    "videnov.bg": "Мебели Виденов",
    "ru.videnov.bg": "Мебели Виденов",
    "emag.bg": "eMAG",
    "praktiker.bg": "Praktiker",
    "home-max.bg": "Home Max",
    "technopolis.bg": "Технополис",
    "bauhaus.bg": "Bauhaus",
    "ikea.bg": "ИКЕА",
    "mebelmag.bg": "Мебелмаг",
    "aiko.bg": "Aiko",
    "aiko-bg.com": "Aiko",
    "moemax.bg": "mömax",
    "jumbo.bg": "Jumbo",
    "pepco.bg": "Pepco",
    "kika.bg": "kika",
}


def shop_of(url: str) -> str:
    host = domain(url)
    return DOMAIN_NAMES.get(host, host)


PROMPT = """ЗАДЪЛЖИТЕЛНО първо потърси в интернет. Не отговаряй по памет —
цените се менят и адресите остаряват. Направи няколко търсения, отвори
резултатите и чак тогава отговори.

Търсиш истински продукт, който се продава ОНЛАЙН в български магазин сега.

Търси: {query}
Приблизителни размери на предмета: {width} x {depth} x {height} см.

Изисквания:
- магазинът да е български и да има онлайн страница на продукта;
- цената да е тази, която пише на страницата днес;
- предпочитай магазини като JYSK, Мебели Виденов, Praktiker, Home Max,
  Технополис, eMAG, Bauhaus, ИКЕА България.

Опиши накратко какво си намерил, после изброй {limit} предложения — всяко
на отделен ред, точно в този вид:

ИМЕ | МАГАЗИН | ЦЕНА | ВАЛУТА

Например:
Диван FALSLEV триместен сив | JYSK | 250.00 | BGN

ВАЛУТА е BGN или EUR. ЦЕНА е само число с точка. Ако не си намерил нищо
подходящо, върни думата НЯМА."""


def gemini_search(query: str, size_mm, limit: int):
    """Пита модела и връща (редове с предложения, адреси от източниците)."""
    from google import genai
    from google.genai import types

    from providers.google import api_key

    client = genai.Client(api_key=api_key())
    prompt = PROMPT.format(
        query=query,
        width=round(size_mm[0] / 10), depth=round(size_mm[1] / 10),
        height=round(size_mm[2] / 10), limit=limit,
    )
    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.0,
        ),
    )
    text = response.text or ""
    candidates = getattr(response, "candidates", None) or []
    metadata = getattr(candidates[0], "grounding_metadata", None) if candidates else None
    sources = []
    queries = getattr(metadata, "web_search_queries", None) or []
    for chunk in (getattr(metadata, "grounding_chunks", None) or []):
        web = getattr(chunk, "web", None)
        if web and getattr(web, "uri", None):
            sources.append(web.uri)
    return text, sources, list(queries)


def parse_rows(text: str) -> list[tuple[str, str, float, str]]:
    rows = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.strip().strip("*-• ").split("|")]
        if len(parts) != 4:
            continue
        name, shop, price, currency = parts
        try:
            value = float(re.sub(r"[^\d.]", "", price.replace(",", ".")))
        except ValueError:
            continue
        currency = currency.upper()
        if value > 0 and currency in ("BGN", "EUR"):
            rows.append((name, shop, value, currency))
    return rows


def fetch_pages(sources: list[str], workers: int = 6) -> list[tuple[str, str]]:
    """Отваря страниците веднъж и едновременно.

    Първият вариант теглеше едни и същи адреси наново за всяко
    предложение — до двайсет и четири заявки на предмет и над две минути
    чакане. Сега всяка страница се взима веднъж, паралелно, и после
    всички цени се проверяват срещу вече изтегления текст.
    """
    from concurrent.futures import ThreadPoolExecutor

    def grab(source: str) -> tuple[str, str] | None:
        final = resolve(source)
        if not final:
            return None
        return (final, page_text(final))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(grab, sources))

    pages, seen = [], set()
    for item in results:
        if item and item[0] not in seen and item[1]:
            seen.add(item[0])
            pages.append(item)
    return pages


def resolve(url: str, timeout: int = 12) -> str | None:
    """Проследява пренасочването на Google до истинската страница."""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.geturl()
    except (urllib.error.URLError, OSError):
        return None


def page_text(url: str, timeout: int = 12) -> str:
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": UA, "Accept-Language": "bg,en"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(400_000)
    except (urllib.error.URLError, OSError):
        return ""
    return raw.decode("utf-8", "ignore")


# Общи думи, които ги има на всяка страница от съответната категория —
# не доказват нищо за конкретния продукт.
STOP_WORDS = {
    "диван", "канапе", "фотьойл", "кресло", "табуретка", "пуф", "маса", "масичка",
    "стол", "лампа", "лампион", "полилей", "шкаф", "шкафче", "скрин", "етажерка",
    "гардероб", "легло", "килим", "ваза", "саксия", "картина", "огледало",
    "пералня", "хладилник", "фризер", "печка", "мивка", "умивалник", "душ",
    "кабина", "чиния", "тоалетна", "моноблок", "телевизор", "бюро", "рафт",
    "цвят", "бяла", "бяло", "бял", "черна", "черно", "черен", "сиво", "сива",
    "сив", "дъб", "дърво", "метал", "стомана", "плат", "текстил", "кожа",
    "см", "мм", "цена", "лева", "евро", "брой", "нов", "нова", "ново",
}


def _tokens(name: str) -> tuple[list[str], list[str]]:
    """Разделя името на отличителни и на общи думи.

    Отличителни са имената на модели и числата — STRANDMON, KRISTOF,
    LINGON, 55C6KS. Точно те доказват, че страницата е за този продукт.
    """
    raw = [t for t in re.split(r"[^\w\d]+", name) if t]
    distinctive, ordinary = [], []
    for token in raw:
        lowered = token.lower()
        if len(token) < 3 or lowered in STOP_WORDS:
            continue
        looks_like_model = (token.isupper() and len(token) >= 4) or any(c.isdigit() for c in token)
        (distinctive if looks_like_model else ordinary).append(lowered)
    return distinctive, ordinary


def name_on_page(name: str, html: str) -> bool:
    """Има ли на страницата отличителна дума от името на продукта.

    Само цената не стига: числото може да съвпадне случайно. Точно така
    предложение „ÖKENSAND · ИКЕА" се потвърди срещу страница на JYSK.
    Затова се иска и нещо характерно — марка, модел или число. Общите
    думи („лампион", „кресло") не се броят: те стоят на всяка страница
    от категорията.
    """
    text = re.sub(r"<[^>]+>", " ", html).lower()
    distinctive, ordinary = _tokens(name)
    if distinctive:
        return any(token in text for token in distinctive)
    return sum(token in text for token in ordinary) >= 2


NUMBER = re.compile(r"(?<![\d])(\d{1,3}(?:[  \u00a0,.]\d{3})*|\d+)(?:[.,](\d{1,2}))?(?![\d])")


def page_prices(html: str) -> set[float]:
    """Всички числа на страницата, приведени към едно изписване.

    Първият вариант търсеше цената като подниз и „250" се намираше вътре
    в „1 250,00" — потвърждаваше грешна цена. Затова числата се изваждат
    цели и се сравняват като числа.
    """
    text = re.sub(r"<[^>]+>", " ", html)
    found = set()
    for whole, cents in NUMBER.findall(text):
        digits = re.sub(r"[^\d]", "", whole)
        if not digits:
            continue
        try:
            value = float(digits) + (int(cents) / 100 if cents else 0.0)
        except ValueError:
            continue
        found.add(round(value, 2))
    return found


def price_on_page(price: float, html: str) -> bool:
    if not html:
        return False
    prices = page_prices(html)
    return any(abs(price - found) < 0.005 for found in prices)


def domain(url: str) -> str:
    return re.sub(r"^www\.", "", urllib.parse.urlsplit(url).netloc) if url else ""


def find_for(item: dict, query: str, limit: int, verbose: bool) -> Candidate | None:
    size = item.get("size_mm") or item.get("natural_mm") or [600, 600, 800]
    try:
        text, sources, queries = gemini_search(query, size, limit)
    except Exception as error:
        print(f"      търсенето не мина: {str(error)[:90]}", file=sys.stderr)
        return None

    rows = parse_rows(text)
    if verbose:
        print(f"      търсения: {queries or 'НЯМА — моделът е отговорил по памет'}", flush=True)
        print(f"      {len(rows)} предложения, {len(sources)} източника", flush=True)
    if not rows:
        return None

    pages = fetch_pages(sources[:5])
    if verbose:
        print(f"      отворени страници: {[domain(u) for u, _ in pages]}", flush=True)

    for name, _claimed_shop, price, currency in rows:
        for url, html in pages:
            if price_on_page(price, html) and name_on_page(name, html):
                return Candidate(name, shop_of(url), price, currency, url)
    if verbose:
        print("      нищо не се потвърди: цената и името трябва да са на една страница",
              flush=True)
    return None


def main(argv: list[str] | None = None) -> int:
    from core.shops import load as load_shops
    from providers.base import load_dotenv

    load_dotenv()   # ключът за Gemini живее в .env

    parser = argparse.ArgumentParser(description="Намира продукти за каталога")
    parser.add_argument("--only", nargs="*", default=None, help="само тези категории")
    parser.add_argument("--limit", type=int, default=3, help="предложения на предмет")
    parser.add_argument("--max-items", type=int, default=8, help="най-много предмета наведнъж")
    parser.add_argument("--refresh", action="store_true",
                        help="търси наново и за автоматично намерените")
    parser.add_argument("--dry-run", action="store_true", help="показва, без да записва")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    shops = load_shops()
    data = json.loads(CATALOGUE.read_text(encoding="utf-8"))

    todo, seen = [], set()
    for item in data["items"]:
        product = item.get("product")
        if product and not (args.refresh and product.get("match") == "similar"):
            continue
        category = item["category"]
        if args.only and category not in args.only:
            continue
        if category in seen:          # един продукт на категория стига
            continue
        if category not in shops.terms:
            continue
        seen.add(category)
        todo.append(item)

    todo = todo[:args.max_items]
    if not todo:
        print("Няма за какво да се търси.")
        return 0

    print(f"Търся продукти за {len(todo)} предмета…\n")
    found = 0
    for index, item in enumerate(todo, 1):
        query = shops.terms[item["category"]].q
        print(f"  [{index}/{len(todo)}] {item['name']}  („{query}“)", flush=True)
        candidate = find_for(item, query, args.limit, args.verbose)
        if candidate is None:
            print("      нищо проверено\n", flush=True)
            continue

        symbol = "лв." if candidate.currency == "BGN" else "€"
        print(f"      ✓ {candidate.name[:52]}")
        print(f"        {candidate.price} {symbol} · {candidate.shop} · {domain(candidate.url)}\n",
              flush=True)
        found += 1

        if not args.dry_run:
            item["name"] = candidate.name[:70]
            item["product"] = {
                "shop": candidate.shop,
                "url": candidate.url,
                "price": candidate.price,
                "currency": candidate.currency,
                "checked_on": date.today().isoformat(),
                # намерен автоматично: цената е проверена, но размерите в
                # реда си остават на 3D модела
                "match": "similar",
            }
            item.pop("note", None)

    if found and not args.dry_run:
        CATALOGUE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        print(f"Записани {found} продукта в {CATALOGUE}")
    elif found:
        print(f"{found} намерени (пробно пускане, нищо не е записано)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
