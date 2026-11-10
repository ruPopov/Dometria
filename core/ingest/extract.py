"""Четецът на страница на продукт: адрес → всичко, което магазинът обявява.

Стратегиите са по ред на доверие и всяка попълва само празното:

1. **JSON-LD / Schema.org** — ``Product``, ``ProductGroup`` (вариантите в
   ``hasVariant``), ``Offer`` и ``AggregateOffer`` (цената), ``ImageObject``
   (снимките), ``BreadcrumbList`` (пътеката на раздела);
2. **вграден продуктов JSON** — ``__NEXT_DATA__`` и другите
   ``application/json`` блокове, и JSON отговорите, хванати от браузъра;
3. **метаданни** — ``og:title``, ``og:image``, ``product:price:amount``,
   микроданни ``itemprop``;
4. **видимият HTML** — ``<h1>``, таблицата със спецификации, текстът;
5. **браузър** — само ако суровата страница не обявява продукт.

Адаптерът на магазин (`ADAPTERS`) пипа само разликите — как магазинът
пише заглавието, какво добавя към него, къде крие размерите. Цялата
система не се повтаря за всеки магазин.

Нищо не се допълва от догадки: липсващото остава празно и се казва.
"""
from __future__ import annotations

import html as htmllib
import json
import re
import urllib.parse
from dataclasses import asdict, dataclass, field

from core.ingest.categories import detect_category
from core.ingest.dimensions import DimensionResult, extract_dimensions
from core.ingest.fetch import Page, fetch_page, render_page
from core.ingest.materials import extract_colour, extract_materials
from core.shops import чисто_име
from core.specs import LD_SCRIPT
from tools.find_pages import declared_price

JSON_SCRIPT = re.compile(r"<script[^>]+type=[\"']application/json[\"'][^>]*>(.*?)</script>", re.I | re.S)
META = re.compile(r"<meta\s+[^>]*>", re.I)
H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
TAG = re.compile(r"<[^>]+>")


@dataclass
class ExtractedProduct:
    url: str
    store: str = ""
    name: str = ""
    description: str = ""
    brand: str = ""
    sku: str = ""
    mpn: str = ""
    gtin: str = ""
    price: float | None = None
    currency: str = ""
    availability: str = ""
    breadcrumbs: list[str] = field(default_factory=list)
    declared_category: str = ""
    category: str | None = None
    category_source: str = ""
    category_confidence: float = 0.0
    image_urls: list[tuple[str, str]] = field(default_factory=list)   # (адрес, източник)
    json_ld_images: list[str] = field(default_factory=list)
    image_hints: dict[str, dict] = field(default_factory=dict)         # адрес → какво показва според магазина
    specs: dict[str, str] = field(default_factory=dict)                # таблицата със спецификации, цялата
    features: dict = field(default_factory=dict)                       # числата и материалите по части от нея
    variants: list[dict] = field(default_factory=list)                 # вариантите на продукта (цвят, размер)
    dimensions: DimensionResult | None = None
    materials: list[dict] = field(default_factory=list)
    colour: dict = field(default_factory=dict)
    method: str = ""                   # http | cache | browser
    sources: dict[str, str] = field(default_factory=dict)   # поле → откъде
    status: str = "ok"
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "ok" and bool(self.name)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["dimensions"] = self.dimensions.as_dict() if self.dimensions else None
        return d


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        return _text(value.get("name") or value.get("@value") or "")
    if isinstance(value, list):
        return ", ".join(t for t in (_text(v) for v in value) if t)
    return htmllib.unescape(TAG.sub(" ", str(value))).strip()


def _types(node: dict) -> set[str]:
    t = node.get("@type")
    return {str(x).lower() for x in (t if isinstance(t, list) else [t])}


def _walk(node, out: list[dict]) -> None:
    if isinstance(node, dict):
        out.append(node)
        for v in node.values():
            _walk(v, out)
    elif isinstance(node, list):
        for v in node:
            _walk(v, out)


def json_ld_nodes(html: str) -> list[dict]:
    nodes: list[dict] = []
    for block in LD_SCRIPT.findall(html or ""):
        try:
            data = json.loads(block.strip())
        except (ValueError, TypeError):
            # някои магазини слагат нов ред в низ — втори опит без тях
            try:
                data = json.loads(re.sub(r"[\r\n\t]+", " ", block.strip()))
            except (ValueError, TypeError):
                continue
        _walk(data, nodes)
    return nodes


def _images_of(value) -> list[str]:
    out = []
    for v in value if isinstance(value, list) else [value]:
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            url = v.get("contentUrl") or v.get("url") or v.get("@id")
            if isinstance(url, str):
                out.append(url)
    return out


