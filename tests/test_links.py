"""Страницата с връзките: /links на сайта и links.<домейна> (за профилите в мрежите)."""
from tests.test_server import заявка, сървър  # noqa: F401 — общият сървър за пробите


def test_връзките_на_сайта_и_на_поддомейна(сървър, monkeypatch):  # noqa: F811
    from core import auth

    monkeypatch.setattr(auth, "_env", lambda name: {"ARCHISTUDIO_PUBLIC_URL": "https://dometria.test"}.get(name, ""))
    status, _, тяло = заявка(сървър, "GET", "/links?lang=bg", headers={"Host": "dometria.test"})
    assert status == 200 and "Dometria — всички връзки" in тяло.decode("utf-8")
    връзки = {"Host": "links.dometria.test"}
    status, _, тяло = заявка(сървър, "GET", "/?lang=bg", headers=връзки)       # началото на поддомейна е страницата
    текст = тяло.decode("utf-8")
    assert status == 200 and "Dometria — всички връзки" in текст
    for адрес in ("https://discord.gg/", "https://www.youtube.com/@dometria-app", "https://www.tiktok.com/@dometria_",
                  "https://www.instagram.com/_dometria"):
        assert адрес in текст
    assert заявка(сървър, "GET", "/assets/links.css", headers=връзки)[0] == 200   # стиловете — оттам
    status, headers, _ = заявка(сървър, "GET", "/catalog?q=1", headers=връзки)     # другите страници — към сайта
    assert status == 302 and headers["Location"] == "https://dometria.test/catalog?q=1"


def test_страницата_не_пази_нищо_в_браузъра():
    """Без бисквитки и без localStorage — затова и без прозореца за съгласие отгоре."""
    from pathlib import Path

    корен = Path(__file__).resolve().parent.parent / "web"
    код = (корен / "assets" / "links.js").read_text(encoding="utf-8") + (корен / "links.html").read_text(encoding="utf-8")
    for следа in ("localStorage.", "sessionStorage.", "document.cookie", "consent.js", "consent-store"):
        assert следа not in код, следа


def test_връзките_са_на_български_без_избор(сървър):  # noqa: F811
    """Без ?lang и без бисквитка — български; изборът на човека се пази."""
    from core import i18n

    assert i18n.pick(None) == "en" and i18n.pick(None, None, "bg") == "bg" and i18n.pick("lang=en", None, "bg") == "en"
    assert "всички връзки" in заявка(сървър, "GET", "/links?lang=bg")[2].decode("utf-8")
    assert "all links" in заявка(сървър, "GET", "/links?lang=en")[2].decode("utf-8")
