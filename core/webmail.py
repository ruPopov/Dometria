"""Пощата на mail.<домейна> (core/mail_web.py) — писмата и пращането.

Кутията е support@<домейна> на този сървър: Dovecot (IMAP, 127.0.0.1:993) за
писмата, Postfix (SMTP, 127.0.0.1:25) за пращането. Влиза се с админ профилите
(core/admin.py); до самата кутия сайтът влиза с нейната парола от .env:

    MAIL_PASSWORD   паролата на кутията — deploy/mail-keys.sh я пита и записва
    MAIL_USER       потребителят в Dovecot (по подразбиране dometria)
    MAIL_ADDRESS    адресът (по подразбиране support@<домейна на сайта>)
    MAIL_NAME       името в „От“ (по подразбиране Dometria)
    MAIL_IMAP_HOST, MAIL_IMAP_PORT, MAIL_TLS_NAME   127.0.0.1, 993, planty-care.eu
    MAIL_SMTP_HOST, MAIL_SMTP_PORT                  127.0.0.1, 25
    MAIL_FAKE=1     кутия в паметта с примерни писма — за разработка и тестовете

Папките са определен списък (входящи, изпратени, чернови, архив, спам, кошче)
плюс „Със звезда“, която събира отбелязаните от входящи, архив и изпратени.
Писмото в API-то е „папка/номер“ (UID в IMAP).

HTML-ът на чуждо писмо минава през nh3 (само позволени тагове и атрибути, без
скриптове и събития); снимките от чужди адреси се махат, докато човек не
поиска да ги види — иначе подателят разбира кога е отворено писмото.
"""
from __future__ import annotations

import base64
import email
import email.policy
import html as htmlmod
import imaplib
import re
import smtplib
import ssl
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from email.message import EmailMessage, Message
from email.utils import format_datetime, formataddr, getaddresses, make_msgid, parsedate_to_datetime
from urllib.parse import quote

import nh3

from core import auth, mail_theme

FOLDERS = [("INBOX", "inbox", "Входящи"), ("Sent", "sent", "Изпратени"), ("Drafts", "drafts", "Чернови"),
           ("Archive", "archive", "Архив"), ("Junk", "junk", "Спам"), ("Trash", "trash", "Кошче")]
STARRED = "Starred"                              # събира \Flagged от тези папки
STARRED_FROM = ("INBOX", "Archive", "Sent")
NAMES = {f: n for f, _, n in FOLDERS} | {STARRED: "Със звезда"}
PAGE = 50
MAX_ATTACH = 10 * 1024 * 1024                    # общо прикачено; base64 + JSON трябва да влезе в 16 MB на Apache
MAX_RECIPIENTS = 50


class MailError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _env(name: str, default: str = "") -> str:
    return auth._env(name) or default


def address() -> str:
    домейн = re.sub(r"^https?://", "", auth.site_url()).split("/")[0] or "dometria.app"
    return _env("MAIL_ADDRESS", f"support@{домейн}")


def sender_name() -> str:
    return _env("MAIL_NAME", "Dometria")


def site() -> str:
    return auth.site_url() or "https://dometria.app"


def social() -> list[tuple[str, str, str]]:
    """Профилите в долната част на писмата — същите като в долната част на сайта."""
    return [("site", "Сайт", site()),
            ("discord", "Discord", _env("MAIL_DISCORD", "https://discord.gg/BhPX8GyD2b")),
            ("instagram", "Instagram", _env("MAIL_INSTAGRAM", "https://www.instagram.com/_dometria")),
            ("tiktok", "TikTok", _env("MAIL_TIKTOK", "https://www.tiktok.com/@dometria_")),
            ("youtube", "YouTube", _env("MAIL_YOUTUBE", "https://www.youtube.com/@dometria-app"))]


def configured() -> bool:
    return bool(_env("MAIL_FAKE") or _env("MAIL_PASSWORD"))


# --- четене на писмо ------------------------------------------------------------

def _parse(raw: bytes) -> Message:
    return email.message_from_bytes(raw, policy=email.policy.default)


def _header(msg: Message, name: str) -> str:
    try:
        return str(msg.get(name, "") or "").strip()
    except Exception:                                            # счупен заглавен ред
        return ""


def _people(msg: Message, name: str) -> list[dict]:
    стойност = _header(msg, name)
    if not стойност:
        return []
    return [{"name": n.strip().strip('"'), "address": a.strip().lower()}
            for n, a in getaddresses([стойност]) if "@" in a]


def _date(msg: Message, fallback: float) -> float:
    try:
        return parsedate_to_datetime(_header(msg, "Date")).timestamp()
    except (TypeError, ValueError, IndexError):
        return fallback


def _parts(part: Message):
    """Частите на писмото по ред — без вътрешността на приложени писма
    (message/rfc822): върнатото писмо носи оригинала, а той не е текстът на отказа."""
    yield part
    if part.get_content_type() == "message/rfc822":
        return
    if part.is_multipart():
        for вътре in part.get_payload():
            yield from _parts(вътре)


def _payload(part: Message) -> bytes:
    if part.get_content_type() == "message/rfc822":            # приложено писмо — цялото, като .eml
        вътре = part.get_payload()
        вътре = вътре[0] if isinstance(вътре, list) and вътре else вътре
        return вътре.as_bytes() if isinstance(вътре, Message) else b""
    try:
        данни = part.get_payload(decode=True)
    except Exception:
        данни = None
    return данни or b""


def _text(part: Message) -> str:
    charset = part.get_content_charset() or "utf-8"
    данни = _payload(part)
    try:
        return данни.decode(charset, errors="replace")
    except LookupError:
        return данни.decode("utf-8", errors="replace")


