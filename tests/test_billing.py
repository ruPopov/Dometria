"""Плащанията през PayPal — без истински заявки: API-то на PayPal се подменя
(и проверката на известията, която при PayPal прави самият PayPal)."""
import json
import time

import pytest

from core import auth, billing


@pytest.fixture
def среда(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "a.sqlite")
    стойности = {"PAYPAL_CLIENT_ID": "id_x", "PAYPAL_CLIENT_SECRET": "secret_x", "PAYPAL_WEBHOOK_ID": "WH-1",
                 "PAYPAL_MODE": "sandbox", "ARCHISTUDIO_PUBLIC_URL": "https://archistudio.example"}
    monkeypatch.setattr(auth, "_env", lambda name: стойности.get(name, ""))
    цени = auth.pricing()
    for p in цени["plans"]:
        if p["monthly"]:
            p["paypal"] = {"month": f"P-{p['id'].upper()}M", "year": f"P-{p['id'].upper()}Y"}
    monkeypatch.setattr(auth, "pricing", lambda: цени)
    _, знак = auth.register("klient@primer.bg", "parola-za-proba")
    return auth.user_id_for(знак)


class ФалшивPayPal:
    """Подменя billing._call: пази заявките и връща каквото е заредено."""
    def __init__(self, monkeypatch, абонамент=None, проверка="SUCCESS"):
        self.заявки, self.абонамент, self.проверка = [], абонамент or {}, проверка
        monkeypatch.setattr(billing, "_call", self)

    def __call__(self, метод, път, тяло=None):
        self.заявки.append((метод, път, тяло))
        if път == "/v1/billing/subscriptions" and метод == "POST":
            return {"id": "I-NEW", "status": "APPROVAL_PENDING"}
        if път.startswith("/v1/billing/subscriptions/"):
            return self.абонамент
        if път == "/v1/notifications/verify-webhook-signature":
            return {"verification_status": self.проверка}
        raise AssertionError(път)


ЗАГЛАВКИ = {"PAYPAL-AUTH-ALGO": "SHA256withRSA", "PAYPAL-CERT-URL": "https://api.paypal.com/cert",
            "PAYPAL-TRANSMISSION-ID": "t1", "PAYPAL-TRANSMISSION-SIG": "sig", "PAYPAL-TRANSMISSION-TIME": "2026-10-09T10:00:00Z"}


def известие(събитие, заглавки=ЗАГЛАВКИ):
    return billing.handle_webhook(json.dumps(събитие).encode(), заглавки)


def test_абонаментът_се_създава_на_сървъра(среда, monkeypatch):
    pp = ФалшивPayPal(monkeypatch)
    assert billing.create_subscription(среда, "klient@primer.bg", "pro", "year", "en") == "I-NEW"
    метод, път, тяло = pp.заявки[0]
    assert (метод, път) == ("POST", "/v1/billing/subscriptions")
    assert тяло["plan_id"] == "P-PROY" and тяло["custom_id"] == str(среда)
    assert тяло["subscriber"]["email_address"] == "klient@primer.bg"
    assert тяло["application_context"]["shipping_preference"] == "NO_SHIPPING"
    assert тяло["application_context"]["locale"] == "en-GB"
    with pytest.raises(billing.BillingError):
        billing.create_subscription(среда, "klient@primer.bg", "free", "month")    # безплатният не се плаща


def test_заместителят_на_плана_не_е_план(среда):
    for p in auth.pricing()["plans"]:
        if p["monthly"]:
            p["paypal"] = {"month": "P-...", "year": "P-..."}
    with pytest.raises(billing.BillingError) as грешка:
        billing.create_subscription(среда, "klient@primer.bg", "pro", "month")
    assert грешка.value.code == 503


def test_потвърждението_се_проверява_в_paypal(среда, monkeypatch):
    чужд = {"id": "I-1", "status": "ACTIVE", "plan_id": "P-MAXM", "custom_id": "999"}
    ФалшивPayPal(monkeypatch, чужд)
    with pytest.raises(billing.BillingError) as грешка:
        billing.confirm(среда, "I-1")                                        # чужд абонамент — не
    assert грешка.value.code == 403 and auth.usage(среда)["plan"] == "free"
    ФалшивPayPal(monkeypatch, {**чужд, "custom_id": str(среда), "status": "APPROVAL_PENDING"})
    with pytest.raises(billing.BillingError):
        billing.confirm(среда, "I-1")                                        # неодобрен — не
    ФалшивPayPal(monkeypatch, {**чужд, "custom_id": str(среда), "subscriber": {"payer_id": "PAYER1"},
                               "billing_info": {"next_billing_time": "2026-11-09T10:00:00Z"}})
    assert billing.confirm(среда, "I-1") == "max"
    sub = billing.subscription(среда)
    assert sub["subscription_id"] == "I-1" and sub["customer_id"] == "PAYER1" and billing.is_active(sub)
    with pytest.raises(billing.BillingError):
        billing.confirm(среда, "../../oauth")                                # лош номер


def test_известията_водят_плана(среда, monkeypatch):
    ФалшивPayPal(monkeypatch)
    известие({"id": "WH-a", "event_type": "BILLING.SUBSCRIPTION.ACTIVATED", "resource": {
        "id": "I-2", "status": "ACTIVE", "plan_id": "P-PROM", "custom_id": str(среда)}})
    assert auth.usage(среда)["plan"] == "pro"
    спрян = {"id": "WH-b", "event_type": "BILLING.SUBSCRIPTION.CANCELLED", "resource": {
        "id": "I-2", "status": "CANCELLED", "plan_id": "P-PROM",
        "billing_info": {"next_billing_time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 86400 * 10))}}}
    известие(спрян)
    сега = auth.usage(среда)
    assert сега["plan"] == "pro" and сега["until"] > time.time()            # до края на платения период
    assert "повторено" in известие(спрян)
    известие({"id": "WH-c", "event_type": "BILLING.SUBSCRIPTION.SUSPENDED", "resource": {
        "id": "I-2", "status": "SUSPENDED", "plan_id": "P-PROM"}})           # по номера на абонамента
    assert auth.usage(среда)["plan"] == "free"


def test_подновяването_минава_през_абонамента(среда, monkeypatch):
    ФалшивPayPal(monkeypatch, {"id": "I-3", "status": "ACTIVE", "plan_id": "P-MAXY", "custom_id": str(среда)})
    известие({"id": "WH-d", "event_type": "PAYMENT.SALE.COMPLETED", "resource": {"billing_agreement_id": "I-3"}})
    assert auth.usage(среда)["plan"] == "max"


def test_непотвърдено_известие_се_отказва(среда, monkeypatch):
    ФалшивPayPal(monkeypatch, проверка="FAILURE")
    събитие = {"id": "WH-x", "event_type": "BILLING.SUBSCRIPTION.ACTIVATED", "resource": {
        "id": "I-9", "status": "ACTIVE", "plan_id": "P-MAXM", "custom_id": str(среда)}}
    for заглавки in (ЗАГЛАВКИ, {}):
        with pytest.raises(billing.BillingError) as грешка:
            известие(събитие, заглавки)
        assert грешка.value.code == 401
    assert auth.usage(среда)["plan"] == "free"
