"""`read.py` отвън: кодове за изход и съобщения, без нито една мрежова заявка.

Доставчикът се подменя. Проверява се, че приложението не пада с
traceback, когато ИИ не е на разположение или върне неизползваем план —
точно това, което става в деня, в който кредитът в AI Studio свърши.
"""
import json

import pytest

import read
from providers.base import ProviderError
from tests.test_providers import MINIMAL_PLAN, FakeProvider, make_png


class Отказващ(FakeProvider):
    def __init__(self, kind, **kwargs):
        super().__init__("{}", **kwargs)
        self.kind = kind

    def _call(self, images, prompt):
        self.calls += 1
        raise ProviderError("402 RESOURCE_EXHAUSTED. Your prepayment credits are depleted.",
                            kind=self.kind)

    def check(self):
        raise ProviderError("402 RESOURCE_EXHAUSTED", kind=self.kind)


def _подмени(monkeypatch, provider):
    monkeypatch.setattr(read, "get_provider", lambda *a, **k: provider)


def test_свършеният_кредит_дава_съвет_а_не_traceback(tmp_path, monkeypatch, capsys):
    _подмени(monkeypatch, Отказващ("quota", use_cache=False))
    код = read.main([str(make_png(tmp_path / "p.png")), "-o", str(tmp_path / "out")])
    assert код == 2
    грешка = capsys.readouterr().err
    assert "RESOURCE_EXHAUSTED" in грешка
    assert "aistudio.google.com" in грешка and "plan.json" in грешка


def test_проверката_при_свършен_кредит(monkeypatch, capsys):
    _подмени(monkeypatch, Отказващ("quota", use_cache=False))
    assert read.main(["--check"]) == 2
    assert "Грешка" in capsys.readouterr().err


def test_план_без_мащаб_не_пада(tmp_path, monkeypatch, capsys):
    """Стени без нито един размер и без --area: ясен отказ и суровият отговор
    остава за преглед."""
    без_размери = dict(MINIMAL_PLAN, measurements=[])
    _подмени(monkeypatch, FakeProvider(json.dumps(без_размери), use_cache=False))
    out = tmp_path / "out"
    код = read.main([str(make_png(tmp_path / "p.png")), "-o", str(out)])
    assert код == 1
    assert (out / "raw-plan.json").exists()
    assert not (out / "plan.json").exists()
    assert "--area" in capsys.readouterr().err


def test_липсващ_файл(tmp_path, monkeypatch):
    _подмени(monkeypatch, FakeProvider("{}", use_cache=False))
    assert read.main([str(tmp_path / "няма.png")]) == 2


@pytest.mark.parametrize("вид", ["auth", "model", "temporary", "response", "config"])
def test_всеки_вид_грешка_има_съвет(вид):
    from providers.base import СЪВЕТ

    assert СЪВЕТ.get(вид)