def _is_attachment(part: Message) -> bool:
    if part.get_content_type() == "message/rfc822":
        return True
    if part.is_multipart():
        return False
    disposition = (part.get_content_disposition() or "").lower()
    return disposition == "attachment" or bool(part.get_filename()) or \
        (part.get_content_maintype() == "image" and bool(part.get("Content-ID")))


def _bodies(msg: Message) -> tuple[str, str]:
    """(текст, html) — първите, които не са прикачени файлове."""
    текст = html = ""
    for part in _parts(msg):
        if part.is_multipart() or _is_attachment(part):
            continue
        вид = part.get_content_type()
        if вид == "text/plain" and not текст:
            текст = _text(part)
        elif вид == "text/html" and not html:
            html = _text(part)
    return текст, html


def to_text(html: str) -> str:
    """HTML → четим текст: редовете остават, таговете и излишните празни места — не."""
    html = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h[1-6]|blockquote)>", "\n", html)
    текст = htmlmod.unescape(nh3.clean(html, tags=set()))
    текст = re.sub(r"[ \t\r\f\v ]+", " ", текст)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", текст).strip()


def _snippet(msg: Message) -> str:
    текст, html = _bodies(msg)
    текст = текст or to_text(html)
    редове = [r for r in текст.splitlines() if not r.lstrip().startswith(">")]
    return re.sub(r"\s+", " ", " ".join(редове)).strip()[:180]


def summary(raw: bytes, *, folder: str, uid: int, flags: set[str], arrived: float, size: int) -> dict:
    """Редът в списъка: от кого, тема, начало на текста, кога, флагове."""
    msg = _parse(raw)
    от = _people(msg, "From")
    вид = _header(msg, "Content-Type").lower()
    return {
        "id": f"{folder}/{uid}", "folder": folder, "uid": uid,
        "from": от[0] if от else {"name": "", "address": ""},
        "to": _people(msg, "To") + _people(msg, "Cc"),
        "subject": _header(msg, "Subject"),
        "snippet": _snippet(msg),
        "date": _date(msg, arrived),
        "seen": "\\Seen" in flags, "flagged": "\\Flagged" in flags, "answered": "\\Answered" in flags,
        "draft": folder == "Drafts" or "\\Draft" in flags,
        "attachments": "multipart/mixed" in вид, "size": size,
    }


# Позволеното в HTML на чуждо писмо — оформлението на бюлетините (таблици,
# шрифтове, цветове), но нищо, което изпълнява код или праща заявки само.
TAGS = {"a", "abbr", "address", "article", "b", "big", "blockquote", "br", "caption", "center", "cite", "code",
        "col", "colgroup", "dd", "del", "div", "dl", "dt", "em", "figcaption", "figure", "font", "footer",
        "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "i", "img", "ins", "kbd", "li", "main", "mark",
        "ol", "p", "pre", "q", "s", "section", "small", "span", "strike", "strong", "sub", "sup", "table",
        "tbody", "td", "tfoot", "th", "thead", "time", "tr", "tt", "u", "ul"}
_COMMON = {"style", "align", "valign", "width", "height", "bgcolor", "dir", "title", "lang"}
ATTRIBUTES = {"*": _COMMON, "a": _COMMON | {"href", "name"}, "img": _COMMON | {"src", "alt", "border"},
              "table": _COMMON | {"cellpadding", "cellspacing", "border"},
              "td": _COMMON | {"colspan", "rowspan", "nowrap"}, "th": _COMMON | {"colspan", "rowspan", "nowrap"},
              "font": _COMMON | {"color", "face", "size"}, "col": _COMMON | {"span"},
              "ol": _COMMON | {"start", "type"}, "li": _COMMON | {"value"}}
STYLES = {"background", "background-color", "border", "border-bottom", "border-collapse", "border-color",
          "border-left", "border-radius", "border-right", "border-spacing", "border-style", "border-top",
          "border-width", "color", "display", "font", "font-family", "font-size", "font-style", "font-weight",
          "height", "letter-spacing", "line-height", "list-style", "list-style-type", "margin", "margin-bottom",
          "margin-left", "margin-right", "margin-top", "max-height", "max-width", "min-height", "min-width",
          "padding", "padding-bottom", "padding-left", "padding-right", "padding-top", "table-layout",
          "text-align", "text-decoration", "text-indent", "text-transform", "vertical-align", "white-space",
          "width", "word-break", "word-spacing"}


def clean(html: str, *, images: bool = True, cid: dict[str, str] | None = None) -> tuple[str, int]:
    """Безопасният HTML и колко снимки от чужди адреси са махнати (ако images=False)."""
    махнати = 0

    def филтър(таг: str, атрибут: str, стойност: str) -> str | None:
        nonlocal махнати
        if таг == "img" and атрибут == "src":
            if стойност.lower().startswith("cid:"):
                return (cid or {}).get(стойност[4:].strip("<>"))
            if стойност.lower().startswith(("http:", "https:", "//")):
                if стойност.startswith(site().rstrip("/") + "/assets/email/"):
                    return стойност                                # логата на темите — от нашия сайт
                if not images:
                    махнати += 1
                    return None
                return стойност
            return стойност if стойност.startswith("data:image/") else None
        if атрибут == "href" and стойност.lower().startswith("data:"):
            return None
        if атрибут == "style" and re.search(r"(?i)url\s*\(|expression|@import", стойност):
            return None                                           # фон от чужд адрес — същото като снимка
        return стойност

    чист = nh3.clean(html, tags=TAGS, attributes=ATTRIBUTES, attribute_filter=филтър,
                     url_schemes={"http", "https", "mailto", "tel", "cid", "data"},
                     link_rel="noopener noreferrer nofollow",
                     clean_content_tags={"script", "style", "title"},     # заглавието на документа не е текст на писмото
                     set_tag_attribute_values={"a": {"target": "_blank"}},
                     filter_style_properties=STYLES)
    return чист, махнати


