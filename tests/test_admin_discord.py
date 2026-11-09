"""Съобщенията от бота през админ панела (core/admin_discord.py, раздел „Discord“).

Ботът е подменен: тук се проверява какво му се праща, какво се пази в
историята (без съдържанието на файловете), редакцията и триенето, и че HTTP
пътищата са само за влезлия администратор — големите заявки (с файловете) също."""
import http.client
import json
import threading

import pytest

import server
from core import admin, admin_discord, admin_web, auth, discord


@pytest.fixture
def бот(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "accounts.sqlite")
    admin._fails.clear()
    admin.set_admin("shef@primer.bg", "dulga-admin-parola")
    заявки = []

    def фалшив(път, тяло, timeout=15):
        заявки.append((път, тяло, timeout))
        if път == "/admin/meta":
            return {"guild": {"name": "Dometria"}, "bot": {"name": "Dometria", "avatar": ""},
                    "channels": [{"id": "111", "name": "news", "category": ""}], "roles": [], "emojis": []}
        if път in ("/admin/send", "/admin/edit"):
            if not тяло.get("content") and not тяло.get("embeds"):
                raise discord.DiscordError("Съобщението е празно.", 502)
            return {"id": "999", "channel": тяло["channel"], "channel_name": "news", "url": "https://discord.com/channels/1/111/999"}
        return {"ok": True}

    monkeypatch.setattr(discord, "_bot", фалшив)
    return заявки


def test_пратено_редактирано_изтрито(бот):
    кой = {"email": "shef@primer.bg"}
    отговор = admin_discord.send(кой, {"channel": "111", "content": "# Здравей", "files": [{"name": "a.png", "data": "QUJD"}],
                                       "непознато": "не минава"})
    път, тяло, timeout = бот[-1]
    assert път == "/admin/send" and timeout >= 60 and "непознато" not in тяло and тяло["files"][0]["data"] == "QUJD"
    [пост] = admin_discord.posts()
    assert пост["id"] == отговор["post"] and пост["admin"] == "shef@primer.bg" and пост["message_id"] == "999"
    assert пост["payload"]["files"] == [{"name": "a.png"}]               # съдържанието на файла не се пази

    admin_discord.edit(кой, пост["id"], {"channel": "чужд", "content": "# Ново"})
    път, тяло, _ = бот[-1]
    assert път == "/admin/edit" and тяло["message"] == "999" and тяло["channel"] == "111"   # каналът е този на съобщението
    [пост] = admin_discord.posts()
    assert пост["edited_at"] and пост["payload"]["content"] == "# Ново" and пост["payload"]["files"] == [{"name": "a.png"}]

    admin_discord.delete(кой, пост["id"])
    assert бот[-1][0] == "/admin/delete" and admin_discord.posts()[0]["deleted_at"]
    with pytest.raises(admin.AdminError):
        admin_discord.edit(кой, пост["id"], {"content": "пак"})


def test_грешките_на_бота_стигат_до_панела(бот):
    with pytest.raises(admin.AdminError, match="празно"):
        admin_discord.send({"email": "a"}, {"channel": "111", "content": ""})
    with pytest.raises(admin.AdminError, match="канал"):
        admin_discord.send({"email": "a"}, {"content": "без канал"})
    assert admin_discord.posts() == []


def test_http_само_за_администратора(бот, monkeypatch, tmp_path):
    monkeypatch.setattr(auth, "site_url", lambda: "https://primer.bg")
    monkeypatch.setattr(server, "PLANS_DIR", tmp_path / "plans")
    httpd = server.http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                                   server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def заявка(method, path, body=None, cookie=""):
        c = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=10)
        h = {"Host": "admin.primer.bg", "Content-Type": "application/json", "Cookie": cookie}
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        return r.status, dict(r.getheaders()), r.read()

    try:
        assert заявка("GET", "/api/discord/meta")[0] == 401
        голямо = json.dumps({"channel": "111", "content": "x", "files": [{"name": "a", "data": "A" * 40000}]})
        assert заявка("POST", "/api/discord/send", голямо)[0] == 413        # без вход — само малки заявки
        status, h, _ = заявка("POST", "/api/login", json.dumps({"email": "shef@primer.bg", "password": "dulga-admin-parola"}))
        бисквитка = h["Set-Cookie"].split(";")[0]
        status, h, тяло = заявка("GET", "/api/discord/meta", cookie=бисквитка)
        assert status == 200 and json.loads(тяло)["channels"][0]["name"] == "news"
        assert "img-src 'self' data: https:" in h["Content-Security-Policy"]
        status, _, тяло = заявка("POST", "/api/discord/send", голямо, cookie=бисквитка)
        assert status == 200 and json.loads(тяло)["post"]
        status, _, тяло = заявка("GET", "/api/discord/posts", cookie=бисквитка)
        assert len(json.loads(тяло)["posts"]) == 1
        assert заявка("POST", "/api/discord/posts/1/delete", "{}", cookie=бисквитка)[0] == 200
    finally:
        httpd.shutdown()


def test_панелът_има_раздела():
    html = (admin_web.WEB / "index.html").read_text(encoding="utf-8")
    js = (admin_web.WEB / "assets" / "admin.js").read_text(encoding="utf-8")
    assert 'href="#/discord"' in html and "/assets/discord.css" in html
    assert "import { renderDiscord } from './discord.js';" in js and "'#/discord': 'discord'" in js
