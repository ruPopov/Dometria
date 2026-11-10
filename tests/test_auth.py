"""Профилите: регистрация, вход, сесии, защитата и Google без ключове."""
import http.client
import json
import threading
import time

import pytest

import server
from core import auth


@pytest.fixture
def база(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "accounts.sqlite")
    auth._fails.clear()
    return tmp_path / "accounts.sqlite"


def test_паролата_не_се_пази_като_текст(база):
    профил, знак = auth.register("Ana@Primer.BG", "dulga-parola-1", "Ана")
    assert профил | {"email": "ana@primer.bg", "name": "Ана", "providers": ["password"]} == профил
    assert профил["avatar"] is None and профил["prefs"] == {"style": "modern", "units": "", "guide_dashboard": "", "guide_viewer": ""}
    сурово = база.read_bytes()
    assert b"dulga-parola-1" not in сурово and знак.encode() not in сурово   # и знакът е само отпечатък
    assert auth.user_for(знак)["email"] == "ana@primer.bg"


def test_регистрация_и_вход(база):
    auth.register("ana@primer.bg", "dulga-parola-1")
    with pytest.raises(auth.AuthError) as грешка:
        auth.register("ana@primer.bg", "друга-парола-2")
    assert грешка.value.code == 409
    профил, знак = auth.login("ANA@primer.bg", "dulga-parola-1")
    assert профил["name"] == "ana" and auth.user_for(знак)
    with pytest.raises(auth.AuthError) as грешка:
        auth.login("ana@primer.bg", "грешна-парола")
    assert грешка.value.code == 401
    with pytest.raises(auth.AuthError):
        auth.login("nyama@primer.bg", "dulga-parola-1")


@pytest.mark.parametrize("email, парола", [("не-е-имейл", "dulga-parola-1"), ("a@b.bg", "kratka")])
def test_лоши_данни(база, email, парола):
    with pytest.raises(auth.AuthError):
        auth.register(email, парола)


def test_изходът_спира_сесията(база):
    _, знак = auth.register("ana@primer.bg", "dulga-parola-1")
    auth.logout(знак)
    assert auth.user_for(знак) is None
    assert auth.user_for("измислен") is None and auth.user_for(None) is None


def test_много_грешни_опити_спират(база):
    auth.register("ana@primer.bg", "dulga-parola-1")
    for _ in range(auth.MAX_FAILS):
        with pytest.raises(auth.AuthError):
            auth.login("ana@primer.bg", "грешна-парола", ip="1.2.3.4")
    with pytest.raises(auth.AuthError) as грешка:
        auth.login("ana@primer.bg", "dulga-parola-1", ip="1.2.3.4")
    assert грешка.value.code == 429
    assert auth.login("ana@primer.bg", "dulga-parola-1", ip="5.6.7.8")      # другият адрес не е спрян


def test_пренасочването_е_само_в_сайта():
    assert auth.safe_next("/catalog") == "/catalog"
    for лош in ("//zlo.example", "https://zlo.example", "/\\\\zlo.example", None, ""):
        assert auth.safe_next(лош) == "/upload"


def test_google_без_ключове_казва_го(база, monkeypatch):
    monkeypatch.setattr(auth, "_env", lambda name: "")
    assert auth.providers() == {"google": False, "discord": False}
    with pytest.raises(auth.AuthError) as грешка:
        auth.start_url("/upload")
    assert грешка.value.code == 503 and "не е настроен" in str(грешка.value)


def test_google_с_ключове(база, monkeypatch):
    стойности = {"ARCHISTUDIO_PUBLIC_URL": "https://archistudio.example", "GOOGLE_CLIENT_ID": "id-1",
                 "GOOGLE_CLIENT_SECRET": "таен"}
    monkeypatch.setattr(auth, "_env", lambda name: стойности.get(name, ""))
    адрес = auth.start_url("/catalog")
    assert адрес.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "code_challenge_method=S256" in адрес and "таен" not in адрес
    from urllib.parse import parse_qs, urlparse
    state = parse_qs(urlparse(адрес).query)["state"][0]

    import base64
    твърдения = {"aud": "id-1", "sub": "g-42", "email": "ana@primer.bg", "email_verified": True, "name": "Ана"}
    id_token = "x." + base64.urlsafe_b64encode(json.dumps(твърдения).encode()).decode().rstrip("=") + ".y"
    monkeypatch.setattr(auth, "_post_form", lambda url, data: {"id_token": id_token})
    профил, знак, напред = auth.finish({"state": state, "code": "c"})
    assert профил | {"email": "ana@primer.bg", "name": "Ана", "providers": ["google"]} == профил and напред == "/catalog"
    assert профил["avatar"] is None          # снимката от Google не се пази
    assert auth.email_status("ana@primer.bg") == {"exists": True, "password": False, "providers": ["google"]}
    with pytest.raises(auth.AuthError):                       # същият state не става втори път
        auth.finish({"state": state, "code": "c"})


