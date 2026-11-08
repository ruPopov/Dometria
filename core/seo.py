"""Търсачките и споделянето: robots.txt, sitemap.xml и главата на публичните страници.

Сайтът е на два езика на едни и същи пътища — английски по подразбиране и
български с `?lang=bg` (core/i18n.py). За търсачката това са два адреса на
страницата, `/catalog` и `/catalog?lang=bg`: всеки е каноничен за себе си, а
`hreflang` ги свързва (x-default е английският). Бисквитката с езика не мени
адреса за търсачката — роботът идва без нея.

Главата (`с_глава`) се слага на сървъра при всяко пращане, затова
`canonical`, `og:url` и езикът винаги отговарят на това, което страницата
наистина е. Заглавието и описанието са от самата страница (вече преведени);
Open Graph и Twitter ги повтарят. Структурираните данни (JSON-LD) описват само
каквото има на страницата: организацията с истинските ѝ профили, сайта,
приложението с цените от data/pricing.json и въпросите от началната
страница — без оценки и отзиви.

Страниците за вход, таблото и плащането не са тук: те са с noindex в самите
файлове и не влизат в картата на сайта.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from core import i18n

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
VIEWER = ROOT / "viewer"
PRICING = ROOT / "data" / "pricing.json"
CATALOGUE = ROOT / "data" / "catalogue.json"

ИМЕ = "Dometria"
ПОДДРЪЖКА = "support@dometria.app"
# профилите от долната част на страниците — същите адреси
ПРОФИЛИ = ("https://www.youtube.com/@dometria-app", "https://www.tiktok.com/@dometria_",
           "https://www.instagram.com/_dometria")
ЛОГО = ("/assets/brand/dometria-app-icon-512.png", 512, 512)
КАРТИНКА = ("/assets/og/dometria.jpg", 1200, 630)          # tools/make_og_image.py
КАРТИНКА_ОПИС = "Обзаведен апартамент в 3D, построен от чертеж в Dometria"
LOCALE = {"en": "en_US", "bg": "bg_BG"}

# Публичните страници: път → файлът и видът по schema.org. „заглавие“ и
# „описание“ заместват тези във файла — огледът е общ за примера и за
# плановете на хората, а в търсачката е само примерът.
СТРАНИЦИ = {
    "/": {"файл": WEB / "index.html", "вид": "WebPage"},
    "/catalog": {"файл": WEB / "catalog.html", "вид": "CollectionPage"},
    "/demo/viewer.html": {
        "файл": VIEWER / "viewer.html", "вид": "WebPage",
        "заглавие": "Примерен апартамент в 3D — Dometria",
        "описание": "Разгледайте обзаведен апартамент в 3D: сменете стила, материалите и осветлението, "
                    "вижте го денем и нощем и цената на всеки предмет.",
    },
    "/privacy": {"файл": WEB / "privacy.html", "вид": "WebPage"},
    "/terms": {"файл": WEB / "terms.html", "вид": "WebPage"},
    "/tochnost": {"файл": WEB / "tochnost.html", "вид": "WebPage"},
    # страниците за търсенията — всяка за едно търсене, с истинския пример
    "/3d-ot-chertezh": {"файл": WEB / "3d-ot-chertezh.html", "вид": "WebPage"},
    "/obzavezhdane": {"файл": WEB / "obzavezhdane.html", "вид": "WebPage"},
    "/za-brokeri": {"файл": WEB / "za-brokeri.html", "вид": "WebPage"},
    "/cookies": {"файл": WEB / "cookies.html", "вид": "WebPage"},
}

# Частните части на сайта; публичните API (/api/site, /api/pricing,
# /api/catalogue) остават отворени — страниците ги четат при показване.
ЗАТВОРЕНИ = ("/api/auth/", "/api/billing/", "/api/discord/", "/api/my/", "/api/plans/",
             "/auth/", "/plans/", "/upload", "/login", "/reset", "/checkout", "/discord",
             "/r/", "/api/reports/")          # докладите за клиента — само по линка

TITLE = re.compile(r"(<title>)(.*?)(</title>)", re.S)
DESCRIPTION = re.compile(r'(<meta\s+name="description"\s+content=")([^"]*)(")')
# каквото главата слага сама — старото от файла се маха, за да няма двойно
OLD = re.compile(r'\s*<(?:link\s+rel="canonical"|link\s+rel="alternate"\s+hreflang=|'
                 r'meta\s+(?:property="og:|name="twitter:|name="robots"))[^>]*>')
FAQ = re.compile(r"<details>\s*<summary>(.*?)</summary>(.*?)</details>", re.S)
TAG = re.compile(r"<[^>]+>")


def адрес(основа: str, път: str, език: str) -> str:
    """Каноничният адрес на страницата на езика — само с ?lang=bg, без друго."""
    return основа + път + ("?lang=bg" if език == "bg" else "")


def _текст(част: str) -> str:
    return i18n.normal(html.unescape(TAG.sub(" ", част)))


def _атрибут(стойност: str) -> str:
    return html.escape(стойност, quote=True)


def печат() -> str:
    """Част от отпечатъка на страницата: главата зависи и от цените, а
    началната страница — и от броя продукти в каталога."""
    части = [Path(__file__), PRICING, CATALOGUE]
    return "-".join(f"{p.stat().st_mtime_ns:x}" for p in части if p.exists())


def _цени() -> dict:
    try:
        return json.loads(PRICING.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _граф(път: str, вид: str, език: str, основа: str, заглавие: str, описание: str, текст: str) -> dict:
    сайт = основа + "/"
    url = адрес(основа, път, език)
    организация = {
        "@type": "Organization", "@id": сайт + "#organization", "name": ИМЕ, "url": сайт,
        "logo": {"@type": "ImageObject", "url": основа + ЛОГО[0], "width": ЛОГО[1], "height": ЛОГО[2]},
        "email": ПОДДРЪЖКА, "sameAs": list(ПРОФИЛИ),
    }
    уебсайт = {"@type": "WebSite", "@id": сайт + "#website", "url": сайт, "name": ИМЕ,
               "inLanguage": list(i18n.LANGS), "publisher": {"@id": сайт + "#organization"}}
    страница = {"@type": вид, "@id": url + "#webpage", "url": url, "name": заглавие,
                "description": описание, "inLanguage": език,
                "isPartOf": {"@id": сайт + "#website"},
                "primaryImageOfPage": {"@type": "ImageObject", "url": основа + КАРТИНКА[0],
                                       "width": КАРТИНКА[1], "height": КАРТИНКА[2]}}
    граф = [организация, уебсайт, страница]
    if път == "/":
        # въпросите са тези от страницата, на нейния език
        въпроси = [{"@type": "Question", "name": _текст(q),
                    "acceptedAnswer": {"@type": "Answer", "text": _текст(a)}}
                   for q, a in FAQ.findall(текст)]
        if въпроси:
            страница["@type"] = [вид, "FAQPage"]
            страница["mainEntity"] = въпроси
        цени = _цени()
        валута = цени.get("currency", "EUR")
        оферти = [{
            "@type": "Offer", "name": i18n.tr(plan["name"], език), "price": f'{plan["monthly"]:.2f}',
            "priceCurrency": валута, "url": сайт + "#ceni",
            "priceSpecification": {"@type": "UnitPriceSpecification", "price": plan["monthly"],
                                   "priceCurrency": валута,
                                   "referenceQuantity": {"@type": "QuantitativeValue", "value": 1,
                                                         "unitCode": "MON"}},
        } for plan in цени.get("plans", []) if isinstance(plan.get("monthly"), (int, float))]
        приложение = {"@type": "WebApplication", "@id": сайт + "#app", "name": ИМЕ, "url": сайт,
                      "description": описание, "applicationCategory": "DesignApplication",
                      "operatingSystem": "Web browser", "browserRequirements": "Requires WebGL",
                      "inLanguage": list(i18n.LANGS), "image": основа + КАРТИНКА[0],
                      "publisher": {"@id": сайт + "#organization"}}
        if оферти:
            приложение["offers"] = оферти
        страница["about"] = {"@id": сайт + "#app"}
        граф.append(приложение)
    return {"@context": "https://schema.org", "@graph": граф}


def с_глава(тяло: bytes, път: str, език: str, основа: str) -> bytes:
    """Страницата с главата за търсачките и споделянето. Непубличните — без промяна."""
    страница = СТРАНИЦИ.get(път)
    if страница is None or b"</head>" not in тяло:
        return тяло
    текст = тяло.decode("utf-8")
    if страница.get("заглавие"):
        ново = html.escape(i18n.tr(страница["заглавие"], език), quote=False)
        текст = TITLE.sub(lambda m: m.group(1) + ново + m.group(3), текст, count=1)
    if страница.get("описание"):
        ново = _атрибут(i18n.tr(страница["описание"], език))
        if DESCRIPTION.search(текст):
            текст = DESCRIPTION.sub(lambda m: m.group(1) + ново + m.group(3), текст, count=1)
        else:
            текст = TITLE.sub(lambda m: m.group(0) + f'\n<meta name="description" content="{ново}">', текст, count=1)
    заглавие = _текст(TITLE.search(текст).group(2)) if TITLE.search(текст) else ИМЕ
    описание = html.unescape(DESCRIPTION.search(текст).group(2)) if DESCRIPTION.search(текст) else ""
    текст = OLD.sub("", текст)

    url = адрес(основа, път, език)
    картинка = основа + КАРТИНКА[0]
    картинка_опис = i18n.tr(КАРТИНКА_ОПИС, език)
    друг = "bg" if език == "en" else "en"
    meta = [
        '<meta name="robots" content="index, follow, max-image-preview:large">',
        f'<link rel="canonical" href="{_атрибут(url)}">',
        *(f'<link rel="alternate" hreflang="{е}" href="{_атрибут(адрес(основа, път, е))}">' for е in i18n.LANGS),
        f'<link rel="alternate" hreflang="x-default" href="{_атрибут(адрес(основа, път, i18n.DEFAULT))}">',
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{ИМЕ}">',
        f'<meta property="og:url" content="{_атрибут(url)}">',
        f'<meta property="og:title" content="{_атрибут(заглавие)}">',
        f'<meta property="og:description" content="{_атрибут(описание)}">',
        f'<meta property="og:locale" content="{LOCALE[език]}">',
        f'<meta property="og:locale:alternate" content="{LOCALE[друг]}">',
        f'<meta property="og:image" content="{_атрибут(картинка)}">',
        f'<meta property="og:image:width" content="{КАРТИНКА[1]}">',
        f'<meta property="og:image:height" content="{КАРТИНКА[2]}">',
        f'<meta property="og:image:alt" content="{_атрибут(картинка_опис)}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{_атрибут(заглавие)}">',
        f'<meta name="twitter:description" content="{_атрибут(описание)}">',
        f'<meta name="twitter:image" content="{_атрибут(картинка)}">',
        f'<meta name="twitter:image:alt" content="{_атрибут(картинка_опис)}">',
        f'<link rel="apple-touch-icon" href="/assets/brand/dometria-app-icon-180.png">',
    ]
    граф = _граф(път, страница["вид"], език, основа, заглавие, описание, текст)
    # „</“ в JSON-а не бива да затвори <script> — текстът е наш, но правилото е общо
    данни = json.dumps(граф, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    meta.append(f'<script type="application/ld+json">{данни}</script>')
    текст = текст.replace("</head>", "\n".join(meta) + "\n</head>", 1)
    return текст.encode("utf-8")


def robots(вид: str, основа: str) -> str:
    """robots.txt на хоста: сайтът — отворен без частните пътища; таблото —
    без частните пътища (страниците му са с noindex); админ, поща и вносът — затворени."""
    if вид == "closed":
        return "User-agent: *\nDisallow: /\n"
    редове = ["User-agent: *", "Allow: /", *(f"Disallow: {p}" for p in ЗАТВОРЕНИ)]
    if вид == "site":
        редове += ["", f"Sitemap: {основа}/sitemap.xml"]
    return "\n".join(редове) + "\n"


def _дата(*пътища: Path) -> str:
    време = max((p.stat().st_mtime for p in пътища if p.exists()), default=0)
    return datetime.fromtimestamp(време, timezone.utc).strftime("%Y-%m-%d")


def карта(основа: str) -> bytes:
    """sitemap.xml: всяка публична страница на двата езика, свързани с hreflang."""
    речник = sorted(i18n.DICT_DIR.glob("*.json"))
    редове = ['<?xml version="1.0" encoding="UTF-8"?>',
              '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
              'xmlns:xhtml="http://www.w3.org/1999/xhtml">']
    for път, страница in СТРАНИЦИ.items():
        източници = [страница["файл"], *речник]
        if път == "/":
            източници.append(PRICING)
        if път == "/tochnost":
            източници.append(ROOT / "data" / "accuracy.json")
        дата = _дата(*източници)
        връзки = "".join(
            f'<xhtml:link rel="alternate" hreflang="{е}" href="{html.escape(адрес(основа, път, е))}"/>'
            for е in i18n.LANGS)
        връзки += (f'<xhtml:link rel="alternate" hreflang="x-default" '
                   f'href="{html.escape(адрес(основа, път, i18n.DEFAULT))}"/>')
        for език in i18n.LANGS:
            редове.append(f"<url><loc>{html.escape(адрес(основа, път, език))}</loc>"
                          f"<lastmod>{дата}</lastmod>{връзки}</url>")
    редове.append("</urlset>")
    return ("\n".join(редове) + "\n").encode("utf-8")


СТИЛОВЕ = {"modern": "Модерен", "classic": "Класически", "nordic": "Скандинавски"}


def с_глава_на_доклад(тяло: bytes, доклад: dict, път: str, език: str, основа: str) -> bytes:
    """Споделеният доклад (/r/<знак>): заглавие, описание и първият 3D кадър за
    прегледа на линка във Viber, WhatsApp, Messenger. Търсачките остават
    отвън — noindex от файла не се пипа, адресът е само по линка."""
    if b"</head>" not in тяло:
        return тяло
    текст = тяло.decode("utf-8")
    име = (доклад.get("title") or i18n.tr(доклад.get("plan_name") or "", език)
           or i18n.tr("Проект за обзавеждане", език))
    заглавие = f"{име} — {ИМЕ}"
    части = []
    if доклад.get("style") in СТИЛОВЕ:
        части.append(i18n.tr(СТИЛОВЕ[доклад["style"]], език))
    if isinstance(доклад.get("area_m2"), (int, float)):
        части.append(f"{доклад['area_m2']:.0f} " + ("m²" if език == "en" else "м²"))
    сума = (доклад.get("totals") or {}).get("total_eur")
    if isinstance(сума, (int, float)) and сума > 0:
        части.append(f"€{сума:,.0f}" if език == "en" else f"{сума:,.0f} €".replace(",", " "))
    описание = " · ".join(части + [i18n.tr("план, 3D изгледи и продуктите с цените им", език)])
    url = основа + път
    кадри = доклад.get("shots") or []
    картинка = f"{url}/{кадри[0]}" if кадри else основа + КАРТИНКА[0]
    meta = [
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{ИМЕ}">',
        f'<meta property="og:url" content="{_атрибут(url)}">',
        f'<meta property="og:title" content="{_атрибут(заглавие)}">',
        f'<meta property="og:description" content="{_атрибут(описание)}">',
        f'<meta property="og:locale" content="{LOCALE[език]}">',
        f'<meta property="og:image" content="{_атрибут(картинка)}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{_атрибут(заглавие)}">',
        f'<meta name="twitter:description" content="{_атрибут(описание)}">',
        f'<meta name="twitter:image" content="{_атрибут(картинка)}">',
    ]
    текст = TITLE.sub(lambda m: m.group(1) + html.escape(заглавие, quote=False) + m.group(3), текст, count=1)
    текст = DESCRIPTION.sub(lambda m: m.group(1) + _атрибут(описание) + m.group(3), текст, count=1)
    текст = текст.replace("</head>", "\n".join(meta) + "\n</head>", 1)
    return текст.encode("utf-8")
