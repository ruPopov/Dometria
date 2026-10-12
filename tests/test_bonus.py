"""Подарените генерирания: над месечния лимит, без срок; отнемането — първо от тях."""
import time

import pytest

from core import auth


@pytest.fixture
def профил(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "accounts.sqlite")
    auth._fails.clear()
    auth.register("ana@primer.bg", "dulga-parola-1")
    return 1


def test_подарените_се_харчат_след_лимита_и_не_изтичат(профил):
    лимит = auth.usage(профил)["plan_limit"]
    сега = auth.add_bonus(профил, 3)
    assert (сега["used"], сега["limit"], сега["bonus"]) == (0, лимит + 3, 3)
    for i in range(лимит):
        auth.record_generation(профил, f"p{i}")
    assert auth.usage(профил)["bonus"] == 3                       # първо месечният лимит
    сега = auth.record_generation(профил, "отгоре")
    assert (сега["used"], сега["limit"], сега["bonus"]) == (лимит + 1, лимит + 3, 2)
    auth.record_generation(профил, "a")
    auth.record_generation(профил, "b")
    with pytest.raises(auth.AuthError) as грешка:
        auth.record_generation(профил, "c")
    assert грешка.value.code == 402
    with auth._db() as con:                                       # следващия месец: лимитът е нов, подарените — изхарчени
        con.execute("UPDATE usage_log SET at = at - 40 * 86400")
    assert (auth.usage(профил)["used"], auth.usage(профил)["limit"]) == (0, лимит)


def test_остатъкът_от_подарените_минава_в_следващия_месец(профил):
    auth.add_bonus(профил, 5)
    with auth._db() as con:
        con.execute("UPDATE usage_log SET at = at - 40 * 86400")
    assert auth.usage(профил)["bonus"] == 5 and auth.usage(профил)["limit"] == auth.usage(профил)["plan_limit"] + 5


def test_отнемането_първо_от_подарените_после_от_месеца(профил):
    лимит = auth.usage(профил)["plan_limit"]
    auth.add_bonus(профил, 1)
    отнети, сега = auth.take_generations(профил, 1 + лимит + 10)  # повече от наличното
    assert отнети == 1 + лимит and сега["bonus"] == 0 and сега["used"] == сега["limit"] == лимит
    assert auth.usage_history(профил) == []                      # отнетите не са „генерирания“ в историята
    with pytest.raises(auth.AuthError):
        auth.record_generation(профил, "x")
    with pytest.raises(auth.AuthError):
        auth.add_bonus(профил, 0)
