"""Плащанията — абонаменти през PayPal (с PayPal профил или с карта).

Бутоните на PayPal (JS SDK, от paypal.com) са на страницата за плащане. Тук
е сървърната част, само със стандартната библиотека — REST API-то на PayPal:

* ``create_subscription`` — абонамент за план (Про или Макс, месечно или
  годишно); номерът на профила е в ``custom_id`` — създава го сървърът, за
  да не може да се подмени от браузъра;
* ``confirm`` — след одобрението в PayPal: абонаментът се чете от PayPal и
  планът се включва само ако е на същия профил и е активен;
* ``handle_webhook`` — известията от PayPal (проверени от самия PayPal с
  ``verify-webhook-signature``): активен/подновен → планът; спрян →
  „Безплатен“ (прекратеният — в края на платения период);
* ``portal_url`` — страницата в PayPal, където клиентът вижда и спира
  абонамента си.

Ключовете са в .env (не в кода; `deploy/paypal-keys.sh` ги записва):

    PAYPAL_CLIENT_ID=…        developer.paypal.com → Apps & Credentials
    PAYPAL_CLIENT_SECRET=…
    PAYPAL_WEBHOOK_ID=…       ID на известията (адрес <ARCHISTUDIO_PUBLIC_URL>/api/billing/webhook)
    PAYPAL_MODE=sandbox       пробен режим; live — истински плащания

Кой план в PayPal (P-…) на кой план отговаря — в data/pricing.json
(``plans[].paypal.month`` и ``plans[].paypal.year``); създава ги
`python -m tools.paypal_plans`. Какво още трябва — PAYPAL_SETUP.md.
"""
from __future__ import annotations

import base64
import calendar
import json
import sqlite3
import time
import urllib.error
import urllib.request

from core import auth

АКТИВНИ = {"ACTIVE", "APPROVED"}
СПРЕНИ = {"SUSPENDED", "EXPIRED"}
АКТИВЕН_СТАТУС = {"active", "approved"}            # в нашата таблица — с малки букви

_token: dict = {"value": "", "until": 0.0}


class BillingError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _env(name: str) -> str:
    return auth._env(name)


def configured() -> bool:
    return bool(_env("PAYPAL_CLIENT_ID") and _env("PAYPAL_CLIENT_SECRET") and _env("PAYPAL_WEBHOOK_ID"))


def live() -> bool:
    return _env("PAYPAL_MODE") == "live"


def client_id() -> str:
    return _env("PAYPAL_CLIENT_ID") if configured() else ""


def _base() -> str:
    return "https://api-m.paypal.com" if live() else "https://api-m.sandbox.paypal.com"


