"""Гардеробът от снимката: колко врати, къде е огледалото, къде са дръжките.

Снимката на магазина е под лек ъгъл — пикселите не са сантиметри. Затова:

1. **перспектива**: четирите ъгъла на силуета се изправят (хомография) в
   правоъгълник с **истинските** пропорции 179 : 201 — оттук нататък всеки
   пиксел е еднакъв брой милиметри по двете оси;
2. **цветове**: основният цвят на тялото (дървото), огледалото (светло и
   безцветно), тъмното (дръжки, фуги);
3. **хоризонтални граници**: горната рамка и цокълът — най-силните
   хоризонтални ръбове в горните и долните 12 %;
4. **огледалото**: светлите ивици по височината на вратите; летвите, които
   го делят на стъкла — редовете, където огледалото прекъсва;
5. **дръжките**: тъмните петна с размер на дръжка (1–6 см × 5–25 см);
6. **врати**: фугите — тъмни вертикални линии в дървото; броят се сверява
   с дръжките (плъзгащата врата има една) и с текста („3 врати“).

Всеки параметър носи увереност и откъде е; каквото снимката не показва
(дебелината на плоскостта, вътрешността при затворени врати), се взима
по вида и се отбелязва като прието.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

import numpy as np
from PIL import Image
from scipy import ndimage
from scipy.signal import find_peaks

from core.reconstruct.views import body_colour, hsv, lab, load_rgb, product_mask

BOARD_MM = 18.0          # плоскост ПДЧ — типичната; от снимката не се вижда
RECT_W = 600             # ширина на изправения кадър в пиксели


@dataclass
class Param:
    value: object
    confidence: float
    source: str

    def as_dict(self):
        return asdict(self)


@dataclass
class FrontAnalysis:
    """Какво казва един изглед отпред — в мм, от левия ръб и от пода."""

    path: str
    mm_per_px: float
    frontal: float = 0.0          # 1 — силуетът е правоъгълник (гледано право отпред)
    top_mm: Param | None = None
    plinth_mm: Param | None = None
    side_mm: Param | None = None
    mirrors: list[dict] = field(default_factory=list)     # {x0, x1, y0, y1, panes: [(y0, y1)]}
    handles: list[dict] = field(default_factory=list)     # {x, y, w, h}
    seams: list[float] = field(default_factory=list)      # x на фугите между вратите
    top_candidates: list[float] = field(default_factory=list)
    plinth_candidates: list[float] = field(default_factory=list)
    body_rgb: list[float] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self):
        d = asdict(self)
        for k in ("top_mm", "plinth_mm", "side_mm"):
            d[k] = getattr(self, k).as_dict() if getattr(self, k) else None
        return d


# --- перспективата ---------------------------------------------------------------

def corners(mask: np.ndarray) -> np.ndarray:
    """Горе-ляво, горе-дясно, долу-дясно, долу-ляво на силуета."""
    ys, xs = np.where(mask)
    pts = np.stack([xs, ys], axis=1).astype(float)
    return np.array([pts[np.argmin(xs + ys)], pts[np.argmax(xs - ys)],
                     pts[np.argmax(xs + ys)], pts[np.argmax(ys - xs)]])


def homography(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """3×3 матрица, която праща точките dst → src (за Image.transform)."""
    A = []
    for (x, y), (u, v) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y, -u])
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y, -v])
    _, _, vt = np.linalg.svd(np.asarray(A))
    H = vt[-1].reshape(3, 3)
    return H / H[2, 2]


def rectify(a: np.ndarray, mask: np.ndarray, real_w: float, real_h: float) -> tuple[np.ndarray, float]:
    """Силуетът → правоъгълник в истинските пропорции. Връща и мм/пиксел."""
    q = corners(mask)
    Wr = RECT_W
    Hr = int(round(RECT_W * real_h / real_w))
    dst = np.array([[0, 0], [Wr - 1, 0], [Wr - 1, Hr - 1], [0, Hr - 1]], float)
    H = homography(q, dst)
    img = Image.fromarray((a * 255).astype(np.uint8))
    out = img.transform((Wr, Hr), Image.PERSPECTIVE, tuple(H.flatten()[:8]), Image.BICUBIC)
    return np.asarray(out).astype(np.float32) / 255.0, real_w / Wr


def frontal_score(q: np.ndarray) -> float:
    """Колко право отпред е снимано: при изглед право отпред лявият и
    десният ръб на силуета са равни, горният и долният — също."""
    ляв, десен = np.linalg.norm(q[3] - q[0]), np.linalg.norm(q[2] - q[1])
    горен, долен = np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[3])
    return round(float(1.0 - abs(ляв - десен) / max(ляв, десен) - abs(горен - долен) / max(горен, долен)), 4)


# --- анализът -----------------------------------------------------------------------

def _peaks(profile: np.ndarray, lo: int, hi: int, prominence: float) -> list[int]:
    seg = profile[lo:hi]
    if len(seg) < 3:
        return []
    found, props = find_peaks(seg, prominence=prominence)
    order = np.argsort(-props["prominences"])
    return [int(found[i]) + lo for i in order]


def analyze_front(path: str, real_mm) -> FrontAnalysis:
    real_w, _, real_h = real_mm
    a0 = load_rgb(path, 1200)
    mask0 = product_mask(a0)
    R, k = rectify(a0, mask0, real_w, real_h)
    Hr, Wr = R.shape[:2]
    fa = FrontAnalysis(path, round(k, 3), frontal_score(corners(mask0)))
    body = body_colour(R, np.ones(R.shape[:2], bool))
    fa.body_rgb = [round(float(c), 3) for c in body]
    L = lab(R)
    dE = np.linalg.norm(L - lab(body[None, None])[0, 0], axis=2)
    S = hsv(R)
    is_body = dE < 16
    is_mirror = (S[..., 1] < 0.16) & (S[..., 2] > 0.55) & ~is_body
    is_dark = S[..., 2] < 0.22

    # 3. горна рамка и цокъл — хоризонтални ръбове в центъра на ширината
    gy = np.abs(np.diff(ndimage.gaussian_filter(L[..., 0], 1.2), axis=0))
    # само колоните без огледало: ръбът светло/дърво на огледалото е по-силен
    # от ръба на рамката и иначе го засенчва
    без_огледало = is_mirror.mean(axis=0) < 0.2
    без_огледало[:int(Wr * 0.08)] = без_огледало[int(Wr * 0.92):] = False
    row_edge = gy[:, без_огледало].mean(axis=1) if без_огледало.any() else gy.mean(axis=1)
    top = _peaks(row_edge, 2, int(Hr * 0.12), 0.3)
    bottom = _peaks(row_edge, int(Hr * 0.85), Hr - 2, 0.3)
    # всички значими ръбове — за проверката на модела („има ли ръб там,
    # където е на снимката"), не за избора
    fa.top_candidates = [round((y + 1) * k, 1) for y in top]
    fa.plinth_candidates = [round((Hr - y - 1) * k, 1) for y in bottom]
    fa.top_mm = Param(round((top[0] + 1) * k, 1), 0.7, "хоризонтален ръб горе") if top else \
        Param(40.0, 0.3, "прието: няма ясен ръб горе")
    fa.plinth_mm = Param(round((Hr - bottom[0] - 1) * k, 1), 0.7, "хоризонтален ръб долу") if bottom else \
        Param(60.0, 0.3, "прието: няма ясен ръб долу")
    y_top = int(fa.top_mm.value / k)
    y_bot = Hr - int(fa.plinth_mm.value / k)
    band = slice(y_top + 3, y_bot - 3)

    # 4. огледалото — светли ивици по височината на вратите
    labels, n = ndimage.label(ndimage.binary_closing(is_mirror, iterations=2))
    # петната едно над друго в една колона са една ивица: летвите между
    # стъклата я режат на части (в изгледа на модела — по-ясно от снимката)
    петна = []
    for sl in ndimage.find_objects(labels):
        if sl is None:
            continue
        y0p, y1p, x0p, x1p = sl[0].start, sl[0].stop - 1, sl[1].start, sl[1].stop - 1
        if (y1p - y0p) >= 0.06 * (y_bot - y_top) and (x1p - x0p) >= 6:
            петна.append([x0p, x1p, y0p, y1p])
    групи: list[list[int]] = []
    for p_ in sorted(петна, key=lambda q: q[2]):
        for g in групи:
            общо = min(g[1], p_[1]) - max(g[0], p_[0])
            if общо >= 0.7 * min(g[1] - g[0], p_[1] - p_[0]):
                g[0], g[1], g[2], g[3] = min(g[0], p_[0]), max(g[1], p_[1]), min(g[2], p_[2]), max(g[3], p_[3])
                break
        else:
            групи.append(list(p_))
    for x0, x1, y_min, y_max in групи:
        if (y_max - y_min) / max(1, y_bot - y_top) < 0.25:
            continue
        # стъклата: редовете в средата на ивицата, където огледалото прекъсва
        mid = slice(x0 + (x1 - x0) // 4, x1 - (x1 - x0) // 4 + 1)
        прекъсва = is_mirror[:, mid].mean(axis=1) > 0.5
        rows = np.where(прекъсва[y_min:y_max + 1])[0]
        panes, start = [], None
        for y in range(y_min, y_max + 2):
            on = y <= y_max and прекъсва[y]
            if on and start is None:
                start = y
            elif not on and start is not None:
                if y - start > 8:
                    panes.append((round(start * k, 1), round((y - 1) * k, 1)))
                start = None
        fa.mirrors.append({"x0": round(float(x0) * k, 1), "x1": round(float(x1) * k, 1),
                           "y0": round(float(Hr - y_max) * k, 1), "y1": round(float(Hr - y_min) * k, 1),
                           "panes": [(round(real_h - b, 1), round(real_h - t, 1)) for t, b in panes[::-1]],
                           "rows": int(len(rows))})
    fa.mirrors.sort(key=lambda m: m["x0"])

    # 5. дръжките — тъмни петна с размер на дръжка
    labels, n = ndimage.label(is_dark & (np.arange(Hr)[:, None] > y_top) & (np.arange(Hr)[:, None] < y_bot))
    for i in range(1, n + 1):
        ys, xs = np.where(labels == i)
        w_mm, h_mm = (np.ptp(xs) + 1) * k, (np.ptp(ys) + 1) * k
        if 8 <= w_mm <= 70 and 45 <= h_mm <= 260 and h_mm > 1.6 * w_mm:
            fa.handles.append({"x": round(float(xs.mean()) * k, 1), "y": round(real_h - float(ys.mean()) * k, 1),
                               "w": round(w_mm, 1), "h": round(h_mm, 1)})
    fa.handles.sort(key=lambda h: h["x"])

    # 6. фугите — тъмни тънки вертикални линии в дървото на вратите
    gx = ndimage.gaussian_filter(L[..., 0], 1.0)
    тъмно = (ndimage.uniform_filter(gx, size=(1, 9)) - gx)          # по-тъмно от съседите встрани
    тъмно[~is_body] = 0
    col = np.clip(тъмно[band], 0, None).mean(axis=0)
    for h in fa.handles:                                              # дръжката не е фуга
        c = int(h["x"] / k)
        col[max(0, c - 8):c + 9] = 0
    for m in fa.mirrors:                                              # ръбът на огледалото също
        col[max(0, int(m["x0"] / k) - 5):int(m["x0"] / k) + 6] = 0
        col[max(0, int(m["x1"] / k) - 5):int(m["x1"] / k) + 6] = 0
    side_peaks = _peaks(col, 1, int(Wr * 0.06), 0.15)
    fa.side_mm = Param(round((side_peaks[0] + 0.5) * k, 1), 0.5, "тъмна линия до ръба") if side_peaks else \
        Param(BOARD_MM, 0.3, "прието: плоскост 18 мм")
    fa.seams = sorted(round(p * k, 1) for p in _peaks(col, int(Wr * 0.1), int(Wr * 0.9), 0.35)[:6])
    return fa


# --- от изгледите към параметри --------------------------------------------------

TEXT_DOORS = re.compile(r"(\d)\s*(?:врати|вратни|плъзгащи врати|doors?)", re.I)


def doors_from_text(*texts: str) -> int | None:
    for t in texts:
        found = TEXT_DOORS.search(t or "")
        if found:
            return int(found.group(1))
    return None


def sliding_from_text(*texts: str) -> bool | None:
    joined = " ".join(t or "" for t in texts).lower()
    if "плъзга" in joined or "sliding" in joined or "шиби" in joined:
        return True
    if "панти" in joined or "hinged" in joined:
        return False
    return None


def _median(values):
    return float(np.median(values)) if values else None


def wardrobe_params(views: list[FrontAnalysis], real_mm, name: str = "", description: str = "",
                    overrides: dict | None = None, hints: dict | None = None) -> dict:
    """Параметрите за строителя — от всички изгледи отпред, текста и
    поправките на човека. Всеки параметър: стойност, увереност, откъде."""
    W, D, H = real_mm
    ov = overrides or {}
    out: dict = {"width": W, "depth": D, "height": H, "evidence": {}}
    ev = out["evidence"]

    def put(key, value, conf, source):
        out[key] = value
        ev[key] = {"value": value, "confidence": round(conf, 2), "source": source}

    # основният изглед — най-правият (правоъгълен силует); другите проверяват
    views = sorted(views, key=lambda v: -v.frontal)
    primary = views[0]
    ev["primary_view"] = {"value": primary.path.rsplit("/", 1)[-1], "confidence": primary.frontal,
                          "source": f"най-прав изглед отпред (от {len(views)})"}
    for key, attr, default in (("top_mm", "top_mm", 40.0), ("plinth_mm", "plinth_mm", 60.0)):
        own = getattr(primary, attr)
        others = [getattr(v, attr).value for v in views[1:] if getattr(v, attr)]
        if key in ov:
            put(key, float(ov[key]), 1.0, "човек")
        elif own and own.confidence >= 0.5:
            съгласни = [o for o in others if abs(o - own.value) < 0.35 * own.value]
            put(key, own.value, 0.8 if съгласни else 0.6,
                f"основният изглед" + (f"; другите: {others}" if others else ""))
        else:
            put(key, default, 0.3, "прието по вида")
    # страничната плоскост: под ъгъл изгледът я показва дебела — от
    # снимката не се мери надеждно; плоскост 18 мм, освен ако човекът каже друго
    put("side_mm", float(ov.get("side_mm", BOARD_MM)), 1.0 if "side_mm" in ov else 0.4,
        "човек" if "side_mm" in ov else "прието: плоскост 18 мм (снимката не я показва надеждно)")

    # огледала: брой ивици, ширина, стъкла — съгласие между изгледите
    strips = [v.mirrors for v in views if v.mirrors]
    if "mirror" in ov:
        put("mirror", bool(ov["mirror"]), 1.0, "човек")
    else:
        put("mirror", bool(strips), 0.9 if len(strips) == len(views) else 0.6,
            f"огледало в {len(strips)} от {len(views)} изгледа")
    if out["mirror"] and strips:
        m = (primary.mirrors or max(strips, key=lambda s: sum(m["rows"] for m in s)))[0]
        widths = [s[0]["x1"] - s[0]["x0"] for s in strips]
        panes = [len(s[0]["panes"]) for s in strips]
        pane_n = int(round(_median(panes))) if panes else 1
        put("mirror_width_mm", round(_median(widths), 1), 0.8 if max(widths) - min(widths) < 60 else 0.55,
            "ширината на светлата ивица")
        put("mirror_x_mm", float(m["x0"]), 0.7, "положението в основния изглед")
        put("mirror_panes", int(ov.get("mirror_panes", pane_n)), 1.0 if "mirror_panes" in ov else
            (0.85 if len(set(panes)) == 1 else 0.6), f"летвите в огледалото ({panes})")
        put("mirror_y_mm", [float(m["y0"]), float(m["y1"])], 0.7, "височината на ивицата")

    # дръжки
    handle_counts = [len(v.handles) for v in views]
    if "handles" in ov:
        put("handle_count", int(ov["handles"]), 1.0, "човек")
    else:
        put("handle_count", int(round(_median(handle_counts))) if handle_counts else 0,
            0.9 if len(set(handle_counts)) == 1 else 0.6, f"тъмни петна с размер на дръжка ({handle_counts})")
    hs = primary.handles
    if hs:
        put("handle_size_mm", [round(_median([h["w"] for h in hs]), 1), round(_median([h["h"] for h in hs]), 1)],
            0.7, "размерът на петната")
        put("handle_y_mm", round(_median([h["y"] for h in hs]), 1), 0.75, "височината на петната")
    out["handles_x_mm"] = [h["x"] for h in hs]

    # врати: фуги, дръжки, текст — гласуване
    гласове = {}
    text_n = doors_from_text(name, description)
    if text_n:
        гласове["текст"] = text_n
    # фугите не гласуват: жилката на дървото дава същите тъмни линии
    ev["seams_seen"] = {"value": [len(v.seams) for v in views], "confidence": 0.2,
                        "source": "тъмни вертикални линии — не се ползват за броя врати"}
    if out["handle_count"]:
        гласове["дръжки"] = out["handle_count"]
    hints = hints or {}
    if hints.get("doors"):
        гласове["gemini"] = int(hints["doors"])       # видял е снимката и заглавието
    # видът на вратите се решава по откритото на снимката — не по поправения брой
    открити_врати = max(set(гласове.values()), key=list(гласове.values()).count) if гласове else None
    if "doors" in ov:
        put("doors", int(ov["doors"]), 1.0, "човек")
    elif гласове:
        броеве = list(гласове.values())
        n = max(set(броеве), key=броеве.count)
        съгласни = броеве.count(n) / len(броеве)
        еднакви_изгледи = len(set(handle_counts)) == 1 and len(views) > 1
        увереност = 0.5 + 0.45 * съгласни if len(гласове) > 1 else (0.85 if еднакви_изгледи else 0.65)
        put("doors", n, увереност, "гласуване: " + ", ".join(f"{k} {v}" for k, v in гласове.items())
            + (f" (еднакво в {len(views)} изгледа)" if еднакви_изгледи else ""))
    else:
        put("doors", max(2, round(W / 700)), 0.3, "прието по ширината")

    sliding = sliding_from_text(name, description)
    if "door_type" in ov:
        put("door_type", ov["door_type"], 1.0, "човек")
    elif sliding is not None:
        put("door_type", "sliding" if sliding else "hinged", 0.9, "текст")
    elif hints.get("door_type") in ("sliding", "hinged"):
        по_една = out["handle_count"] == (открити_врати or out["doors"])
        съгласни = (hints["door_type"] == "sliding") == по_една
        put("door_type", hints["door_type"], 0.9 if съгласни else 0.7,
            "Gemini" + (" и по една дръжка на врата" if съгласни and по_една else
                        "; дръжките казват друго" if not съгласни else ""))
    else:
        # по една вдлъбната дръжка на врата, до ръба ѝ — плъзгащи
        по_една = out["handle_count"] == (открити_врати or out["doors"])
        put("door_type", "sliding" if по_една else "hinged", 0.7 if по_една else 0.5,
            "по една дръжка на врата" if по_една else "дръжките не са по една на врата")

    # границите на вратите. Плъзгащите са равни по ширина и се застъпват —
    # така се правят; фугите на снимката не се четат надеждно (жилката на
    # дървото дава същите тъмни линии). Отворящите се — по фугите, ако са
    # колкото трябва, иначе на равни части.
    n = out["doors"]
    inner0, inner1 = out["side_mm"], W - out["side_mm"]
    good = [s for s in primary.seams if inner0 + 100 < s < inner1 - 100]
    if out["door_type"] != "sliding" and len(good) == n - 1:
        edges = [inner0] + good + [inner1]
        ev["door_edges"] = {"value": edges, "confidence": 0.7, "source": "фугите в основния изглед"}
    else:
        edges = [inner0 + (inner1 - inner0) * i / n for i in range(n + 1)]
        ev["door_edges"] = {"value": [round(e, 1) for e in edges], "confidence": 0.75 if out["door_type"] == "sliding" else 0.45,
                            "source": "равни врати — плъзгащите се правят еднакви" if out["door_type"] == "sliding"
                            else f"равни части (фуги: {len(good)}, трябват {n - 1})"}
    out["door_edges"] = [round(e, 1) for e in edges]
    out["overlap_mm"] = 30.0 if out["door_type"] == "sliding" else 0.0

    # коя врата е с огледало: тази, в която е ивицата
    out["mirror_door"] = None
    if out["mirror"] and "mirror_x_mm" in out:
        c = out["mirror_x_mm"] + out["mirror_width_mm"] / 2
        out["mirror_door"] = next((i for i in range(n) if edges[i] <= c <= edges[i + 1]), n // 2)
    if "mirror_door" in ov:
        out["mirror_door"] = int(ov["mirror_door"])
    ev["mirror_door"] = {"value": out["mirror_door"], "confidence": 0.7 if out["mirror"] else 0.0,
                         "source": "вратата, в която е огледалната ивица"}
    # дръжка на всяка врата: тази, която стои в нея (по една), на поне 35 мм
    # от ръба; врата без открита дръжка — до външния ѝ ръб
    import bisect

    по_врати: dict[int, float] = {}
    for x in out["handles_x_mm"]:
        i = min(n - 1, max(0, bisect.bisect_right(edges, x) - 1))
        по_врати.setdefault(i, x)
    out["door_handles"] = []
    for i in range(n):
        x0, x1 = edges[i], edges[i + 1]
        x = по_врати.get(i)
        off = (x - x0) if x is not None else (60.0 if i < n / 2 else (x1 - x0) - 60.0)
        out["door_handles"].append(round(float(np.clip(off, 35.0, (x1 - x0) - 35.0)), 1))
    ev["door_handles"] = {"value": out["door_handles"], "confidence": 0.7 if len(по_врати) == n else 0.45,
                          "source": f"{len(по_врати)} от {n} врати с открита дръжка"}
    # огледалото — спрямо своята врата (вратите се плъзгат: в различните
    # изгледи ивицата е на различно място, но в собствената врата — на едно)
    if out["mirror"] and out["mirror_door"] is not None:
        d = out["mirror_door"]
        off = out["mirror_x_mm"] - edges[d]
        dw = edges[d + 1] - edges[d]
        out["mirror_offset_mm"] = round(float(np.clip(off, 40.0, dw - out["mirror_width_mm"] - 40.0)), 1)
    return out