def text_to_html(текст: str) -> str:
    """Писмо само с текст — с връзките като връзки и цитатите като цитати."""
    редове = []
    for ред in htmlmod.escape(текст).splitlines():
        ред = re.sub(r"(https?://(?:[^\s<>&]|&amp;)+)", r'<a href="\1" target="_blank" rel="noopener noreferrer nofollow">\1</a>', ред)
        редове.append(f'<span class="q">{ред}</span>' if ред.startswith("&gt;") else ред)
    return '<div class="plain">' + "<br>".join(редове) + "</div>"


# причината на човешки език — по кода в отказа
ПРИЧИНИ = [
    (r"blocked using|spamhaus|zen\.|blacklist|block ?list|listed", "Пощенският сървър на получателя отказва писма от адреса на "
     "нашия сървър — той е в черен списък (Spamhaus). Писмата трябва да минават през услуга за изпращане."),
    (r"user unknown|no such user|does not exist|unknown user|mailbox unavailable|5\.1\.1", "Такъв адрес няма — проверете дали е написан правилно."),
    (r"mailbox full|quota|over quota|5\.2\.2", "Пощенската кутия на получателя е пълна."),
    (r"PTR|reverse|rdns", "Получателят иска обратен DNS (PTR) за адреса на нашия сървър."),
    (r"SPF|DKIM|DMARC|authenticat", "Получателят не прие подписа на писмото (SPF/DKIM/DMARC)."),
    (r"timed out|connection refused|deferred|try again", "Сървърът на получателя не отговаря — ще се опита пак."),
]


def bounce(msg: Message) -> list[dict]:
    """Писмо „недоставено“ (multipart/report): до кого, какво стана и защо."""
    if msg.get_content_type() != "multipart/report":
        return []
    out = []
    for part in _parts(msg):
        if part.get_content_type() != "message/delivery-status":
            continue
        for блок in part.get_payload() if isinstance(part.get_payload(), list) else []:
            действие = str(блок.get("Action", "")).strip().lower()
            if not блок.get("Final-Recipient") or действие not in ("failed", "delayed"):
                continue
            код = re.sub(r"\s+", " ", str(блок.get("Diagnostic-Code", ""))).strip()
            код = re.sub(r"^\s*smtp;\s*", "", код, flags=re.I)
            разбираемо = next((текст for шаблон, текст in ПРИЧИНИ if re.search(шаблон, код, re.I)), "")
            out.append({"recipient": str(блок.get("Final-Recipient")).split(";")[-1].strip(),
                        "action": действие, "status": str(блок.get("Status", "")).strip(),
                        "reason": код[:500], "explain": разбираемо})
    return out


def detail(raw: bytes, *, folder: str, uid: int, flags: set[str], arrived: float, images: bool = False) -> dict:
    """Цялото писмо за четене: хората, безопасният HTML, прикачените файлове."""
    msg = _parse(raw)
    прикачени, cid = [], {}
    ид = quote(f"{folder}/{uid}", safe="/")
    for номер, part in enumerate(_parts(msg)):
        if not _is_attachment(part):
            continue
        данни = _payload(part)
        име = part.get_filename() or ("снимка" if part.get_content_maintype() == "image" else
                                      "оригиналното-писмо.eml" if part.get_content_type() == "message/rfc822" else "файл")
        адрес = f"/api/attachment?id={ид}&part={номер}"
        content_id = str(part.get("Content-ID", "")).strip().strip("<>")
        вграден = bool(content_id) and (part.get_content_disposition() or "inline") == "inline"
        if content_id:
            cid[content_id] = адрес + "&inline=1"
        if not вграден:
            прикачени.append({"part": номер, "name": име, "type": part.get_content_type(),
                              "size": len(данни), "url": адрес})
    текст, html = _bodies(msg)
    чист, махнати = clean(html, images=images, cid=cid) if html else (text_to_html(текст), 0)
    от = _people(msg, "From")
    return {
        "id": f"{folder}/{uid}", "folder": folder, "uid": uid,
        "from": от[0] if от else {"name": "", "address": ""},
        "to": _people(msg, "To"), "cc": _people(msg, "Cc"), "bcc": _people(msg, "Bcc"),
        "reply_to": _people(msg, "Reply-To"),
        "subject": _header(msg, "Subject"), "date": _date(msg, arrived),
        "html": чист, "text": текст or to_text(html), "remote_images": махнати,
        "attachments": прикачени,
        "message_id": _header(msg, "Message-ID"), "references": _header(msg, "References"),
        "in_reply_to": _header(msg, "In-Reply-To"),
        "theme": _header(msg, "X-Dometria-Theme") if _header(msg, "X-Dometria-Theme") in mail_theme.THEMES else "",
        "bounce": bounce(msg),
        "seen": True, "flagged": "\\Flagged" in flags, "answered": "\\Answered" in flags,
        "draft": folder == "Drafts" or "\\Draft" in flags,
    }


def attachment(raw: bytes, part: int) -> tuple[bytes, str, str]:
    for номер, p in enumerate(_parts(_parse(raw))):
        if номер == part and _is_attachment(p):
            име = p.get_filename() or ("original.eml" if p.get_content_type() == "message/rfc822" else "file")
            return _payload(p), име, p.get_content_type()
    raise MailError("няма такъв файл", 404)


# --- писане -----------------------------------------------------------------------

