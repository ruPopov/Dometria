"""Плановете в PayPal — създава ги по data/pricing.json и записва ID-тата им там.

    .venv/bin/python -m tools.paypal_plans            # създава, ако още ги няма
    .venv/bin/python -m tools.paypal_plans --force    # наново (смяна на цена, или sandbox → live)

Иска ключовете в .env (`deploy/paypal-keys.sh`). Създава един продукт
„ArchiStudio“ (услуга, софтуер) и по два абонаментни плана на всеки платен план:
месечен (`monthly`) и годишен (`yearly`), в евро, без край. ID-тата (P-…) отиват
в `plans[].paypal.month` / `.year`. Плановете в sandbox и в live са различни —
след преминаване към истински плащания се пуска наново с --force.
"""
from __future__ import annotations

import argparse
import json
import sys

from core import auth, billing


def _ready(plan: dict) -> bool:
    ids = plan.get("paypal") or {}
    return all(str(ids.get(c, "")).startswith("P-") and not str(ids.get(c)).endswith("...") for c in ("month", "year"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="създай наново, дори ако вече има ID-та")
    args = parser.parse_args(argv)
    from providers.base import load_dotenv

    load_dotenv()
    if not billing.configured():
        print("Няма ключове за PayPal — първо ./deploy/paypal-keys.sh", file=sys.stderr)
        return 1
    data = json.loads(auth.PRICING_PATH.read_text(encoding="utf-8"))
    платени = [p for p in data["plans"] if p.get("monthly")]
    if not args.force and all(_ready(p) for p in платени):
        print("Плановете вече са в PayPal (--force — наново).")
        return 0
    режим = "live" if billing.live() else "sandbox"
    product = billing._call("POST", "/v1/catalogs/products", {
        "name": "ArchiStudio", "type": "SERVICE", "category": "SOFTWARE",
        "description": "От план на жилище до обзаведен 3D апартамент — абонамент"})["id"]
    for plan in платени:
        ids = {}
        for cycle, unit, price in (("month", "MONTH", plan["monthly"]), ("year", "YEAR", plan.get("yearly") or
                                   round(plan["monthly"] * 12 * (1 - data.get("yearly_discount", 0)), 2))):
            created = billing._call("POST", "/v1/billing/plans", {
                "product_id": product,
                "name": f"ArchiStudio {plan['name']} — {'месечно' if cycle == 'month' else 'годишно'}",
                "status": "ACTIVE",
                "billing_cycles": [{"frequency": {"interval_unit": unit, "interval_count": 1}, "tenure_type": "REGULAR",
                                    "sequence": 1, "total_cycles": 0,
                                    "pricing_scheme": {"fixed_price": {"value": f"{price:.2f}", "currency_code": "EUR"}}}],
                "payment_preferences": {"auto_bill_outstanding": True, "setup_fee_failure_action": "CANCEL",
                                        "payment_failure_threshold": 2},
            })
            ids[cycle] = created["id"]
            print(f"{plan['name']}, {cycle}: {price:.2f} € → {created['id']}")
        plan["paypal"] = ids
    data["paypal_product"] = {"id": product, "mode": режим}
    auth.PRICING_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Записано в {auth.PRICING_PATH.relative_to(auth.ROOT)} ({режим}). Рестартирайте сайта: ./run-server.sh stop; ./run-server.sh")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
