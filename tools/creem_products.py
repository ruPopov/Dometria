"""Продуктите в Creem — дали ID-тата в data/pricing.json са верните.

    .venv/bin/python -m tools.creem_products          # проверка: име, цена, период, ДДС
    .venv/bin/python -m tools.creem_products --fix    # разместени ли са — подрежда ги по цена и период

Иска ключа в .env (`deploy/creem-keys.sh`). За всеки платен план — два продукта:
месечен (`monthly`, every-month) и годишен (`yearly`, every-year), в евро. ID-тата
(prod_…) са в `plans[].creem.month` / `.year`. Тестовите и истинските продукти в
Creem са различни — тестов ключ вижда само тестовите.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.parse

from core import auth, billing

PERIOD = {"month": "every-month", "year": "every-year"}


def _product(product_id: str) -> dict:
    try:
        return billing._call("GET", f"/products/{urllib.parse.quote(product_id)}")
    except billing.BillingError as error:
        if error.code != 404:
            raise
        return billing._call("GET", "/products?" + urllib.parse.urlencode({"product_id": product_id}))


def _price(plan: dict, cycle: str) -> int:
    return round((plan["monthly"] if cycle == "month" else plan["yearly"]) * 100)


def _fits(product: dict, plan: dict, cycle: str) -> bool:
    return (product.get("price") == _price(plan, cycle) and str(product.get("currency", "")).upper() == "EUR"
            and product.get("billing_period") == PERIOD[cycle])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fix", action="store_true", help="подреди разместените ID-та по цена и период")
    args = parser.parse_args(argv)
    if not billing._env("CREEM_API_KEY"):
        print("Няма ключ за Creem — първо ./deploy/creem-keys.sh", file=sys.stderr)
        return 1
    data = json.loads(auth.PRICING_PATH.read_text(encoding="utf-8"))
    платени = [p for p in data["plans"] if p.get("monthly")]
    режим = "тестов" if billing.test_mode() else "истински"
    продукти = {}
    for product_id in {pid for p in платени for pid in (p.get("creem") or {}).values()}:
        try:
            продукти[product_id] = _product(product_id)
        except billing.BillingError as error:
            print(f"✗ {product_id}: {error} (ключът е {режим} — продуктът от същия режим ли е?)")
    наред = True
    for plan in платени:
        for cycle in ("month", "year"):
            product_id = (plan.get("creem") or {}).get(cycle, "")
            product = продукти.get(product_id)
            if product is None:
                наред = False
                continue
            добре = _fits(product, plan, cycle)
            наред &= добре
            print(f"{'✓' if добре else '✗'} {plan['name']}, {cycle}: {product_id} — „{product.get('name')}“, "
                  f"{product.get('price', 0) / 100:.2f} {product.get('currency')}, {product.get('billing_period')}"
                  f" (очаква се {_price(plan, cycle) / 100:.2f} EUR, {PERIOD[cycle]})")
            if product.get("tax_mode") == "exclusive":
                print("   ДДС-то се добавя отгоре — клиентът ще плати повече от цената на сайта "
                      "(в Creem включете „Tax included in price“)")
            if product.get("status") not in (None, "active"):
                print(f"   продуктът не е активен ({product.get('status')})")
    if наред:
        print(f"Продуктите съвпадат с цените на сайта ({режим} режим).")
        return 0
    if not args.fix:
        print("Не съвпадат — пуснете с --fix, за да се подредят по цена и период.")
        return 1
    нови = {}
    for plan in платени:
        for cycle in ("month", "year"):
            match = [pid for pid, product in продукти.items() if _fits(product, plan, cycle)]
            if len(match) != 1:
                print(f"✗ {plan['name']}, {cycle}: в Creem няма точно един продукт за "
                      f"{_price(plan, cycle) / 100:.2f} EUR, {PERIOD[cycle]} — оправете цената или периода там.")
                return 1
            нови.setdefault(plan["id"], {})[cycle] = match[0]
    for plan in платени:
        plan["creem"] = нови[plan["id"]]
    auth.PRICING_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Подредено в {auth.PRICING_PATH.relative_to(auth.ROOT)}. Рестартирайте сайта: ./run-server.sh stop; ./run-server.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