def _discord(monkeypatch, me):
    from core import discord
    monkeypatch.setattr(discord, "_bot", lambda път, тяло, timeout=15: {})    # ботът — в отделен тест
    стойности = {"ARCHISTUDIO_PUBLIC_URL": "https://dometria.example", "DISCORD_CLIENT_ID": "123", "DISCORD_CLIENT_SECRET": "таен"}
    monkeypatch.setattr(auth, "_env", lambda name: стойности.get(name, ""))
    заявки = []
    monkeypatch.setattr(auth, "_post_form", lambda url, data: заявки.append((url, data)) or {"access_token": "a-1"})
    monkeypatch.setattr(auth, "_get_json", lambda url, token: dict(me) if token == "a-1" else {})
    from urllib.parse import parse_qs, urlparse
    адрес = auth.start_url("/catalog", "discord")
    return адрес, parse_qs(urlparse(адрес).query)["state"][0], заявки


def test_discord_вход_и_свързване_по_имейла(база, monkeypatch):
    адрес, state, заявки = _discord(monkeypatch, {"id": "8001", "username": "ana", "global_name": "Ана",
                                                   "email": "Ana@Primer.bg", "verified": True})
    assert auth.providers()["discord"] and адрес.startswith("https://discord.com/oauth2/authorize?")
    assert "scope=identify+email+guilds.join" in адрес and "таен" not in адрес
    assert "redirect_uri=https%3A%2F%2Fdometria.example%2Fauth%2Fdiscord%2Fcallback" in адрес
    профил, знак, напред = auth.finish({"state": state, "code": "c"}, provider="discord")
    assert профил["email"] == "ana@primer.bg" and профил["name"] == "Ана" and профил["providers"] == ["discord"]
    assert напред == "/catalog" and auth.user_id_for(знак)
    assert заявки[0][1]["client_secret"] == "таен" and заявки[0][1]["redirect_uri"].endswith("/auth/discord/callback")
    assert auth.email_status("ana@primer.bg")["providers"] == ["discord"]
    with pytest.raises(auth.AuthError, match="Discord"):              # без парола — казва с какво се влиза
        auth.register("ana@primer.bg", "dulga-parola-1")
    # профил с парола и същия имейл — Discord се свързва с него, не прави нов
    auth.register("ivan@primer.bg", "dulga-parola-1")
    _, state, _ = _discord(monkeypatch, {"id": "8002", "username": "ivan", "email": "ivan@primer.bg", "verified": True})
    профил, _, _ = auth.finish({"state": state, "code": "c"}, provider="discord")
    assert set(профил["providers"]) == {"password", "discord"}
    # после влиза по Discord номера, дори имейлът в Discord да е сменен
    _, state, _ = _discord(monkeypatch, {"id": "8002", "username": "ivan", "email": "drug@primer.bg", "verified": True})
    assert auth.finish({"state": state, "code": "c"}, provider="discord")[0]["email"] == "ivan@primer.bg"


def test_discord_client_id_от_токена_на_бота(tmp_path, monkeypatch):
    import base64
    конфигурация = tmp_path / "config.json"
    част = base64.b64encode(b"1559131267927375942").decode().rstrip("=")
    конфигурация.write_text(json.dumps({"token": f"{част}.XyZ.tainata-na-bota"}), encoding="utf-8")
    стойности = {"DOMETRIA_BOT_CONFIG": str(конфигурация), "ARCHISTUDIO_PUBLIC_URL": "https://dometria.example"}
    monkeypatch.setattr(auth, "_env", lambda name: стойности.get(name, ""))
    assert auth.discord_client_id() == "1559131267927375942"
    assert auth.providers()["discord"] is False                          # без Client Secret — не
    стойности["DISCORD_CLIENT_SECRET"] = "s"
    assert auth.providers()["discord"] is True
    адрес = auth.start_url("/upload", "discord")
    assert "client_id=1559131267927375942" in адрес and "tainata" not in адрес
    стойности["DISCORD_CLIENT_ID"] = "123456789012345678"                  # изричният е с предимство
    assert auth.discord_client_id() == "123456789012345678"
    конфигурация.write_text("{}", encoding="utf-8")
    del стойности["DISCORD_CLIENT_ID"]
    assert auth.discord_client_id() == "" and auth.providers()["discord"] is False


