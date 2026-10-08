"""Материалът и цветът на продукта — нормализирани.

„Oak veneer" → ``{"material_type": "wood", "material_name": "oak",
"finish": "veneer"}``. Думите идват от страницата (JSON-LD ``material`` и
``color``, редовете „Материал:"/„Цвят:" в спецификациите) и от името.
Цветът се превежда в RGB от същата таблица, с която вече се строят
моделите (`core.colours`), за да излезе новият продукт в същия тон,
в който и старите.
"""
from __future__ import annotations

import re

from core.colours import colour_from_name, материали_от_името
from core.specs import _plain

# дума → (вид, име)
MATERIALS: tuple[tuple[str, str, str], ...] = (
    ("дъб", "wood", "oak"), ("oak", "wood", "oak"), ("орех", "wood", "walnut"), ("walnut", "wood", "walnut"),
    ("бук", "wood", "beech"), ("beech", "wood", "beech"), ("бор", "wood", "pine"), ("pine", "wood", "pine"),
    ("бамбук", "wood", "bamboo"), ("bamboo", "wood", "bamboo"), ("ратан", "wood", "rattan"),
    ("rattan", "wood", "rattan"), ("масив", "wood", "solid wood"), ("solid wood", "wood", "solid wood"),
    ("дърв", "wood", "wood"), ("wood", "wood", "wood"),
    ("мдф", "board", "mdf"), ("mdf", "board", "mdf"), ("пдч", "board", "particleboard"),
    ("particleboard", "board", "particleboard"), ("chipboard", "board", "particleboard"),
    ("кадифе", "fabric", "velvet"), ("velvet", "fabric", "velvet"), ("букле", "fabric", "boucle"),
    ("boucle", "fabric", "boucle"), ("лен", "fabric", "linen"), ("linen", "fabric", "linen"),
    ("памук", "fabric", "cotton"), ("cotton", "fabric", "cotton"), ("полиестер", "fabric", "polyester"),
    ("polyester", "fabric", "polyester"), ("текстил", "fabric", "fabric"), ("плат", "fabric", "fabric"),
    ("fabric", "fabric", "fabric"),
    ("еко кожа", "leather", "faux leather"), ("faux leather", "leather", "faux leather"),
    ("кожа", "leather", "leather"), ("leather", "leather", "leather"),
    ("месинг", "metal", "brass"), ("brass", "metal", "brass"), ("хром", "metal", "chrome"),
    ("chrome", "metal", "chrome"), ("неръждаем", "metal", "stainless steel"),
    ("stainless", "metal", "stainless steel"), ("стомана", "metal", "steel"), ("steel", "metal", "steel"),
    ("алуминий", "metal", "aluminium"), ("alumin", "metal", "aluminium"), ("метал", "metal", "metal"),
    ("metal", "metal", "metal"), ("iron", "metal", "iron"),
    ("закалено стъкло", "glass", "tempered glass"), ("tempered glass", "glass", "tempered glass"),
    ("стъкл", "glass", "glass"), ("glass", "glass", "glass"),
    ("санитарен фаянс", "ceramic", "ceramic"), ("керамик", "ceramic", "ceramic"), ("ceramic", "ceramic", "ceramic"),
    ("порцелан", "ceramic", "porcelain"), ("porcelain", "ceramic", "porcelain"),
    ("акрил", "plastic", "acrylic"), ("acrylic", "plastic", "acrylic"),
    ("мрамор", "stone", "marble"), ("marble", "stone", "marble"), ("травертин", "stone", "travertine"),
    ("камък", "stone", "stone"), ("stone", "stone", "stone"),
    ("пластмас", "plastic", "plastic"), ("plastic", "plastic", "plastic"), ("полипропилен", "plastic", "pp"),
)
FINISHES: tuple[tuple[str, str], ...] = (
    ("фурнир", "veneer"), ("veneer", "veneer"), ("мат", "matt"), ("matt", "matt"), ("matte", "matt"),
    ("гланц", "gloss"), ("gloss", "gloss"), ("сатен", "satin"), ("satin", "satin"),
    ("лакиран", "lacquered"), ("lacquer", "lacquered"), ("меламин", "melamine"), ("melamine", "melamine"),
    ("прахово", "powder coated"), ("powder", "powder coated"), ("четкан", "brushed"), ("brushed", "brushed"),
)

