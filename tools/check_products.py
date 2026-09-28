"""Минава през целия каталог и проверява всяка връзка на самата страница.

Досега каталогът вярваше на онова, което инструментите са записали при
добавянето: цената отпреди седмица, име отчасти, размери почти никъде, а
``match`` — „similar" на сляпо. Тук всеки ред се отваря наново и от
страницата се вади каквото тя наистина казва:

* **размерите** (`core/specs.py`) — оттам идва `size_mm`, тоест предметът
  в апартамента става голям колкото истинския продукт;
* **името, цената и снимката** — както магазинът ги обявява днес;
* **оценката** (`tools/verify.py`) — „exact", „similar" или „dead".

Ред, чиято страница магазинът не дава да се прочете (eMAG отговаря с 511),
**не се пипа**. Не сме я видели — значи не знаем нищо ново за продукта, а
да го обявим за мъртъв би било по наша грешка, не по негова.

Записва се през `core.catalogue.patch_item`, защото по същото време по
файла може да работи и инструментът за модели от снимки.

    python -m tools.check_products                # само отчет
    python -m tools.check_products --write        # и записва
    python -m tools.check_products --only sofa-modern --write
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.catalogue import load, patch_item        # noqa: E402
from core.shops import чисто_име                   # noqa: E402
from tools.verify import check                     # noqa: E402

MARK = {"exact": "точен", "similar": "подобен", "dead": "мъртъв",
        "unread": "непрочетен"}


def changes_for(item, result) -> dict:
    """Какво да се запише по реда след проверката.

    Пипат се само полетата, които страницата потвърждава. Размерите се
    записват само при „exact": иначе предметът би станал голям колкото
    числа, за които вече е казано, че не са негови.
    """
    product = dict(item.product.model_dump(mode="json"))
    product["match"] = result.grade or "dead"
    product["checked_on"] = date.today().isoformat()

    if result.alive:
        if result.price is not None:
            product["price"] = result.price
            product["currency"] = result.currency or product.get("currency", "BGN")
        if result.title:
            product["name"] = чисто_име(result.title)[:90]
        if result.image:
            product["image"] = result.image

    changes: dict = {"product": product}
    if result.grade == "exact" and result.size_mm:
        changes["size_mm"] = list(result.size_mm)
    if result.size_from:
        changes["size_from"] = result.size_from
    return changes


def размерът_се_мени(item, result) -> bool:
    """Страницата обявява друг размер от записания — моделът трябва наново."""
    if not (result.grade == "exact" and result.size_mm and item.size_mm):
        return False
    return any(abs(a - b) > max(3.0, 0.015 * b) for a, b in zip(result.size_mm, item.size_mm))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Проверява връзките в каталога")
    parser.add_argument("--only", nargs="*", default=None, help="кои редове (id)")
    parser.add_argument("--categories", nargs="*", default=None, help="само тези видове")
    parser.add_argument("--limit", type=int, default=0, help="най-много редове наведнъж")
    parser.add_argument("--stale", action="store_true",
                        help="само непроверените днес")
    parser.add_argument("--pause", type=float, default=2.0,
                        help="секунди между редовете; магазините не обичат бързане")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    catalogue = load()
    rows = [item for item in catalogue.items if item.product is not None]
    if args.only:
        rows = [item for item in rows if item.id in args.only]
    if args.categories:
        rows = [item for item in rows if item.category in args.categories]
    if args.stale:
        rows = [item for item in rows if item.product.checked_on != date.today()]
    if args.limit:
        rows = rows[:args.limit]

    if not rows:
        print("Няма какво да се проверява.")
        return 0

    print(f"{len(rows)} реда за проверка:\n")
    tally: Counter = Counter()
    for number, item in enumerate(rows):
        if number and args.pause:
            time.sleep(args.pause)
        result = check(item)
        state = "unread" if not result.reachable else (result.grade or "dead")
        tally[state] += 1
        size = f"{result.size_mm[0]:.0f}×{result.size_mm[1]:.0f}×{result.size_mm[2]:.0f}" \
            if result.size_mm else ""
        промяна = "  ← размерът се мени, строй модела наново" if размерът_се_мени(item, result) else ""
        if промяна:
            tally["size_changed"] += 1
        print(f"  {item.id:34s} {MARK[state]:11s} {size:>16s}  {result.size_from or '':9s}"
              f"{result.reason[:44]}{промяна}")
        tally["от:" + (result.size_from or "—")] += 1
        # непрочетеният ред остава какъвто е бил — не знаем нищо ново за него
        if args.write and result.reachable:
            patch_item(item.id, changes_for(item, result))

    print(f"\nТочни: {tally['exact']}   подобни: {tally['similar']}   "
          f"мъртви: {tally['dead']}   непрочетени: {tally['unread']}")
    print("Размерите са от: " + ", ".join(
        f"{ключ[3:]} {брой}" for ключ, брой in sorted(tally.items()) if ключ.startswith("от:")))
    if tally["size_changed"]:
        print(f"При {tally['size_changed']} реда страницата обявява друг размер — след --write "
              "пусни `python -m tools.make_furniture --write` за тях.")
    if tally["dead"]:
        print("Мъртвите не влизат в апартамента; потърси им заместител с "
              "`python -m tools.fill_products`.")
    if tally["unread"]:
        print("Непрочетените са си както преди — магазинът блокира четенето, "
              "не продуктът е изчезнал.")
    if not args.write:
        print("В каталога не е записано нищо — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
