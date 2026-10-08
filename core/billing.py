"""Плащанията — през Creem (creem.io), Merchant of Record.

Creem продава абонамента от наше име: страницата за плащане, картите, ДДС
и фактурите са негови; парите идват по IBAN. Тук е само връзката:

* ``checkout_url`` — страница за плащане на план (Про или Макс, месечно
  или годишно) за влезлия профил; номерът на профила и планът пътуват в
  ``metadata`` и се връщат в известията;
* ``handle_webhook`` — известията от Creem (подписани с HMAC-SHA256 в
  заглавката ``creem-signature``): платен абонамент → профилът минава на
  плана; изтекъл/неплатен/прекратен → обратно на „Безплатен“;
* ``portal_url`` — страницата на Creem, където клиентът сам вижда
  плащанията си и спира абонамента.

Ключовете са в .env (не в кода):

    CREEM_API_KEY=creem_…          от Creem → Developers → API keys
    CREEM_WEBHOOK_SECRET=whsec_…   от Creem → Developers → Webhooks
    CREEM_TEST_MODE=1              тестов режим (test-api.creem.io); махнете за истински плащания

Кой продукт в Creem на кой план отговаря — в data/pricing.json
(``plans[].creem.month`` и ``plans[].creem.year``).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import time
import urllib.error
import urllib.request

from core import auth

ПЛАТЕНИ = {"subscription.active", "subscription.paid", "subscription.trialing", "checkout.completed"}
КРАЙ = {"subscription.expired", "subscription.unpaid", "subscription.canceled"}


class BillingError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _env(name: str) -> str:
    return auth._env(name)


def configured() -> bool:
    return bool(_env("CREEM_API_KEY") and _env("CREEM_WEBHOOK_SECRET"))


def _base() -> str:
    return "https://test-api.creem.io/v1" if _env("CREEM_TEST_MODE") not in ("", "0") else "https://api.creem.io/v1"


def _post(path: str, body: dict) -> dict:
    request = urllib.request.Request(_base() + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"x-api-key": _env("CREEM_API_KEY"), "Content-Type": "application/json",
                                              "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read())
        except ValueError:
            detail = {}
        raise BillingError(f"Creem {error.code}: {detail.get('message') or detail.get('error') or 'грешка'}", 502) from None


# --- базата: кой абонамент е на кой профил ---------------------------------------

def _db():
    con = auth._db()
    con.executescript("""
        CREATE TABLE IF NOT EXISTS billing(
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            customer_id TEXT, subscription_id TEXT, plan TEXT, status TEXT, period_end TEXT, updated_at REAL);
        CREATE TABLE IF NOT EXISTS billing_events(id TEXT PRIMARY KEY, type TEXT, at REAL);
    """)
    return con


def subscription(user_id: int) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM billing WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def _product(plan_id: str, cycle: str) -> str:
    plan = next((p for p in auth.pricing()["plans"] if p["id"] == plan_id), None)
    if plan is None or not plan.get("monthly"):
        raise BillingError("няма такъв платен план")
    product = (plan.get("creem") or {}).get(cycle)
    if not product:
        raise BillingError("плащането за този план още не е настроено", 503)
    return product


def _plan_for_product(product_id: str) -> str | None:
    for plan in auth.pricing()["plans"]:
        if product_id and product_id in (plan.get("creem") or {}).values():
            return plan["id"]
    return None


# --- плащане -------------------------------------------------------------------

def checkout_url(user_id: int, email: str, plan_id: str, cycle: str, discount_code: str | None = None) -> str:
    if not configured():
        raise BillingError("плащането още не е включено", 503)
    if cycle not in ("month", "year"):
        raise BillingError("непознат период")
    product = _product(plan_id, cycle)
    public = _env("ARCHISTUDIO_PUBLIC_URL").rstrip("/")
    reply = _post("/checkouts", {
        "product_id": product,
        "request_id": f"u{user_id}-{plan_id}-{cycle}-{int(time.time())}",
        "customer": {"email": email},
        "success_url": f"{public}/upload?paid={plan_id}#tablo",
        "metadata": {"user_id": str(user_id), "plan": plan_id, "cycle": cycle},
        **({"discount_code": discount_code} if discount_code else {}),
    })
    url = reply.get("checkout_url")
    if not url:
        raise BillingError("Creem не върна страница за плащане", 502)
    return url


def portal_url(user_id: int) -> str:
    sub = subscription(user_id)
    if not configured() or not sub or not sub.get("customer_id"):
        raise BillingError("нямате платен абонамент", 404)
    return _post("/customers/billing", {"customer_id": sub["customer_id"]})["customer_portal_link"]


# --- известията от Creem --------------------------------------------------------

def verify(body: bytes, signature: str | None) -> bool:
    secret = _env("CREEM_WEBHOOK_SECRET")
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())


def handle_webhook(body: bytes, signature: str | None) -> str:
    """Обработва едно известие. Връща какво е направено (за дневника)."""
    if not verify(body, signature):
        raise BillingError("грешен подпис", 401)
    event = json.loads(body)
    kind, obj = event.get("eventType", ""), event.get("object") or {}
    with _db() as con:
        try:
            con.execute("INSERT INTO billing_events(id, type, at) VALUES(?, ?, ?)", (event.get("id"), kind, time.time()))
        except sqlite3.IntegrityError:
            return "повторено известие — пропуснато"

    sub = obj.get("subscription") if kind == "checkout.completed" else obj
    sub = sub if isinstance(sub, dict) else {}
    metadata = obj.get("metadata") or sub.get("metadata") or {}
    customer = obj.get("customer") or sub.get("customer") or {}
    product = obj.get("product") or sub.get("product") or {}
    product_id = product.get("id") if isinstance(product, dict) else product
    customer_id = customer.get("id") if isinstance(customer, dict) else customer
    email = customer.get("email") if isinstance(customer, dict) else None

    user_id = int(metadata["user_id"]) if str(metadata.get("user_id", "")).isdigit() else None
    if user_id is None:                                   # без метаданни — по имейла или по клиента
        with _db() as con:
            row = con.execute("SELECT user_id FROM billing WHERE customer_id = ?", (customer_id,)).fetchone() if customer_id else None
            if row is None and email:
                row = con.execute("SELECT id AS user_id FROM users WHERE email = ?", (email.lower(),)).fetchone()
        user_id = row["user_id"] if row else None
    if user_id is None:
        return f"{kind}: няма такъв профил"

    plan_id = _plan_for_product(product_id) or metadata.get("plan")
    if kind in ПЛАТЕНИ and plan_id:
        auth.set_plan(user_id, plan_id, until=None)
        status = "active"
    elif kind in КРАЙ:
        auth.set_plan(user_id, "free")
        status = kind.split(".", 1)[1]
    else:
        status = kind.split(".", 1)[-1]
    with _db() as con:
        con.execute("""INSERT INTO billing(user_id, customer_id, subscription_id, plan, status, period_end, updated_at)
                       VALUES(?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(user_id) DO UPDATE SET
                         customer_id = COALESCE(excluded.customer_id, customer_id),
                         subscription_id = COALESCE(excluded.subscription_id, subscription_id),
                         plan = COALESCE(excluded.plan, plan), status = excluded.status,
                         period_end = COALESCE(excluded.period_end, period_end), updated_at = excluded.updated_at""",
                    (user_id, customer_id, sub.get("id"), plan_id, status, sub.get("current_period_end_date"), time.time()))
    return f"{kind}: профил {user_id} → {auth.usage(user_id)['plan']}"
