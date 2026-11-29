"""Езикът на сайта: английски по подразбиране, български по избор.

Изходният текст — в страниците, в JS и в съобщенията на сървъра — е
български, както целият проект. Английският е речник в `i18n/en/*.json`:
ключът е българският текст (с нормализирани интервали), стойността —
преводът. Ключ с `{име}` е шаблон: „Остават {брой}“ → „{брой} left“; така
се превеждат и съобщения с числа и имена в тях.

* Страниците (`translate_html`) се превеждат на сървъра, преди да тръгнат —
  без примигване и с правилния `<html lang>`. Превежда се текстът, атрибутите
  `title`, `alt`, `placeholder`, `aria-label` и описанието в `<meta>`.
  Елемент, в който има само текст и вградени тагове (`<b>`, `<a>`, `<br>`…),
  се превежда цял — „Качете <b>план</b>“ е едно изречение, не три парчета.
* Отговорите в JSON (`translate_json`) — всеки низ с кирилица, който е в
  речника; имената на продуктите и стаите от чертежа ги няма там и остават.
* JS ползва `/assets/i18n.js` → `t('Текст {x}', {x})` със същия речник
  (`ui.json` и `viewer.json` — `/i18n/en.json`).

Изборът е в бисквитка `lang` (`en` или `bg`); `?lang=bg` в адреса също
сменя езика. Непреведен текст остава на български — `missing()` и тестът
`tests/test_i18n.py` ги намират.
"""
from __future__ import annotations

import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DICT_DIR = ROOT / "i18n" / "en"
LANGS = ("en", "bg")
DEFAULT = "en"
COOKIE = "lang"
CLIENT_PARTS = ("ui", "viewer")       # каквото трябва и на JS — /i18n/en.json

