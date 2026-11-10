"""Закача истински продукт на редовете от каталога, които нямат такъв.

Целта е проста: **всеки предмет в апартамента да го има в някой магазин**,
с проверена цена и връзка. Иначе сметката показва празни редове, а на
въпроса „откъде да го купя" няма отговор.

Продуктът се търси през търсачката на самия магазин, с българската дума
за този вид от `data/shops.json`, и се проверява като всеки друг: да е
страница на един продукт, заглавието да е на конкретна вещ от търсения
вид и цената да е обявена от магазина. Нищо не се измисля — ред без
намерен продукт си остава без продукт.

``--replace-from`` подменя продукт, чийто магазин не дава да се чете.
eMAG отговаря с 511 на автоматично четене и оттам не идват нито снимки,
нито размери — тоест такъв ред не може да получи нито модел от снимка,
нито проверени размери. Продуктът си е истински, но е сляпа улица.
Затова се търси същата вещ в магазин, който се чете.

Магазините се обикалят **най-слабо застъпеният пръв**, а не по реда във
файла. Дотук вървеше по ред и eMAG вземаше всичко: той покрива седем вида
стока и винаги връща нещо, затова стигна до три четвърти от каталога. Един
магазин, от който зависи всичко, е и едно място, където всичко може да
падне — eMAG отговаря с 511 на автоматично четене. ``--max-per-shop``
слага и таван.
"""
from __future__ import annotations

import argparse
import sys
import urllib.parse
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.catalogue import load, patch_item        # noqa: E402
from core.dims import dims_from_name               # noqa: E402
from core.shops import load as load_shops          # noqa: E402
from tools.find_pages import search                # noqa: E402

SHOP_NAMES = {"emag": "eMAG", "jysk": "JYSK", "videnov": "Мебели Виденов",
              "praktiker": "Praktiker", "moemax": "mömax", "technopolis": "Технополис",
              "aiko": "Айко", "onlinemebeli": "Онлайн Мебели", "homemax": "Home Max",
              "bauhaus": "Bauhaus", "mebelisto": "mebelisto.bg"}


def host(url: str) -> str:
    """Адресът на магазина, без „www". Брои се по него, а не по име.

    Имената в каталога са се разминали с времето — „Aiko" и „Айко",
    „onlinemebeli.bg" и „Онлайн Мебели". Адресът не се разминава.
    """
    return urllib.parse.urlsplit(url).netloc.removeprefix("www.").lower()


def taken_from(catalogue) -> Counter:
    """От кой магазин колко реда вече идват."""
    return Counter(host(item.product.url) for item in catalogue.items
                   if item.product is not None)


def shop_order(shops, term, taken: Counter, cap: int,
               avoid: set[str] | None = None) -> list:
    """Магазините за този вид, най-слабо застъпеният пръв.

    Подредбата е устойчива: при равен брой печели редът във файла.

    ``avoid`` маха магазини, от които нарочно излизаме. Без него подмяната
    връщаше продукти в същия магазин: нулирането на брояча му го правеше
    „най-слабо застъпен" и той отиваше пръв в редицата.
    """
    matching = [shop for shop in shops.shops if term.group in shop.covers]
    if avoid:
        matching = [shop for shop in matching if host(shop.search) not in avoid]
    if cap:
        matching = [shop for shop in matching if taken[host(shop.search)] < cap]
    return sorted(matching, key=lambda shop: taken[host(shop.search)])


def product_from(found) -> dict:
    """Ред „продукт" по намереното — само проверени данни."""
    title = found.title.split("|")[0].strip()
    return {
        "shop": SHOP_NAMES.get(found.shop, found.shop),
        "url": found.url,
        "price": found.price,
        "currency": found.currency,
        "checked_on": date.today().isoformat(),
        "match": "similar",       # намерен по вида, не избран нарочно
        "name": title[:90],
    }


