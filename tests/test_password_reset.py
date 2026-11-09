"""Забравена парола (core/password_reset.py): писмото, връзката, новата парола."""
import http.client
import json
import os
import threading
import time

import pytest

import server
from core import auth, password_reset


@pytest.fixture
def база(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "accounts.sqlite")
    monkeypatch.setenv("ARCHISTUDIO_APP_URL", "https://app.dometria.app")
    monkeypatch.setenv("ARCHISTUDIO_PUBLIC_URL", "https://dometria.app")
    monkeypatch.setenv("MAIL_ADDRESS", "support@dometria.app")
    password_reset._sent.clear()
    auth._fails.clear()
    писма = []
    monkeypatch.setattr(password_reset, "_send", lambda до, тема, html, текст: писма.append((до, тема, html, текст)))
    auth.register("ana@primer.bg", "stara-parola-1", "Ана")
    return писма


def _знак(писмо) -> str:
    return писмо[3].split("/reset?t=")[1].split()[0]


def test_писмото_е_в_темата_с_голям_бутон(база):
    password_reset.request("Ana@Primer.bg", "1.2.3.4", "bg")
    до, тема, html, текст = база[0]
    # писмата са на английски за всички, дори от българската страница (email_codes.ПИСМАТА)
    assert до == "ana@primer.bg" and тема == "Reset your Dometria password"
    знак = _знак(база[0])
    assert f"https://app.dometria.app/reset?t={знак}" in html and "Set a new password" in html
    assert "Hi Ана," in html and "logo-on-indigo.png" in html and "ic-instagram.png" in html
    assert знак not in (auth.DB_PATH.read_bytes().decode("latin-1"))           # в базата — само отпечатъкът
    password_reset.request("ana@primer.bg", "1.2.3.4", "en")
    assert база[1][1] == "Reset your Dometria password" and "Set a new password" in база[1][2]
    assert "from floor plan to a furnished 3D home" in база[1][2]


def test_без_профил_няма_писмо_и_няма_разлика(база):
    password_reset.request("nikoi@primer.bg", "1.2.3.4")
    assert база == []
    with pytest.raises(auth.AuthError):
        password_reset.request("не е имейл", "1.2.3.4")


def test_най_много_три_писма_на_час(база):
    for _ in range(5):
        password_reset.request("ana@primer.bg", "1.2.3.4")
    assert len(база) == 3                                                  # тихо — без грешка
    for i in range(password_reset.PER_IP - 5):                             # до 10 от един адрес (с петте горе)
        password_reset.request(f"x{i}@primer.bg", "1.2.3.4")
    with pytest.raises(auth.AuthError) as грешка:                         # единайсетата — спира
        password_reset.request("ana@primer.bg", "1.2.3.4")
    assert грешка.value.code == 429


def test_новата_парола_и_изход_навсякъде(база):
    _, стара_сесия = auth.login("ana@primer.bg", "stara-parola-1")
    password_reset.request("ana@primer.bg", "1.2.3.4")
    знак = _знак(база[0])
    assert password_reset.check(знак) == {"email": "ana@primer.bg"}
    with pytest.raises(auth.AuthError):
        password_reset.reset(знак, "kratka")
    профил, сесия = password_reset.reset(знак, "nova-parola-2")
    assert профил["email"] == "ana@primer.bg" and auth.user_for(сесия)
    assert auth.user_for(стара_сесия) is None                              # старите сесии излизат
    assert auth.login("ana@primer.bg", "nova-parola-2")[1]
    with pytest.raises(auth.AuthError):
        auth.login("ana@primer.bg", "stara-parola-1")
    with pytest.raises(auth.AuthError) as грешка:                         # връзката е еднократна
        password_reset.reset(знак, "treta-parola-3")
    assert грешка.value.code == 410