LABEL = re.compile(r"\b(Материал[иа]?|Material[s]?|Изработка|Дамаска|Upholstery|Frame|Рамка)\s*[:|]\s*"
                   r"([^|]{2,80})", re.I)
COLOUR_LABEL = re.compile(r"\b(Цвят|Colou?r)\s*[:|]\s*([^|]{2,40})", re.I)


def _съвпада(текст: str, дума: str) -> bool:
    """Начало на дума: „дъб" хваща „дъбов", но „бор" не хваща „бордо"."""
    опашка = {"бор": r"(?!до)", "лен": r"(?!т)"}.get(дума, "")
    return re.search(rf"(?<!\w){re.escape(дума)}{опашка}", текст, re.I) is not None


def _цяла(текст: str, дума: str) -> bool:
    """Дума с до три букви окончание: „мат/матов", но не „материал"."""
    return re.search(rf"(?<!\w){re.escape(дума)}\w{{0,3}}(?!\w)", текст, re.I) is not None


def normalize_material(text: str, source: str) -> list[dict]:
    out: list[dict] = []
    for дума, вид, име in MATERIALS:
        if _съвпада(text, дума) and not any(m["material_name"] == име for m in out):
            if any(m["material_type"] == вид and m["material_name"] == вид for m in out):
                out = [m for m in out if not (m["material_type"] == вид and m["material_name"] == вид)]
            if any(m["material_type"] == вид for m in out) and име == вид:
                continue            # „дърво" след „дъб" не добавя нищо
            finish = next((f for d, f in FINISHES if _цяла(text, d)), "")
            out.append({"material_type": вид, "material_name": име, "finish": finish, "source": source})
    return out


def extract_materials(html: str, name: str, declared: list[str] | None = None) -> list[dict]:
    """Материалите: обявените за машините, после спецификациите, после името."""
    out: list[dict] = []
    for текст in declared or []:
        out += normalize_material(текст, "json_ld")
    for found in LABEL.finditer(_plain(html)):
        out += normalize_material(found.group(2), "product_specifications")
    out += normalize_material(name, "product_name")
    seen, unique = set(), []
    for m in out:
        if m["material_name"] not in seen:
            seen.add(m["material_name"])
            unique.append(m)
    return unique[:4]


def extract_colour(html: str, name: str, declared: str = "") -> dict:
    """Цветът: име, RGB и откъде. Цветът в името е най-точен за модела —
    от него се строи; обявеният отделно е справка."""
    rgb, дума = colour_from_name(name)
    if дума:
        return {"name": дума, "rgb": list(rgb), "hex": _hex(rgb), "source": "product_name"}
    for текст, откъде in ((declared, "json_ld"),
                          (next((m.group(2) for m in COLOUR_LABEL.finditer(_plain(html))), ""),
                           "product_specifications")):
        if текст:
            rgb, дума = colour_from_name(текст)
            if дума:
                return {"name": текст.strip().lower()[:40], "rgb": list(rgb), "hex": _hex(rgb), "source": откъде}
            return {"name": текст.strip().lower()[:40], "rgb": None, "hex": None, "source": откъде}
    return {"name": "", "rgb": None, "hex": None, "source": ""}


def model_kinds(name: str, category: str) -> tuple[str, str]:
    """Видът на материала за строителя (тяло, детайл) — както при старите продукти."""
    return материали_от_името(name, category)


def _hex(rgb) -> str:
    return "#" + "".join(f"{round(max(0, min(1, c)) * 255):02x}" for c in rgb)
