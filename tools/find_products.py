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
    image: str | None = None
    exact_page: bool = False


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
    import logging

    from google import genai
    from google.genai import types

    # SDK-то предупреждава за "automatic function calling" при всяко
    # извикване с инструмент. Тук инструментът е търсачката, не наша
    # функция — съобщението е само шум и скрива същинския изход.
    logging.getLogger("google_genai.models").setLevel(logging.ERROR)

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


DIMENSION = re.compile(r"^\d+(?:[.,]\d+)?[xх×/]\d+", re.IGNORECASE)


def _tokens(name: str) -> tuple[list[str], list[str]]:
    """Разделя името на отличителни и на общи думи.

    Отличителни са имената на модели — STRANDMON, KRISTOF, LINGON, 55C6KS.
    Точно те доказват, че страницата е за този продукт.

    Размерите НЕ са отличителни, макар да съдържат цифри. „140x200" го има
    на всяка страница с килими и веднъж вече потвърди предложение
    „Килим STORRAPP" срещу страница на съвсем друг магазин.
    """
    raw = [t for t in re.split(r"[^\w\d]+", name) if t]
    distinctive, ordinary = [], []
    for token in raw:
        lowered = token.lower()
        if len(token) < 3 or lowered in STOP_WORDS:
            continue
        has_letters = any(c.isalpha() for c in token)
        has_digits = any(c.isdigit() for c in token)
        if not has_letters or DIMENSION.match(token):
            continue                      # чисти числа и размери не доказват нищо
        looks_like_model = (token.isupper() and len(token) >= 4) or (has_digits and len(token) >= 5)
        (distinctive if looks_like_model else ordinary).append(lowered)
    return distinctive, ordinary


SCRIPTS = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)


def visible_text(html: str) -> str:
    """Само видимият текст: без код, без стилове, без етикети.

    Иначе имена като „Class Multi" се „намират" в кода на всяка страница —
    „class" стои в почти всеки етикет.
    """
    without_code = SCRIPTS.sub(" ", html)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", without_code)).lower()


def name_on_page(name: str, html: str) -> bool:
    """Има ли на страницата отличителна следа от името на продукта.

    Само цената не стига: числото може да съвпадне случайно. Точно така
    предложение „ÖKENSAND · ИКЕА" се потвърди срещу страница на JYSK.
    Затова се иска и нещо характерно — марка или модел.

    Когато такова няма, обикновените думи се търсят като **словосъчетание**,
    не разпръснати. „Class" и „Multi" поотделно ги има навсякъде; „class
    multi" едно до друго — само на страницата на този килим.
    """
    text = visible_text(html)
    distinctive, ordinary = _tokens(name)
    if distinctive:
        return any(token in text for token in distinctive)
    pairs = [f"{a} {b}" for a, b in zip(ordinary, ordinary[1:])]
    return any(pair in text for pair in pairs)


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


OG_IMAGE = re.compile(
    r'<meta[^>]+(?:property|name)=["\']'
    r'(?:og:image(?::secure_url)?|twitter:image(?::src)?)["\'][^>]*>',
    re.IGNORECASE)
CONTENT = re.compile(r'content=["\']([^"\']+)["\']', re.IGNORECASE)


PRODUCT_MARKERS = (
    'property="og:type" content="product',
    "property='og:type' content='product",
    '"@type":"product"',
    '"@type": "product"',
    'itemtype="https://schema.org/product"',
    'itemtype="http://schema.org/product"',
)


def is_product_page(html: str) -> bool:
    """Страница на конкретен продукт ли е, или списък с много.

    Списъкът минава проверката за цена и име — съдържа ги, но заедно с
    още двайсет продукта, а обявената снимка е рекламен банер. Затова се
    гледа какво самата страница обявява за себе си: og:type=product или
    schema.org Product. Тези белези ги слагат магазините заради Google,
    затова са надеждни.
    """
    lowered = html.lower()
    return any(marker in lowered for marker in PRODUCT_MARKERS)


def page_image(html: str, page_url: str) -> str | None:
    """Снимката, която самият магазин обявява за продукта.

    Всеки сериозен магазин слага ``og:image`` заради споделянето в
    социалните мрежи. Това е и най-честният източник: взима се точно
    картинката, която магазинът е посочил за тази страница, а не някоя,
    изровена от кода ѝ.
    """
    for tag in OG_IMAGE.findall(html):
        found = CONTENT.search(tag)
        if not found:
            continue
        # някои магазини разливат адреса на няколко реда в кода на
        # страницата; интервалите и новите редове чупят заявката
        candidate = "".join(found.group(1).split())
        if not candidate or candidate.startswith("data:"):
            continue
        absolute = urllib.parse.urljoin(page_url, candidate)
        if absolute.startswith("https://"):
            return absolute

    # Home Max няма ``og:image`` — снимката е само в описанието по
    # schema.org. То е същият източник по същество: магазинът сам казва
    # коя картинка е на този продукт.
    от_кода = re.search(r'"image"\s*:\s*"(https://[^"]+)"', html)
    if от_кода:
        return "".join(от_кода.group(1).split()).replace("\\/", "/")
    return None


