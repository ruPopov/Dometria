"""Промо кодовете: 100 % — планът без плащане, за срок; веднъж на профил."""
import time

import pytest

from core import auth, promo


@pytest.fixture
def среда(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "a.sqlite")
    monkeypatch.setattr(promo, "PROMO_PATH", tmp_path / "promo.json")
    promo.save([{"code": "ARCHI100", "percent": 100, "plans": ["pro", "max"], "months": None, "max_uses": 2, "expires": None},
                {"code": "SAMOPRO", "percent": 100, "plans": ["pro"], "months": 3, "max_uses": None, "expires": None},
                {"code": "STARO", "percent": 100, "plans": [], "months": 1, "max_uses": None, "expires": "2020-01-01"},
                {"code": "MINUS20", "percent": 20, "plans": [], "months": None, "max_uses": None, "expires": None}])
    ids = []
    for i in range(3):
        _, знак = auth.register(f"k{i}@primer.bg", "parola-za-proba")
        ids.append(auth.user_id_for(знак))
    return ids


def test_код_100_дава_плана_без_плащане(среда):
    аз = среда[0]
    assert promo.check("archi100", "max", "year", аз)["free"]                 # без значение главни/малки
    резултат = promo.redeem(аз, "ARCHI100", "max", "year")
    assert auth.usage(аз)["plan"] == "max"
    assert 360 * 86400 < резултат["until"] - time.time() < 370 * 86400         # годишно — 12 месеца
    with pytest.raises(promo.PromoError, match="Вече"):
        promo.redeem(аз, "ARCHI100", "pro", "month")                          # веднъж на профил


def test_ограниченията_на_кода(среда):
    with pytest.raises(promo.PromoError, match="Няма"):
        promo.check("ГРЕШЕН", "pro", "month")
    with pytest.raises(promo.PromoError, match="изтекъл"):
        promo.check("STARO", "pro", "month")
    with pytest.raises(promo.PromoError, match="само за"):
        promo.check("SAMOPRO", "max", "month")
    with pytest.raises(promo.PromoError, match="отстъпка"):
        promo.redeem(среда[0], "MINUS20", "pro", "month")                    # 20 % — към плащане, не безплатно
    promo.redeem(среда[0], "ARCHI100", "pro", "month")
    promo.redeem(среда[1], "ARCHI100", "pro", "month")
    with pytest.raises(promo.PromoError, match="докрай"):
        promo.redeem(среда[2], "ARCHI100", "pro", "month")                    # max_uses: 2


def test_промо_планът_изтича(среда):
    аз = среда[0]
    promo.redeem(аз, "SAMOPRO", "pro", "month")
    assert auth.usage(аз)["plan"] == "pro"
    auth.set_plan(аз, "pro", until=time.time() - 1)                           # срокът мина
    assert auth.usage(аз)["plan"] == "free"
