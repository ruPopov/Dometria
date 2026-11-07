"""Пощата на mail.<домейна>: писмата (core/webmail.py) и адресите (core/mail_web.py).

Кутията е в паметта (webmail.MemoryStore) — същото поведение като IMAP, без
пощенски сървър. Входът е с админ профил, както в истинската поща."""
import email
import email.policy
import http.client
import json
import os
import threading
from email.message import EmailMessage

import pytest

import server
from core import admin, auth, webmail

ДОМЕЙН = "dometria.test"


@pytest.fixture
def база(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "accounts.sqlite")
    admin._fails.clear()
    return tmp_path


@pytest.fixture
def кутия(monkeypatch, база):
    monkeypatch.setenv("MAIL_ADDRESS", "support@dometria.app")
    s = webmail.MemoryStore()
    monkeypatch.setattr(webmail, "_store", s)
    return s


# --- писмата ------------------------------------------------------------------------

def test_html_на_чуждо_писмо_е_безопасен():
    чист, махнати = webmail.clean(
        '<p onclick="x()">Здравей<script>alert(1)</script></p><img src="https://t.example/p.gif">'
        '<a href="javascript:alert(1)">а</a><a href="data:text/html,x">б</a><iframe src="https://x.example"></iframe>'
        '<div style="background:url(https://t.example/x.png)">в</div><table><tr><td style="color:#5b3df5">г</td></tr></table>',
        images=False)
    for лошо in ("script", "onclick", "javascript", "data:text", "iframe", "t.example"):
        assert лошо not in чист, лошо
    assert махнати == 1                                         # снимката от чужд адрес чака разрешение
    assert "color:#5b3df5" in чист and "<table>" in чист        # оформлението на бюлетините остава
    assert 'target="_blank"' in webmail.clean('<a href="https://dometria.app">x</a>')[0]
    assert "t.example" in webmail.clean('<img src="https://t.example/p.gif">', images=True)[0]


def _с_файл() -> bytes:
    msg = EmailMessage()
    msg["From"] = "=?utf-8?b?0JzQsNGA0LjRjw==?= <maria@primer.bg>"
    msg["To"] = "support@dometria.app"
    msg["Subject"] = "=?utf-8?q?=D0=9E=D1=84=D0=B5=D1=80=D1=82=D0=B0?="
    msg.set_content("Ето офертата.")
    msg.add_alternative('<p>Ето <b>офертата</b>.</p><img src="cid:logo@primer">', subtype="html")
    msg.get_payload()[1].add_related(b"\x89PNG\r\n", maintype="image", subtype="png", cid="<logo@primer>")
    msg.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="оферта.pdf")
    return msg.as_bytes(policy=email.policy.SMTP)


def test_писмо_с_файл_и_вградена_снимка():
    raw = _с_файл()
    d = webmail.detail(raw, folder="INBOX", uid=7, flags=set(), arrived=0)
    assert d["from"] == {"name": "Мария", "address": "maria@primer.bg"} and d["subject"] == "Оферта"
    assert "/api/attachment?id=INBOX/7&amp;part=" in d["html"] and "cid:" not in d["html"]
    assert [a["name"] for a in d["attachments"]] == ["оферта.pdf"]          # вградената снимка не е „файл“
    данни, име, вид = webmail.attachment(raw, d["attachments"][0]["part"])
    assert (данни, име, вид) == (b"%PDF-1.4", "оферта.pdf", "application/pdf")
    ред = webmail.summary(raw, folder="INBOX", uid=7, flags={"\\Seen"}, arrived=0, size=len(raw))
    assert ред["snippet"] == "Ето офертата." and ред["attachments"] and ред["seen"]