def _recipients(стойност) -> list[tuple[str, str]]:
    if isinstance(стойност, str):
        стойност = [стойност]
    хора = getaddresses([str(s) for s in (стойност or []) if str(s).strip()])
    out = []
    for име, адрес in хора:
        адрес = адрес.strip()
        if not re.fullmatch(r"[^@\s<>,;\"]+@[^@\s<>,;\"]+\.[^@\s<>,;\"]+", адрес):
            raise MailError(f"„{адрес or име}“ не е имейл адрес")
        out.append((re.sub(r"[\r\n]", " ", име).strip(), адрес))
    return out


def compose(data: dict, *, extra: list[tuple[bytes, str, str]] = (), draft: bool = False) -> tuple[EmailMessage, list[str]]:
    """Писмото от формата: до, копие, скрито копие, тема, текст (HTML), файлове.
    Връща го и всички получатели (заедно със скритото копие)."""
    до, копие, скрито = (_recipients(data.get(k)) for k in ("to", "cc", "bcc"))
    всички = [a for _, a in до + копие + скрито]
    if not всички and not draft:
        raise MailError("Добавете поне един получател.")
    if len(всички) > MAX_RECIPIENTS:
        raise MailError(f"Най-много {MAX_RECIPIENTS} получатели в едно писмо.")
    тема_на_писмото = re.sub(r"[\r\n]+", " ", str(data.get("subject") or "")).strip()[:300]
    html = str(data.get("html") or "")
    if len(html) > 2_000_000:
        raise MailError("Текстът е твърде дълъг.")
    html, _ = clean(html)

    msg = EmailMessage()
    msg["From"] = formataddr((settings()["name"], address()))
    for заглавие, хора in (("To", до), ("Cc", копие), ("Bcc", скрито)):
        if хора:
            msg[заглавие] = ", ".join(formataddr(х) for х in хора)
    msg["Subject"] = тема_на_писмото
    msg["Date"] = format_datetime(time_now())
    msg["Message-ID"] = make_msgid(domain=address().split("@")[1])
    for заглавие, ключ in (("In-Reply-To", "in_reply_to"), ("References", "references")):
        стойност = re.sub(r"[\r\n]+", " ", str(data.get(ключ) or "")).strip()
        if стойност:
            msg[заглавие] = стойност[:2000]
    настройки = settings()
    тема = str(data.get("theme") or "")
    тема = тема if тема in mail_theme.THEMES else настройки["theme"]
    текст = to_text(html)
    if draft:                                     # черновата — само тялото, рамката се слага при пращане
        msg["X-Dometria-Theme"] = тема
        msg.set_content(текст or " ")
        msg.add_alternative(html or "<p></p>", subtype="html")
    else:
        if тема != "plain":                       # в темите подписът е в рамката, не в тялото
            текст += f"\n\n-- \n{настройки['name']}\n" + (to_text(настройки["signature"]) + "\n" if настройки["signature"] else "") + address()
        msg.set_content(текст or " ")
        msg.add_alternative(mail_theme.render(тема, html, subject=тема_на_писмото, name=настройки["name"],
                                              signature=настройки["signature"], address=address(), site=site(),
                                              social=social(), preview=to_text(html)), subtype="html")

    общо = 0
    файлове = list(extra)
    for файл in data.get("attachments") or []:
        try:
            съдържание = base64.b64decode(str(файл.get("data", "")), validate=True)
        except (ValueError, TypeError, AttributeError):
            raise MailError("Файлът не се прочете — опитайте пак.")
        файлове.append((съдържание, str(файл.get("name") or "file"), str(файл.get("type") or "")))
    for съдържание, име, вид in файлове:
        общо += len(съдържание)
        if общо > MAX_ATTACH:
            raise MailError(f"Файловете са повече от {MAX_ATTACH // 1024 // 1024} MB.")
        основен, _, подвид = (вид if re.fullmatch(r"[\w.+-]+/[\w.+-]+", вид or "") else "application/octet-stream").partition("/")
        msg.add_attachment(съдържание, maintype=основен, subtype=подвид,
                           filename=re.sub(r"[\r\n/\\]", "_", име)[:200] or "file")
    return msg, всички


def time_now() -> datetime:
    return datetime.now(timezone.utc).astimezone()


def as_bytes(msg: EmailMessage) -> bytes:
    """С CRLF в края на редовете — както иска IMAP."""
    return msg.as_bytes(policy=email.policy.SMTP)


# --- кутията ------------------------------------------------------------------------

