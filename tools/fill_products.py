"""Закача истински продукт на редовете от каталога, които нямат такъв.

Целта е проста: **всеки предмет в апартамента да го има в някой магазин**,
с проверена цена и връзка. Иначе сметката показва празни редове, а на
въпроса „откъде да го купя" няма отговор.

Продуктът се търси през търсачката на самия магазин, с българската дума
за този вид от `data/shops.json`, и се проверява като всеки друг: да е
страница на един продукт, заглавието да е на конкретна вещ от търсения
вид и цената да е обявена от магазина. Нищо не се измисля — ред без
намерен продукт си остава без продукт.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.catalogue import load, patch_item        # noqa: E402
from core.shops import load as load_shops          # noqa: E402
from tools.find_pages import search                # noqa: E402

SHOP_NAMES = {"emag": "eMAG", "jysk": "JYSK", "videnov": "Мебели Виденов",
              "praktiker": "Praktiker", "moemax": "mömax", "technopolis": "Технополис",
              "aiko": "Айко", "onlinemebeli": "onlinemebeli.bg", "mebelisto": "mebelisto.bg"}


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


def fill(item, shops, want_from: int, write: bool) -> bool:
    """Търси продукт за един ред. Връща дали е намерен."""
    term = shops.terms.get(item.category)
    if term is None:
        print(f"  {item.id:30s} няма дума за търсене за вида „{item.category}“")
        return False

    for shop in shops.shops:
        if term.group not in shop.covers:
            continue
        hits = search(term.q, shop, want=want_from)
        if not hits:
            continue
        found = hits[0]
        money = f"{found.price:.2f} {found.currency}"
        print(f"  {item.id:30s} {money:>13s}  {found.title[:44]}")
        if write:
            patch_item(item.id, {"product": product_from(found)})
        return True

    print(f"  {item.id:30s} няма намерен продукт")
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Търси продукт за редовете без такъв")
    parser.add_argument("--only", nargs="*", default=None, help="кои редове (id)")
    parser.add_argument("--categories", nargs="*", default=None, help="само тези видове")
    parser.add_argument("--limit", type=int, default=0, help="най-много редове наведнъж")
    parser.add_argument("--want", type=int, default=1, help="колко попадения да гледа")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    catalogue, shops = load(), load_shops()
    rows = [item for item in catalogue.items
            if item.product is None or item.product.price is None]
    if args.only:
        rows = [item for item in rows if item.id in args.only]
    if args.categories:
        rows = [item for item in rows if item.category in args.categories]
    if args.limit:
        rows = rows[:args.limit]

    if not rows:
        print("Всички редове вече имат продукт с цена.")
        return 0

    print(f"{len(rows)} реда без продукт:\n")
    found = sum(fill(item, shops, args.want, args.write) for item in rows)
    print(f"\nНамерени: {found} от {len(rows)}.")
    if not args.write:
        print("В каталога не е записано нищо — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