def fill(item, shops, want_from: int, write: bool,
         taken: Counter | None = None, cap: int = 0,
         used: set[str] | None = None, avoid: set[str] | None = None) -> bool:
    """Търси продукт за един ред. Връща дали е намерен.

    ``used`` пази вече раздадените адреси. Без него трите стила на един
    вид получаваха **един и същ** продукт — търсенето връща едно и също
    първо попадение, а каталог с три еднакви реда е по-лош от каталог с
    един празен.
    """
    term = shops.terms.get(item.category)
    if term is None:
        print(f"  {item.id:30s} няма дума за търсене за вида „{item.category}“")
        return False

    if taken is None:
        taken = Counter()
    if used is None:
        used = set()
    for shop in shop_order(shops, term, taken, cap, avoid):
        hits = [hit for hit in search(term.q, shop, want=want_from)
                if hit.url not in used]
        if not hits:
            continue
        found = hits[0]
        used.add(found.url)
        money = f"{found.price:.2f} {found.currency}"
        print(f"  {item.id:30s} {money:>13s}  {shop.name:14s} {found.title[:34]}")
        taken[host(found.url)] += 1
        if write:
            # Името на реда също се сменя. Иначе то описва стария продукт, а
            # свалянето на снимки сверява страницата именно с него и я
            # отхвърля като чужда: пет реда отпаднаха с „страницата е на
            # друго", след като им подменихме продукта.
            title = found.title.split("|")[0].strip()[:90]
            changes = {"product": product_from(found), "name": title}
            # Магазините често пишат размерите в самото име: „Шкаф за
            # телевизор Irim Dafni, 138x32x41 см". Това са техни числа и
            # важат дори когато страницата не се чете — а при eMAG тя не
            # се чете, значи иначе редът би останал с размерите на модела.
            размери = dims_from_name(title)
            if размери and len(размери) == 3:
                changes["size_mm"] = list(размери)
            patch_item(item.id, changes)
        return True

    print(f"  {item.id:30s} няма намерен продукт")
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Търси продукт за редовете без такъв")
    parser.add_argument("--only", nargs="*", default=None, help="кои редове (id)")
    parser.add_argument("--categories", nargs="*", default=None, help="само тези видове")
    parser.add_argument("--limit", type=int, default=0, help="най-много редове наведнъж")
    parser.add_argument("--want", type=int, default=1, help="колко попадения да гледа")
    parser.add_argument("--max-per-shop", type=int, default=0,
                        help="таван колко реда може да дойдат от един магазин")
    parser.add_argument("--replace-from", nargs="*", default=None,
                        help="подменя продуктите от тези магазини, например emag.bg")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    catalogue, shops = load(), load_shops()
    if args.replace_from:
        unwanted = {name.removeprefix("www.").lower() for name in args.replace_from}
        rows = [item for item in catalogue.items
                if item.product is not None and host(item.product.url) in unwanted]
    else:
        rows = [item for item in catalogue.items
                if item.product is None or item.product.price is None]
    if args.only:
        rows = [item for item in rows if item.id in args.only]
    if args.categories:
        rows = [item for item in rows if item.category in args.categories]
    if args.limit:
        rows = rows[:args.limit]

    if not rows:
        print("Няма редове за обработка.")
        return 0

    taken = taken_from(catalogue)
    # при подмяна старите магазини отпадат изцяло като цел — иначе продуктът
    # се връща там, откъдето излизаме
    avoid = {name.removeprefix("www.").lower() for name in (args.replace_from or [])}
    for name in avoid:
        taken.pop(name, None)
    заглавие = "за подмяна" if args.replace_from else "без продукт"
    print(f"{len(rows)} реда {заглавие}:\n")
    used = {item.product.url for item in catalogue.items if item.product}
    found = sum(fill(item, shops, args.want, args.write, taken,
                     args.max_per_shop, used, avoid)
                for item in rows)
    print(f"\nНамерени: {found} от {len(rows)}.")
    водещ, брой = taken.most_common(1)[0] if taken else ("—", 0)
    дял = 100 * брой / max(sum(taken.values()), 1)
    print(f"Най-голям магазин: {водещ} — {брой} реда ({дял:.0f} %).")
    if not args.write:
        print("В каталога не е записано нищо — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
