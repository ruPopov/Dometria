"""Добавя намерените продукти като редове в каталога.

`tools/find_pages.py` намира страници на продукти през търсенето на самите
магазини. Тук намереното става ред от каталога, готов за строене на модел:
име, вид, магазин, цена и адрес — всичко от самата страница.

Моделът засега сочи към библиотечния за този вид; истинският се прави
после с `tools.make_panel` или `tools.make_model` и влиза само ако мине
проверките.
"""
from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.catalogue import CATALOGUE_PATH, load          # noqa: E402
from core.dims import dims_from_name                     # noqa: E402

SHOP_NAMES = {"emag": "eMAG", "jysk": "JYSK", "videnov": "Мебели Виденов",
              "praktiker": "Praktiker", "moemax": "mömax", "technopolis": "Технополис"}


def slug(text: str, limit: int = 28) -> str:
    """Кратко име на латиница за id на реда."""
    table = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh",
             "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
             "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
             "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a",
             "ь": "y", "ю": "yu", "я": "ya"}
    out = []
    for character in unicodedata.normalize("NFKD", text.lower()):
        if character in table:
            out.append(table[character])
        elif character.isalnum():
            out.append(character)
        elif out and out[-1] != "-":
            out.append("-")
    return "".join(out).strip("-")[:limit].strip("-")


def row_for(found: dict, category: str, styles: list[str], library: str) -> dict:
    """Един ред от каталога по намереното."""
    title = found["title"].split("|")[0].strip()
    dims = found.get("dims_mm") or dims_from_name(title)
    return {
        "id": f"{category}-{slug(title, 20)}",
        "name": title[:90],
        "category": category,
        "model": library,
        "natural_mm": [600.0, 600.0, 600.0],     # премерва се с tools.measure_models
        "size_mm": list(dims) if dims and len(dims) == 3 else None,
        # схематичните модели се разтягат до обявените размери; на
        # фотореалистичните това им личи, затова те пазят мащаба си
        "fit": "stretch" if library.startswith("kenney:") else "uniform",
        "styles": styles,
        "product": {
            "shop": SHOP_NAMES.get(found["shop"], found["shop"]),
            "url": found["url"],
            "price": found["price"],
            "currency": found["currency"],
            "checked_on": date.today().isoformat(),
            "match": "similar",
            "name": title[:90],
        },
        "note": "намерен през търсенето на магазина",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Добавя намерени продукти в каталога")
    parser.add_argument("found", type=Path, help="файл от tools.find_pages --out")
    parser.add_argument("--category", required=True)
    parser.add_argument("--library", required=True, help="библиотечен модел за този вид")
    parser.add_argument("--styles", nargs="*", default=[])
    parser.add_argument("--take", type=int, default=1, help="колко от намерените")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)

    rows = json.loads(args.found.read_text(encoding="utf-8"))
    known = {item.id for item in load().items}
    data = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))

    added = 0
    for found in rows:
        if added >= args.take:
            break
        row = row_for(found, args.category, args.styles, args.library)
        if row["id"] in known:
            print(f"  вече го има: {row['id']}")
            continue
        print(f"  + {row['id']:34s} {row['product']['price']:8.2f} "
              f"{row['product']['currency']}  {row['name'][:44]}")
        data["items"].append(row)
        known.add(row["id"])
        added += 1

    if args.write and added:
        CATALOGUE_PATH.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nДобавени {added} реда. Премери с tools.measure_models --write.")
    elif not args.write:
        print("\nНищо не е записано — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