def _price_of(offers) -> tuple[float | None, str, str]:
    """Цената от Offer/AggregateOffer (за вариантите — най-ниската)."""
    for offer in offers if isinstance(offers, list) else [offers]:
        if not isinstance(offer, dict):
            continue
        raw = offer.get("price", offer.get("lowPrice"))
        if raw is None and isinstance(offer.get("priceSpecification"), dict):
            raw = offer["priceSpecification"].get("price")
        try:
            price = float(str(raw).replace(",", ".")) if raw is not None else None
        except ValueError:
            price = None
        if price and price >= 1.0:
            return price, str(offer.get("priceCurrency") or ""), _text(offer.get("availability")).rsplit("/", 1)[-1]
    return None, "", ""


def _meta(html: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for tag in META.findall(html):
        key = re.search(r"(?:property|name|itemprop)=[\"']([^\"']+)", tag, re.I)
        val = re.search(r"content=[\"']([^\"']*)", tag, re.I)
        if key and val and key.group(1).lower() not in out:
            out[key.group(1).lower()] = htmllib.unescape(val.group(1)).strip()
    return out


def _embedded_products(html: str, payloads: list) -> list[dict]:
    """Продуктови речници от вградения JSON: имат име и цена."""
    found: list[dict] = []
    blocks = []
    for block in JSON_SCRIPT.findall(html or ""):
        try:
            blocks.append(json.loads(block))
        except (ValueError, TypeError):
            continue
    for data in blocks + list(payloads or []):
        nodes: list[dict] = []
        _walk(data, nodes)
        for n in nodes:
            has_name = isinstance(n.get("name") or n.get("title"), str)
            has_price = any(k in n for k in ("price", "salePrice", "currentPrice", "offers"))
            if has_name and has_price:
                found.append(n)
    return found[:5]


class GenericExtractor:
    """Общият четец. Адаптерите наследяват и пипат само куките."""

    # --- куки за адаптерите -----------------------------------------------------
    def clean_name(self, name: str) -> str:
        name = чисто_име(re.split(r"\s+[|–—]\s+", name)[0]) if name else ""
        return re.sub(r"\s+", " ", name).strip()

    def extra_html(self, html: str) -> str:
        """Част от страницата, където магазинът крие спецификациите."""
        return ""

    def gallery(self, html: str) -> list:
        """Галерията, както я обявява магазинът (`core.ingest.gallery`): всички
        кадри в най-големия размер и какво показва всеки. Празно — общият четец."""
        return []

    # --- четенето ---------------------------------------------------------------
    def extract(self, page: Page) -> ExtractedProduct:
        html, url = page.html, page.url
        p = ExtractedProduct(url=url, store=store_name(url), method=page.method)
        nodes = json_ld_nodes(html)
        products = [n for n in nodes if _types(n) & {"product", "productgroup"}]
        # вариантите: групата описва общото, първият вариант — цената
        variants = [v for g in products if "productgroup" in _types(g)
                    for v in (g.get("hasVariant") or []) if isinstance(v, dict)]
        # групата носи общото (марка, снимки, материал); първият вариант —
        # цената и кодовете, които групата няма
        група = next((n for n in products if "productgroup" in _types(n)), None)
        главен = група or next((n for n in products if "product" in _types(n)), {})
        # вариантът на ТАЗИ страница: по адреса, после по заглавието. JYSK
        # обявява групата („BILLUND Гардероби") и всичките ѝ размери с
        # различни цени — първият не е непременно този, който гледаме.
        h1_text = _text(H1.search(html).group(1)) if H1.search(html) else ""
        og_title = _meta(html).get("og:title", "")
        всички_продукти = variants + [n for n in products if "product" in _types(n) and n not in variants]

        def _адрес(a: str) -> str:
            return a.split("?")[0].split("#")[0].rstrip("/").lower()

        def _същият(n: dict) -> bool:
            оферти = n.get("offers")
            адреси = [str(n.get("url") or ""), str(n.get("@id") or "")] + [
                str(o.get("url") or "") for o in (оферти if isinstance(оферти, list) else [оферти])
                if isinstance(o, dict)]
            if any(a and _адрес(a) == _адрес(url) for a in адреси):
                return True
            име = re.sub(r"\s+", " ", _text(n.get("name"))).lower()
            h1 = re.sub(r"\s+", " ", h1_text).lower()
            # JYSK: <h1> = „BILLUND  Гардероб BILLUND 80x193 …" — името е вътре
            return len(име) > 12 and (име in h1 or име == og_title.lower().split("|")[0].strip())

        вариант = next((n for n in всички_продукти if _същият(n)), None)
        if група is not None and вариант is not None:
            variants = [вариант] + [v for v in variants if v is not вариант]
            p.name, p.sources["name"] = _text(вариант.get("name")), "json_ld"

        def set_(field_: str, value, source: str) -> None:
            if value and not getattr(p, field_):
                setattr(p, field_, value)
                p.sources[field_] = source

        # вариантите — за сведение и за да не се смесят снимките им
        for v in variants:
            оферти = v.get("offers")
            оферта = (оферти[0] if isinstance(оферти, list) and оферти else оферти) or {}
            картини = _images_of(v.get("image"))
            p.variants.append({"name": _text(v.get("name")), "colour": _text(v.get("color")),
                               "sku": _text(v.get("sku")), "url": str(оферта.get("url") or v.get("url") or ""),
                               "image": картини[0] if картини else "", "current": v is вариант})

        # 1. JSON-LD
        if главен:
            set_("name", _text(главен.get("name")), "json_ld")
            if вариант is not None:        # описанието на групата често липсва — това на варианта е за този продукт
                set_("description", _text(вариант.get("description"))[:1000], "json_ld")
            set_("description", _text(главен.get("description"))[:1000], "json_ld")
            set_("brand", _text(главен.get("brand")), "json_ld")
            set_("sku", _text(главен.get("sku") or главен.get("productID")), "json_ld")
            set_("mpn", _text(главен.get("mpn")), "json_ld")
            set_("gtin", _text(главен.get("gtin13") or главен.get("gtin") or главен.get("gtin8")), "json_ld")
            set_("declared_category", _text(главен.get("category")), "json_ld")
            for v in variants:
                set_("sku", _text(v.get("sku")), "json_ld")
                set_("gtin", _text(v.get("gtin13") or v.get("gtin")), "json_ld")
                set_("mpn", _text(v.get("mpn")), "json_ld")
            for кандидат in [главен] + variants:
                price, currency, availability = _price_of(кандидат.get("offers"))
                if price:
                    set_("price", price, "json_ld")
                    set_("currency", currency.upper(), "json_ld")
                    set_("availability", availability, "json_ld")
                    break
            for n in [главен] + variants + [n for n in nodes if "imageobject" in _types(n)]:
                for img in _images_of(n.get("image") if "imageobject" not in _types(n) else n):
                    if img not in p.json_ld_images:
                        p.json_ld_images.append(img)
        for n in nodes:
            if "breadcrumblist" in _types(n):
                for item in n.get("itemListElement") or []:
                    if isinstance(item, dict):
                        name = _text(item.get("name") or (item.get("item") or {}).get("name")
                                     if isinstance(item.get("item"), dict) else item.get("name"))
                        if name:
                            p.breadcrumbs.append(name)

        # 2. вграден JSON и мрежата на браузъра
        for n in _embedded_products(html, page.json_payloads):
            set_("name", _text(n.get("name") or n.get("title")), "embedded_json")
            raw = n.get("price") or n.get("salePrice") or n.get("currentPrice")
            if isinstance(raw, dict):
                raw = raw.get("value") or raw.get("amount")
            try:
                set_("price", float(str(raw).replace(",", ".")) if raw else None, "embedded_json")
            except ValueError:
                pass
            set_("sku", _text(n.get("sku") or n.get("id")), "embedded_json")

        # 3. метаданни
        meta = _meta(html)
        set_("name", meta.get("og:title", ""), "meta")
        set_("description", meta.get("og:description", "")[:1000], "meta")
        try:
            set_("price", float(meta.get("product:price:amount", "").replace(",", ".") or 0) or None, "meta")
        except ValueError:
            pass
        set_("currency", meta.get("product:price:currency", "").upper(), "meta")
        set_("sku", meta.get("sku", "") or meta.get("product:retailer_item_id", ""), "meta")
        set_("brand", meta.get("product:brand", "") or meta.get("brand", ""), "meta")

        # 4. видимият HTML
        h1 = H1.search(html)
        set_("name", _text(h1.group(1)) if h1 else "", "html")
        title = TITLE.search(html)
        set_("name", _text(title.group(1)) if title else "", "html")
        if not p.price:
            price, currency = declared_price(html)
            set_("price", price, "html")
            set_("currency", currency, "html")
        if p.price and not p.currency:
            p.currency = "BGN" if "лв" in html.lower() else "EUR"
            p.sources["currency"] = "html"
        if p.currency in ("ЛВ", "ЛВ.", "BGL"):
            p.currency = "BGN"

        p.name = self.clean_name(p.name)
        if not p.name:
            p.status = "no_product"
            p.warnings.append("страницата не обявява име на продукт")
            return p
        if not главен and not p.sources.get("price"):
            p.warnings.append("страницата не обявява продукт по Schema.org — четено от HTML")

        # вид, размери, материал, цвят, снимки
        p.category, p.category_source, p.category_confidence = detect_category(
            p.name, p.breadcrumbs, p.declared_category)
        full = html + self.extra_html(html)
        p.dimensions = extract_dimensions(full, p.name, p.category or "")
        declared_materials = [_text(главен.get("material"))] if главен.get("material") else []
        p.materials = extract_materials(full, p.name, declared_materials)
        обявен_цвят = _text((вариант or {}).get("color")) or (_text(главен.get("color")) if главен else "")
        p.colour = extract_colour(full, p.name, обявен_цвят)
        from core.ingest.features import features, spec_table
        from core.ingest.images import collect_urls

        p.specs = spec_table(full)
        p.features = features(p.specs)
        галерия = self.gallery(html)
        if галерия:
            # магазинът сам изброява кадрите на ТОЗИ продукт — без свързаните продукти,
            # в най-големия размер и с вида на всеки
            p.image_urls = [(g.url, "gallery_json") for g in галерия]
            p.image_hints = {g.url: g.hint() for g in галерия}
        else:
            p.image_urls = collect_urls(html, url, p.json_ld_images)
        if p.price is None:
            p.warnings.append("цената не е намерена")
        if p.category is None:
            p.warnings.append("видът не е разпознат — избери го")
        if p.dimensions and not p.dimensions.verified:
            p.warnings.append("размерите не са сигурни — потвърди ги")
        return p


class JyskAdapter(GenericExtractor):
    """JYSK: заглавието е „Име | JYSK"; JSON-LD обявява свързаните
    продукти — главният е първият."""

    def clean_name(self, name: str) -> str:
        return super().clean_name(re.sub(r"\s*\|\s*JYSK.*$", "", name, flags=re.I))

    def gallery(self, html: str) -> list:
        from core.ingest.gallery import jysk_gallery

        return jysk_gallery(html)


class HomeMaxAdapter(GenericExtractor):
    """Home Max: към заглавието добавя номер и „на топ цена"; мярката е
    пред числото („Широчина см | 60") — чете се от `core.specs`."""


class IkeaAdapter(GenericExtractor):
    """IKEA: размерите са в раздела „Размери на продукта" като
    „Широчина: 220 см" — общият четец ги хваща; заглавието носи вида и
    цвета след запетая."""

    def clean_name(self, name: str) -> str:
        return super().clean_name(re.sub(r"\s*-\s*IKEA.*$", "", name, flags=re.I))


ADAPTERS: dict[str, type[GenericExtractor]] = {
    "jysk.bg": JyskAdapter, "homemax.bg": HomeMaxAdapter, "ikea.bg": IkeaAdapter, "ikea.com": IkeaAdapter,
}

STORES = {"jysk.bg": "JYSK", "moemax.bg": "mömax", "technopolis.bg": "Технополис", "emag.bg": "eMAG",
          "homemax.bg": "Home Max", "praktiker.bg": "Praktiker", "bauhaus.bg": "Bauhaus",
          "videnov.bg": "Мебели Виденов", "aiko-bg.com": "Мебели AIKO", "ikea.bg": "IKEA",
          "ikea.com": "IKEA", "mr-bricolage.bg": "Mr. Bricolage"}


def store_name(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")
    for домейн, име in STORES.items():
        if host == домейн or host.endswith("." + домейн):
            return име
    return host


def extractor_for(url: str) -> GenericExtractor:
    host = urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")
    for домейн, cls in ADAPTERS.items():
        if host == домейн or host.endswith("." + домейн):
            return cls()
    return GenericExtractor()


def analyze_url(url: str, use_cache: bool = True, allow_browser: bool = True) -> ExtractedProduct:
    """Адрес → продукт. Суровата страница първо; браузър — само ако тя не
    обявява продукт и Playwright е наличен."""
    page = fetch_page(url, use_cache)
    if page.status == "robots":
        return ExtractedProduct(url=url, store=store_name(url), status="robots",
                                warnings=["robots.txt на магазина забранява тази страница — не се чете"])
    extractor = extractor_for(url)
    product = extractor.extract(page) if page.ok else None
    нужен_браузър = product is None or product.price is None or not product.json_ld_images and not product.image_urls
    if нужен_браузър and allow_browser:
        rendered = render_page(url, use_cache)
        if rendered.ok:
            second = extractor.extract(rendered)
            if second.ok and (product is None or (second.price and not product.price)):
                second.warnings.append("страницата е прочетена с браузър")
                return second
        elif product is None:
            return ExtractedProduct(url=url, store=store_name(url), status=page.status,
                                    warnings=[f"страницата не се чете ({page.status}); "
                                              f"браузър: {rendered.status}"])
    if product is None:
        return ExtractedProduct(url=url, store=store_name(url), status=page.status,
                                warnings=[f"страницата не се чете ({page.status})"])
    return product
