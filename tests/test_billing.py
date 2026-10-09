"""Плащанията през Creem — без истински заявки: API-то на Creem се подменя,
известията се подписват с тестова тайна."""
import hashlib
import hmac
import json
import time

import pytest

from core import auth, billing

ТАЙНА = "whsec_test"


@pytest.fixture
def среда(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "a.sqlite")
    стойности = {"CREEM_API_KEY": "creem_test_x", "CREEM_WEBHOOK_SECRET": ТАЙНА, "CREEM_TEST_MODE": "1",
                 "ARCHISTUDIO_PUBLIC_URL": "https://archistudio.example"}
    monkeypatch.setattr(auth, "_env", lambda name: стойности.get(name, ""))
    цени = auth.pricing()
    for p in цени["plans"]:
        if p["monthly"]:
            p["creem"] = {"month": f"prod_{p['id']}M", "year": f"prod_{p['id']}Y"}
    monkeypatch.setattr(auth, "pricing", lambda: цени)
    _, знак = auth.register("klient@primer.bg", "parola-za-proba")
    return auth.user_id_for(знак)


class ФалшивCreem:
    """Подменя billing._call: пази заявките и връща каквото е заредено."""
    def __init__(self, monkeypatch, плащане=None):
        self.заявки, self.плащане = [], плащане or {}
        monkeypatch.setattr(billing, "_call", self)

    def __call__(self, метод, път, тяло=None):
        self.заявки.append((метод, път, тяло))
        if (метод, път) == ("POST", "/checkouts"):
            return {"id": "ch_new", "checkout_url": "https://checkout.creem.io/ch_new"}
        if път.startswith("/checkouts?"):
            return self.плащане
        if (метод, път) == ("POST", "/customers/billing"):
            return {"customer_portal_link": "https://creem.io/portal/cust_1"}
        raise AssertionError(път)


def известие(събитие, тайна=ТАЙНА):
    тяло = json.dumps(събитие).encode()
    return billing.handle_webhook(тяло, hmac.new(тайна.encode(), тяло, hashlib.sha256).hexdigest())


def след(дни):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + 86400 * дни))


def test_страницата_за_плащане_се_прави_на_сървъра(среда, monkeypatch):
    creem = ФалшивCreem(monkeypatch)
    assert billing.checkout_url(среда, "klient@primer.bg", "pro", "year", "SAVE20") == "https://checkout.creem.io/ch_new"
    метод, път, тяло = creem.заявки[0]
    assert (метод, път) == ("POST", "/checkouts")
    assert тяло["product_id"] == "prod_proY" and тяло["metadata"]["user_id"] == str(среда)
    assert тяло["customer"]["email"] == "klient@primer.bg" and тяло["discount_code"] == "SAVE20"
    assert тяло["success_url"] == "https://archistudio.example/upload?paid=pro"
    with pytest.raises(billing.BillingError):
        billing.checkout_url(среда, "klient@primer.bg", "free", "month")         # безплатният не се плаща
    with pytest.raises(billing.BillingError):
        billing.checkout_url(среда, "klient@primer.bg", "pro", "week")


def test_без_продукт_плащането_не_е_настроено(среда):
    for p in auth.pricing()["plans"]:
        if p["monthly"]:
            p["creem"] = {}
    with pytest.raises(billing.BillingError) as грешка:
        billing.checkout_url(среда, "klient@primer.bg", "pro", "month")
    assert грешка.value.code == 503


