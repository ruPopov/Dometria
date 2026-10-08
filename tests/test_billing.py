"""Плащанията през Creem — без истински заявки: известията се подписват
тук със същия таен ключ, а заявката за страница за плащане се подменя."""
import hashlib
import hmac
import json

import pytest

from core import auth, billing

ТАЕН = "whsec_проба"


@pytest.fixture
def среда(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "a.sqlite")
    стойности = {"CREEM_API_KEY": "creem_test_x", "CREEM_WEBHOOK_SECRET": ТАЕН, "CREEM_TEST_MODE": "1",
                 "ARCHISTUDIO_PUBLIC_URL": "https://archistudio.example"}
    monkeypatch.setattr(auth, "_env", lambda name: стойности.get(name, ""))
    цени = auth.pricing()
    for p in цени["plans"]:
        if p["monthly"]:
            p["creem"] = {"month": f"prod_{p['id']}_m", "year": f"prod_{p['id']}_y"}
    monkeypatch.setattr(auth, "pricing", lambda: цени)
    _, знак = auth.register("klient@primer.bg", "parola-za-proba")
    return auth.user_id_for(знак)


def изпрати(събитие: dict, подпис: str | None = None) -> str:
    тяло = json.dumps(събитие).encode()
    return billing.handle_webhook(тяло, подпис or hmac.new(ТАЕН.encode(), тяло, hashlib.sha256).hexdigest())


def test_страница_за_плащане(среда, monkeypatch):
    видяно = {}

    def пост(път, тяло):
        видяно.update(път=път, тяло=тяло, база=billing._base())
        return {"checkout_url": "https://creem.io/checkout/x"}

    monkeypatch.setattr(billing, "_post", пост)
    assert billing.checkout_url(среда, "klient@primer.bg", "pro", "year") == "https://creem.io/checkout/x"
    assert видяно["база"].startswith("https://test-api.creem.io") and видяно["път"] == "/checkouts"
    assert видяно["тяло"]["product_id"] == "prod_pro_y" and видяно["тяло"]["metadata"]["user_id"] == str(среда)
    with pytest.raises(billing.BillingError):
        billing.checkout_url(среда, "klient@primer.bg", "free", "month")         # безплатният не се плаща


def test_абонаментът_включва_и_спира_плана(среда):
    платено = {"id": "evt_1", "eventType": "subscription.active", "object": {
        "id": "sub_1", "status": "active", "product": {"id": "prod_max_m"}, "customer": {"id": "cust_1", "email": "klient@primer.bg"},
        "metadata": {"user_id": str(среда), "plan": "max"}, "current_period_end_date": "2026-11-07T00:00:00Z"}}
    изпрати(платено)
    assert auth.usage(среда)["plan"] == "max"
    assert billing.subscription(среда)["customer_id"] == "cust_1"
    assert "повторено" in изпрати(платено)                                       # едно известие — веднъж
    изпрати({"id": "evt_2", "eventType": "subscription.expired", "object": {
        "id": "sub_1", "status": "expired", "product": {"id": "prod_max_m"}, "customer": {"id": "cust_1"}}})
    assert auth.usage(среда)["plan"] == "free"                                   # по клиента, без метаданни


def test_фалшиво_известие_се_отказва(среда):
    with pytest.raises(billing.BillingError) as грешка:
        изпрати({"id": "evt_x", "eventType": "subscription.active", "object": {"metadata": {"user_id": str(среда)}}},
                подпис="0" * 64)
    assert грешка.value.code == 401 and auth.usage(среда)["plan"] == "free"