def test_изтекла_и_счупена_връзка(база, monkeypatch):
    password_reset.request("ana@primer.bg", "1.2.3.4")
    знак = _знак(база[0])
    сега = time.time()
    monkeypatch.setattr(password_reset.time, "time", lambda: сега + password_reset.TTL + 1)
    with pytest.raises(auth.AuthError) as грешка:
        password_reset.check(знак)
    assert грешка.value.code == 410
    for лош in ("", "x" * 200, "несъществуващ"):
        with pytest.raises(auth.AuthError):
            password_reset.check(лош)


# --- през server.py -----------------------------------------------------------------

@pytest.fixture(scope="module")
def сайт(tmp_path_factory):
    папка = tmp_path_factory.mktemp("reset")
    стари = auth.DB_PATH, password_reset._send, {k: os.environ.get(k) for k in ("ARCHISTUDIO_APP_URL", "ARCHISTUDIO_PUBLIC_URL")}
    auth.DB_PATH = папка / "accounts.sqlite"
    os.environ["ARCHISTUDIO_APP_URL"] = ""
    os.environ["ARCHISTUDIO_PUBLIC_URL"] = ""
    auth._fails.clear()
    password_reset._sent.clear()
    писма = []
    password_reset._send = lambda до, тема, html, текст: писма.append((до, тема, html, текст))
    auth.register("bob@primer.bg", "stara-parola-1")
    auth.register("karl@primer.bg", "parola-na-karl")
    httpd = server.http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port, писма
    httpd.shutdown()
    auth.DB_PATH, password_reset._send = стари[0], стари[1]
    for k, v in стари[2].items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def заявка(port, method, path, data=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    тяло = json.dumps(data).encode() if data is not None else None
    conn.request(method, path, body=тяло, headers={**({"Content-Type": "application/json"} if data is not None else {}),
                                                   "Cookie": "lang=bg", **(headers or {})})
    отговор = conn.getresponse()
    out = (отговор.status, dict(отговор.getheaders()), отговор.read())
    conn.close()
    return out


def test_страниците_и_адресите(сайт):
    port, писма = сайт
    status, _, тяло = заявка(port, "GET", "/reset")
    assert status == 200 and "Нова парола" in тяло.decode()
    assert заявка(port, "POST", "/api/auth/forgot", {"email": "nikoi@primer.bg"})[0] == 200    # същото като с профил
    assert заявка(port, "POST", "/api/auth/forgot", {"email": "bob@primer.bg"})[0] == 200 and len(писма) == 1
    знак = _знак(писма[0])
    status, _, тяло = заявка(port, "GET", f"/api/auth/reset?t={знак}")
    assert status == 200 and json.loads(тяло) == {"email": "bob@primer.bg"}
    status, заглавия, _ = заявка(port, "POST", "/api/auth/reset", {"t": знак, "password": "nova-parola-2"})
    assert status == 200 and заглавия["Set-Cookie"].startswith(auth.COOKIE + "=")          # влиза веднага
    assert заявка(port, "GET", f"/api/auth/reset?t={знак}")[0] == 410


def test_опитите_за_вход_се_броят_по_истинския_адрес(сайт):
    """Зад Apache всички идват от 127.0.0.1 — без X-Forwarded-For осем грешни
    пароли от един човек спираха входа за всички."""
    port, _ = сайт
    for _ in range(auth.MAX_FAILS):
        заявка(port, "POST", "/api/auth/login", {"email": "karl@primer.bg", "password": "greshna"},
               headers={"X-Forwarded-For": "5.5.5.5"})
    assert заявка(port, "POST", "/api/auth/login", {"email": "karl@primer.bg", "password": "greshna"},
                  headers={"X-Forwarded-For": "5.5.5.5"})[0] == 429
    status, _, _ = заявка(port, "POST", "/api/auth/login", {"email": "karl@primer.bg", "password": "parola-na-karl"},
                          headers={"X-Forwarded-For": "6.6.6.6"})
    assert status == 200