def _access_token() -> str:
    """OAuth за сървъра (client credentials) — пази се, докато не изтече."""
    if _token["value"] and _token["until"] > time.time() + 60:
        return _token["value"]
    pair = base64.b64encode(f"{_env('PAYPAL_CLIENT_ID')}:{_env('PAYPAL_CLIENT_SECRET')}".encode()).decode()
    request = urllib.request.Request(_base() + "/v1/oauth2/token", data=b"grant_type=client_credentials", method="POST",
                                     headers={"Authorization": f"Basic {pair}", "Accept": "application/json",
                                              "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            data = json.loads(reply.read())
    except urllib.error.HTTPError as error:
        raise BillingError(f"PayPal не прие ключовете ({error.code})", 502) from None
    _token.update(value=data["access_token"], until=time.time() + int(data.get("expires_in", 300)))
    return _token["value"]


def _call(method: str, path: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(_base() + path, data=json.dumps(body).encode() if body is not None else None,
                                     method=method, headers={"Authorization": f"Bearer {_access_token()}",
                                                             "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            raw = reply.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read())
        except ValueError:
            detail = {}
        message = (detail.get("details") or [{}])[0].get("description") or detail.get("message") or "грешка"
        raise BillingError(f"PayPal {error.code}: {message}", 502) from None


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
    return bool(sub) and sub.get("status") in АКТИВЕН_СТАТУС


def _paypal_plan(plan_id: str, cycle: str) -> str:
    plan = next((p for p in auth.pricing()["plans"] if p["id"] == plan_id), None)
    if plan is None or not plan.get("monthly"):
        raise BillingError("няма такъв платен план")
    paypal = (plan.get("paypal") or {}).get(cycle) or ""
    if not paypal.startswith("P-") or paypal.endswith("..."):          # още заместител
        raise BillingError("плащането за този план още не е настроено", 503)
    return paypal


def _plan_for(paypal_plan: str | None) -> str | None:
    for plan in auth.pricing()["plans"]:
        if paypal_plan and paypal_plan in (plan.get("paypal") or {}).values():
            return plan["id"]
    return None


def _save(user_id: int, sub: dict, plan_id: str | None, status: str) -> None:
    период = (sub.get("billing_info") or {}).get("next_billing_time")
    payer = (sub.get("subscriber") or {}).get("payer_id")
    with _db() as con:
        con.execute("""INSERT INTO billing(user_id, customer_id, subscription_id, plan, status, period_end, updated_at)
                       VALUES(?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(user_id) DO UPDATE SET
                         customer_id = COALESCE(excluded.customer_id, customer_id),
                         subscription_id = COALESCE(excluded.subscription_id, subscription_id),
                         plan = COALESCE(excluded.plan, plan), status = excluded.status,
                         period_end = COALESCE(excluded.period_end, period_end), updated_at = excluded.updated_at""",
                    (user_id, payer, sub.get("id"), plan_id, status, период, time.time()))


def _apply(user_id: int, sub: dict) -> str:
    """Състоянието на абонамента от PayPal → планът на профила."""
    status = (sub.get("status") or "").upper()
    plan_id = _plan_for(sub.get("plan_id"))
    if status in АКТИВНИ and plan_id:
        auth.set_plan(user_id, plan_id, until=None)
    elif status == "CANCELLED":
        # прекратеният остава до края на платения период
        край = (sub.get("billing_info") or {}).get("next_billing_time")
        до = calendar.timegm(time.strptime(край[:19], "%Y-%m-%dT%H:%M:%S")) if край else None   # в UTC
        if до and до > time.time() and plan_id:
            auth.set_plan(user_id, plan_id, until=до)
        else:
            auth.set_plan(user_id, "free")
    elif status in СПРЕНИ:
        auth.set_plan(user_id, "free")
    _save(user_id, sub, plan_id, status.lower())
    return auth.usage(user_id)["plan"]


# --- абонамент -------------------------------------------------------------------

def create_subscription(user_id: int, email: str, plan_id: str, cycle: str, lang: str = "bg") -> str:
    """Нов абонамент в PayPal — връща ID-то му за бутона (createSubscription)."""
    if not configured():
        raise BillingError("плащането още не е включено", 503)
    if cycle not in ("month", "year"):
        raise BillingError("непознат период")
    paypal_plan = _paypal_plan(plan_id, cycle)
    public = _env("ARCHISTUDIO_PUBLIC_URL").rstrip("/")
    sub = _call("POST", "/v1/billing/subscriptions", {
        "plan_id": paypal_plan,
        "custom_id": str(user_id),
        "subscriber": {"email_address": email},
        "application_context": {
            "brand_name": "ArchiStudio", "locale": "bg-BG" if lang == "bg" else "en-GB",
            "shipping_preference": "NO_SHIPPING", "user_action": "SUBSCRIBE_NOW",
            "return_url": f"{public}/upload?paid={plan_id}#tablo",
            "cancel_url": f"{public}/checkout?plan={plan_id}&cycle={cycle}",
        },
    })
    if not sub.get("id"):
        raise BillingError("PayPal не върна абонамент", 502)
    return sub["id"]


def confirm(user_id: int, subscription_id: str) -> str:
    """След „Одобри“ в PayPal: четем абонамента от PayPal, не вярваме на браузъра."""
    if not configured():
        raise BillingError("плащането още не е включено", 503)
    if not subscription_id.startswith("I-") or len(subscription_id) > 40:
        raise BillingError("лош номер на абонамент")
    sub = _call("GET", f"/v1/billing/subscriptions/{subscription_id}")
    if sub.get("custom_id") != str(user_id):
        raise BillingError("абонаментът не е на този профил", 403)
    if (sub.get("status") or "").upper() not in АКТИВНИ:
        raise BillingError("абонаментът още не е активен — опитайте след малко", 409)
    return _apply(user_id, sub)


def portal_url(user_id: int) -> str:
    sub = subscription(user_id)
    if not sub or not sub.get("subscription_id"):
        raise BillingError("нямате платен абонамент", 404)
    return ("https://www.paypal.com" if live() else "https://www.sandbox.paypal.com") + "/myaccount/autopay/"


# --- известията от PayPal ----------------------------------------------------------

def verify(body: bytes, headers) -> bool:
    """PayPal сам потвърждава подписа на известието (verify-webhook-signature)."""
    if not configured():
        return False
    get = lambda name: headers.get(name) or headers.get(name.lower()) or ""
    needed = ["PAYPAL-AUTH-ALGO", "PAYPAL-CERT-URL", "PAYPAL-TRANSMISSION-ID", "PAYPAL-TRANSMISSION-SIG", "PAYPAL-TRANSMISSION-TIME"]
    if not all(get(h) for h in needed):
        return False
    try:
        event = json.loads(body)
        reply = _call("POST", "/v1/notifications/verify-webhook-signature", {
            "auth_algo": get("PAYPAL-AUTH-ALGO"), "cert_url": get("PAYPAL-CERT-URL"),
            "transmission_id": get("PAYPAL-TRANSMISSION-ID"), "transmission_sig": get("PAYPAL-TRANSMISSION-SIG"),
            "transmission_time": get("PAYPAL-TRANSMISSION-TIME"), "webhook_id": _env("PAYPAL_WEBHOOK_ID"),
            "webhook_event": event})
    except (BillingError, ValueError):
        return False
    return reply.get("verification_status") == "SUCCESS"


def handle_webhook(body: bytes, headers) -> str:
    """Обработва едно известие. Връща какво е направено (за дневника)."""
    if not verify(body, headers):
        raise BillingError("грешен подпис", 401)
    event = json.loads(body)
    kind, resource = event.get("event_type", ""), event.get("resource") or {}
    with _db() as con:
        try:
            con.execute("INSERT INTO billing_events(id, type, at) VALUES(?, ?, ?)", (event.get("id"), kind, time.time()))
        except sqlite3.IntegrityError:
            return "повторено известие — пропуснато"
    if kind.startswith("BILLING.SUBSCRIPTION."):
        sub = resource
    elif kind == "PAYMENT.SALE.COMPLETED" and resource.get("billing_agreement_id"):
        sub = _call("GET", f"/v1/billing/subscriptions/{resource['billing_agreement_id']}")   # подновяване
    else:
        return f"{kind}: не се ползва"
    user_ref = sub.get("custom_id")
    user_id = int(user_ref) if str(user_ref or "").isdigit() else None
    if user_id is None:
        with _db() as con:
            row = con.execute("SELECT user_id FROM billing WHERE subscription_id = ?", (sub.get("id"),)).fetchone()
        user_id = row["user_id"] if row else None
    if user_id is None:
        return f"{kind}: няма такъв профил"
    return f"{kind}: профил {user_id} → {_apply(user_id, sub)}"
