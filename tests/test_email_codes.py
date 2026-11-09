"""Кодове по имейл (core/email_codes.py): регистрация с потвърждение, двуфакторна
защита (с парола и с Google) и парола за профил, влизал само с Google."""
import base64
import json
import re
import time

import pytest

from core import auth, email_codes, password_reset
from tests.test_auth import база, заявка, сървър  # noqa: F401 — базата и сървърът на тестовете за профилите


@pytest.fixture
def писма(monkeypatch):
    кутия = []
    monkeypatch.setattr(password_reset, "_send", lambda до, тема, html, текст: кутия.append((до, тема, html, текст)))
    email_codes._писма.clear()
    return кутия


def код(писма) -> str:
    """Кодът от последното писмо — слят, „123456“, за да го разпознае пощата."""
    return re.search(r"\b(\d{6})\b", писма[-1][3]).group(1)


def сесия(headers) -> str:
    return headers["Set-Cookie"].split(";")[0]


def регистрирай(port, писма, email="ana@primer.bg", парола="dulga-parola-1") -> str:
    status, _, отговор = заявка(port, "POST", "/api/auth/register", {"email": email, "password": парола, "name": "Ана"})
    assert status == 202
    status, headers, отговор = заявка(port, "POST", "/api/auth/verify", {"ticket": отговор["verify"]["ticket"],
                                                                         "code": код(писма)})
    assert status == 201
    return сесия(headers)


def test_регистрацията_чака_кода(сървър, писма):
    status, headers, отговор = заявка(сървър, "POST", "/api/auth/register",
                                      {"email": "ana@primer.bg", "password": "dulga-parola-1", "name": "Ана"})
    assert status == 202 and "Set-Cookie" not in headers
    заявка_ = отговор["verify"]
    assert заявка_["purpose"] == "register" and заявка_["email"].endswith("@primer.bg") and "ana@" not in заявка_["email"]
    assert заявка(сървър, "POST", "/api/auth/check", {"email": "ana@primer.bg"})[2] == {"exists": False}
    assert писма[-1][0] == "ana@primer.bg" and код(писма) in писма[-1][1]          # кодът е и в темата
    status, _, отговор = заявка(сървър, "POST", "/api/auth/verify", {"ticket": заявка_["ticket"], "code": "000000"})
    assert status == 400 and "4" in отговор["error"]
    status, headers, отговор = заявка(сървър, "POST", "/api/auth/verify", {"ticket": заявка_["ticket"], "code": код(писма)})
    assert status == 201 and отговор["user"]["name"] == "Ана" and отговор["user"]["two_factor"] is False
    assert заявка(сървър, "GET", "/api/auth/me", headers={"Cookie": сесия(headers)})[2]["user"]["email"] == "ana@primer.bg"
    # кодът се ползва веднъж
    assert заявка(сървър, "POST", "/api/auth/verify", {"ticket": заявка_["ticket"], "code": код(писма)})[0] == 410


def test_пет_грешни_опита_и_нов_код(сървър, писма, monkeypatch):
    _, _, отговор = заявка(сървър, "POST", "/api/auth/register", {"email": "b@primer.bg", "password": "dulga-parola-1"})
    знак = отговор["verify"]["ticket"]
    assert заявка(сървър, "POST", "/api/auth/resend", {"ticket": знак})[0] == 429        # пауза между кодовете
    for _ in range(email_codes.ОПИТИ):
        status, _, _ = заявка(сървър, "POST", "/api/auth/verify", {"ticket": знак, "code": "111111"})
    assert status == 429
    assert заявка(сървър, "POST", "/api/auth/verify", {"ticket": знак, "code": код(писма)})[0] == 429
    monkeypatch.setattr(email_codes, "ПАУЗА", 0)
    брой = len(писма)
    assert заявка(сървър, "POST", "/api/auth/resend", {"ticket": знак})[0] == 200     # нов код — нови опити
    assert len(писма) == брой + 1
    assert заявка(сървър, "POST", "/api/auth/verify", {"ticket": знак, "code": код(писма)})[0] == 201


def test_двуфакторна_защита_с_парола(сървър, писма):
    сесия_ = регистрирай(сървър, писма)
    # включване — с код; без влизане не става
    status, _, отговор = заявка(сървър, "POST", "/api/auth/2fa", {"enable": True}, headers={"Cookie": сесия_})
    assert status == 200 and отговор["verify"]["purpose"] == "2fa-on"
    знак = отговор["verify"]["ticket"]
    assert заявка(сървър, "POST", "/api/auth/verify", {"ticket": знак, "code": код(писма)})[0] == 403
    status, _, отговор = заявка(сървър, "POST", "/api/auth/2fa", {"enable": True}, headers={"Cookie": сесия_})
    status, _, отговор = заявка(сървър, "POST", "/api/auth/verify", {"ticket": отговор["verify"]["ticket"],
                                                                     "code": код(писма)}, headers={"Cookie": сесия_})
    assert status == 200 and отговор["user"]["two_factor"] is True
    # входът вече иска код
    status, headers, отговор = заявка(сървър, "POST", "/api/auth/login", {"email": "ana@primer.bg", "password": "dulga-parola-1"})
    assert status == 202 and "Set-Cookie" not in headers and отговор["verify"]["purpose"] == "login"
    assert "вход" in писма[-1][3].lower() or "sign" in писма[-1][3].lower()
    status, headers, отговор = заявка(сървър, "POST", "/api/auth/verify", {"ticket": отговор["verify"]["ticket"],
                                                                           "code": код(писма)})
    assert status == 200 and сесия(headers)
    # грешна парола — без писмо
    брой = len(писма)
    assert заявка(сървър, "POST", "/api/auth/login", {"email": "ana@primer.bg", "password": "greshna-parola"})[0] == 401
    assert len(писма) == брой
    # изключване — също с код
    status, _, отговор = заявка(сървър, "POST", "/api/auth/2fa", {"enable": False}, headers={"Cookie": сесия(headers)})
    status, _, отговор = заявка(сървър, "POST", "/api/auth/verify", {"ticket": отговор["verify"]["ticket"],
                                                                     "code": код(писма)}, headers={"Cookie": сесия(headers)})
    assert отговор["user"]["two_factor"] is False
    assert заявка(сървър, "POST", "/api/auth/login", {"email": "ana@primer.bg", "password": "dulga-parola-1"})[0] == 200