def test_върнатото_писмо_показва_причината_не_оригинала():
    """Отказът носи оригинала като приложение — показва се обяснението и защо."""
    from email.message import EmailMessage as M
    оригинал = M()
    оригинал["Subject"] = "Нова парола"
    оригинал.set_content("текст")
    оригинал.add_alternative("<h1>Нова парола</h1>", subtype="html")
    отказ = M()
    отказ["From"] = "MAILER-DAEMON@planty-care.eu"
    отказ["Subject"] = "Undelivered Mail Returned to Sender"
    отказ.set_content("This is the mail system at host planty-care.eu.\n\nI'm sorry to have to inform you...")
    отказ.make_mixed()
    отказ.set_param("report-type", "delivery-status")
    отказ.set_type("multipart/report")
    доклад = M()
    доклад.set_type("message/delivery-status")
    блок1, блок2 = M(), M()
    блок1["Reporting-MTA"] = "dns; planty-care.eu"
    блок2["Final-Recipient"] = "rfc822; ana@abv.bg"
    блок2["Action"] = "failed"
    блок2["Status"] = "5.7.1"
    блок2["Diagnostic-Code"] = "smtp; 550 5.7.1 Service unavailable; client [37.63.122.228] blocked using zen.ni.bg"
    доклад.set_payload([блок1, блок2])
    отказ.attach(доклад)
    приложено = M()
    приложено.set_type("message/rfc822")
    приложено.set_payload([оригинал])
    отказ.attach(приложено)
    raw = отказ.as_bytes(policy=email.policy.SMTP)
    d = webmail.detail(raw, folder="INBOX", uid=9, flags=set(), arrived=0)
    assert "This is the mail system" in d["html"] and "Нова парола</h1>" not in d["html"]
    assert d["bounce"][0]["recipient"] == "ana@abv.bg" and d["bounce"][0]["status"] == "5.7.1"
    assert "черен списък" in d["bounce"][0]["explain"]
    файл = d["attachments"][0]
    assert файл["type"] == "message/rfc822" and файл["name"].endswith(".eml")
    приложеното = email.message_from_bytes(webmail.attachment(raw, файл["part"])[0], policy=email.policy.default)
    assert приложеното["Subject"] == "Нова парола"                  # .eml е самото оригинално писмо


def test_писмо_само_с_текст_става_четим_html():
    html = webmail.text_to_html("Вижте https://dometria.app/?a=1&b=2\n> цитат <script>")
    assert '<a href="https://dometria.app/?a=1&amp;b=2"' in html and '<span class="q">&gt; цитат &lt;script&gt;</span>' in html


def test_папките_списъкът_и_търсенето(кутия):
    папки = {f["id"]: f for f in кутия.folders()}
    assert list(папки)[:2] == ["INBOX", "Starred"] and папки["INBOX"]["unread"] == 2 and папки["Junk"]["total"] == 1
    редове = кутия.listing("INBOX")["messages"]
    assert [r["subject"] for r in редове][0] == "Въпрос за плана Макс"   # най-новото отгоре
    assert кутия.listing("INBOX", q="чертежа")["total"] == 1
    assert кутия.listing("INBOX", only="unread")["total"] == 2
    assert [r["subject"] for r in кутия.listing("Starred")["messages"]] == ["Чертежът ми не се разчита"]


def test_отваряне_маркира_прочетено_и_спира_проследяването(кутия):
    ред = next(r for r in кутия.listing("INBOX")["messages"] if r["subject"].startswith("Ново плащане"))
    писмо = кутия.message("INBOX", ред["uid"])
    assert писмо["remote_images"] == 1 and "creem.io/pixel" not in писмо["html"] and "<script" not in писмо["html"]
    assert "creem.io/pixel" in кутия.message("INBOX", ред["uid"], images=True)["html"]
    нов = next(r for r in кутия.listing("INBOX")["messages"] if not r["seen"])
    кутия.message("INBOX", нов["uid"])
    assert кутия.folders()[0]["unread"] == 1