def test_discord_вход_слага_в_сървъра_без_verify(база, monkeypatch):
    from core import discord
    _, state, _ = _discord(monkeypatch, {"id": "8100", "username": "maria", "email": "maria@primer.bg", "verified": True})
    заявки = []
    monkeypatch.setattr(discord, "_bot", lambda път, тяло, timeout=15: заявки.append((път, тяло)) or
                        {"role": "Free", "name": "maria", "guild": "1", "joined": True})
    профил, знак, _ = auth.finish({"state": state, "code": "c"}, provider="discord")
    assert заявки == [("/link", {"discord_id": "8100", "plan": "free", "drop": [], "access_token": "a-1"})]
    assert discord.is_linked(auth.user_id_for(знак))
    # ботът не отговаря — входът пак става, само без сървъра
    _, state, _ = _discord(monkeypatch, {"id": "8101", "username": "petar", "email": "petar@primer.bg", "verified": True})

    def счупен(път, тяло, timeout=15):
        raise discord.DiscordError("Ботът в Discord не отговаря — опитайте след малко.", 503)
    monkeypatch.setattr(discord, "_bot", счупен)
    профил, знак, _ = auth.finish({"state": state, "code": "c"}, provider="discord")
    assert профил["email"] == "petar@primer.bg" and not discord.is_linked(auth.user_id_for(знак))


def test_discord_без_потвърден_имейл_и_чужд_state(база, monkeypatch):
    _, state, _ = _discord(monkeypatch, {"id": "8003", "username": "x", "email": "x@primer.bg", "verified": False})
    with pytest.raises(auth.AuthError, match="потвърди"):
        auth.finish({"state": state, "code": "c"}, provider="discord")
    assert not auth.email_status("x@primer.bg")["exists"]
    _, state, _ = _discord(monkeypatch, {"id": "8003", "username": "x", "email": "x@primer.bg", "verified": True})
    with pytest.raises(auth.AuthError):                                   # state от Discord не става за Google
        auth.finish({"state": state, "code": "c"})


def test_таблото_на_поддомейн_дели_бисквитката(monkeypatch):
    адреси = {"ARCHISTUDIO_PUBLIC_URL": "https://dometria.app", "ARCHISTUDIO_APP_URL": "https://app.dometria.app/"}
    monkeypatch.setattr(auth, "_env", lambda name: адреси.get(name, ""))
    assert auth.cookie_domain("app.dometria.app") == auth.cookie_domain("dometria.app:443") == "dometria.app"
    assert auth.cookie_domain("192.168.100.74:8090") is None        # в домашната мрежа — само за адреса
    assert auth._callback() == "https://app.dometria.app/auth/google/callback"
    assert "; Domain=dometria.app" in auth.cookie("x", True, "dometria.app")
    assert "Domain" not in auth.cookie("x", True) and "Domain" not in auth.clear_cookie(True)
    адреси["ARCHISTUDIO_APP_URL"] = "https://studio.drug.example"    # не е поддомейн на сайта
    assert auth.cookie_domain("studio.drug.example") is None


# --- през сървъра ---------------------------------------------------------------

@pytest.fixture
def сървър(база, tmp_path):
    httpd = server.http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()


def на_български(headers: dict | None) -> dict:
    """Тестовете проверяват българския текст: сайтът е на английски по
    подразбиране, затова заявките идат с бисквитка lang=bg (ако нямат своя)."""
    headers = dict(headers or {})
    бисквитка = headers.get("Cookie", "")
    if "lang=" not in бисквитка:
        headers["Cookie"] = (бисквитка + "; " if бисквитка else "") + "lang=bg"
    return headers


