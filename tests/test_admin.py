"""Админ панелът: входът (и спирането при налучкване), данните и действията с журнал."""
import time

import pytest

from core import admin, auth


@pytest.fixture
def база(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "accounts.sqlite")
    auth._fails.clear()
    admin._fails.clear()
    admin.set_admin("Shef@Primer.BG", "dulga-admin-parola")
    return tmp_path / "accounts.sqlite"


def test_вход_сесия_и_изход(база):
    профил, знак = admin.login("shef@primer.bg", "dulga-admin-parola", "1.2.3.4")
    assert профил == {"email": "shef@primer.bg"}
    assert admin.admin_for(знак)["email"] == "shef@primer.bg"
    assert знак.encode() not in база.read_bytes()                 # пази се само отпечатъкът
    admin.logout(знак)
    assert admin.admin_for(знак) is None and admin.admin_for(None) is None


def test_грешна_парола_и_спиране_при_налучкване(база):
    for _ in range(admin.MAX_FAILS):
        with pytest.raises(admin.AdminError) as грешка:
            admin.login("shef@primer.bg", "greshna", "5.5.5.5")
        assert грешка.value.code == 401
    with pytest.raises(admin.AdminError) as грешка:                # и вярната вече не минава от този адрес
        admin.login("shef@primer.bg", "dulga-admin-parola", "5.5.5.5")
    assert грешка.value.code == 429
    assert admin.login("shef@primer.bg", "dulga-admin-parola", "6.6.6.6")[1]   # друг адрес — може


def test_кратка_парола_и_смяна(база):
    with pytest.raises(admin.AdminError):
        admin.set_admin("drug@primer.bg", "kratka")
    _, знак = admin.login("shef@primer.bg", "dulga-admin-parola", "1.1.1.1")
    кой = admin.admin_for(знак)
    with pytest.raises(admin.AdminError):
        admin.change_password(кой, "greshna-stara", "nova-dulga-parola", "1.1.1.1")
    admin.change_password(кой, "dulga-admin-parola", "nova-dulga-parola", "1.1.1.1")
    assert admin.login("shef@primer.bg", "nova-dulga-parola", "1.1.1.1")[1]
    admin.logout(None, everywhere_for=кой["id"])
    assert admin.admin_for(знак) is None


def test_данните_и_действията(база):
    auth.register("ana@primer.bg", "dulga-parola-1", "Ана")
    auth.register("bob@primer.bg", "dulga-parola-1")
    auth.set_plan(2, "pro", until=time.time() - 5)                 # изтекъл промо план → Безплатен
    кой = admin.admin_for(admin.login("shef@primer.bg", "dulga-admin-parola", "1.1.1.1")[1])
    s = admin.stats()
    assert s["users"] == 2 and s["plans"]["free"] == 2 and s["paid"] == 0 and len(s["signups"]) == 30
    assert admin.users(q="ana")["total"] == 1 and admin.users(plan="pro")["total"] == 0

    след = admin.set_plan(кой, 1, "max", 30 * 86400)
    assert след["plan"] == "max" and abs(след["until"] - (time.time() + 30 * 86400)) < 5
    assert admin.users(plan="max")["users"][0]["email"] == "ana@primer.bg"
    assert admin.generations(кой, 1, 7)["bonus"] == 7
    assert admin.generations(кой, 1, -3)["change"] == -3
    with pytest.raises(admin.AdminError):
        admin.generations(кой, 1, 0)
    with pytest.raises(admin.AdminError):
        admin.set_plan(кой, 1, "gold", 0)
    with pytest.raises(admin.AdminError):
        admin.user(99)
    видове = [e["type"] for e in admin.user(1)["events"]]
    assert видове.count("generations") == 2 and "plan" in видове and "signup" in видове
    assert all(e["email"] for e in admin.activity())
