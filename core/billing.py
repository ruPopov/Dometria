"""Плащанията — абонаменти през Creem (creem.io), Merchant of Record.

Creem продава абонамента от наше име: страницата за плащане (карта, Apple Pay,
Google Pay), ДДС-то и фактурите са негови, парите идват по IBAN. Тук е само
връзката, със стандартната библиотека:

* ``checkout_url`` — страница за плащане на план (Про или Макс, месечно или
  годишно) за влезлия профил; номерът на профила и планът пътуват в
  ``metadata`` и се връщат в известията;
* ``confirm`` — след връщането от Creem (``?checkout_id=…``): плащането се
  чете от самия Creem и планът се включва веднага, без да чака известието;
* ``handle_webhook`` — известията от Creem (HMAC-SHA256 в заглавката
  ``creem-signature``): платен/подновен → планът; прекратен → планът до края
  на платения период; изтекъл/неплатен → „Безплатен“;
* ``portal_url`` — страницата на Creem, където клиентът вижда плащанията си
  и спира абонамента.

Ключовете са в .env (не в кода; `deploy/creem-keys.sh` ги записва):

    CREEM_API_KEY=creem_…          Creem → Settings → Developers → API keys
    CREEM_WEBHOOK_SECRET=whsec_…   Developers → Webhooks (адрес <ARCHISTUDIO_PUBLIC_URL>/api/billing/webhook)
    CREEM_TEST_MODE=1              тестов режим (test-api.creem.io); без него — истински плащания

Кой продукт в Creem на кой план отговаря — в data/pricing.json
(``plans[].creem.month`` и ``plans[].creem.year``); `python -m tools.creem_products`
проверява цените им в Creem. Какво още трябва — CREEM_SETUP.md.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from core import auth

ПЛАТЕНИ = {"active", "trialing", "paid", "completed"}
ДО_КРАЯ = {"canceled", "scheduled_cancel"}           # платеното време остава
СПРЕНИ = {"expired", "unpaid", "paused"}
ТЕЧЕ = {"active", "trialing", "past_due", "paused"}  # ще таксува пак — профилът не се трие
# Cloudflare пред Creem спира „Python-urllib“ (грешка 1010) — представяме се сами
USER_AGENT = "Dometria/1.0 (+https://dometria.app)"


class BillingError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _env(name: str) -> str:
    return auth._env(name)


def configured() -> bool:
    return bool(_env("CREEM_API_KEY") and _env("CREEM_WEBHOOK_SECRET"))


def test_mode() -> bool:
    return _env("CREEM_TEST_MODE") not in ("", "0")


def _base() -> str:
    return "https://test-api.creem.io/v1" if test_mode() else "https://api.creem.io/v1"


def _call(method: str, path: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(_base() + path, data=json.dumps(body).encode() if body is not None else None,
                                     method=method, headers={"x-api-key": _env("CREEM_API_KEY"), "Accept": "application/json",
                                                             "Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            raw = reply.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read())
        except ValueError:
            detail = {}
        message = detail.get("message") or detail.get("error") or "грешка"
        if isinstance(message, list):
            message = "; ".join(map(str, message))
        raise BillingError(f"Creem {error.code}: {message}", 404 if error.code == 404 else 502) from None
    except urllib.error.URLError:
        raise BillingError("Creem не отговаря — опитайте след малко", 502) from None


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


def is_active(sub: dict | None) -> bool:
    """Тече ли платен абонамент — тогава профилът не се трие, а първо се прекратява."""
    return bool(sub) and sub.get("status") in ТЕЧЕ


def product_for(plan_id: str, cycle: str) -> str:
    plan = next((p for p in auth.pricing()["plans"] if p["id"] == plan_id), None)
    if plan is None or not plan.get("monthly"):
        raise BillingError("няма такъв платен план")
    product = (plan.get("creem") or {}).get(cycle) or ""
    if not product.startswith("prod_"):
        raise BillingError("плащането за този план още не е настроено", 503)
    return product


def _plan_for(product_id: str | None) -> str | None:
    for plan in auth.pricing()["plans"]:
        if product_id and product_id in (plan.get("creem") or {}).values():
            return plan["id"]
    return None


def _paid(plan_id) -> str | None:
    return plan_id if any(p["id"] == plan_id and p.get("monthly") for p in auth.pricing()["plans"]) else None


def _id(value) -> str | None:
    """Creem дава свързаните неща или като обект, или само като ID."""
    return value.get("id") if isinstance(value, dict) else value or None


def _seconds(when: str | None) -> float | None:
    try:
        return datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp() if when else None
    except ValueError:
        return None


def _apply(user_id: int, sub: dict, status: str, plan_id: str | None, customer_id: str | None) -> str:
    """Състоянието на абонамента → планът на профила."""
    край = sub.get("current_period_end_date")
    if status in ПЛАТЕНИ and plan_id:
        auth.set_plan(user_id, plan_id, until=None)
        status = "active"
    elif status in ДО_КРАЯ:
        до = _seconds(край)
        if до and до > time.time() and plan_id:
            auth.set_plan(user_id, plan_id, until=до)
        else:
            auth.set_plan(user_id, "free")
    elif status in СПРЕНИ:
        auth.set_plan(user_id, "free")
    with _db() as con:
        con.execute("""INSERT INTO billing(user_id, customer_id, subscription_id, plan, status, period_end, updated_at)
                       VALUES(?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(user_id) DO UPDATE SET
                         customer_id = COALESCE(excluded.customer_id, customer_id),
                         subscription_id = COALESCE(excluded.subscription_id, subscription_id),
                         plan = COALESCE(excluded.plan, plan), status = excluded.status,
                         period_end = COALESCE(excluded.period_end, period_end), updated_at = excluded.updated_at""",
                    (user_id, customer_id, _id(sub), plan_id, status, край, time.time()))
    return auth.usage(user_id)["plan"]


# --- плащане -------------------------------------------------------------------

def checkout_url(user_id: int, email: str, plan_id: str, cycle: str, discount_code: str | None = None) -> str:
    """Страница за плащане в Creem за този профил и план."""
    if not configured():
        raise BillingError("плащането още не е включено", 503)
    if cycle not in ("month", "year"):
        raise BillingError("непознат период")
    product = product_for(plan_id, cycle)
    # след плащането — обратно в таблото (на поддомейна му, ако е отделно)
    public = (_env("ARCHISTUDIO_APP_URL") or _env("ARCHISTUDIO_PUBLIC_URL")).rstrip("/")
    reply = _call("POST", "/checkouts", {
        "product_id": product,
        "request_id": f"u{user_id}-{plan_id}-{cycle}-{int(time.time())}",
        "customer": {"email": email},
        "success_url": f"{public}/upload?paid={plan_id}",          # Creem добавя ?checkout_id=… и др.
        "metadata": {"user_id": str(user_id), "plan": plan_id, "cycle": cycle},
        **({"discount_code": discount_code} if discount_code else {}),
    })
    url = reply.get("checkout_url") or ""
    if not url.startswith("https://"):
        raise BillingError("Creem не върна страница за плащане", 502)
    return url


def confirm(user_id: int, checkout_id: str) -> str:
    """След връщането от Creem: четем плащането от Creem, не вярваме на браузъра."""
    if not configured():
        raise BillingError("плащането още не е включено", 503)
    if not checkout_id.startswith("ch_") or len(checkout_id) > 64 or not checkout_id[3:].isalnum():
        raise BillingError("лош номер на плащане")
    checkout = _call("GET", "/checkouts?" + urllib.parse.urlencode({"checkout_id": checkout_id}))
    if str((checkout.get("metadata") or {}).get("user_id")) != str(user_id):
        raise BillingError("плащането не е на този профил", 403)
    if checkout.get("status") != "completed":
        raise BillingError("плащането още не е завършено — опитайте след малко", 409)
    sub = checkout.get("subscription") if isinstance(checkout.get("subscription"), dict) else {"id": checkout.get("subscription")}
    plan_id = _plan_for(_id(checkout.get("product"))) or _paid((checkout.get("metadata") or {}).get("plan"))
    return _apply(user_id, sub, sub.get("status") or "active", plan_id, _id(checkout.get("customer")))


def portal_url(user_id: int) -> str:
    sub = subscription(user_id)
    if not configured() or not sub or not sub.get("customer_id"):
        raise BillingError("нямате платен абонамент", 404)
    link = _call("POST", "/customers/billing", {"customer_id": sub["customer_id"]}).get("customer_portal_link") or ""
    if not link.startswith("https://"):
        raise BillingError("Creem не върна страницата за абонамента", 502)
    return link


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
    if not (kind == "checkout.completed" or kind.startswith("subscription.")):
        return f"{kind}: не се ползва"
    with _db() as con:
        try:
            con.execute("INSERT INTO billing_events(id, type, at) VALUES(?, ?, ?)", (event.get("id"), kind, time.time()))
        except sqlite3.IntegrityError:
            return "повторено известие — пропуснато"

    if kind == "checkout.completed":
        sub = obj.get("subscription") if isinstance(obj.get("subscription"), dict) else {"id": obj.get("subscription")}
        status = sub.get("status") or "active"
    else:
        sub = obj
        status = kind.split(".", 1)[1] if kind != "subscription.update" else obj.get("status") or ""
    metadata = obj.get("metadata") or sub.get("metadata") or {}
    customer = obj.get("customer") or sub.get("customer")
    customer_id, email = _id(customer), customer.get("email") if isinstance(customer, dict) else None

    user_id = int(metadata["user_id"]) if str(metadata.get("user_id", "")).isdigit() else None
    if user_id is None:                                   # без метаданни — по абонамента, клиента или имейла
        with _db() as con:
            row = con.execute("SELECT user_id FROM billing WHERE subscription_id = ? OR customer_id = ?",
                              (_id(sub) or "-", customer_id or "-")).fetchone()
            if row is None and email:
                row = con.execute("SELECT id AS user_id FROM users WHERE email = ?", (email.lower(),)).fetchone()
        user_id = row["user_id"] if row else None
    with _db() as con:
        има = user_id is not None and con.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone()
    if not има:
        return f"{kind}: няма такъв профил"
    plan_id = _plan_for(_id(obj.get("product") or sub.get("product"))) or _paid(metadata.get("plan"))
    return f"{kind}: профил {user_id} → {_apply(user_id, sub, status, plan_id, customer_id)}"