def domain(url: str) -> str:
    return re.sub(r"^www\.", "", urllib.parse.urlsplit(url).netloc) if url else ""


def save_item(item: dict) -> None:
    """Записва един ред веднага след намирането му.

    Обхождането трае десетки минути и често го прекъсват — затова всеки
    резултат ляга веднага, а не чак накрая. Пише се само този ред: другият
    инструмент може междувременно да е допълнил същия файл.
    """
    from core.catalogue import patch_item

    patch_item(item["id"], {k: item[k] for k in ("name", "product", "options")},
               remove=("note",))


def find_for(item: dict, query: str, limit: int, verbose: bool,
             keep: int = 5) -> list[Candidate]:
    size = item.get("size_mm") or item.get("natural_mm") or [600, 600, 800]
    try:
        text, sources, queries = gemini_search(query, size, limit)
    except Exception as error:
        print(f"      търсенето не мина: {str(error)[:90]}", file=sys.stderr)
        return []

    rows = parse_rows(text)
    if verbose:
        print(f"      търсения: {queries or 'НЯМА — моделът е отговорил по памет'}", flush=True)
        print(f"      {len(rows)} предложения, {len(sources)} източника", flush=True)
    if not rows:
        return []

    pages = fetch_pages(sources[:10])   # повече страници = повече потвърдени варианти
    if verbose:
        print(f"      отворени страници: {[domain(u) for u, _ in pages]}", flush=True)

    # Страниците на конкретни продукти вървят първи: списъкът също съдържа
    # цената и името, но води до двайсет мебели и рекламна снимка.
    ranked = sorted(pages, key=lambda page: not is_product_page(page[1]))
    if verbose:
        kinds = [("продукт" if is_product_page(h) else "списък") for _, h in ranked]
        print(f"      страници: {list(zip([domain(u) for u, _ in ranked], kinds))}", flush=True)

    found: list[Candidate] = []
    used: set[str] = set()
    for name, _claimed_shop, price, currency in rows:
        for url, html in ranked:
            if url in used:
                continue
            if price_on_page(price, html) and name_on_page(name, html):
                used.add(url)
                found.append(Candidate(name, shop_of(url), price, currency, url,
                                       page_image(html, url), is_product_page(html)))
                break
        if len(found) >= keep:
            break

    found.sort(key=lambda c: not c.exact_page)

    if verbose and not found:
        print("      нищо не се потвърди: цената и името трябва да са на една страница",
              flush=True)
    return found


def main(argv: list[str] | None = None) -> int:
    from core.shops import load as load_shops
    from providers.base import load_dotenv

    load_dotenv()   # ключът за Gemini живее в .env

    parser = argparse.ArgumentParser(description="Намира продукти за каталога")
    parser.add_argument("--only", nargs="*", default=None, help="само тези категории")
    parser.add_argument("--limit", type=int, default=6, help="колко да поиска от модела")
    parser.add_argument("--keep", type=int, default=5, help="колко потвърдени да запази")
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
        candidates = find_for(item, query, args.limit, args.verbose, args.keep)
        if not candidates:
            print("      нищо проверено\n", flush=True)
            continue

        today = date.today().isoformat()
        for position, candidate in enumerate(candidates):
            symbol = "лв." if candidate.currency == "BGN" else "€"
            mark = "✓" if position == 0 else " "
            picture = "📷" if candidate.image else "  "
            if not candidate.exact_page:
                picture = "📄"          # страница със списък, не с продукт
            print(f"      {mark} {picture} {candidate.name[:46]:<46} "
                  f"{candidate.price:>8} {symbol}  {candidate.shop}", flush=True)
        print(flush=True)
        found += 1

        if not args.dry_run:
            def as_dict(c):
                return {"name": c.name[:80], "shop": c.shop, "url": c.url,
                        "price": c.price, "currency": c.currency,
                        "image": c.image, "checked_on": today,
                        "product_page": c.exact_page}

            first = candidates[0]
            item["name"] = first.name[:70]
            # Първият става "текущият" продукт, но всички остават видими в
            # приложението — 3D моделът е само подобен и човекът сам преценява
            # кое от намереното наистина прилича.
            item["product"] = {
                "shop": first.shop, "url": first.url, "price": first.price,
                "currency": first.currency, "checked_on": today,
                "image": first.image, "match": "similar",
            }
            item["options"] = [as_dict(c) for c in candidates]
            item.pop("note", None)
            save_item(item)   # веднага, и само този ред

    if found and not args.dry_run:
        print(f"Записани {found} продукта в {CATALOGUE}")
    elif found:
        print(f"{found} намерени (пробно пускане, нищо не е записано)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
