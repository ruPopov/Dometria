"""Фотореалистичен изглед („AI Render“) — 3D кадърът става снимка, без да става друг интериор.

Огледът праща точния кадър от камерата на човека, маска (какво да се
обработи; без маска — целият кадър) и кои предмети се виждат. Сървърът
взима данните за предметите от собствения model.json на плана — продукта,
размерите, магазина и снимката му от магазина, — не от браузъра: това, което
стига до Gemini, е само истинското.

Gemini (Nano Banana Pro) получава кадъра, маската и снимките на продуктите
и връща фотореалистичната версия. Маска като отделен вход моделът няма —
затова е второ изображение с обяснение, а след това резултатът се слепва
с оригинала по маската (с омекотен ръб): извън маркираното остава
пиксел по пиксел 3D кадърът. Така „не променяй нищо друго“ е гарантирано,
не само поискано.

Само платените планове: безплатният ключ няма квота за изображения
(проверено на 22.10.2026 — 429 с лимит 0), затова се ползва платеният
(GEMINI_API_KEY_PAID) и всеки план има свой месечен брой (pricing.json →
ai_renders).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REFS_CACHE = ROOT / ".cache" / "ai-refs"
# водният знак: истинското лого за тъмен фон (бял надпис, лилавата къща) — непроменено
WATERMARK = ROOT / "web" / "assets" / "brand" / "dometria-logo-dark.png"
WATERMARK_WIDTH = 0.16                  # от ширината на снимката

# Nano Banana Pro — „професионален двигател с разсъждение“, за прецизни
# редакции; при претоварване или липса — Nano Banana 2.1. И двата са видими
# с нашите ключове (models.list, 22.10.2026).
MODELS = [m.strip() for m in os.environ.get("AI_RENDER_MODELS", "gemini-3-pro-image,gemini-nano-banana-2.1").split(",")
          if m.strip()]
IMAGE_SIZE = os.environ.get("AI_RENDER_SIZE", "2K")
TIMEOUT_S = float(os.environ.get("AI_RENDER_TIMEOUT_S", "150"))
# (модел, пауза преди опита в секунди): при временна грешка — пак, после резервният
ATTEMPTS = [(0, 0), (0, 8), (1, 0), (0, 25), (1, 20)]
MAX_REFERENCES = 4                      # Pro приема до 6 изображения на обекти; кадърът и маската са отделно
MAX_REF_BYTES = 6 * 1024 * 1024
MAX_EDGE = 4096                          # кадърът — до 4K по дългата страна
WORKERS = int(os.environ.get("AI_RENDER_WORKERS", "2"))

# Съотношенията, които моделът дава (image_config.aspect_ratio).
ASPECTS = {"1:1": 1.0, "4:3": 4 / 3, "3:4": 3 / 4, "3:2": 3 / 2, "2:3": 2 / 3, "5:4": 5 / 4, "4:5": 4 / 5,
           "16:9": 16 / 9, "9:16": 9 / 16, "21:9": 21 / 9}


class RenderError(RuntimeError):
    def __init__(self, message: str, status: int = 400, kind: str = "other"):
        super().__init__(message)
        self.status = status
        self.kind = kind


def nearest_aspect(width: int, height: int) -> str:
    """Най-близкото съотношение, което моделът дава. Огледът реже кадъра до
    него още при заснемането — тук само се проверява."""
    r = width / height
    return min(ASPECTS, key=lambda k: abs(ASPECTS[k] - r) / ASPECTS[k])


# ------------------------------------------------------------------ сцената

CATEGORY_EN = {
    "sofa": "sofa", "armchair": "armchair", "coffee_table": "coffee table", "side_table": "side table",
    "tv_stand": "TV unit", "tv": "television", "rug": "rug", "floor_lamp": "floor lamp", "table_lamp": "table lamp",
    "ceiling_lamp": "ceiling lamp", "pendant": "pendant lamp", "dining_table": "dining table", "chair": "dining chair",
    "bed": "bed", "wardrobe": "wardrobe", "nightstand": "bedside table", "dresser": "chest of drawers",
    "desk": "desk", "office_chair": "office chair", "cabinet": "shelving unit", "bookcase": "bookcase",
    "curtain": "curtain", "blind": "blind", "plant": "plant", "wall_art": "framed wall art", "mirror": "mirror",
    "cushion": "cushion", "throw": "throw blanket", "vase": "vase", "track": "ceiling track", "track_spot": "track spotlight",
    "kitchen": "kitchen unit", "kitchen_upper": "kitchen wall cabinet", "fridge": "refrigerator", "sink": "sink",
    "toilet": "toilet", "bathtub": "bathtub", "shower": "shower enclosure", "washbasin": "washbasin",
    "washing_machine": "washing machine", "shoe_cabinet": "shoe cabinet", "coat_rack": "coat rack",
}
ROOM_EN = {"Спалня": "bedroom", "Дневна": "living room", "Кухня": "kitchen", "Баня": "bathroom", "Антре": "entrance hall",
           "Килер": "storage room", "Балкон": "balcony", "Детска": "children's room", "Кабинет": "study",
           "Тоалетна": "toilet", "Трапезария": "dining room"}


def _items(model: dict, style: str | None) -> dict[str, dict]:
    """Всички предмети на стила — по името на възела в сцената (node)."""
    styles = model.get("styles") or {}
    style = style if style in styles else model.get("default_style") or next(iter(styles), None)
    if not style:
        return {}
    st = styles[style]
    return {i["node"]: i for i in [*st.get("items", []), *st.get("decor", [])] if i.get("node")}


def scene_objects(model: dict, style: str | None, seen: list[dict]) -> list[dict]:
    """Предметите в кадъра — данните от плана, подредени по това колко се виждат.

    `seen` идва от огледа: [{node, pixels, in_mask, bbox}] — само кои и колко,
    всичко друго (продукт, размер, цвят, снимка) е от model.json."""
    items = _items(model, style)
    out = []
    for s in seen[:60]:
        entry = items.get(str(s.get("node", "")))
        if not entry:
            continue
        product = entry.get("product") or {}
        size = entry.get("size_mm") or []
        out.append({
            "node": entry["node"],
            "type": CATEGORY_EN.get(entry.get("category"), (entry.get("category") or "object").replace("_", " ")),
            "category": entry.get("category"),
            "room": ROOM_EN.get(entry.get("room"), entry.get("room")),
            "name": product.get("name") or entry.get("name"),
            "brand": product.get("shop"),
            "size_mm": [round(float(v)) for v in size[:3]] if len(size) >= 3 else None,
            "position_m": [round(float(v), 2) for v in (entry.get("position") or [])[:3]],
            "rotation_deg": entry.get("yaw_deg"),
            "colour": entry.get("tint") or entry.get("note"),
            "price": product.get("price"), "currency": product.get("currency"),
            "url": product.get("url"),
            "reference_image": product.get("image") if str(product.get("image", "")).startswith("http") else None,
            "pixels": float(s.get("pixels") or 0), "in_mask": float(s.get("in_mask") or 0),
            "bbox": s.get("bbox"),
        })
    out.sort(key=lambda o: -(o["in_mask"] if o["in_mask"] else o["pixels"] * 0.25))
    return out


def references_for(objects: list[dict], masked: bool) -> list[dict]:
    """Кои продукти получават снимка за образец: истински продукт със снимка,
    видим поне малко (в маската, ако има маска), най-видимите първо."""
    chosen, seen_urls = [], set()
    for o in objects:
        if not o["reference_image"] or o["reference_image"] in seen_urls:   # четири завеси — една снимка
            continue
        share = o["in_mask"] if masked else o["pixels"]
        if share < 0.004:                      # под 0,4 % от кадъра — снимката не помага
            continue
        chosen.append(o)
        seen_urls.add(o["reference_image"])
        if len(chosen) >= MAX_REFERENCES:
            break
    return chosen


def fetch_reference(url: str) -> bytes | None:
    """Снимката на продукта от магазина (кеширана), до 1024 px, JPEG.

    Адресът е от model.json, но пак минава през netguard: само публични
    адреси, и при пренасочване."""
    from core import netguard

    REFS_CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(url.encode()).hexdigest()[:32]
    cached = REFS_CACHE / f"{key}.jpg"
    if cached.exists():
        return cached.read_bytes()
    if not netguard.public_url(url):
        return None
    import urllib.request

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Dometria AI Render)",
                                                   "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"})
        with netguard.open_public(req, 20) as r:
            data = r.read(MAX_REF_BYTES + 1)
        if len(data) > MAX_REF_BYTES:
            return None
        from PIL import Image

        im = Image.open(io.BytesIO(data))
        im = im.convert("RGBA") if im.mode in ("P", "LA") else im
        if im.mode == "RGBA":                   # прозрачният фон на магазина — бял
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[3])
            im = bg
        im = im.convert("RGB")
        im.thumbnail((1024, 1024))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=90)
        cached.write_bytes(buf.getvalue())
        return buf.getvalue()
    except Exception:
        return None


# ------------------------------------------------------------------ промптът

def build_prompt(context: dict, objects: list[dict], refs: list[dict], masked: bool) -> str:
    """Указанието към модела: да направи точно този проект реален — не нов."""
    lines = [
        "Transform the supplied 3D interior render (IMAGE 1) into a highly photorealistic architectural photograph.",
        "",
        "CRITICAL CONSTRAINT: The supplied image represents an existing, already designed space. Do NOT redesign it.",
        "",
        "Preserve exactly:",
        "- camera position, lens, framing and perspective (the output must overlay IMAGE 1 pixel for pixel)",
        "- room geometry, dimensions and proportions",
        "- walls, ceiling and floor, and their finishes and colours",
        "- doors and windows, their sizes and positions",
        "- furniture placement, object dimensions, layout and composition",
        "",
        "Only increase visual realism. Replace the synthetic 3D appearance with physically believable real-world "
        "materials, lighting, shadows, reflections and surface detail. The result should look like a photograph "
        "taken with a high-quality full-frame camera in a real, completed interior.",
        "",
        "Colours and materials: keep the colour, tone and material of every surface and every object exactly as "
        "in IMAGE 1 (light oak stays light oak, white stays white, the same paint colour on the walls), unless a "
        "product photograph below shows that real product — then match the photograph.",
        "",
        "Do NOT add furniture. Do NOT remove furniture. Do NOT move objects. Do NOT invent architectural elements, "
        "decorations, plants, artworks or accessories. Do NOT alter the layout. Do NOT change the camera. "
        "Do NOT stylize the scene.",
        "",
        "Photographic realism: physically plausible daylight and artificial light, soft realistic shadows and contact "
        "shadows, natural global illumination and light bounce, believable reflections, realistic glass, real wood "
        "grain, real textile weave and folds, subtle material imperfections, realistic roughness, natural exposure "
        "and white balance, gentle photographic depth.",
        "Avoid: over-perfect surfaces, glow or bloom, HDR look, oversharpening, plastic-looking materials, "
        "invented decorations, deformed furniture, changed architecture, any text or watermark.",
    ]
    if masked:
        lines += [
            "",
            "MASKED EDIT: IMAGE 2 is a black-and-white mask of the same size as IMAGE 1. White marks the region to make "
            "photorealistic; black must stay as in IMAGE 1. Only modify the white region, except for a tiny "
            "surrounding adjustment if physically consistent lighting, reflections or shadows require it. "
            "Everything outside the white region must remain visually consistent with the original image.",
        ]
    scene = []
    if context.get("room"):
        scene.append(f"Room: {context['room']}.")
    if context.get("time") == "night":
        scene.append("Time: evening, after dark; the interior lamps are on — keep exactly the lighting of the render.")
    elif context.get("time") == "day":
        scene.append("Time: daytime; daylight through the windows as in the render.")
    if context.get("style"):
        scene.append(f"Interior style of the design: {context['style']}.")
    if context.get("floor"):
        scene.append(f"Floor finish: {context['floor']}.")
    if context.get("walls"):
        scene.append(f"Wall paint colour: {context['walls']}.")
    if context.get("ceiling_height_m"):
        scene.append(f"Ceiling height: {context['ceiling_height_m']} m.")
    if context.get("view") == "cutaway":
        scene.append("The view is a cutaway from above (walls cut at a fixed height, no ceiling) — keep it a cutaway "
                     "architectural model view, do not add ceilings or close the walls.")
    if scene:
        lines += ["", "SCENE (from the project data):", *scene]
    visible = [o for o in objects if (o["in_mask"] if masked else o["pixels"]) >= 0.002][:18]
    if visible:
        lines += ["", "OBJECTS IN THE IMAGE (from the project data; keep each one exactly where and as large as it is):"]
        for o in visible:
            bits = [o["type"]]
            if o["name"]:
                bits.append(f"“{o['name']}”")
            if o["brand"]:
                bits.append(f"by {o['brand']}")
            if o["size_mm"]:
                bits.append("{}×{}×{} mm (W×D×H)".format(*o["size_mm"]))
            if o["colour"] and isinstance(o["colour"], str) and len(o["colour"]) < 80:
                bits.append(f"colour/material note: {o['colour']}")
            if o["room"]:
                bits.append(f"in the {o['room']}")
            lines.append("- " + ", ".join(bits))
    if refs:
        first = 3 if masked else 2
        lines += ["", "REAL PRODUCTS: the following images are the manufacturers' product photographs of real products "
                      "that appear in the render. Make each of them look exactly like its photograph — the same "
                      "shape, proportions, materials, colours, legs, seams and identifying details. Do not invent a "
                      "different version. Keep the position, size and orientation they have in IMAGE 1."]
        for n, o in enumerate(refs):
            lines.append(f"- IMAGE {first + n}: {o['type']} “{o['name']}”" + (f" ({o['brand']})" if o["brand"] else ""))
    lines += ["", "Return one photorealistic image with exactly the same framing as IMAGE 1. "
                  "Quality over creativity: be faithful to the design rather than impressive."]
    return "\n".join(lines)


# ------------------------------------------------------------------ Gemini

def _client(key: str):
    from google import genai
    from google.genai import types

    return genai.Client(api_key=key, http_options=types.HttpOptions(timeout=int(TIMEOUT_S * 1000)))


def call_gemini(key: str, model: str, prompt: str, images: list[bytes], aspect: str) -> bytes:
    """Едно извикване. Връща PNG/JPEG байтовете на изображението или ProviderError."""
    from google.genai import types

    from providers.base import ProviderError, mime_of
    from providers.google import classify

    client = _client(key)
    contents = [prompt, *(types.Part.from_bytes(data=b, mime_type=mime_of(b)) for b in images)]
    try:
        response = client.models.generate_content(
            model=model, contents=contents,
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(aspect_ratio=aspect, image_size=IMAGE_SIZE),
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ))
    except Exception as error:   # noqa: BLE001 — всяка грешка става ProviderError с вид
        raise classify(error) from error
    for candidate in response.candidates or []:
        for part in (candidate.content.parts if candidate.content else []) or []:
            if part.inline_data and part.inline_data.data:
                return part.inline_data.data
    reason = ""
    if response.candidates:
        reason = str(response.candidates[0].finish_reason or "")
    if response.prompt_feedback and response.prompt_feedback.block_reason:
        reason = str(response.prompt_feedback.block_reason)
    raise ProviderError(f"Gemini не върна изображение ({reason or 'без причина'})", kind="response")


def generate(key: str, prompt: str, images: list[bytes], aspect: str, on_stage=lambda s: None,
             sleep=time.sleep) -> tuple[bytes, str]:
    """С повторни опити и резервен модел. Връща (изображение, модел)."""
    from providers.base import ProviderError

    last: ProviderError | None = None
    skip: set[int] = set()
    for model_index, pause in ATTEMPTS:
        if model_index >= len(MODELS) or model_index in skip:
            continue
        if pause:
            on_stage("retrying")
            sleep(pause)
        model = MODELS[model_index]
        try:
            on_stage("rendering")
            return call_gemini(key, model, prompt, images, aspect), model
        except ProviderError as error:
            last = error
            if error.kind == "model":
                skip.add(model_index)
                continue
            if error.kind in ("auth", "quota", "config", "input"):
                break
            # temporary, response (без изображение), other — още един опит
    raise last or ProviderError("Gemini не отговори", kind="other")


# ------------------------------------------------------------------ слепването

def composite(original_png: bytes, generated: bytes, mask_png: bytes | None, feather_px: float) -> bytes:
    """Резултатът в точния размер на кадъра; с маска — само в маркираното,
    с омекотен ръб (feather), извън него — оригиналният 3D кадър."""
    from PIL import Image, ImageFilter

    original = Image.open(io.BytesIO(original_png)).convert("RGB")
    out = Image.open(io.BytesIO(generated)).convert("RGB")
    if out.size != original.size:
        # същото съотношение (заснето е по него) — само мащаб; ако все пак се различава, реже се от центъра
        ow, oh = out.size
        tw, th = original.size
        if abs(ow / oh - tw / th) > 0.01:
            if ow / oh > tw / th:
                nw = round(oh * tw / th)
                out = out.crop(((ow - nw) // 2, 0, (ow - nw) // 2 + nw, oh))
            else:
                nh = round(ow * th / tw)
                out = out.crop((0, (oh - nh) // 2, ow, (oh - nh) // 2 + nh))
        out = out.resize(original.size, Image.LANCZOS)
    if mask_png is not None:
        mask = Image.open(io.BytesIO(mask_png)).convert("L")
        if mask.size != original.size:
            raise RenderError("маската не е с размера на кадъра", 400)
        if feather_px > 0:
            mask = mask.filter(ImageFilter.GaussianBlur(radius=feather_px))
        out = Image.composite(out, original, mask)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=93, subsampling=0, optimize=True)
    return buf.getvalue()


def watermark(jpeg: bytes) -> bytes:
    """Логото на Dometria долу вдясно — на всяко копие (изтеглено или запазено от
    огледа). Мека сянка под него, за да се чете и върху светъл интериор."""
    from PIL import Image, ImageFilter

    photo = Image.open(io.BytesIO(jpeg)).convert("RGB")
    logo = Image.open(WATERMARK).convert("RGBA")
    w = max(120, round(photo.width * WATERMARK_WIDTH))
    logo = logo.resize((w, round(w * logo.height / logo.width)), Image.LANCZOS)
    margin = round(photo.width * 0.022)
    x, y = photo.width - logo.width - margin, photo.height - logo.height - margin
    layer = Image.new("RGBA", photo.size, (0, 0, 0, 0))
    # сянката: силуетът на логото, размит и прозрачен
    alpha = logo.split()[3]
    shadow = Image.new("RGBA", logo.size, (10, 8, 30, 0))
    shadow.putalpha(alpha.point(lambda a: a * 0.45))
    pad = round(w * 0.06)
    padded = Image.new("RGBA", (logo.width + pad * 2, logo.height + pad * 2), (0, 0, 0, 0))
    padded.paste(shadow, (pad, pad))
    padded = padded.filter(ImageFilter.GaussianBlur(radius=max(2, w * 0.02)))
    layer.alpha_composite(padded, (x - pad, y - pad + max(1, round(w * 0.006))))
    logo.putalpha(alpha.point(lambda a: round(a * 0.92)))
    layer.alpha_composite(logo, (x, y))
    out = Image.alpha_composite(photo.convert("RGBA"), layer).convert("RGB")
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=93, subsampling=0, optimize=True)
    return buf.getvalue()


def _png_info(data: bytes) -> tuple[int, int]:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        if im.format != "PNG":
            raise RenderError("кадърът трябва да е PNG", 415)
        return im.size


def mask_coverage(mask_png: bytes) -> float:
    from PIL import Image

    with Image.open(io.BytesIO(mask_png)) as im:
        hist = im.convert("L").histogram()
    total = sum(hist)
    return sum(c for v, c in enumerate(hist) if v >= 128) / total if total else 0.0


# ------------------------------------------------------------------ задачите

@dataclass
class Job:
    id: str
    owner: int
    plan: str
    folder: Path
    stage: str = "queued"           # queued → references → rendering → finalizing → done | error
    status: str = "running"
    error: str | None = None
    model: str | None = None
    created: float = field(default_factory=time.time)
    finished: float | None = None


class Jobs:
    """Задачите на заден план — Gemini отговаря за 20–90 секунди, по-дълго
    от разумна HTTP заявка. Огледът пита за етапа; етапите са истинските."""

    def __init__(self, workers: int = WORKERS):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._slots = threading.Semaphore(workers)

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def running_for(self, owner: int) -> int:
        with self._lock:
            return sum(1 for j in self._jobs.values() if j.owner == owner and j.status == "running")

    def start(self, job: Job, work) -> None:
        with self._lock:
            self._jobs[job.id] = job
            # старите приключени задачи не стоят в паметта вечно
            for jid in [k for k, j in self._jobs.items() if j.finished and time.time() - j.finished > 3600]:
                del self._jobs[jid]

        def run():
            with self._slots:
                try:
                    work(job)
                    job.stage, job.status = "done", "done"
                except RenderError as error:
                    job.stage, job.status, job.error = "error", "error", str(error)
                except Exception as error:   # noqa: BLE001
                    job.stage, job.status = "error", "error"
                    job.error = getattr(error, "args", [None])[0] or "неочаквана грешка"
                finally:
                    job.finished = time.time()
        threading.Thread(target=run, name=f"ai-render-{job.id}", daemon=True).start()


JOBS = Jobs()


def new_job_id() -> str:
    return uuid.uuid4().hex[:16]


def run_job(job: Job, *, key: str, capture: bytes, mask: bytes | None, feather: float, context: dict,
            model: dict, record=lambda: None) -> None:
    """Цялата работа на една задача: данните → образците → Gemini → слепване → запис."""
    from providers.base import ProviderError

    job.stage = "references"
    width, height = _png_info(capture)
    aspect = nearest_aspect(width, height)
    if abs(ASPECTS[aspect] - width / height) / ASPECTS[aspect] > 0.012:
        raise RenderError("кадърът трябва да е заснет в съотношение, което моделът дава", 400)
    style = context.get("style_id")
    objects = scene_objects(model, style, context.get("seen") or [])
    masked = mask is not None
    refs = references_for(objects, masked)
    ref_images, used_refs = [], []
    for o in refs:
        data = fetch_reference(o["reference_image"])
        if data:
            ref_images.append(data)
            used_refs.append(o)
    prompt = build_prompt(context, objects, used_refs, masked)
    images = [capture, *([mask] if masked else []), *ref_images]
    try:
        generated, model_name = generate(key, prompt, images, aspect, on_stage=lambda s: setattr(job, "stage", s))
    except ProviderError as error:
        status = {"quota": 503, "auth": 503, "config": 503}.get(error.kind, 502)
        message = {"quota": "Услугата за фотореалистичен изглед временно не е достъпна (квота). Опитайте по-късно.",
                   "auth": "Услугата за фотореалистичен изглед не е настроена.",
                   "config": "Услугата за фотореалистичен изглед не е настроена.",
                   "response": "Моделът не върна изображение. Опитайте отново или маркирайте по-малка зона.",
                   }.get(error.kind, "Gemini не отговори навреме. Опитайте отново.")
        raise RenderError(message, status, error.kind) from error
    job.model = model_name
    job.stage = "finalizing"
    result = watermark(composite(capture, generated, mask, feather))
    job.folder.mkdir(parents=True, exist_ok=True)
    (job.folder / "input.png").write_bytes(capture)
    if masked:
        (job.folder / "mask.png").write_bytes(mask)
    (job.folder / "raw").write_bytes(generated)
    (job.folder / "result.jpg").write_bytes(result)
    (job.folder / "meta.json").write_text(json.dumps({
        "id": job.id, "plan": job.plan, "model": model_name, "aspect": aspect, "size": [width, height],
        "masked": masked, "feather": feather, "created": job.created, "finished": time.time(),
        "references": [{"node": o["node"], "name": o["name"], "image": o["reference_image"]} for o in used_refs],
        "camera": context.get("camera"), "prompt": prompt,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    record()


def check_request(data: dict) -> tuple[bytes, bytes | None, float, dict]:
    """Проверява тялото на заявката: кадър (PNG), маска (PNG, същият размер) или null, омекотяване, контекст."""
    import base64
    import binascii

    def b64(name: str) -> bytes:
        value = data.get(name)
        if not isinstance(value, str):
            raise RenderError(f"липсва {name}", 400)
        if value.startswith("data:"):
            value = value.split(",", 1)[1]
        try:
            return base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError):
            raise RenderError(f"{name} не е валиден base64", 400) from None

    capture = b64("capture")
    width, height = _png_info(capture)
    if max(width, height) > MAX_EDGE or min(width, height) < 256:
        raise RenderError("кадърът трябва да е между 256 и 4096 пиксела", 400)
    mask = None
    if data.get("mask") is not None:
        mask = b64("mask")
        if _png_info(mask) != (width, height):
            raise RenderError("маската трябва да е с размера на кадъра", 400)
        coverage = mask_coverage(mask)
        if coverage < 0.0005:
            raise RenderError("маркираната зона е празна — маркирайте или изберете целия изглед", 400)
        if coverage > 0.995:
            mask = None                     # всичко е маркирано — целият кадър
    try:
        feather = float(data.get("feather", 6))
    except (TypeError, ValueError):
        feather = 6.0
    feather = max(0.0, min(64.0, feather))
    context = data.get("context") if isinstance(data.get("context"), dict) else {}
    # само познатите полета, с разумна дължина — нищо свободно не стига до промпта без проверка
    clean = {}
    for k in ("room", "style", "style_id", "floor", "walls", "time", "view"):
        v = context.get(k)
        if isinstance(v, str) and 0 < len(v) <= 80:
            clean[k] = v
    if isinstance(context.get("ceiling_height_m"), (int, float)):
        clean["ceiling_height_m"] = round(float(context["ceiling_height_m"]), 2)
    if isinstance(context.get("camera"), dict):
        cam = context["camera"]
        clean["camera"] = {k: cam[k] for k in ("position", "quaternion", "fov", "aspect", "mode") if k in cam}
    seen = context.get("seen")
    if isinstance(seen, list):
        clean["seen"] = [s for s in seen[:200] if isinstance(s, dict) and isinstance(s.get("node"), str)
                         and len(s["node"]) < 200]
    return capture, mask, feather, clean