def test_пращане_с_копие_скрито_копие_и_файл(кутия):
    webmail.save_settings({"name": "Екипът на Dometria", "signature": "<p>Поздрави</p><script>x</script>"})
    assert "script" not in webmail.settings()["signature"]
    ред = next(r for r in кутия.listing("INBOX")["messages"] if r["subject"] == "Въпрос за плана Макс")
    отговор = кутия.send({"to": ["Мария <maria.petrova@primer.bg>"], "cc": "ivan@primer.bg", "bcc": ["shef@primer.bg"],
                          "subject": "Re: Въпрос за плана Макс", "html": "<p>Здравейте!</p><img src=x onerror=alert(1)>",
                          "attachments": [{"name": "ценоразпис.pdf", "type": "application/pdf", "data": "JVBERi0xLjQ="}],
                          "in_reply_to": "<a@primer.bg>", "references": "<a@primer.bg>", "reply_to_id": ред["id"]})
    msg, получатели = кутия.sent[0]
    assert получатели == ["maria.petrova@primer.bg", "ivan@primer.bg", "shef@primer.bg"]
    assert msg["From"] == "Екипът на Dometria <support@dometria.app>" and msg["In-Reply-To"] == "<a@primer.bg>"
    assert "onerror" not in msg.get_body(("html",)).get_content()
    assert [p.get_filename() for p in msg.iter_attachments()] == ["ценоразпис.pdf"]
    копие = кутия.message("Sent", int(отговор["id"].split("/")[1]))
    assert копие["bcc"] == [{"name": "", "address": "shef@primer.bg"}]       # скритото копие се вижда само в „Изпратени“
    assert кутия.listing("INBOX")["messages"][0]["answered"]


def test_писмото_излиза_в_темата(кутия, monkeypatch):
    """Получателят вижда писмото в рамката на темата: логото, подписът, връзките."""
    monkeypatch.setenv("ARCHISTUDIO_PUBLIC_URL", "https://dometria.app")
    webmail.save_settings({"name": "Dometria", "signature": "<p>Екипът на Dometria</p>", "theme": "dometria"})
    кутия.send({"to": ["a@primer.bg"], "subject": "Добре дошли", "html": "<p>Здравейте, <a href='https://dometria.app'>влезте</a>.</p>"})
    msg = кутия.sent[0][0]
    html = msg.get_body(("html",)).get_content()
    текст = msg.get_body(("plain",)).get_content()
    assert "https://dometria.app/assets/email/logo-on-indigo.png" in html and "Екипът на Dometria" in html
    assert "<title>Добре дошли</title>" in html and "Здравейте, влезте." in html.split("</div>")[0]   # скритият ред за прегледа
    assert 'style="color:#274aff' in html                       # стиловете са в таговете — за Gmail и Outlook
    for профил in ("ic-site.png", "ic-discord.png", "ic-instagram.png", "ic-tiktok.png", "ic-youtube.png",
                   "https://www.instagram.com/_dometria", "https://www.tiktok.com/@dometria_", "https://www.youtube.com/@dometria-app"):
        assert профил in html, профил                           # иконките на профилите долу
    assert "-- \nDometria\nЕкипът на Dometria\nsupport@dometria.app" in текст
    кутия.send({"to": ["a@primer.bg"], "subject": "Кратко", "html": "<p>Да.</p>", "theme": "plain"})
    обикновено = кутия.sent[1][0].get_body(("html",)).get_content()
    assert "<table" not in обикновено and "Да." in обикновено
    # в „Изпратени“ логото се вижда веднага — то е от нашия сайт, не следи никого
    копие = кутия.message("Sent", int(кутия.listing("Sent")["messages"][1]["uid"]))
    assert "logo-on-indigo.png" in копие["html"] and копие["remote_images"] == 0
    assert "Добре дошли" not in копие["html"]                    # <title> не излиза като текст над писмото


def test_черновата_пази_темата_без_рамката(кутия):
    uid = кутия.save_draft({"to": ["a@primer.bg"], "subject": "Чернова", "html": "<p>Текст</p>", "theme": "light"})
    чернова = кутия.message("Drafts", uid)
    assert чернова["theme"] == "light" and "<table" not in чернова["html"]
    assert webmail.save_settings({"theme": "zla-tema"})["theme"] == "dometria"      # непозната тема не се приема