def заявка(port, method, path, data=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    тяло = json.dumps(data).encode() if data is not None else None
    conn.request(method, path, body=тяло, headers={"Content-Type": "application/json", **на_български(headers)})
    отговор = conn.getresponse()
    тяло = отговор.read()
    conn.close()
    return отговор.status, dict(отговор.getheaders()), json.loads(тяло) if тяло.startswith(b"{") else тяло


@pytest.fixture
def писма(monkeypatch):
    """Писмата с кодове — тук, не по пощата (core/email_codes.py)."""
    from core import email_codes, password_reset

    кутия = []
    monkeypatch.setattr(password_reset, "_send", lambda до, тема, html, текст: кутия.append((до, тема, html, текст)))
    email_codes._писма.clear()
    return кутия


def регистрация(port, писма, данни):
    """Регистрацията през сайта: заявка → кодът от писмото → профилът и сесията."""
    import re

    status, _, отговор = заявка(port, "POST", "/api/auth/register", данни)
    assert status == 202, отговор
    код = re.search(r"\b(\d{6})\b", писма[-1][3]).group(1)
    return заявка(port, "POST", "/api/auth/verify", {"ticket": отговор["verify"]["ticket"], "code": код})


def test_целият_път_през_сървъра(сървър, писма):
    assert заявка(сървър, "POST", "/api/auth/check", {"email": "ana@primer.bg"})[2] == {"exists": False}
    status, headers, отговор = регистрация(сървър, писма,
                                           {"email": "ana@primer.bg", "password": "dulga-parola-1", "name": "Ана"})
    assert status == 201 and отговор["user"]["name"] == "Ана"
    бисквитка = headers["Set-Cookie"]
    assert "HttpOnly" in бисквитка and "SameSite=Lax" in бисквитка
    сесия = бисквитка.split(";")[0]
    assert заявка(сървър, "GET", "/api/auth/me", headers={"Cookie": сесия})[2]["user"]["email"] == "ana@primer.bg"
    assert заявка(сървър, "POST", "/api/auth/check", {"email": "ana@primer.bg"})[2]["password"] is True
    status, _, _ = заявка(сървър, "POST", "/api/auth/login", {"email": "ana@primer.bg", "password": "грешна-парола"})
    assert status == 401
    assert заявка(сървър, "POST", "/api/auth/login", {"email": "ana@primer.bg", "password": "dulga-parola-1"})[0] == 200
    status, headers, _ = заявка(сървър, "POST", "/api/auth/logout", {}, headers={"Cookie": сесия})
    assert status == 200 and "Max-Age=0" in headers["Set-Cookie"]
    assert заявка(сървър, "GET", "/api/auth/me", headers={"Cookie": сесия})[2] == {"user": None}


def test_чужд_сайт_не_може_да_вписва(сървър):
    status, _, _ = заявка(сървър, "POST", "/api/auth/register", {"email": "a@primer.bg", "password": "dulga-parola-1"},
                          headers={"Origin": "https://zlo.example"})
    assert status == 403
    status, _, _ = заявка(сървър, "POST", "/api/auth/login", None, headers={"Content-Type": "text/plain"})
    assert status == 403


def test_неналичен_доставчик_връща_към_входа(сървър, monkeypatch):
    monkeypatch.setattr(auth, "_env", lambda name: "")
    status, headers, _ = заявка(сървър, "GET", "/auth/google?next=/upload")
    assert status == 302 and headers["Location"].startswith("/login?error=")
    assert заявка(сървър, "GET", "/api/auth/providers")[2] == {"google": False, "discord": False}
    status, headers, _ = заявка(сървър, "GET", "/auth/discord?next=/upload")
    assert status == 302 and headers["Location"].startswith("/login?error=")
    assert заявка(сървър, "GET", "/auth/apple")[0] == 404


def test_бисквитката_е_secure_само_по_https(сървър, писма):
    данни = {"email": "ana@primer.bg", "password": "dulga-parola-1"}
    _, headers, _ = регистрация(сървър, писма, данни)
    assert "Secure" not in headers["Set-Cookie"]                 # домашната мрежа, http
    _, headers, _ = заявка(сървър, "POST", "/api/auth/login", данни, headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in headers["Set-Cookie"]                     # през Apache, https


def test_плановете_и_лимитът(база):
    _, знак = auth.register("ana@primer.bg", "dulga-parola-1")
    ид = auth.user_id_for(знак)
    сега = auth.usage(ид)
    assert сега["plan"] == "free" and сега["used"] == 0 and сега["limit"] >= 1
    for i in range(сега["limit"]):
        auth.record_generation(ид, f"p{i}")
    with pytest.raises(auth.AuthError) as грешка:
        auth.record_generation(ид, "отгоре")
    assert грешка.value.code == 402
    auth.set_plan(ид, "pro")
    assert auth.usage(ид)["limit"] > сега["limit"]
    auth.record_generation(ид, "с про")                     # на по-голям план — пак може
    with pytest.raises(auth.AuthError):
        auth.set_plan(ид, "несъществуващ")


def test_стар_профил_минава_на_безплатния_план(tmp_path, monkeypatch):
    import sqlite3
    база = tmp_path / "old.sqlite"
    con = sqlite3.connect(база)                       # базата отпреди плановете
    con.executescript("""CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL DEFAULT '',
        password TEXT, google_sub TEXT UNIQUE, created_at REAL NOT NULL);
        INSERT INTO users(email, created_at) VALUES('star@primer.bg', 0);""")
    con.commit(); con.close()
    monkeypatch.setattr(auth, "DB_PATH", база)
    assert auth.usage(1)["plan"] == "free"



def _профил(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "a.sqlite")
    monkeypatch.setattr(auth, "AVATAR_DIR", tmp_path / "avatars")
    auth.register("ivo@primer.bg", "дълга-парола-1", "Иво")
    with auth._db() as con:
        return con.execute("SELECT id FROM users WHERE email = ?", ("ivo@primer.bg",)).fetchone()[0]


def test_името_и_предпочитанията(tmp_path, monkeypatch):
    номер = _профил(tmp_path, monkeypatch)
    профил = auth.update_profile(номер, name="  Иво   Петров ", prefs={"style": "nordic"})
    assert профил["name"] == "Иво Петров" and профил["prefs"] == {"style": "nordic", "units": "", "guide_dashboard": "", "guide_viewer": ""}
    assert auth.update_profile(номер, prefs={"units": "сантиметри"})["prefs"]["style"] == "nordic"
    # разходките: видяна е („done“) или пак ще се покаже („“)
    assert auth.update_profile(номер, prefs={"guide_dashboard": "done"})["prefs"]["guide_dashboard"] == "done"
    assert auth.update_profile(номер, prefs={"guide_dashboard": ""})["prefs"]["guide_dashboard"] == ""
    for лошо in ({"name": ""}, {"name": "я" * 81}, {"prefs": {"style": "baroque"}}, {"prefs": {"theme": "x"}},
                 {"prefs": {"guide_viewer": "yes"}}):
        with pytest.raises(auth.AuthError):
            auth.update_profile(номер, **лошо)


def test_профилната_снимка_се_изрязва_и_чисти(tmp_path, monkeypatch):
    from io import BytesIO

    from PIL import Image

    номер = _профил(tmp_path, monkeypatch)
    буфер = BytesIO()
    снимка = Image.new("RGB", (900, 600), "red")
    exif = снимка.getexif()
    exif[0x010F] = "Апарат"                           # производител — не трябва да остане
    снимка.save(буфер, "JPEG", exif=exif)
    профил = auth.set_avatar(номер, буфер.getvalue())
    assert профил["avatar"].startswith("/api/auth/avatar?v=")
    with Image.open(auth.avatar_path(номер)) as готова:
        assert готова.format == "WEBP" and готова.size == (256, 256) and not готова.getexif()
    with pytest.raises(auth.AuthError):
        auth.set_avatar(номер, b"<svg></svg>")
    # записана, но без файл (изтрит на ръка) — без адрес, за да се покаже началната буква
    auth.avatar_path(номер).unlink()
    assert auth.update_profile(номер)["avatar"] is None
    auth.set_avatar(номер, буфер.getvalue())
    assert auth.remove_avatar(номер)["avatar"] is None and not auth.avatar_path(номер).exists()


def test_изход_отвсякъде_и_изтриване(tmp_path, monkeypatch):
    номер = _профил(tmp_path, monkeypatch)
    знаци = [auth.new_session(номер) for _ in range(3)]
    auth.record_generation(номер, "free")
    assert auth.usage_history(номер)[0]["plan"] == "free"
    assert auth.usage(номер)["resets"] > time.time()
    assert auth.logout_all(номер) >= 3 and all(auth.user_for(з) is None for з in знаци)
    auth.delete_account(номер)
    assert auth.email_status("ivo@primer.bg")["exists"] is False
    assert auth.usage_history(номер) == []
