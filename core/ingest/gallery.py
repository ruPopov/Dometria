"""Галерията на магазина: всички снимки на продукта в най-големия размер и — когато
магазинът го казва — какво показва всяка.

Общият четец (`core.ingest.images.collect_urls`) взима каквото е в ``<img>`` — при JYSK
това е средният размер (600 px) и без нищо за изгледа. А страницата им носи целия
списък (``images_sorted`` в ``data-jysk-react-properties``): всеки кадър в пет размера
и с вида си — „cut out front“, „cut out side“, „cut out back“, „cut out front right“,
„detail #2“, „environment single product“. Това е по-сигурно от всяко отгатване по
пропорции или от Gemini: изгледът е обявен от този, който е снимал.

`view_from_label` превежда такъв етикет към нашите видове (както в
`core.reconstruct.views`): front, back, side, three_quarter, top, detail, context,
function (отворен/разгънат), drawing. Непознат етикет → празно: изгледът се решава
както досега.
"""
from __future__ import annotations

import html as htmllib
import json
import re
from dataclasses import dataclass

# по-дългите първи: „front right“ е под ъгъл, не отпред
VIEW_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("drawing", ("dimension", "drawing", "measure", "sketch", "line art", "чертеж", "схема")),
    ("context", ("environment", "lifestyle", "ambient", "interior", "roomset", "mood", "интериор")),
    ("function", ("function", "opened", "open", "unfolded", "отворен", "разгънат")),
    ("detail", ("detail", "close up", "closeup", "close-up", "zoom", "детайл")),
    ("three_quarter", ("front right", "front left", "right front", "left front", "back right", "back left",
                       "angle", "angled", "perspective", "3/4", "three quarter", "под ъгъл")),
    ("top", ("top", "above", "отгоре")),
    ("back", ("back", "rear", "отзад")),
    ("side", ("side", "profile", "отстрани", "профил")),
    ("front", ("front", "frontal", "отпред")),
)
ORDER = ("front", "side", "three_quarter", "back", "top", "function", "drawing", "", "detail", "context")
REACT = re.compile(r"data-jysk-react-properties=\"([^\"]*)\"")
# от най-големия; „quickview“ е квадратен изрез за бърз преглед
JYSK_SIZES = ("wd3.extralarge", "wd3.large", "wd3.medium", "wd3.quickview", "wd3.teaser", "wd3.small")


@dataclass
class GalleryImage:
    url: str
    view: str = ""        # front | back | side | three_quarter | top | detail | context | function | drawing | ""
    label: str = ""       # както го нарича магазинът
    facing: str = ""      # под ъгъл: коя страна се вижда до лицето (left/right)

    def hint(self) -> dict:
        return {"view_hint": self.view, "label": self.label, "facing": self.facing}


def view_from_label(label: str) -> tuple[str, str]:
    """(изглед, посока) от етикета на магазина; непознат → ("", "")."""
    text = re.sub(r"[-_#]+", " ", (label or "").lower())
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return "", ""
    for view, words in VIEW_WORDS:
        for word in words:
            if re.search(rf"(?<![a-zа-я]){re.escape(word)}(?![a-zа-я])", text):
                facing = ""
                if view == "three_quarter":
                    facing = "right" if "right" in text else "left" if "left" in text else ""
                return view, facing
    return "", ""


def in_order(images: list[GalleryImage]) -> list[GalleryImage]:
    """Изрязаните изгледи първи (отпред, отстрани, под ъгъл, отзад) — от тях се мери;
    после отвореният, чертежът, отблизо и стаята. В групата — редът на магазина."""
    return sorted(images, key=lambda g: ORDER.index(g.view) if g.view in ORDER else ORDER.index(""))


def jysk_gallery(html: str) -> list[GalleryImage]:
    out: list[GalleryImage] = []
    seen: set[str] = set()
    for found in REACT.finditer(html or ""):
        if "images_sorted" not in found.group(1):
            continue
        try:
            data = json.loads(htmllib.unescape(found.group(1)))
        except ValueError:
            continue
        for image in (data.get("images_sorted") or []) if isinstance(data, dict) else []:
            sizes = image.get("sizes") if isinstance(image, dict) else None
            if not isinstance(sizes, dict):
                continue
            url = next((sizes[s] for s in JYSK_SIZES if isinstance(sizes.get(s), str) and sizes[s]), "")
            if not url:
                continue
            url = "https:" + url if url.startswith("//") else url
            key = url.rsplit("/", 1)[-1]
            if key in seen:
                continue
            seen.add(key)
            label = str(image.get("type") or "")
            view, facing = view_from_label(label)
            if not view and str(image.get("groupName") or sizes.get("image_group") or "") == "cutout":
                view = "three_quarter"           # изрязан, но без посока в името — мери се само по силует
            out.append(GalleryImage(url, view, label, facing))
    return in_order(out)