def test_грешен_адрес_и_без_получател(кутия):
    with pytest.raises(webmail.MailError):
        кутия.send({"to": ["не е адрес"], "subject": "x", "html": "x"})
    with pytest.raises(webmail.MailError):
        кутия.send({"to": [], "subject": "x", "html": "x"})
    msg, получатели = webmail.compose({"to": ["a@primer.bg"], "subject": "x\nBcc: zli@primer.bg", "html": "x"})
    assert msg["Bcc"] is None and получатели == ["a@primer.bg"]   # нов ред в темата не става нов заглавен ред


def test_препращане_с_файловете(кутия):
    ред = next(r for r in кутия.listing("INBOX")["messages"] if r["attachments"])
    писмо = кутия.message("INBOX", ред["uid"])
    кутия.send({"to": ["drug@primer.bg"], "subject": "Fwd: " + писмо["subject"], "html": "<p>Виж</p>",
                "forward": ред["id"], "forward_parts": [a["part"] for a in писмо["attachments"]]})
    assert [p.get_filename() for p in кутия.sent[0][0].iter_attachments()] == ["cherteg-apartament.pdf"]


def test_изхвърлената_чернова_не_отива_в_кошчето(кутия):
    uid = кутия.save_draft({"to": [], "subject": "Недовършено", "html": "<p>…</p>"})
    assert кутия.delete([f"Drafts/{uid}"]) == [] and кутия.listing("Trash")["total"] == 0


def test_чернова_се_заменя_и_изчезва_при_пращане(кутия):
    uid = кутия.save_draft({"to": ["a@primer.bg"], "subject": "Чернова", "html": "<p>1</p>"})
    uid = кутия.save_draft({"to": ["a@primer.bg"], "subject": "Чернова", "html": "<p>12</p>"}, replaces=uid)
    assert кутия.listing("Drafts")["total"] == 1 and кутия.message("Drafts", uid)["html"].count("12") == 1
    кутия.send({"to": ["a@primer.bg"], "subject": "Чернова", "html": "<p>12</p>", "draft_uid": uid})
    assert кутия.listing("Drafts")["total"] == 0


def test_архив_кошче_и_изпразване(кутия):
    ред = кутия.listing("INBOX")["messages"][0]
    нови = кутия.move([ред["id"]], "Archive")
    архивирано = кутия.listing("Archive")["messages"][0]
    assert нови == [архивирано["id"]]                              # за „Отмени“ — къде е отишло
    assert webmail._uidset(b"3:5,9") == [3, 4, 5, 9]
    кутия.delete([архивирано["id"]])                              # от архива — в кошчето
    в_кошчето = кутия.listing("Trash")["messages"][0]
    кутия.delete([в_кошчето["id"]])                               # от кошчето — завинаги
    assert кутия.listing("Trash")["total"] == 0
    кутия.empty("Junk")
    assert кутия.listing("Junk")["total"] == 0
    with pytest.raises(webmail.MailError):
        кутия.empty("INBOX")
    with pytest.raises(webmail.MailError):
        кутия.move([ред["id"]], "../etc")


# --- по HTTP, през server.py ------------------------------------------------------

@pytest.fixture(scope="module")
def поща(tmp_path_factory):
    папка = tmp_path_factory.mktemp("mail")
    стари = auth.DB_PATH, webmail._store, os.environ.get("ARCHISTUDIO_PUBLIC_URL")
    auth.DB_PATH = папка / "accounts.sqlite"
    os.environ["ARCHISTUDIO_PUBLIC_URL"] = f"https://{ДОМЕЙН}"
    admin._fails.clear()
    admin.set_admin("shef@primer.bg", "dulga-admin-parola")
    webmail._store = webmail.MemoryStore()
    httpd = server.http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_port
    httpd.shutdown()
    auth.DB_PATH, webmail._store = стари[0], стари[1]
    if стари[2] is None:
        os.environ.pop("ARCHISTUDIO_PUBLIC_URL", None)
    else:
        os.environ["ARCHISTUDIO_PUBLIC_URL"] = стари[2]