def test_потвърждението_се_проверява_в_creem(среда, monkeypatch):
    плащане = {"id": "ch_1", "status": "completed", "metadata": {"user_id": "999", "plan": "max"},
               "product": {"id": "prod_maxM"}, "customer": {"id": "cust_1", "email": "klient@primer.bg"},
               "subscription": {"id": "sub_1", "status": "active", "current_period_end_date": след(30)}}
    ФалшивCreem(monkeypatch, плащане)
    with pytest.raises(billing.BillingError) as грешка:
        billing.confirm(среда, "ch_1")                                         # чуждо плащане — не
    assert грешка.value.code == 403 and auth.usage(среда)["plan"] == "free"
    ФалшивCreem(monkeypatch, {**плащане, "metadata": {"user_id": str(среда)}, "status": "pending"})
    with pytest.raises(billing.BillingError):
        billing.confirm(среда, "ch_1")                                         # незавършено — не
    ФалшивCreem(monkeypatch, {**плащане, "metadata": {"user_id": str(среда)}})
    assert billing.confirm(среда, "ch_1") == "max"
    sub = billing.subscription(среда)
    assert sub["subscription_id"] == "sub_1" and sub["customer_id"] == "cust_1" and billing.is_active(sub)
    for лош in ("../../products", "ch_1/../x", "sub_1"):
        with pytest.raises(billing.BillingError):
            billing.confirm(среда, лош)
    assert billing.portal_url(среда) == "https://creem.io/portal/cust_1"


def test_известията_водят_плана(среда, monkeypatch):
    ФалшивCreem(monkeypatch)
    известие({"id": "evt_a", "eventType": "checkout.completed", "object": {
        "metadata": {"user_id": str(среда)}, "product": {"id": "prod_proM"}, "customer": {"id": "cust_1"},
        "subscription": {"id": "sub_2", "status": "active"}}})
    assert auth.usage(среда)["plan"] == "pro"
    прекратен = {"id": "evt_b", "eventType": "subscription.scheduled_cancel", "object": {
        "id": "sub_2", "status": "scheduled_cancel", "product": {"id": "prod_proM"}, "customer": {"id": "cust_1"},
        "current_period_end_date": след(10)}}                                 # без metadata — по абонамента
    известие(прекратен)
    сега = auth.usage(среда)
    assert сега["plan"] == "pro" and сега["until"] > time.time()             # до края на платения период
    assert "повторено" in известие(прекратен)
    известие({"id": "evt_c", "eventType": "subscription.paid", "object": {
        "id": "sub_2", "status": "active", "product": "prod_maxY", "customer": "cust_1"}})   # и само с ID-та
    assert auth.usage(среда)["plan"] == "max" and auth.usage(среда)["until"] is None
    известие({"id": "evt_d", "eventType": "subscription.expired", "object": {
        "id": "sub_2", "status": "expired", "product": {"id": "prod_maxY"}, "customer": {"id": "cust_1"}}})
    assert auth.usage(среда)["plan"] == "free" and not billing.is_active(billing.subscription(среда))


def test_по_имейла_когато_няма_друго(среда, monkeypatch):
    ФалшивCreem(monkeypatch)
    известие({"id": "evt_e", "eventType": "subscription.active", "object": {
        "id": "sub_3", "status": "active", "product": {"id": "prod_maxM"},
        "customer": {"id": "cust_9", "email": "KLIENT@primer.bg"}}})
    assert auth.usage(среда)["plan"] == "max"
    assert "няма такъв профил" in известие({"id": "evt_f", "eventType": "subscription.active", "object": {
        "id": "sub_x", "product": {"id": "prod_maxM"}, "customer": {"id": "cust_x", "email": "drug@primer.bg"}}})


def test_неподписано_известие_се_отказва(среда, monkeypatch):
    ФалшивCreem(monkeypatch)
    събитие = {"id": "evt_x", "eventType": "subscription.active", "object": {
        "id": "sub_9", "status": "active", "product": {"id": "prod_maxM"}, "metadata": {"user_id": str(среда)}}}
    with pytest.raises(billing.BillingError) as грешка:
        известие(събитие, тайна="whsec_drugo")
    assert грешка.value.code == 401
    with pytest.raises(billing.BillingError):
        billing.handle_webhook(json.dumps(събитие).encode(), None)
    assert auth.usage(среда)["plan"] == "free"