def _google(monkeypatch, sub="g-7", email="gosho@gmail.com"):
    стойности = {"ARCHISTUDIO_PUBLIC_URL": "https://dometria.example", "GOOGLE_CLIENT_ID": "id-1", "GOOGLE_CLIENT_SECRET": "т"}
    monkeypatch.setattr(auth, "_env", lambda name: стойности.get(name, ""))
    твърдения = {"aud": "id-1", "sub": sub, "email": email, "email_verified": True, "name": "Гошо"}
    id_token = "x." + base64.urlsafe_b64encode(json.dumps(твърдения).encode()).decode().rstrip("=") + ".y"
    monkeypatch.setattr(auth, "_post_form", lambda url, data: {"id_token": id_token})
    from urllib.parse import parse_qs, urlparse
    return parse_qs(urlparse(auth.start_url("/upload")).query)["state"][0]


def test_google_профил_си_задава_парола(сървър, писма, monkeypatch):
    профил, знак, _ = auth.finish({"state": _google(monkeypatch), "code": "c"})
    assert профил["providers"] == ["google"]
    бисквитка = f"{auth.COOKIE}={знак}"
    assert заявка(сървър, "POST", "/api/auth/password", {"password": "kratka"}, headers={"Cookie": бисквитка})[0] == 400
    status, _, отговор = заявка(сървър, "POST", "/api/auth/password", {"password": "nova-parola-123"}, headers={"Cookie": бисквитка})
    assert status == 200 and set(отговор["user"]["providers"]) == {"password", "google"}
    assert писма[-1][0] == "gosho@gmail.com"                                  # писмо за сведение
    assert заявка(сървър, "POST", "/api/auth/check", {"email": "gosho@gmail.com"})[2]["password"] is True
    status, headers, _ = заявка(сървър, "POST", "/api/auth/login", {"email": "gosho@gmail.com", "password": "nova-parola-123"})
    assert status == 200
    втора = сесия(headers)
    # смяната иска сегашната парола и изписва другите устройства, не това
    assert заявка(сървър, "POST", "/api/auth/password", {"password": "oshte-edna-456"}, headers={"Cookie": бисквитка})[0] == 403
    status, _, _ = заявка(сървър, "POST", "/api/auth/password", {"password": "oshte-edna-456", "current": "nova-parola-123"},
                          headers={"Cookie": бисквитка})
    assert status == 200
    assert заявка(сървър, "GET", "/api/auth/me", headers={"Cookie": бисквитка})[2]["user"]
    assert заявка(сървър, "GET", "/api/auth/me", headers={"Cookie": втора})[2] == {"user": None}


def test_google_вход_с_двуфакторна_защита(сървър, писма, monkeypatch):
    профил, знак, _ = auth.finish({"state": _google(monkeypatch), "code": "c"})
    номер = auth.user_id_for(знак)
    with auth._db() as con:
        con.execute("UPDATE users SET two_factor = 1 WHERE id = ?", (номер,))
    state = _google(monkeypatch)
    status, headers, _ = заявка(сървър, "GET", f"/auth/google/callback?state={state}&code=c")
    assert status == 302 and "Set-Cookie" not in headers
    assert headers["Location"].startswith("/login?next=/upload#verify=")
    знак_на_заявката = headers["Location"].split("#verify=")[1]
    assert заявка(сървър, "GET", f"/api/auth/challenge?t={знак_на_заявката}")[2]["purpose"] == "login"
    status, headers, _ = заявка(сървър, "POST", "/api/auth/verify", {"ticket": знак_на_заявката, "code": код(писма)})
    assert status == 200 and сесия(headers)


def test_кодът_изтича(сървър, писма, monkeypatch):
    _, _, отговор = заявка(сървър, "POST", "/api/auth/register", {"email": "c@primer.bg", "password": "dulga-parola-1"})
    реално = time.time
    monkeypatch.setattr(time, "time", lambda: реално() + email_codes.TTL + 5)
    assert заявка(сървър, "POST", "/api/auth/verify", {"ticket": отговор["verify"]["ticket"], "code": код(писма)})[0] == 410
