"""Dometria Studio (studio.<домейна>): входът, адресите, защитата от вътрешни
адреси и Blender по един наведнъж."""
import base64
import hashlib
import http.client
import json
import re
import threading
import time
import urllib.error

import pytest

import server
from core import admin, auth, netguard
from core.ingest import record, web

САЙТ = "https://dometria.test"
STUDIO = {"Host": "studio.dometria.test"}


def test_само_адреси_в_интернет():
    for лош in ("http://127.0.0.1:8090/", "http://localhost/x", "http://10.0.0.5/", "http://192.168.100.1/",
                "http://169.254.169.254/latest/meta-data/", "http://[::1]/", "ftp://example.com/x", "http:///x",
                "http://0.0.0.0/", "http://100.64.0.1/", "http://example.com:99999/", "file:///etc/passwd"):
        assert netguard.public_url(лош) is False, лош
    assert netguard.public_url("http://93.184.215.14/product") is True          # публичен адрес — без DNS
    with pytest.raises(urllib.error.URLError):
        netguard.open_public("http://127.0.0.1:8090/", 2)
    with pytest.raises(urllib.error.URLError):                                 # и пренасочване навътре
        netguard._СамоНавън().redirect_request(None, None, 302, "Found", {}, "http://192.168.1.1/admin")


def test_вносът_отказва_вътрешен_адрес():
    код, отговор = web.post("/api/ingest/analyze", b'{"url": "http://127.0.0.1:8090/api/me"}')
    assert код == 400 and "интернет" in отговор["error"]
    from core.ingest.fetch import fetch_page

    assert fetch_page("http://192.168.100.74/").status.startswith("error:вътрешен")


def test_blender_по_един(monkeypatch):
    едновременно, най_много, чакащи = [0], [0], []

    def генерирай(rec_id, **_):
        едновременно[0] += 1
        най_много[0] = max(най_много[0], едновременно[0])
        чакащи.append(list(web._чакащи))
        time.sleep(0.15)
        едновременно[0] -= 1

    monkeypatch.setattr(web.pipeline, "generate", генерирай)
    нишки = [threading.Thread(target=web._генерирай, args=(f"p{i}", {})) for i in range(3)]
    for н in нишки:
        web._работещи.add(н._args[0])
        н.start()
        time.sleep(0.02)
    for н in нишки:
        н.join()
    assert най_много[0] == 1 and web._работещи == set() and web._чакащи == []
    assert any(чакащи)                                                         # другите са чакали на опашка


@pytest.fixture
def студио(tmp_path, monkeypatch):
    стари = auth.DB_PATH
    auth.DB_PATH = tmp_path / "accounts.sqlite"
    admin._fails.clear()
    monkeypatch.setattr(auth, "_env", lambda name: {"ARCHISTUDIO_PUBLIC_URL": САЙТ}.get(name, ""))
    monkeypatch.setattr(record, "PRODUCTS", tmp_path / "products")
    monkeypatch.setattr(web, "PRODUCTS", tmp_path / "products")
    admin.set_admin("shef@primer.bg", "dulga-admin-parola")
    httpd = server.http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()
    auth.DB_PATH = стари