CYRILLIC = re.compile(r"[А-Яа-яЁёЪъЬь]")
SPACE = re.compile(r"\s+")
PLACEHOLDER = re.compile(r"\{(\w+)\}")
# вграденото съдържание — превежда се заедно с текста около него
INLINE = {"a", "abbr", "b", "br", "code", "em", "i", "kbd", "mark", "q", "s", "small", "span",
          "strong", "sub", "sup", "time", "u", "wbr"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
RAW = {"script", "style", "svg", "textarea", "code", "pre"}
ATTRS = ("title", "alt", "placeholder", "aria-label", "data-label")
ATTR = re.compile(r'(\s(?:' + "|".join(ATTRS) + r')=")([^"]*)(")')
META_CONTENT = re.compile(r'(<meta\s[^>]*(?:name|property)="(?:description|og:title|og:description|twitter:title|twitter:description)"[^>]*\scontent=")([^"]*)(")')


def normal(text: str) -> str:
    return SPACE.sub(" ", text).strip()


# --- речникът ---------------------------------------------------------------------

_cache: dict = {"stamp": None}


def _stamp(parts=None) -> tuple:
    files = sorted(DICT_DIR.glob("*.json")) if DICT_DIR.exists() else []
    return tuple((f.name, f.stat().st_mtime_ns) for f in files if parts is None or f.stem in parts)


def _load() -> dict:
    stamp = _stamp()
    if _cache["stamp"] != stamp:
        exact, patterns = {}, []
        for name, _ in stamp:
            for key, value in json.loads((DICT_DIR / name).read_text(encoding="utf-8")).items():
                if key.startswith("_") or not value:
                    continue
                key = normal(key)
                exact[key] = value
                # Шаблоните — само за съобщенията на сървъра: страниците и JS
                # търсят точно (JS попълва сам). Иначе „{a} от {b}“ хваща
                # всяко изречение с „от“ в него.
                if name.startswith(PATTERN_PARTS) and PLACEHOLDER.search(key):
                    patterns.append((_pattern(key), value))
        _cache.update(stamp=stamp, exact=exact, patterns=patterns, memo={})
    return _cache


PATTERN_PARTS = ("server",)
# полетата с тези имена са числа — и в шаблона приемат само число
NUMERIC = {"брой", "лимит", "използвани", "общо", "процент", "пауза", "секунди", "код", "n", "мин", "с",
           "метри", "площ", "височина", "ш", "в", "месеци", "размер", "мм"}


def _pattern(key: str) -> re.Pattern:
    parts, last = [], 0
    for m in PLACEHOLDER.finditer(key):
        parts.append(re.escape(key[last:m.start()]))
        name = m.group(1)
        parts.append(f"(?P<{name}>[-−+]?\\d[\\d\\s.,]*)" if name in NUMERIC else f"(?P<{name}>.+?)")
        last = m.end()
    parts.append(re.escape(key[last:]))
    return re.compile("^" + "".join(parts) + "$", re.S)


def client_dict() -> dict:
    """Речникът за браузъра — само частите, които ползва JS."""
    out = {}
    for name in CLIENT_PARTS:
        path = DICT_DIR / f"{name}.json"
        if path.exists():
            out.update({normal(k): v for k, v in json.loads(path.read_text(encoding="utf-8")).items()
                        if not k.startswith("_") and v})
    return out


def client_stamp() -> str:
    return "-".join(f"{m:x}" for _, m in _stamp(CLIENT_PARTS)) or "0"


# --- превод на текст ----------------------------------------------------------------

def tr(text: str, lang: str = DEFAULT, missed: set | None = None) -> str:
    """Един текст: точно, после по шаблон. Без превод — както е."""
    if lang != "en" or not text or not CYRILLIC.search(text):
        return text
    d = _load()
    key = normal(text)
    if key in d["exact"]:
        return d["exact"][key]
    name = _name(key, d["exact"])
    if name is not None:
        return name
    memo = d.setdefault("memo", {})          # каталогът минава стотици низове при всяка заявка
    if key not in memo:
        memo[key] = None
        for pattern, value in d["patterns"]:
            m = pattern.match(key)
            if m:
                memo[key] = PLACEHOLDER.sub(lambda p: tr(m.group(p.group(1)), lang), value)
                break
    if memo[key] is not None:
        return memo[key]
    if missed is not None:
        missed.add(key)
    return text


TRAILING_NUMBER = re.compile(r"^(.*?)(\s+\d+)$")


def _name(key: str, exact: dict) -> str | None:
    """Имената от чертежа: „ДНЕВНА“, „СПАЛНЯ 2“, „ДНЕВНА — общ план“."""
    if " — " in key:
        parts = key.split(" — ")
        done = [exact.get(p) or _name(p, exact) for p in parts]
        return " — ".join(done) if all(done) else None          # само цяло — не смес от двата езика
    m = TRAILING_NUMBER.match(key)
    if m:
        base = exact.get(m.group(1)) or _name(m.group(1), exact)
        return base + m.group(2) if base else None
    if key.isupper() and len(key) > 1:
        found = exact.get(key[0] + key[1:].lower()) or exact.get(key.capitalize())
        return found.upper() if found else None
    return None


SKIP_KEYS = {"id", "stage", "failed_at", "category", "kind", "error_kind", "plan", "status", "style",
             "shop", "url", "image", "href", "model", "email", "prefs", "units", "slug", "source",
             "size_from", "size_source", "match", "room_kind", "role"}


def translate_json(data, lang: str = DEFAULT):
    """Всички низове с кирилица в отговора — без ключовете, които са
    идентификатори (`stage: "готово"` е стойност за кода, не текст)."""
    if lang != "en":
        return data
    if isinstance(data, str):
        return tr(data, lang)
    if isinstance(data, list):
        return [translate_json(x, lang) for x in data]
    if isinstance(data, dict):
        return {k: (v if k in SKIP_KEYS and isinstance(v, str) else translate_json(v, lang))
                for k, v in data.items()}
    return data


# --- превод на страници ------------------------------------------------------------

class _Node:
    __slots__ = ("tag", "start", "end", "children", "raw")

    def __init__(self, tag=None, start="", raw=None):
        self.tag, self.start, self.end, self.children, self.raw = tag, start, "", [], raw


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.root = _Node("#root")
        self.stack = [self.root]

    def _add(self, node):
        self.stack[-1].children.append(node)

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, self.get_starttag_text())
        self._add(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self._add(_Node(tag, self.get_starttag_text()))

    def handle_endtag(self, tag):
        raw = f"</{tag}>" if self.rawdata is None else self._last_end
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                self.stack[i].end = raw
                del self.stack[i:]
                return
        self._add(_Node(raw=raw))           # затварящ таг без отварящ — както е

    def parse_endtag(self, i):              # пази точния текст на затварящия таг
        j = self.rawdata.find(">", i)
        self._last_end = self.rawdata[i:j + 1] if j >= 0 else ""
        return super().parse_endtag(i)

    def handle_data(self, data):
        self._add(_Node(raw=data))

    def handle_entityref(self, name):
        self._add(_Node(raw=f"&{name};"))

    def handle_charref(self, name):
        self._add(_Node(raw=f"&#{name};"))

    def handle_comment(self, data):
        self._add(_Node("#comment", raw=f"<!--{data}-->"))

    def handle_decl(self, decl):
        self._add(_Node("#decl", raw=f"<!{decl}>"))

    def handle_pi(self, data):
        self._add(_Node("#decl", raw=f"<?{data}>"))

    def unknown_decl(self, data):
        self._add(_Node("#decl", raw=f"<![{data}]>"))


def _plain(node) -> str:
    if node.tag is None or node.tag in ("#comment", "#decl"):
        return node.raw or ""
    return node.start + "".join(_plain(c) for c in node.children) + node.end


def _inline_only(node) -> bool:
    for c in node.children:
        if c.tag is None:
            continue
        if c.tag == "#comment" or c.tag not in INLINE or not _inline_only(c):
            return False
    return True


def _text_of(node) -> str:
    if node.tag is None:
        return node.raw or ""
    return "".join(_text_of(c) for c in node.children)


def _attrs(start: str, lang: str, missed) -> str:
    def one(m):
        value = html.unescape(m.group(2))
        done = tr(value, lang, missed)
        return m.group(1) + (html.escape(done, quote=True) if done != value else m.group(2)) + m.group(3)
    start = ATTR.sub(one, start)
    return META_CONTENT.sub(one, start)


def _render(node, lang, missed) -> str:
    if node.tag is None:
        raw = node.raw or ""
        if not CYRILLIC.search(raw):
            return raw
        done = tr(raw, lang, missed)
        if done == raw:
            return raw
        lead = raw[:len(raw) - len(raw.lstrip())]
        trail = raw[len(raw.rstrip()):]
        return lead + done + trail
    if node.tag in ("#comment", "#decl"):
        return node.raw or ""
    start = _attrs(node.start, lang, missed) if node.start else ""
    if node.tag in RAW:
        return start + "".join(_plain(c) for c in node.children) + node.end
    mixed = any(c.tag is None and (c.raw or "").strip() for c in node.children) \
        and any(c.tag is not None for c in node.children)
    if mixed and _inline_only(node) and CYRILLIC.search(_text_of(node)):
        # изречение с вградени тагове — цялото, ако го има в речника
        inner = "".join(_plain(c) for c in node.children)
        d = _load()
        key = normal(inner)
        if key in d["exact"]:
            lead = inner[:len(inner) - len(inner.lstrip())]
            trail = inner[len(inner.rstrip()):]
            return start + lead + d["exact"][key] + trail + node.end
        # иначе по парчета; ако някое липсва — липсва цялото изречение
        sub: set = set()
        body = "".join(_render(c, lang, sub) for c in node.children)
        if sub and missed is not None:
            missed.add(key)
        return start + body + node.end
    return start + "".join(_render(c, lang, missed) for c in node.children) + node.end


HTML_LANG = re.compile(r'(<html\b[^>]*\slang=")[^"]*(")')


def translate_html(source: str, lang: str = DEFAULT, missed: set | None = None) -> str:
    """Страницата на езика `lang`; `missed` събира непреведеното."""
    source = HTML_LANG.sub(lambda m: m.group(1) + lang + m.group(2), source, count=1)
    if lang != "en":
        return source
    tree = _Tree()
    tree.feed(source)
    tree.close()
    return "".join(_render(c, lang, missed) for c in tree.root.children)


SVG_TEXT = re.compile(r">([^<>]*[А-Яа-яЁё][^<>]*)<")
SVG_NUMBER = re.compile(r">(\s*\d+,\d+\s*(?:m|m²|м|м²)?\s*)<")


def translate_svg(source: str, lang: str = DEFAULT, missed: set | None = None) -> str:
    """Надписите в картинка SVG (стаите на скицата на плана)."""
    if lang != "en":
        return source
    def one(m):
        raw = m.group(1)
        done = tr(html.unescape(raw), lang, missed)
        return ">" + (html.escape(done, quote=False) if done != html.unescape(raw) else raw) + "<"
    source = SVG_TEXT.sub(one, source)
    # размерите: „12,30 m“ → „12.30 m“
    return SVG_NUMBER.sub(lambda m: ">" + m.group(1).replace(",", ".") + "<", source)


_pages: dict = {}


def page(path: Path, lang: str) -> bytes:
    """Готовата страница — пази се, докато файлът и речникът са същите."""
    stat = path.stat()
    key = (str(path), lang)
    stamp = (stat.st_mtime_ns, stat.st_size, _stamp())
    hit = _pages.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    text = path.read_text(encoding="utf-8")
    body = (translate_svg(text, lang) if path.suffix == ".svg" else translate_html(text, lang)).encode("utf-8")
    _pages[key] = (stamp, body)
    return body


def page_stamp(path: Path, lang: str) -> str:
    stat = path.stat()
    return f'"{stat.st_mtime_ns:x}-{stat.st_size:x}-{lang}-{abs(hash(_stamp())) & 0xffffff:x}"'


def missing(source: str) -> set[str]:
    """Непреведеният текст на една страница."""
    missed: set[str] = set()
    translate_html(source, "en", missed)
    return missed


def pick(cookie_header: str | None, query_lang: str | None = None, default: str = DEFAULT) -> str:
    """Езикът на заявката: ?lang=…, после бисквитката, после `default` (английски)."""
    if query_lang in LANGS:
        return query_lang
    for part in (cookie_header or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and value in LANGS:
            return value
    return default