def заявка(port, method, path, data=None, headers=None, host=f"mail.{ДОМЕЙН}"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    тяло = json.dumps(data).encode() if data is not None else None
    заглавия = {"Host": host, **({"Content-Type": "application/json"} if data is not None else {}), **(headers or {})}
    conn.request(method, path, body=тяло, headers=заглавия)
    отговор = conn.getresponse()
    out = (отговор.status, dict(отговор.getheaders()), отговор.read())
    conn.close()
    return out


@pytest.fixture(scope="module")
def влязъл(поща):
    status, заглавия, _ = заявка(поща, "POST", "/api/login", {"email": "shef@primer.bg", "password": "dulga-admin-parola"})
    assert status == 200
    бисквитка = заглавия["Set-Cookie"]
    assert "HttpOnly" in бисквитка and "SameSite=Strict" in бисквитка
    return {"Cookie": бисквитка.split(";")[0]}


def test_без_вход_няма_нищо(поща):
    status, заглавия, _ = заявка(поща, "GET", "/")
    assert status == 302 and заглавия["Location"] == "/login"
    assert заявка(поща, "GET", "/login")[0] == 200
    assert заявка(поща, "GET", "/api/folders")[0] == 401
    assert заявка(поща, "POST", "/api/login", {"email": "shef@primer.bg", "password": "greshna"})[0] == 401


def test_пощата_е_само_на_своя_адрес(поща, влязъл):
    assert заявка(поща, "GET", "/api/folders", headers=влязъл, host=ДОМЕЙН)[0] != 200     # сайтът не я знае
    status, _, тяло = заявка(поща, "GET", "/api/folders", headers=влязъл)
    assert status == 200 and json.loads(тяло)["folders"][0]["name"] == "Входящи"


def test_писмата_и_файлът_по_http(поща, влязъл):
    _, _, тяло = заявка(поща, "GET", "/api/messages?folder=INBOX", headers=влязъл)
    ред = next(r for r in json.loads(тяло)["messages"] if r["attachments"])
    _, _, тяло = заявка(поща, "GET", f"/api/message?id={ред['id']}", headers=влязъл)
    писмо = json.loads(тяло)
    status, заглавия, данни = заявка(поща, "GET", писмо["attachments"][0]["url"], headers=влязъл)
    assert status == 200 and данни.startswith(b"%PDF")
    assert заглавия["Content-Type"] == "application/octet-stream" and заглавия["Content-Disposition"].startswith("attachment")
    assert заглавия["Content-Security-Policy"].startswith("sandbox")       # HTML файл не може да изпълни нищо


def test_post_само_от_пощата_и_само_json(поща, влязъл):
    assert заявка(поща, "POST", "/api/flags", {"ids": ["INBOX/1"], "seen": True},
                  headers={**влязъл, "Origin": "https://zlo.example"})[0] == 403
    conn = http.client.HTTPConnection("127.0.0.1", поща, timeout=30)
    conn.request("POST", "/api/flags", body="ids=INBOX/1", headers={"Host": f"mail.{ДОМЕЙН}", **влязъл,
                                                                   "Content-Type": "application/x-www-form-urlencoded"})
    assert conn.getresponse().status == 415
    conn.close()
    assert заявка(поща, "POST", "/api/move", {"ids": ["INBOX/1"], "to": "Nowhere"}, headers=влязъл)[0] == 404


def test_изход(поща):
    _, заглавия, _ = заявка(поща, "POST", "/api/login", {"email": "shef@primer.bg", "password": "dulga-admin-parola"})
    сесия = {"Cookie": заглавия["Set-Cookie"].split(";")[0]}
    assert заявка(поща, "POST", "/api/logout", {}, headers=сесия)[0] == 200
    assert заявка(поща, "GET", "/api/folders", headers=сесия)[0] == 401