def заявка(port, method, path, data=None, headers=None, raw=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    тяло = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    conn.request(method, path, body=тяло, headers={**STUDIO, **({"Content-Type": "application/json"} if data is not None else {}),
                                                   **(headers or {})})
    r = conn.getresponse()
    out = (r.status, dict(r.getheaders()), r.read())
    conn.close()
    return out


def test_студиото_иска_вход_и_работи_с_вноса(студио):
    port = студио
    код, заглавки, _ = заявка(port, "GET", "/")
    assert код == 302 and заглавки["Location"] == "/login"
    код, заглавки, тяло = заявка(port, "GET", "/login")
    assert код == 200 and "Dometria <em>Studio</em>" in тяло.decode()
    assert заявка(port, "GET", "/api/overview")[0] == 401
    assert заявка(port, "POST", "/api/analyze", {"url": "https://jysk.bg/x"})[0] == 401
    assert заявка(port, "GET", "/api/overview", headers={"Host": "dometria.test"})[0] == 404   # на сайта го няма

    assert заявка(port, "POST", "/api/login", {"email": "shef@primer.bg", "password": "greshna"})[0] == 401
    код, заглавки, _ = заявка(port, "POST", "/api/login", {"email": "shef@primer.bg", "password": "dulga-admin-parola"})
    assert код == 200 and заглавки["Set-Cookie"].startswith("dm_studio=") and "HttpOnly" in заглавки["Set-Cookie"]
    аз = {"Cookie": заглавки["Set-Cookie"].split(";")[0]}

    assert json.loads(заявка(port, "GET", "/api/me", headers=аз)[2])["email"] == "shef@primer.bg"
    код, _, тяло = заявка(port, "GET", "/api/overview", headers=аз)
    данни = json.loads(тяло)
    assert код == 200 and данни["history"] == [] and "sofa" in данни["categories"] and данни["category_names"]["sofa"] == "Диван"
    код, _, тяло = заявка(port, "POST", "/api/analyze", {"url": "http://192.168.100.1/"}, аз)
    assert код == 400 and "интернет" in json.loads(тяло)["error"]
    assert заявка(port, "POST", "/api/analyze", {"url": "https://jysk.bg/x"}, {**аз, "Origin": "https://evil.example"})[0] == 403
    assert заявка(port, "POST", "/api/analyze", headers={**аз, "Content-Type": "text/plain"}, raw=b"url=x")[0] == 415
    assert заявка(port, "GET", "/api/products/nyama_takav_123456", headers=аз)[0] == 404
    assert заявка(port, "GET", "/api/products/x/file/../../../server.py", headers=аз)[0] == 404

    # страницата: CSP пуска само картата на модулите (по отпечатък), без чужди скриптове
    код, заглавки, тяло = заявка(port, "GET", "/", headers=аз)
    карта = re.search(r'<script type="importmap">(.*?)</script>', тяло.decode(), re.S).group(1)
    отпечатък = base64.b64encode(hashlib.sha256(карта.encode()).digest()).decode()
    assert код == 200 and f"'sha256-{отпечатък}'" in заглавки["Content-Security-Policy"]
    assert "unsafe-inline" not in заглавки["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    assert заявка(port, "GET", "/assets/studio.js", headers=аз)[0] == 200
    assert заявка(port, "GET", "/assets/admin.css", headers=аз)[0] == 200       # общото оформление от админ панела
    assert заявка(port, "GET", "/lib/three.module.js", headers=аз)[0] == 200
    assert заявка(port, "GET", "/lib/jsm/loaders/GLTFLoader.js", headers=аз)[0] == 200
    assert заявка(port, "GET", "/lib/../server.py", headers=аз)[0] == 404

    assert заявка(port, "POST", "/api/logout", {}, аз)[0] == 200
    assert заявка(port, "GET", "/api/overview", headers=аз)[0] == 401


def test_файловете_на_продукта_са_в_студиото(tmp_path, monkeypatch):
    monkeypatch.setattr(record, "PRODUCTS", tmp_path)
    monkeypatch.setattr(web, "PRODUCTS", tmp_path)
    rec = record.ProductRecord(id="jysk_proba_abc123", source_url="https://jysk.bg/proba", name="Проба",
                               images=[{"path": str(tmp_path / "jysk_proba_abc123" / "source" / "1.jpg"), "view": "primary"}])
    rec.save()
    (tmp_path / rec.id / "source").mkdir()
    (tmp_path / rec.id / "source" / "1.jpg").write_bytes(b"\xff\xd8")
    код, данни = web.get(f"/api/products/{rec.id}")
    assert код == 200 and данни["images"][0]["url"] == f"/api/products/{rec.id}/file/source/1.jpg"
    assert web.get(данни["images"][0]["url"])[0] == 200
    ред = web.overview()["history"][0]
    assert ред["thumb"] == f"/api/products/{rec.id}/file/source/1.jpg" and ред["busy"] is False