class Store:
    """Общото на кутиите: ред, писмо, файл — по суровото писмо."""

    def folders(self) -> list[dict]:
        out = []
        for папка, роля, име in FOLDERS:
            общо, непрочетени = self._count(папка)
            out.append({"id": папка, "role": роля, "name": име, "total": общо, "unread": непрочетени})
        out.insert(1, {"id": STARRED, "role": "starred", "name": NAMES[STARRED],
                       "total": sum(len(self._search(f, flagged=True)) for f in STARRED_FROM), "unread": 0})
        return out

    def listing(self, folder: str, page: int = 0, q: str = "", only: str = "") -> dict:
        папки = STARRED_FROM if folder == STARRED else (_folder(folder),)
        намерени = []
        for папка in папки:
            for uid in self._search(папка, q=q, unread=only == "unread",
                                    flagged=folder == STARRED or only == "starred"):
                намерени.append((папка, uid))
        if len(папки) == 1:                                       # _search дава най-новите първи
            част = намерени[page * PAGE:(page + 1) * PAGE]
            редове = self._summaries(папки[0], [u for _, u in част])
        else:
            редове = [r for папка in папки for r in self._summaries(папка, [u for f, u in намерени if f == папка])]
            редове.sort(key=lambda r: r["date"], reverse=True)
            редове = редове[page * PAGE:(page + 1) * PAGE]
        return {"folder": folder, "page": page, "total": len(намерени),
                "pages": max(1, -(-len(намерени) // PAGE)), "messages": редове}

    def _summaries(self, папка: str, uids: list[int]) -> list[dict]:
        редове = [summary(raw, folder=папка, uid=uid, flags=флагове, arrived=кога, size=размер)
                  for uid, флагове, кога, размер, raw in self._fetch(папка, uids, mode="partial")]
        ред = {u: i for i, u in enumerate(uids)}
        return sorted(редове, key=lambda r: ред.get(r["uid"], 0))

    def message(self, folder: str, uid: int, images: bool = False) -> dict:
        folder = _folder(folder)
        намерени = self._fetch(folder, [uid])
        if not намерени:
            raise MailError("Писмото вече го няма.", 404)
        _, флагове, кога, _, raw = намерени[0]
        if "\\Seen" not in флагове:
            self._store(folder, [uid], "+", "\\Seen")
        return detail(raw, folder=folder, uid=uid, flags=флагове, arrived=кога, images=images)

    def raw(self, folder: str, uid: int) -> bytes:
        намерени = self._fetch(_folder(folder), [uid])
        if not намерени:
            raise MailError("Писмото вече го няма.", 404)
        return намерени[0][4]

    def flags(self, ids: list[str], *, seen: bool | None = None, flagged: bool | None = None) -> None:
        for папка, uids in _group(ids).items():
            if seen is not None:
                self._store(папка, uids, "+" if seen else "-", "\\Seen")
            if flagged is not None:
                self._store(папка, uids, "+" if flagged else "-", "\\Flagged")

    def move(self, ids: list[str], target: str) -> list[str]:
        """Новите номера на преместените (за „Отмени“) — ако сървърът ги казва."""
        target = _folder(target)
        нови = []
        for папка, uids in _group(ids).items():
            if папка != target:
                нови += [f"{target}/{u}" for u in self._move(папка, uids, target)]
        return нови

    def delete(self, ids: list[str]) -> list[str]:
        """В кошчето, спама и черновите — завинаги; другаде — в кошчето (връща новите номера там)."""
        нови = []
        for папка, uids in _group(ids).items():
            if папка in ("Trash", "Junk", "Drafts"):
                self._expunge(папка, uids)
            else:
                нови += [f"Trash/{u}" for u in self._move(папка, uids, "Trash")]
        return нови

    def empty(self, folder: str) -> None:
        folder = _folder(folder)
        if folder not in ("Trash", "Junk"):
            raise MailError("Изпразва се само кошчето и спамът.")
        self._expunge(folder, self._search(folder))

    def poll(self) -> dict:
        общо, непрочетени = self._count("INBOX")
        return {"unread": непрочетени, "total": общо, "last": max(self._search("INBOX"), default=0)}

    _contacts: tuple[float, list[dict]] = (0.0, [])

    def contacts(self) -> list[dict]:
        """Адресите, на които се пише и от които идват писма — за подсказките в „До“."""
        if time.time() - self._contacts[0] < 300:
            return self._contacts[1]
        броя: dict[str, dict] = {}
        for папка, заглавия in (("Sent", ("To", "Cc")), ("INBOX", ("From",))):
            uids = sorted(self._search(папка), reverse=True)[:300]
            for *_, raw in self._fetch(папка, uids, mode="headers"):
                msg = _parse(raw)
                for човек in (ч for з in заглавия for ч in _people(msg, з)):
                    адрес = човек.get("address")
                    if not адрес or адрес == address():
                        continue
                    запис = броя.setdefault(адрес, {"name": "", "address": адрес, "count": 0})
                    запис["count"] += 3 if папка == "Sent" else 1
                    запис["name"] = запис["name"] or човек.get("name", "")
        self._contacts = (time.time(), sorted(броя.values(), key=lambda c: -c["count"])[:400])
        return self._contacts[1]

    def save_draft(self, data: dict, replaces: int | None = None) -> int:
        msg, _ = compose(data, draft=True)
        uid = self.append("Drafts", as_bytes(msg), {"\\Draft", "\\Seen"})
        if replaces:
            self._expunge("Drafts", [int(replaces)])
        return uid

    def send(self, data: dict) -> dict:
        допълнителни = []
        if data.get("forward"):                                    # файловете на препратеното писмо
            папка, _, uid = str(data["forward"]).partition("/")
            raw = self.raw(папка, int(uid))
            оставени = {int(p) for p in data.get("forward_parts") or []}
            for номер, part in enumerate(_parts(_parse(raw))):
                if номер in оставени and _is_attachment(part):
                    допълнителни.append((_payload(part), part.get_filename() or "file", part.get_content_type()))
        msg, получатели = compose(data, extra=допълнителни)
        self._submit(msg, получатели)
        uid = self.append("Sent", as_bytes(msg), {"\\Seen"})
        if data.get("reply_to_id"):
            try:
                self.flags([str(data["reply_to_id"])], seen=True)
                папка, _, номер = str(data["reply_to_id"]).partition("/")
                self._store(_folder(папка), [int(номер)], "+", "\\Answered")
            except (MailError, ValueError):
                pass
        if data.get("draft_uid"):
            self._expunge("Drafts", [int(data["draft_uid"])])
        return {"id": f"Sent/{uid}", "message_id": msg["Message-ID"]}

    # всяка кутия дава тези
    def _count(self, папка: str) -> tuple[int, int]: raise NotImplementedError
    def _search(self, папка: str, *, q: str = "", unread: bool = False, flagged: bool = False) -> list[int]:
        """Номерата на писмата — най-новите (по пристигане) първи."""
        raise NotImplementedError
    def _fetch(self, папка: str, uids: list[int], mode: str = "full") -> list[tuple]: raise NotImplementedError

    @contextmanager
    def session(self):
        """Една връзка за цялата заявка (IMAP); в паметта — нищо."""
        yield
    def _store(self, папка: str, uids: list[int], знак: str, флаг: str) -> None: raise NotImplementedError
    def _move(self, папка: str, uids: list[int], към: str) -> list[int]: raise NotImplementedError
    def _expunge(self, папка: str, uids: list[int]) -> None: raise NotImplementedError
    def append(self, папка: str, raw: bytes, flags: set[str]) -> int: raise NotImplementedError
    def _submit(self, msg: EmailMessage, получатели: list[str]) -> None: raise NotImplementedError


def _folder(папка: str) -> str:
    if папка not in NAMES or папка == STARRED:
        raise MailError("няма такава папка", 404)
    return папка


def _group(ids: list[str]) -> dict[str, list[int]]:
    групи: dict[str, list[int]] = {}
    for ид in ids or []:
        папка, _, uid = str(ид).partition("/")
        if not uid.isdigit():
            raise MailError("лош номер на писмо")
        групи.setdefault(_folder(папка), []).append(int(uid))
    return групи


class _IMAP(imaplib.IMAP4_SSL):
    """Към 127.0.0.1, но сертификатът се проверява за името на пощенския сървър."""
    tls_name = ""

    def _create_socket(self, timeout):
        sock = imaplib.IMAP4._create_socket(self, timeout)
        return self.ssl_context.wrap_socket(sock, server_hostname=self.tls_name or self.host)


class ImapStore(Store):
    """Истинската кутия — Dovecot по IMAP, Postfix по SMTP. Връзка за всяка заявка."""

    def __init__(self):
        self.local = threading.local()
        self._made: set[str] = set()

    @contextmanager
    def session(self):
        if hasattr(self.local, "imap"):                          # вече в заявка
            yield
            return
        self.local.imap = None                                    # връзката — при първата нужда
        try:
            yield
        finally:
            imap = self.local.imap
            del self.local.imap
            if imap is not None:
                try:
                    imap.logout()
                except Exception:
                    pass

    def _connect(self):
        парола = _env("MAIL_PASSWORD")
        if not парола:
            raise MailError("Пощата още не е свързана с кутията — пуснете deploy/mail-keys.sh.", 503)
        _IMAP.tls_name = _env("MAIL_TLS_NAME", "planty-care.eu")
        try:
            imap = _IMAP(_env("MAIL_IMAP_HOST", "127.0.0.1"), int(_env("MAIL_IMAP_PORT", "993")),
                         ssl_context=ssl.create_default_context(), timeout=20)
        except (OSError, ssl.SSLError) as error:
            raise MailError(f"Пощенският сървър не отговаря ({error.__class__.__name__}).", 502)
        try:
            imap.login(_env("MAIL_USER", "dometria"), парола)
        except imaplib.IMAP4.error:
            raise MailError("Кутията не приема паролата — пуснете deploy/mail-keys.sh наново.", 503)
        return imap

    def _with(self, папка: str | None, readonly: bool, работа):
        """Работа в папка — с връзката на заявката (session) или с нова за веднъж."""
        в_заявка = hasattr(self.local, "imap")
        imap = getattr(self.local, "imap", None) or self._connect()
        if в_заявка:
            self.local.imap = imap
        try:
            if папка:
                self._ensure(imap, папка)
                typ, _ = imap.select(_quote(папка), readonly=readonly)
                if typ != "OK":
                    raise MailError("Папката не се отвори.", 502)
            return работа(imap)
        finally:
            if not в_заявка:
                try:
                    imap.logout()
                except Exception:
                    pass

    def _ensure(self, imap, папка: str) -> None:
        if папка in self._made or папка == "INBOX":
            return
        typ, _ = imap.status(_quote(папка), "(MESSAGES)")
        if typ != "OK":
            imap.create(_quote(папка))
            imap.subscribe(_quote(папка))
        self._made.add(папка)

    def _count(self, папка):
        def работа(imap):
            self._ensure(imap, папка)
            typ, data = imap.status(_quote(папка), "(MESSAGES UNSEEN)")
            m = re.search(rb"MESSAGES (\d+).*?UNSEEN (\d+)", data[0] or b"") if typ == "OK" else None
            return (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        return self._with(None, True, работа)

    def _search(self, папка, *, q="", unread=False, flagged=False):
        def работа(imap):
            критерии = (["UNSEEN"] if unread else []) + (["FLAGGED"] if flagged else []) or ["ALL"]
            търсене = критерии + (["TEXT"] if q.strip() else [])
            for команда in ("SORT", "SEARCH"):                     # SORT подрежда самият Dovecot
                if q.strip():
                    imap.literal = q.strip()[:200].encode("utf-8")
                аргументи = ("(REVERSE ARRIVAL)", "UTF-8") if команда == "SORT" else (("CHARSET", "UTF-8") if q.strip() else ())
                try:
                    typ, data = imap.uid(команда, *аргументи, *търсене)
                except imaplib.IMAP4.error:
                    continue
                if typ == "OK":
                    uids = [int(x) for x in (data[0] or b"").split()]
                    return uids if команда == "SORT" else sorted(uids, reverse=True)
            return []
        return self._with(папка, True, работа)

    def _fetch(self, папка, uids, mode="full"):
        if not uids:
            return []
        тяло = {"full": "BODY.PEEK[]", "partial": "BODY.PEEK[]<0.24576>",
                "headers": "BODY.PEEK[HEADER.FIELDS (FROM TO CC)]"}[mode]

        def работа(imap):
            typ, data = imap.uid("FETCH", ",".join(map(str, uids)), f"(UID FLAGS INTERNALDATE RFC822.SIZE {тяло})")
            out = []
            for item in data if typ == "OK" else []:
                if not isinstance(item, tuple):
                    continue
                глава = item[0].decode("latin-1", "replace")
                uid = re.search(r"UID (\d+)", глава)
                if not uid:
                    continue
                флагове = set(re.search(r"FLAGS \(([^)]*)\)", глава).group(1).split()) if "FLAGS (" in глава else set()
                кога = imaplib.Internaldate2tuple(item[0])
                размер = re.search(r"RFC822\.SIZE (\d+)", глава)
                out.append((int(uid.group(1)), флагове, time.mktime(кога) if кога else time.time(),
                            int(размер.group(1)) if размер else len(item[1]), item[1]))
            return out
        return self._with(папка, True, работа)

    def _store(self, папка, uids, знак, флаг):
        if uids:
            self._with(папка, False, lambda imap: imap.uid("STORE", ",".join(map(str, uids)), f"{знак}FLAGS", f"({флаг})"))

    def _move(self, папка, uids, към):
        def работа(imap):
            self._ensure(imap, към)
            набор = ",".join(map(str, uids))
            imap.untagged_responses.pop("OK", None)
            typ, data = imap.uid("MOVE", набор, _quote(към))
            if typ != "OK":                                       # без MOVE: копие, после махане
                typ, data = imap.uid("COPY", набор, _quote(към))
                imap.uid("STORE", набор, "+FLAGS", "(\\Deleted)")
                imap.expunge()
            # COPYUID <uidvalidity> <старите> <новите> — в отговора или преди него (UIDPLUS)
            for ред in [*(data or []), *imap.untagged_responses.get("OK", [])]:
                m = re.search(rb"COPYUID \d+ ([\d:,]+) ([\d:,]+)", ред if isinstance(ред, bytes) else b"")
                if m:
                    стари, нови = _uidset(m.group(1)), _uidset(m.group(2))
                    по_стар = dict(zip(стари, нови))
                    return [по_стар[u] for u in uids if u in по_стар]
            return []
        return self._with(папка, False, работа) if uids else []

    def _expunge(self, папка, uids):
        def работа(imap):
            набор = ",".join(map(str, uids))
            imap.uid("STORE", набор, "+FLAGS", "(\\Deleted)")
            typ, _ = imap.uid("EXPUNGE", набор)
            if typ != "OK":
                imap.expunge()
        if uids:
            self._with(папка, False, работа)

    def append(self, папка, raw, flags):
        def работа(imap):
            self._ensure(imap, папка)
            typ, data = imap.append(_quote(папка), "(" + " ".join(sorted(flags)) + ")",
                                    imaplib.Time2Internaldate(time.time()), raw)
            m = re.search(rb"APPENDUID \d+ (\d+)", data[0] or b"") if typ == "OK" else None
            if typ != "OK":
                raise MailError("Писмото не се записа в папката.", 502)
            return int(m.group(1)) if m else 0
        return self._with(None, False, работа)

    def _submit(self, msg, получатели):
        try:
            with smtplib.SMTP(_env("MAIL_SMTP_HOST", "127.0.0.1"), int(_env("MAIL_SMTP_PORT", "25")), timeout=30) as smtp:
                smtp.send_message(msg, from_addr=address(), to_addrs=получатели)
        except smtplib.SMTPRecipientsRefused as error:
            raise MailError("Не се приема адрес: " + ", ".join(error.recipients), 400)
        except (smtplib.SMTPException, OSError) as error:
            raise MailError(f"Писмото не тръгна — пощенският сървър отказа ({error.__class__.__name__}).", 502)


def _uidset(текст: bytes) -> list[int]:
    """b"3:5,9" → [3, 4, 5, 9]."""
    out = []
    for част in текст.decode().split(","):
        начало, _, край = част.partition(":")
        out += list(range(int(начало), int(край or начало) + 1))
    return out


def _quote(папка: str) -> str:
    return '"' + папка.replace("\\", "\\\\").replace('"', '\\"') + '"'


class MemoryStore(Store):
    """Кутия в паметта (MAIL_FAKE=1 и тестовете) — със същото поведение като IMAP."""

    def __init__(self, sample: bool = True):
        self.boxes: dict[str, dict[int, dict]] = {f: {} for f in NAMES if f != STARRED}
        self.next = 1
        self.sent: list[tuple[EmailMessage, list[str]]] = []
        self.lock = threading.Lock()
        if sample:
            _sample(self)

    def append(self, папка, raw, flags):
        with self.lock:
            uid = self.next
            self.next += 1
            self.boxes[папка][uid] = {"raw": bytes(raw), "flags": set(flags), "at": time.time()}
            return uid

    def _count(self, папка):
        кутия = self.boxes[папка]
        return len(кутия), sum("\\Seen" not in m["flags"] for m in кутия.values())

    def _search(self, папка, *, q="", unread=False, flagged=False):
        out = []
        кутия = self.boxes[папка]
        for uid, m in self.boxes[папка].items():
            if unread and "\\Seen" in m["flags"] or flagged and "\\Flagged" not in m["flags"]:
                continue
            if q.strip():
                msg = _parse(m["raw"])
                текст = " ".join([_header(msg, h) for h in ("From", "To", "Cc", "Subject")] + list(_bodies(msg)))
                if q.strip().lower() not in текст.lower():
                    continue
            out.append(uid)
        return sorted(out, key=lambda u: (кутия[u]["at"], u), reverse=True)

    def _fetch(self, папка, uids, mode="full"):
        return [(u, set(m["flags"]), m["at"], len(m["raw"]), m["raw"][:24576] if mode == "partial" else m["raw"])
                for u in uids if (m := self.boxes[папка].get(u))]

    def _store(self, папка, uids, знак, флаг):
        for u in uids:
            if u in self.boxes[папка]:
                (self.boxes[папка][u]["flags"].add if знак == "+" else self.boxes[папка][u]["flags"].discard)(флаг)

    def _move(self, папка, uids, към):
        нови = []
        for u in uids:
            if (m := self.boxes[папка].pop(u, None)) is not None:
                uid = self.next
                self.next += 1
                self.boxes[към][uid] = m
                нови.append(uid)
        return нови

    def _expunge(self, папка, uids):
        for u in uids:
            self.boxes[папка].pop(u, None)

    def _submit(self, msg, получатели):
        self.sent.append((msg, получатели))


def _sample(store: MemoryStore) -> None:
    """Примерни писма — колкото да се види всичко: HTML, файл, отговор, спам."""
    def писмо(от, тема, текст, *, html=None, папка="INBOX", flags=(), преди=0, файл=None, до=None):
        msg = EmailMessage()
        msg["From"] = от
        msg["To"] = до or formataddr((sender_name(), address()))
        msg["Subject"] = тема
        msg["Date"] = format_datetime(datetime.fromtimestamp(time.time() - преди, timezone.utc).astimezone())
        msg["Message-ID"] = make_msgid(domain="primer.bg")
        msg.set_content(текст)
        if html:
            msg.add_alternative(html, subtype="html")
        if файл:
            msg.add_attachment(файл[1], maintype="application", subtype="pdf", filename=файл[0])
        uid = store.append(папка, as_bytes(msg), set(flags))
        store.boxes[папка][uid]["at"] = time.time() - преди
    писмо("Мария Петрова <maria.petrova@primer.bg>", "Въпрос за плана Макс",
          "Здравейте,\n\nИмам апартамент от 92 м² с три спални. Ако взема Макс, колко варианта на обзавеждане мога да генерирам?\n\nБлагодаря!\nМария", преди=600)
    писмо("Creem <noreply@creem.io>", "Ново плащане: Dometria Pro — 9,99 €",
          "Получихте плащане от ivan@primer.bg за Dometria Pro (месечно).",
          html='<table width="100%" style="background:#f6f4ff;padding:24px"><tr><td align="center">'
               '<h2 style="color:#5b3df5;font-family:Arial">Ново плащане</h2><p style="font-size:15px">Dometria Pro — <b>9,99 €</b></p>'
               '<img src="https://creem.io/pixel.gif" width="1" height="1"><a href="https://creem.io" style="background:#5b3df5;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none">Отвори в Creem</a>'
               '<script>alert(1)</script></td></tr></table>', flags={"\\Seen"}, преди=5400)
    писмо("Иван Георгиев <ivan.g@primer.bg>", "Чертежът ми не се разчита",
          "Качих снимка на чертежа, но стените излизат криви. Прилагам го като PDF.\n\nИван",
          файл=("cherteg-apartament.pdf", b"%PDF-1.4\n% primer\n"), flags={"\\Flagged"}, преди=86400)
    писмо("Discord <noreply@discord.com>", "Нов член в Dometria", "Някой се присъедини към сървъра ви.",
          flags={"\\Seen"}, преди=2 * 86400)
    писмо(formataddr((sender_name(), address())), "Re: Въпрос за плана Макс",
          "Здравейте, Мария,\n\nС Макс имате 150 генерирания на месец — достатъчно за всички стаи и стилове.\n\nПоздрави,\nDometria",
          папка="Sent", flags={"\\Seen"}, преди=300, до="Мария Петрова <maria.petrova@primer.bg>")
    писмо("Спечели iPhone <win@lottery-scam.example>", "ПОЗДРАВЛЕНИЯ!!! Вие спечелихте", "Натиснете тук.",
          папка="Junk", преди=3 * 86400)


_store: Store | None = None
_store_lock = threading.Lock()


def store() -> Store:
    global _store
    with _store_lock:
        if _store is None:
            _store = MemoryStore() if _env("MAIL_FAKE") else ImapStore()
        return _store


# --- настройки (подпис, име, тема) — в базата на сайта ---------------------------

def _settings_table(con) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS mail_settings(id INTEGER PRIMARY KEY CHECK(id = 1), name TEXT, signature TEXT)")
    if "theme" not in {r[1] for r in con.execute("PRAGMA table_info(mail_settings)")}:
        con.execute("ALTER TABLE mail_settings ADD COLUMN theme TEXT")


def settings() -> dict:
    with auth._db() as con:
        _settings_table(con)
        ред = con.execute("SELECT name, signature, theme FROM mail_settings WHERE id = 1").fetchone()
    тема = ред["theme"] if ред and ред["theme"] in mail_theme.THEMES else mail_theme.DEFAULT
    return {"name": (ред["name"] if ред and ред["name"] else sender_name()),
            "signature": (ред["signature"] if ред else "") or "", "theme": тема, "address": address(),
            "themes": mail_theme.THEMES}


def save_settings(data: dict) -> dict:
    име = re.sub(r"[\r\n<>\"]", "", str(data.get("name") or "")).strip()[:80]
    подпис, _ = clean(str(data.get("signature") or "")[:20000])
    тема = str(data.get("theme") or "")
    with auth._db() as con:
        _settings_table(con)
        стара = con.execute("SELECT theme FROM mail_settings WHERE id = 1").fetchone()
        тема = тема if тема in mail_theme.THEMES else (стара["theme"] if стара and стара["theme"] else mail_theme.DEFAULT)
        con.execute("INSERT INTO mail_settings(id, name, signature, theme) VALUES(1, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET name = excluded.name, signature = excluded.signature, theme = excluded.theme",
                    (име, подпис, тема))
    return settings()
