"""Плащанията — през Stripe, с формата на Stripe вградена в сайта.

Stripe Checkout с ``ui_mode="form"``: сървърът създава сесия и връща само
``client_secret``; формата за картата се показва в прозореца за поръчка на
началната страница (Stripe.js от js.stripe.com — данните на картата не минават
през нас). Само стандартната библиотека — заявките са към REST API-то на Stripe
с версията, която формата иска (``STRIPE_VERSION``).

* ``checkout_session`` — сесия за абонамент (Про или Макс, месечно или
  годишно) за влезлия профил; номерът на профила и планът пътуват в
  ``metadata`` (и на абонамента) и се връщат в известията;
* ``handle_webhook`` — известията от Stripe (подпис в заглавката
  ``Stripe-Signature``): платена сесия / активен абонамент → профилът минава
  на плана; прекратен/неплатен → обратно на „Безплатен“;
* ``portal_url`` — порталът на Stripe, където клиентът сам вижда плащанията
  си и спира абонамента.

Ключовете са в .env (не в кода; `deploy/stripe-keys.sh` ги записва):

    STRIPE_PUBLISHABLE_KEY=pk_test_…   Stripe → Developers → API keys
    STRIPE_SECRET_KEY=sk_test_…
    STRIPE_WEBHOOK_SECRET=whsec_…      Stripe → Workbench → Webhooks
                                       (адрес: <ARCHISTUDIO_PUBLIC_URL>/api/billing/webhook)

Кое ID на цена в Stripe на кой план отговаря — в data/pricing.json
(``plans[].stripe.month`` и ``plans[].stripe.year``). Какво още трябва —
STRIPE_INTEGRATION_TODO.md.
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

from core import auth

API = "https://api.stripe.com/v1"
# версията и бета флагът, които иска вградената форма (custom_checkout_payment_form)
STRIPE_VERSION = "2026-03-25.dahlia; custom_checkout_payment_form_preview=v1"
SIGNATURE_TOLERANCE_S = 300

# параметрите от Checkout Studio — както са настроени там
CHECKOUT_STUDIO = {
    "ui_mode": "form",
    "billing_address_collection": "auto",
    "phone_number_collection": {"enabled": False},
    "automatic_tax": {"enabled": False},
    "payment_method_collection": "always",          # само при mode=subscription — а тук е винаги абонамент
    "submit_type": "pay",
    "tax_id_collection": {"enabled": True, "required": "if_supported"},
    "saved_payment_method_options": {"payment_method_save": "enabled"},
    "integration_identifier": "custom_embedded_web_0001",
}
АКТИВНИ = {"active", "trialing", "past_due"}        # past_due — Stripe още опитва да таксува
КРАЙ = {"canceled", "unpaid", "incomplete_expired"}


class BillingError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _env(name: str) -> str:
    return auth._env(name)


def configured() -> bool:
    return bool(_env("STRIPE_SECRET_KEY") and _env("STRIPE_PUBLISHABLE_KEY") and _env("STRIPE_WEBHOOK_SECRET"))


def publishable_key() -> str:
    return _env("STRIPE_PUBLISHABLE_KEY") if configured() else ""


def _form(data, prefix: str = "") -> list[tuple[str, str]]:
    """Вложените параметри — както ги иска Stripe: metadata[user_id]=1, line_items[0][price]=…"""
    out = []
    items = data.items() if isinstance(data, dict) else enumerate(data)
    for key, value in items:
        name = f"{prefix}[{key}]" if prefix else str(key)
        if isinstance(value, (dict, list)):
            out += _form(value, name)
        elif isinstance(value, bool):
            out.append((name, "true" if value else "false"))
        elif value is not None:
            out.append((name, str(value)))
    return out


def _call(method: str, path: str, params: dict | None = None) -> dict:
    data = urllib.parse.urlencode(_form(params or {})).encode()
    url = API + path + (("?" + data.decode()) if method == "GET" and params else "")
    request = urllib.request.Request(url, data=None if method == "GET" else data, method=method, headers={
        "Authorization": f"Bearer {_env('STRIPE_SECRET_KEY')}",
        "Stripe-Version": STRIPE_VERSION,
        "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read()).get("error") or {}
        except ValueError:
            detail = {}
        raise BillingError(f"Stripe {error.code}: {detail.get('message') or 'грешка'}", 502) from None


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
    return bool(sub) and sub.get("status") in АКТИВНИ


def _price(plan_id: str, cycle: str) -> str:
    plan = next((p for p in auth.pricing()["plans"] if p["id"] == plan_id), None)
    if plan is None or not plan.get("monthly"):
        raise BillingError("няма такъв платен план")
    price = (plan.get("stripe") or {}).get(cycle) or ""
    if not price.startswith("price_") or price.endswith("..."):      # още заместител
        raise BillingError("плащането за този план още не е настроено", 503)
    return price


def _plan_for_price(price_id: str | None) -> str | None:
    for plan in auth.pricing()["plans"]:
        if price_id and price_id in (plan.get("stripe") or {}).values():
            return plan["id"]
    return None


# --- плащане -------------------------------------------------------------------

def _promotion_code(code: str) -> str:
    """Промо код с отстъпка (не 100 %) — трябва да го има и в Stripe като promotion code."""
    found = _call("GET", "/promotion_codes", {"code": code, "active": True, "limit": 1}).get("data") or []
    if not found:
        raise BillingError("Кодът с отстъпка още не е настроен в Stripe.", 409)
    return found[0]["id"]


def checkout_session(user_id: int, email: str, plan_id: str, cycle: str, discount_code: str | None = None) -> str:
    """Сесия за плащане с вградената форма — връща ``client_secret``."""
    if not configured():
        raise BillingError("плащането още не е включено", 503)
    if cycle not in ("month", "year"):
        raise BillingError("непознат период")
    price = _price(plan_id, cycle)
    public = _env("ARCHISTUDIO_PUBLIC_URL").rstrip("/")
    metadata = {"user_id": str(user_id), "plan": plan_id, "cycle": cycle}
    sub = subscription(user_id)
    params = {
        **CHECKOUT_STUDIO,
        "mode": "subscription",                    # плановете са месечни и годишни абонаменти
        "line_items": [{"price": price, "quantity": 1}],
        "return_url": f"{public}/upload?paid={plan_id}&session_id={{CHECKOUT_SESSION_ID}}#tablo",
        "client_reference_id": str(user_id),
        "metadata": metadata,
        "subscription_data": {"metadata": metadata},
        # платилият вече — същият клиент в Stripe (картите и фактурите му са на едно място)
        **({"customer": sub["customer_id"]} if sub and sub.get("customer_id") else {"customer_email": email}),
        **({"discounts": [{"promotion_code": _promotion_code(discount_code)}]} if discount_code else {}),
    }
    secret = _call("POST", "/checkout/sessions", params).get("client_secret")
    if not secret:
        raise BillingError("Stripe не върна сесия за плащане", 502)
    return secret


def portal_url(user_id: int) -> str:
    sub = subscription(user_id)
    if not configured() or not sub or not sub.get("customer_id"):
        raise BillingError("нямате платен абонамент", 404)
    public = _env("ARCHISTUDIO_PUBLIC_URL").rstrip("/")
    return _call("POST", "/billing_portal/sessions",
                 {"customer": sub["customer_id"], "return_url": f"{public}/upload#nastroiki/plan"})["url"]


# --- известията от Stripe --------------------------------------------------------

def verify(body: bytes, header: str | None, now: float | None = None) -> bool:
    """`Stripe-Signature: t=…,v1=…` — HMAC-SHA256 на „t.тяло“ с тайната на известията."""
    secret = _env("STRIPE_WEBHOOK_SECRET")
    if not secret or not header:
        return False
    parts = [p.split("=", 1) for p in header.split(",") if "=" in p]
    stamp = next((v for k, v in parts if k.strip() == "t"), "")
    signatures = [v.strip() for k, v in parts if k.strip() == "v1"]
    if not stamp.isdigit() or not signatures or abs((now or time.time()) - int(stamp)) > SIGNATURE_TOLERANCE_S:
        return False
    expected = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in signatures)


def _period_end(sub: dict) -> str | None:
    # в новите версии на API-то краят на периода е при елементите на абонамента
    stamp = sub.get("current_period_end") or next(
        (i.get("current_period_end") for i in (sub.get("items") or {}).get("data") or [] if i.get("current_period_end")), None)
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stamp)) if stamp else None


def handle_webhook(body: bytes, signature: str | None) -> str:
    """Обработва едно известие. Връща какво е направено (за дневника)."""
    if not verify(body, signature):
        raise BillingError("грешен подпис", 401)
    event = json.loads(body)
    kind, obj = event.get("type", ""), (event.get("data") or {}).get("object") or {}
    with _db() as con:
        try:
            con.execute("INSERT INTO billing_events(id, type, at) VALUES(?, ?, ?)", (event.get("id"), kind, time.time()))
        except sqlite3.IntegrityError:
            return "повторено известие — пропуснато"

    metadata = obj.get("metadata") or {}
    customer_id = obj.get("customer") if isinstance(obj.get("customer"), str) else None
    email = (obj.get("customer_details") or {}).get("email") or obj.get("customer_email")
    if kind == "checkout.session.completed":
        if obj.get("mode") != "subscription" or obj.get("payment_status") not in ("paid", "no_payment_required"):
            return f"{kind}: още не е платено"
        sub_id, status, period_end = obj.get("subscription"), "active", None
        plan_id = metadata.get("plan")
        user_ref = obj.get("client_reference_id") or metadata.get("user_id")
    elif kind.startswith("customer.subscription."):
        sub_id, status, period_end = obj.get("id"), obj.get("status", ""), _period_end(obj)
        if kind == "customer.subscription.deleted":
            status = "canceled"
        items = (obj.get("items") or {}).get("data") or []
        plan_id = _plan_for_price(((items[0] if items else {}).get("price") or {}).get("id")) or metadata.get("plan")
        user_ref = metadata.get("user_id")
    else:
        return f"{kind}: не се ползва"

    user_id = int(user_ref) if str(user_ref or "").isdigit() else None
    if user_id is None:                                   # без метаданни — по клиента или по имейла
        with _db() as con:
            row = con.execute("SELECT user_id FROM billing WHERE customer_id = ?", (customer_id,)).fetchone() if customer_id else None
            if row is None and email:
                row = con.execute("SELECT id AS user_id FROM users WHERE email = ?", (email.lower(),)).fetchone()
        user_id = row["user_id"] if row else None
    if user_id is None:
        return f"{kind}: няма такъв профил"

    if status in АКТИВНИ and plan_id:
        auth.set_plan(user_id, plan_id, until=None)
    elif status in КРАЙ:
        auth.set_plan(user_id, "free")
    with _db() as con:
        con.execute("""INSERT INTO billing(user_id, customer_id, subscription_id, plan, status, period_end, updated_at)
                       VALUES(?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(user_id) DO UPDATE SET
                         customer_id = COALESCE(excluded.customer_id, customer_id),
                         subscription_id = COALESCE(excluded.subscription_id, subscription_id),
                         plan = COALESCE(excluded.plan, plan), status = excluded.status,
                         period_end = COALESCE(excluded.period_end, period_end), updated_at = excluded.updated_at""",
                    (user_id, customer_id, sub_id, plan_id, status, period_end, time.time()))
    return f"{kind}: профил {user_id} → {auth.usage(user_id)['plan']}"
