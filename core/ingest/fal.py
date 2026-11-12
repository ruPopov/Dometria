"""TRELLIS през fal.ai — платен външен генератор на 3D модел от снимка.

Както Tripo (`core/ingest/tripo.py`), не се пуска сам: само когато
администратор натисне бутона в Studio, и резултатът е **кандидат** до основния
модел (`core/ingest/candidates.py`). Цена по страницата на fal.ai към
11.11.2026: 0,02 $ на генерация за `fal-ai/trellis`; неуспешните заявки и
чакането на опашката не се таксуват.

Опашката на fal (документацията „Queue“):

    POST https://queue.fal.run/fal-ai/trellis            {"image_url": …}       → request_id
    POST https://queue.fal.run/fal-ai/trellis/multi      {"image_urls": […]}    → request_id
    GET  https://queue.fal.run/fal-ai/trellis/requests/<id>/status   IN_QUEUE | IN_PROGRESS | COMPLETED
    GET  https://queue.fal.run/fal-ai/trellis/requests/<id>          {"model_mesh": {"url": …}}

Адресите за статус и резултат са само със собственика и приложението
(`fal-ai/trellis`), и за двата входа. Снимките се пращат вградени (data URI) —
така fal не тегли нищо от нашия сървър и не се качват файлове предварително.

Ключът е само в `FAL_KEY` (средата или `.env` на сървъра). Не излиза към
браузъра, в записите, в съобщенията и в логовете. Заявката за генериране се
прави **веднъж**: при мрежова грешка не е ясно дали е създадена, затова
кандидатът става „не е ясно“ и нова не се пуска сама.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from core.ingest.tripo import TripoError as GeneratorError

QUEUE = "https://queue.fal.run"
APP = "fal-ai/trellis"
ENV_KEY = "FAL_KEY"
SINGLE, MULTI = "trellis_single", "trellis_multi"
GENERATORS = {SINGLE: "TRELLIS от една снимка", MULTI: "TRELLIS от няколко изгледа"}
PRICE_USD = 0.02                         # fal.ai/pricing, 11.11.2026 — за показване, не за сметки
TEXTURE_SIZE = 2048                      # 512 | 1024 | 2048
MESH_SIMPLIFY = 0.95                     # 0.9–0.98 (по подразбиране 0.95)
MAX_IMAGE_SIDE = 1536
MAX_MODEL_BYTES = 300 * 1024 * 1024
POLL_INTERVAL_S = 3.0
POLL_TIMEOUT_S = 15 * 60
TIMEOUT_S = 60
ДОВЕРЕНИ = (".fal.media", ".fal.run", ".fal.ai")
_ID = re.compile(r"^[\w-]{8,100}$")


def _env(name: str) -> str:
    стойност = os.environ.get(name, "")
    if not стойност:
        файл = Path(__file__).resolve().parent.parent.parent / ".env"
        if файл.exists():
            for ред in файл.read_text(encoding="utf-8", errors="ignore").splitlines():
                if ред.strip().startswith(name + "="):
                    стойност = ред.split("=", 1)[1].strip().strip("'\"")
    return стойност


def config() -> dict:
    """За страницата: настроен ли е и колко струва — без ключа."""
    return {"configured": len(_env(ENV_KEY)) > 8, "price_usd": PRICE_USD, "generators": GENERATORS}


def redact(text: str, key: str | None = None) -> str:
    key = key or _env(ENV_KEY)
    text = str(text)
    if key and len(key) > 8:
        text = text.replace(key, "***")
        for част in key.split(":"):
            if len(част) > 8:
                text = text.replace(част, "***")
    return re.sub(r"(?i)(authorization:\s*key\s+)\S+", r"\1***", text)


# Светлите предмети излизаха с черна текстура: TRELLIS прелива над 255 и бялото се
# завърта към 0 (скрин KORUP: средна яркост 1,6 от 255). Предметът се изпраща потъмнен
# (×GAIN) на чисто бял фон, а свалената текстура се изсветлява обратно (brighten_glb).
GAIN = 0.82


def _за_trellis(path: Path):
    """Предметът потъмнен на чисто бял фон. Снимка без прозрачност първо се изрязва
    (core.ingest.cutout.for_trellis); ако не стане — праща се както е."""
    import tempfile

    import numpy as np
    from PIL import Image

    with Image.open(path) as img:
        img.load()
        img = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("RGB")
    if img.mode == "RGB":
        from core.ingest import cutout

        with tempfile.TemporaryDirectory() as tmp:
            try:
                рез = cutout.for_trellis(path, Path(tmp) / "cut.png")
                with Image.open(рез["path"]) as cut:
                    img = cut.convert("RGBA")
            except (cutout.CutoutError, OSError, ValueError):
                return img                                   # без маска: както досега
    a = np.asarray(img).astype(np.float32)
    rgb, alpha = a[..., :3] * GAIN, a[..., 3:4] / 255.0
    предмет = Image.fromarray((rgb * alpha + 255.0 * (1 - alpha)).round().astype(np.uint8), "RGB")
    # на квадратно бяло платно с поле — предметът в средата, както TRELLIS го очаква
    страна = int(max(предмет.size) * 1.15)
    платно = Image.new("RGB", (страна, страна), (255, 255, 255))
    платно.paste(предмет, ((страна - предмет.width) // 2, (страна - предмет.height) // 2))
    return платно


def brighten_glb(path: Path, gain: float = 1 / GAIN) -> bool:
    """Текстурата за цвят в GLB — по-светла (обратното на GAIN). Пипат се само
    байтовете на снимката; геометрията и всичко друго остават. Връща дали е сменена."""
    import json as _json
    import struct

    import numpy as np
    from PIL import Image

    data = path.read_bytes()
    n = struct.unpack("<I", data[12:16])[0]
    gltf = _json.loads(data[20:20 + n])
    rest = data[20 + n:]
    binary = rest[8:8 + struct.unpack("<I", rest[:4])[0]]
    цветни = {m.get("pbrMetallicRoughness", {}).get("baseColorTexture", {}).get("index")
              for m in gltf.get("materials", [])} - {None}
    снимки = {gltf["textures"][t]["source"] for t in цветни}
    if not снимки:
        return False
    изгледи = gltf["bufferViews"]
    нови = {}
    for i in снимки:
        bv = изгледи[gltf["images"][i]["bufferView"]]
        стари = binary[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
        with Image.open(io.BytesIO(стари)) as img:
            img.load()
            режим = "RGBA" if "A" in img.getbands() else "RGB"
            a = np.asarray(img.convert(режим)).astype(np.float32)
        a[..., :3] = np.clip(a[..., :3] * gain, 0, 255)
        buf = io.BytesIO()
        Image.fromarray(a.round().astype(np.uint8), режим).save(buf, "PNG")
        нови[gltf["images"][i]["bufferView"]] = (buf.getvalue(), i)
    out = bytearray()
    for k in sorted(range(len(изгледи)), key=lambda k: изгледи[k].get("byteOffset", 0)):
        bv = изгледи[k]
        парче = нови[k][0] if k in нови else binary[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
        out += b"\x00" * (-len(out) % 4)
        bv["byteOffset"], bv["byteLength"] = len(out), len(парче)
        out += парче
    for _, i in нови.values():
        gltf["images"][i]["mimeType"] = "image/png"
    out += b"\x00" * (-len(out) % 4)
    gltf["buffers"][0]["byteLength"] = len(out)
    chunk = _json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    chunk += b" " * (-len(chunk) % 4)
    body = struct.pack("<I", len(chunk)) + b"JSON" + chunk + struct.pack("<I", len(out)) + b"BIN\x00" + bytes(out)
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)
    return True


def image_data_uri(path: Path) -> str:
    """Снимката като вграден адрес: JPEG до 1536 px — предметът изрязан, потъмнен
    (×GAIN) и на чисто бял фон (`_за_trellis`)."""
    try:
        from PIL import Image

        with Image.open(path) as оригинал:                  # размерът — на самата снимка, не на изрязаното
            малка = min(оригинал.size) < 256
        img = _за_trellis(path)
        if малка:
            raise GeneratorError("bad_image", f"снимката {path.name} е под 256 px — твърде малка за модел")
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=92)
    except GeneratorError:
        raise
    except Exception as error:
        raise GeneratorError("bad_image", f"снимката {path.name} не се чете ({type(error).__name__})") from None
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _default_open(method: str, url: str, headers: dict, body: bytes | None, timeout: float):
    заявка = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(заявка, timeout=timeout) as отговор:
            return отговор.status, dict(отговор.headers), отговор.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers or {}), error.read()


def error_from(status: int, payload: dict | None) -> GeneratorError:
    """Отговор с грешка от fal → грешка с вид и обяснение на български."""
    payload = payload if isinstance(payload, dict) else {}
    подробно = payload.get("detail")
    if isinstance(подробно, list):
        подробно = "; ".join(str(d.get("msg", d)) if isinstance(d, dict) else str(d) for d in подробно[:3])
    текст = str(подробно or payload.get("error") or "")[:300]
    вид = str(payload.get("error_type") or "")
    if status in (401, 403):
        if "balance" in текст.lower() or "locked" in текст.lower() or "credit" in текст.lower():
            return GeneratorError("no_credits", "сметката във fal.ai няма кредит — зареди я и пусни пак", status)
        return GeneratorError("auth", "fal.ai отказа ключа (FAL_KEY) — провери го в настройките на сървъра", status)
    if status == 402:
        return GeneratorError("no_credits", "сметката във fal.ai няма кредит — зареди я и пусни пак", status)
    if status == 404:
        return GeneratorError("not_found", "fal.ai не намира заявката — изтекла е или номерът е грешен", status)
    if status == 422 or вид == "bad_request" or status == 400:
        return GeneratorError("bad_image", f"fal.ai не прие заявката ({текст or 'невалидни данни'})", status)
    if status == 429:
        return GeneratorError("rate_limit", "fal.ai ограничава заявките — опитай след малко", status)
    return GeneratorError("server", f"fal.ai върна грешка {status}" + (f" ({вид or текст})" if (вид or текст) else ""), status)


class Client:
    """Заявките към fal.ai. `opener(method, url, headers, body, timeout)` →
    (код, заглавия, тяло) — в тестовете се подменя; истинска заявка там няма."""

    def __init__(self, key: str, opener=None, sleep=time.sleep, clock=time.monotonic):
        if not key or len(key) <= 8:
            raise GeneratorError("no_key", "fal.ai не е настроен — липсва FAL_KEY на сървъра")
        self._key, self._open, self._sleep, self._clock = key, opener or _default_open, sleep, clock

    @classmethod
    def from_env(cls, **kw) -> "Client":
        return cls(_env(ENV_KEY), **kw)

    def __repr__(self) -> str:                # ключът — никога
        return "fal.Client(key=***)"

    def _call(self, method: str, url: str, data: dict | None = None) -> dict:
        тяло = json.dumps(data).encode("utf-8") if data is not None else None
        заглавия = {"Authorization": f"Key {self._key}", "Accept": "application/json"}
        if тяло is not None:
            заглавия["Content-Type"] = "application/json"
        код, _, отговор = self._open(method, url, заглавия, тяло, TIMEOUT_S)
        try:
            payload = json.loads(отговор.decode("utf-8")) if отговор else {}
        except (ValueError, UnicodeDecodeError):
            payload = {}
        if код >= 400:
            raise error_from(код, payload)
        return payload if isinstance(payload, dict) else {}

    def _free(self, fn, attempts: int = 3):
        """Безплатните заявки (статус, резултат) се повтарят при мрежова или сървърна грешка."""
        последна = None
        for опит in range(attempts):
            try:
                return fn()
            except GeneratorError as error:
                if error.kind not in ("server", "rate_limit"):
                    raise
                последна = error
            except (OSError, TimeoutError) as error:
                последна = GeneratorError("network", redact(f"няма връзка с fal.ai ({type(error).__name__})", self._key))
            self._sleep(2.0 * (опит + 1))
        raise последна

    def submit(self, images: list[Path], multi: bool = False) -> str:
        """Платената заявка — **един** опит. Връща номера ѝ."""
        if not images:
            raise GeneratorError("bad_image", "няма снимка за изпращане")
        данни = {"texture_size": TEXTURE_SIZE, "mesh_simplify": MESH_SIMPLIFY}
        if multi:
            данни |= {"image_urls": [image_data_uri(p) for p in images], "multiimage_algo": "stochastic"}
        else:
            данни["image_url"] = image_data_uri(images[0])
        try:
            payload = self._call("POST", f"{QUEUE}/{APP}/multi" if multi else f"{QUEUE}/{APP}", данни)
        except GeneratorError as error:
            if error.kind == "server":
                raise GeneratorError("uncertain", "fal.ai върна сървърна грешка при създаването — не е ясно дали заявката "
                                     "е приета; провери във fal.ai, преди да пуснеш нова", error.code) from None
            raise
        except (OSError, TimeoutError) as error:
            raise GeneratorError("uncertain", redact(f"връзката с fal.ai прекъсна при създаването ({type(error).__name__}) — "
                                                    "не е ясно дали заявката е приета; провери във fal.ai, преди да "
                                                    "пуснеш нова", self._key)) from None
        номер = str(payload.get("request_id") or "")
        if not _ID.match(номер):
            raise GeneratorError("uncertain", "fal.ai не върна номер на заявката — провери там, преди да пуснеш нова")
        return номер

    def task(self, request_id: str) -> dict:
        if not _ID.match(request_id or ""):
            raise GeneratorError("not_found", "невалиден номер на заявка")
        return self._free(lambda: self._call("GET", f"{QUEUE}/{APP}/requests/{request_id}/status"))

    def result(self, request_id: str) -> dict:
        return self._free(lambda: self._call("GET", f"{QUEUE}/{APP}/requests/{request_id}"))

    def wait(self, request_id: str, on_update=None, timeout: float = POLL_TIMEOUT_S) -> dict:
        """Чака заявката и връща задачата във вида, който `candidates._follow` очаква:
        {"status", "output": {"model_url"}, "credits_consumed", "created_at", "completed_at"}."""
        начало = self._clock()
        while True:
            състояние = self.task(request_id)
            статус = str(състояние.get("status") or "")
            if статус == "COMPLETED":
                if състояние.get("error") or състояние.get("error_type"):
                    raise GeneratorError("failed", "fal.ai не успя да направи модела ("
                                         + str(състояние.get("error") or състояние.get("error_type"))[:200] + ")")
                break
            if on_update:
                on_update({"status": "running" if статус == "IN_PROGRESS" else "queued",
                           "progress": 50 if статус == "IN_PROGRESS" else 0})
            if self._clock() - начало > timeout:
                raise GeneratorError("timeout", "fal.ai не завърши навреме — „Провери задачата пак“ я взима, "
                                     "без нова генерация")
            self._sleep(POLL_INTERVAL_S)
        резултат = self.result(request_id)
        файл = резултат.get("model_mesh") or резултат.get("model_glb") or {}
        url = файл.get("url") if isinstance(файл, dict) else ""
        if not url:
            raise GeneratorError("failed", "fal.ai завърши, но не върна модел")
        return {"task_id": request_id, "status": "success", "output": {"model_url": url},
                "credits_consumed": None, "created_at": "", "completed_at": "",
                "inference_time_s": (състояние.get("metrics") or {}).get("inference_time"),
                "file_size": файл.get("file_size"), "timings": резултат.get("timings")}

    def download(self, url: str, dest: Path) -> Path:
        адрес = urlparse(url or "")
        if адрес.scheme != "https" or not any(("." + (адрес.hostname or "")).endswith(d) for d in ДОВЕРЕНИ):
            raise GeneratorError("failed", "адресът на модела не е на fal.ai — не се сваля")
        try:
            код, _, данни = self._open("GET", url, {"Accept": "*/*"}, None, 300)
        except (OSError, TimeoutError) as error:
            raise GeneratorError("download", f"моделът не се свали ({type(error).__name__}) — „Провери задачата пак“") from None
        if код in (403, 404, 410):
            raise GeneratorError("expired", "адресът на модела е изтекъл — „Провери задачата пак“ взима нов", код)
        if код >= 400:
            raise GeneratorError("download", f"моделът не се свали (грешка {код}) — „Провери задачата пак“", код)
        if len(данни) > MAX_MODEL_BYTES:
            raise GeneratorError("failed", "моделът е по-голям от 300 MB — не се приема")
        if данни[:4] != b"glTF":
            raise GeneratorError("failed", "сваленият файл не е GLB")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(данни)
        return dest


def public_task(task: dict) -> dict:
    """Задачата за записване — без временния адрес за сваляне."""
    return {k: v for k, v in task.items() if k != "output"} | {"output_keys": sorted((task.get("output") or {}).keys())}
