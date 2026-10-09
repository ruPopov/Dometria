"""Плащанията през Stripe — без истински заявки: известията се подписват
тук със същата тайна, а заявките към API-то на Stripe се подменят."""
import hashlib
import hmac
import json
import time

import pytest

from core import auth, billing

ТАЕН = "whsec_proba"


@pytest.fixture
def среда(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "a.sqlite")
    стойности = {"STRIPE_SECRET_KEY": "sk_test_x", "STRIPE_PUBLISHABLE_KEY": "pk_test_x", "STRIPE_WEBHOOK_SECRET": ТАЕН,
                 "ARCHISTUDIO_PUBLIC_URL": "https://archistudio.example"}
    monkeypatch.setattr(auth, "_env", lambda name: стойности.get(name, ""))
    цени = auth.pricing()
    for p in цени["plans"]:
        if p["monthly"]:
            p["stripe"] = {"month": f"price_{p['id']}_m", "year": f"price_{p['id']}_y"}
    monkeypatch.setattr(auth, "pricing", lambda: цени)
    _, знак = auth.register("klient@primer.bg", "parola-za-proba")
    return auth.user_id_for(знак)


def подпис(тяло: bytes, кога: int | None = None) -> str:
    кога = кога or int(time.time())
    return f"t={кога},v1=" + hmac.new(ТАЕН.encode(), f"{кога}.".encode() + тяло, hashlib.sha256).hexdigest()


def изпрати(събитие: dict, заглавка: str | None = None) -> str:
    тяло = json.dumps(събитие).encode()
    return billing.handle_webhook(тяло, заглавка or подпис(тяло))


def test_сесия_с_параметрите_от_checkout_studio(среда, monkeypatch):
    видяно = {}

    def повикай(метод, път, параметри=None):
        видяно.update(метод=метод, път=път, параметри=параметри)
        return {"client_secret": "cs_test_secret"}

    monkeypatch.setattr(billing, "_call", повикай)
    assert billing.checkout_session(среда, "klient@primer.bg", "pro", "year") == "cs_test_secret"
    p = видяно["параметри"]
    assert видяно["метод"] == "POST" and видяно["път"] == "/checkout/sessions"
    assert p["ui_mode"] == "form" and p["mode"] == "subscription" and p["submit_type"] == "pay"
    assert p["billing_address_collection"] == "auto" and p["payment_method_collection"] == "always"
    assert p["phone_number_collection"] == {"enabled": False} and p["automatic_tax"] == {"enabled": False}
    assert p["tax_id_collection"] == {"enabled": True, "required": "if_supported"}
    assert p["saved_payment_method_options"] == {"payment_method_save": "enabled"}
    assert p["integration_identifier"] == "custom_embedded_web_0001"
    assert p["line_items"] == [{"price": "price_pro_y", "quantity": 1}]
    assert p["metadata"]["user_id"] == str(среда) and p["subscription_data"]["metadata"]["plan"] == "pro"
    assert p["customer_email"] == "klient@primer.bg"
    assert p["return_url"].startswith("https://archistudio.example/upload?paid=pro&session_id={CHECKOUT_SESSION_ID}")
    with pytest.raises(billing.BillingError):
        billing.checkout_session(среда, "klient@primer.bg", "free", "month")    # безплатният не се плаща


def test_заместителят_на_цената_не_е_цена(среда, monkeypatch):
    цени = auth.pricing()
    for p in цени["plans"]:
        if p["monthly"]:
            p["stripe"] = {"month": "price_...", "year": "price_..."}
    with pytest.raises(billing.BillingError) as грешка:
        billing.checkout_session(среда, "klient@primer.bg", "pro", "month")
    assert грешка.value.code == 503


def test_параметрите_се_пращат_като_форма():
    поле = dict(billing._form({"a": {"b": False}, "items": [{"price": "p", "quantity": 1}], "x": None}))
    assert поле == {"a[b]": "false", "items[0][price]": "p", "items[0][quantity]": "1"}


def test_абонаментът_включва_и_спира_плана(среда):
    изпрати({"id": "evt_1", "type": "checkout.session.completed", "data": {"object": {
        "mode": "subscription", "payment_status": "paid", "client_reference_id": str(среда), "customer": "cus_1",
        "subscription": "sub_1", "metadata": {"user_id": str(среда), "plan": "max"}}}})
    assert auth.usage(среда)["plan"] == "max"
    assert billing.subscription(среда)["customer_id"] == "cus_1" and billing.is_active(billing.subscription(среда))
    обновен = {"id": "evt_2", "type": "customer.subscription.updated", "data": {"object": {
        "id": "sub_1", "customer": "cus_1", "status": "active",
        "items": {"data": [{"price": {"id": "price_pro_m"}, "current_period_end": 1793577600}]}}}}
    изпрати(обновен)
    assert auth.usage(среда)["plan"] == "pro"                                    # по цената — смяна на плана
    assert billing.subscription(среда)["period_end"] == "2026-11-02T00:00:00Z"
    assert "повторено" in изпрати(обновен)                                       # едно известие — веднъж
    изпрати({"id": "evt_3", "type": "customer.subscription.deleted", "data": {"object": {
        "id": "sub_1", "customer": "cus_1", "status": "canceled", "items": {"data": []}}}})
    assert auth.usage(среда)["plan"] == "free"                                   # по клиента, без метаданни
    assert not billing.is_active(billing.subscription(среда))


def test_неплатената_сесия_не_включва_план(среда):
    изпрати({"id": "evt_4", "type": "checkout.session.completed", "data": {"object": {
        "mode": "subscription", "payment_status": "unpaid", "client_reference_id": str(среда),
        "metadata": {"plan": "max"}}}})
    assert auth.usage(среда)["plan"] == "free"


def test_фалшиво_или_старо_известие_се_отказва(среда):
    тяло = json.dumps({"id": "evt_x", "type": "checkout.session.completed", "data": {"object": {}}}).encode()
    for заглавка in ("t=1,v1=" + "0" * 64, подпис(тяло, int(time.time()) - 3600), None):
        with pytest.raises(billing.BillingError) as грешка:
            billing.handle_webhook(тяло, заглавка)
        assert грешка.value.code == 401
    assert auth.usage(среда)["plan"] == "free"
