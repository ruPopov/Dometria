"""Tripo API v3 — 3D модел от няколко изгледа (multiview-to-model).

Само това, което официалната документация описва
(developers.tripo3d.ai/en/docs):

    POST /v3/files                          качване на снимка → file_token
                                            (multipart, поле „file“; JPEG или PNG, до 20 MB)
    POST /v3/generation/multiview-to-model  {"inputs": [{"front": token}, {"back": token}…],
                                             "model": …} → task_id
                                            (изглед отпред — задължителен, поне 2 снимки;
                                             ключове: front, left, back, right)
    GET  /v3/tasks/{task_id}                status: queued | running | success | failed |
                                            banned | expired | cancelled; output.model_url;
                                            credits_consumed
    GET  /v3/account/balance                {"balance", "frozen"} — проверка на ключа, безплатна

Ключът е само на сървъра — `TRIPO_API_KEY` (в .env или средата), моделът —
`TRIPO_MODEL`. Ключът не се връща на страниците, не се пише в записите и в
съобщенията (`redact`). Създаването на задача харчи кредити и **не се
повтаря автоматично** — при съмнение дали е създадена, човекът проверява в
конзолата на Tripo. Повтарят се само безплатните заявки: качването и
проверката на статуса.
"""
from __future__ import annotations

import io
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

BASE = "https://openapi.tripo3d.ai/v3"
ENV_KEY = "TRIPO_API_KEY"
ENV_MODEL = "TRIPO_MODEL"
DEFAULT_MODEL = "v3.1-20260211"          # „latest, best quality“ в документацията на endpoint-а
FACE_LIMIT = 50_000                      # документацията: „Web/mobile: 10,000 – 50,000“
VIEW_KEYS = ("front", "left", "back", "right")
MAX_IMAGE_BYTES = 20 * 1024 * 1024       # качване: „Images: JPEG, PNG. Max 20 MB.“
MIN_IMAGE_SIDE = 256                     # „Recommended resolution: at least 256 × 256 px.“
MAX_MODEL_BYTES = 300 * 1024 * 1024
POLL_INTERVAL_S = 2.0                    # „Query once every 1-2 seconds“
POLL_TIMEOUT_S = 10 * 60
TIMEOUT_S = 60
_MODEL = re.compile(r"^[\w.-]{1,40}$")
_TASK = re.compile(r"^[\w-]{4,100}$")


def _env(name: str) -> str:
    from providers.base import load_dotenv

    load_dotenv()
    return os.environ.get(name, "").strip()


def model_version() -> str:
    model = _env(ENV_MODEL)
    return model if _MODEL.match(model) else DEFAULT_MODEL


def config() -> dict:
    """За страниците: настроен ли е и с кой модел — без ключа."""
    return {"configured": bool(_env(ENV_KEY)), "model": model_version(), "endpoint": "multiview-to-model"}


def redact(text: str, key: str | None = None) -> str:
    """Ключът никога не излиза в съобщение — дори ако Tripo го върне обратно."""
    text = str(text)
    for k in {key or "", _env(ENV_KEY)}:
        if k and len(k) >= 6:
            text = text.replace(k, "***")
    return re.sub(r"(?i)bearer\s+[\w.-]{6,}", "Bearer ***", text)


class TripoError(Exception):
    """Грешка, която човекът разбира. `kind` е за кода, `message` — за страницата."""

    def __init__(self, kind: str, message: str, code: int | None = None, request_id: str = "",
                 retry_after: int | None = None):
        super().__init__(message)
        self.kind, self.message, self.code = kind, message, code
        self.request_id, self.retry_after = request_id, retry_after


# обясненията по код на грешката (Error Handling / Rate Limits в документацията)
ПО_КОД = {
    1000: ("auth", "Tripo не прие ключа (невалиден или изтрит). Провери TRIPO_API_KEY на сървъра."),
    1001: ("auth", "Tripo не получи ключа. Провери TRIPO_API_KEY на сървъра."),
    1007: ("rate_limit", "Tripo ограничава заявките — твърде много за кратко време."),
    2000: ("rate_limit", "Tripo ограничава заявките — достигнат е лимитът на едновременните задачи."),
    2002: ("bad_request", "Tripo не прие параметър на заявката."),
    2003: ("invalid_image", "Tripo не прие снимката — файлът е празен или повреден."),
    2004: ("invalid_image", "Tripo не прие снимката — форматът не се поддържа."),
    2008: ("content", "Tripo отказа снимките по правилата си за съдържание."),
    2010: ("credits", "Няма достатъчно кредити в Tripo. Зареди сметката в platform.tripo3d.ai и пусни пак ръчно."),
    2015: ("deprecated", "Тази версия е спряна от Tripo — смени TRIPO_MODEL."),
}


def error_from(status: int, payload: dict | None, headers=None, model: str = "") -> TripoError:
    payload = payload if isinstance(payload, dict) else {}
    code = payload.get("code") if isinstance(payload.get("code"), int) else None
    техен = redact(str(payload.get("message") or "").strip())[:200]
    заявка = str(payload.get("request_id") or "")[:80]
    retry = None
    for име in ("Retry-After", "retry-after"):
        стойност = headers.get(име) if headers is not None else None
        if стойност and str(стойност).isdigit():
            retry = int(стойност)
            break
    if code in ПО_КОД:
        kind, text = ПО_КОД[code]
        if kind == "deprecated":
            text = f"Версията „{model}“ е спряна от Tripo — смени TRIPO_MODEL."
        elif kind == "bad_request" and техен:
            text = f"{text} ({техен})"
    elif status == 401:
        kind, text = ПО_КОД[1000]
    elif status == 403:
        kind, text = ("forbidden", "Tripo отказа достъп" + (f": {техен}" if техен else
                                                              " — нямаш права или кредитите не стигат."))
    elif status == 429:
        kind, text = "rate_limit", "Tripo ограничава заявките в момента."
    elif status == 400:
        kind, text = "bad_request", "Tripo не прие заявката" + (f": {техен}" if техен else ".")
    elif status == 404:
        kind, text = "not_found", "Tripo няма такава задача или файл."
    elif status >= 500:
        kind, text = "server", "Tripo има временен проблем (сървърна грешка)."
    else:
        kind, text = "unknown", f"Неочакван отговор от Tripo (HTTP {status})" + (f": {техен}" if техен else ".")
    if kind == "rate_limit":
        text += (f" Опитай след {retry} s." if retry else " Опитай след малко.") + " Нищо не е пуснато наново автоматично."
    return TripoError(kind, text, code, заявка, retry)


@dataclass
class Prepared:
    data: bytes
    filename: str
    mime: str
    converted: bool = False          # WebP → PNG: качването приема само JPEG и PNG; пикселите са същите
    size_px: tuple[int, int] = (0, 0)


def prepare_image(path: Path) -> Prepared:
    """Оригиналната снимка от галерията — както е; само WebP/друг формат става PNG
    без загуба (документацията приема при качване JPEG и PNG)."""
    from PIL import Image

    path = Path(path)
    try:
        raw = path.read_bytes()
        with Image.open(io.BytesIO(raw)) as img:
            img.load()
            fmt, size = img.format, img.size
            if fmt not in ("JPEG", "PNG"):
                buf = io.BytesIO()
                img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB").save(buf, "PNG")
                raw, fmt, converted = buf.getvalue(), "PNG", True
            else:
                converted = False
    except (OSError, ValueError) as error:
        raise TripoError("invalid_image", f"Снимката {path.name} не се отваря като изображение ({type(error).__name__}).")
    if min(size) < MIN_IMAGE_SIDE:
        raise TripoError("invalid_image", f"Снимката {path.name} е {size[0]} × {size[1]} px — "
                                          f"под {MIN_IMAGE_SIDE} × {MIN_IMAGE_SIDE} px (препоръката на Tripo).")
    if len(raw) > MAX_IMAGE_BYTES:
        raise TripoError("invalid_image", f"Снимката {path.name} е над 20 MB — Tripo не я приема.")
    ext = "jpg" if fmt == "JPEG" else "png"
    return Prepared(raw, f"{path.stem}.{ext}", "image/jpeg" if fmt == "JPEG" else "image/png", converted, size)


def _default_download(url: str, timeout: int):
    from core.netguard import open_public

    return open_public(urllib.request.Request(url, headers={"User-Agent": "Dometria-Studio"}), timeout)


@dataclass
class Client:
    key: str = field(repr=False)
    model: str = DEFAULT_MODEL
    opener: object = None            # (Request, timeout) → отговор; в тестовете — подменен
    downloader: object = None        # (url, timeout) → отговор; само адреси в интернет
    sleep: object = time.sleep
    clock: object = time.monotonic

    @classmethod
    def from_env(cls, **kw) -> "Client":
        key = _env(ENV_KEY)
        if not key:
            raise TripoError("missing_key", "Tripo не е настроен — липсва TRIPO_API_KEY на сървъра.")
        return cls(key=key, model=model_version(), **kw)

    def __repr__(self) -> str:          # ключът — никога
        return f"Client(model={self.model!r})"

    # --- HTTP ---------------------------------------------------------------------
    def _call(self, method: str, path: str, *, body: bytes | None = None, ctype: str = "",
              timeout: int = TIMEOUT_S) -> dict:
        headers = {"Authorization": f"Bearer {self.key}", "Accept": "application/json"}
        if ctype:
            headers["Content-Type"] = ctype
        req = urllib.request.Request(BASE + path, data=body, method=method, headers=headers)
        opener = self.opener or (lambda r, t: urllib.request.urlopen(r, timeout=t))
        try:
            with opener(req, timeout) as r:
                text = r.read()
        except urllib.error.HTTPError as error:
            try:
                payload = json.loads(error.read() or b"{}")
            except ValueError:
                payload = {}
            raise error_from(error.code, payload, error.headers, self.model) from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise TripoError("network", redact(f"Няма връзка с Tripo ({type(error).__name__}: "
                                               f"{getattr(error, 'reason', error)}).", self.key)) from None
        try:
            payload = json.loads(text or b"{}")
        except ValueError:
            raise TripoError("unknown", "Tripo върна отговор, който не е JSON.") from None
        if not isinstance(payload, dict) or payload.get("code", 0) != 0:
            raise error_from(200, payload if isinstance(payload, dict) else {}, None, self.model)
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    def _free(self, fn, attempts: int = 3):
        """Безплатна заявка (качване, статус) — до 3 опита при лимит, сървърна грешка или мрежа."""
        for опит in range(attempts):
            try:
                return fn()
            except TripoError as error:
                if error.kind not in ("rate_limit", "server", "network") or опит == attempts - 1:
                    raise
                self.sleep(min(error.retry_after or 2 ** опит, 30))
        raise AssertionError("недостижимо")

    # --- действията ---------------------------------------------------------------
    def balance(self) -> dict:
        data = self._call("GET", "/account/balance")
        return {"balance": data.get("balance"), "frozen": data.get("frozen")}

    def upload(self, path: Path) -> tuple[str, Prepared]:
        prepared = prepare_image(path)
        граница = "----dometria" + secrets.token_hex(12)
        body = (f"--{граница}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{prepared.filename}\"\r\n"
                f"Content-Type: {prepared.mime}\r\n\r\n").encode() + prepared.data + f"\r\n--{граница}--\r\n".encode()
        data = self._free(lambda: self._call("POST", "/files", body=body,
                                             ctype=f"multipart/form-data; boundary={граница}", timeout=120))
        token = data.get("file_token")
        if not isinstance(token, str) or not token:
            raise TripoError("unknown", "Tripo не върна file_token за качената снимка.")
        return token, prepared

    def create_multiview(self, tokens: dict[str, str]) -> str:
        """Платената заявка — **един** опит. Мрежова или сървърна грешка тук значи,
        че не е ясно дали задачата е създадена: не се пуска наново сама."""
        if "front" not in tokens or len(tokens) < 2 or set(tokens) - set(VIEW_KEYS):
            raise TripoError("bad_request", "Tripo иска изглед отпред и поне 2 снимки (front, left, back, right).")
        body = {"inputs": [{k: tokens[k]} for k in VIEW_KEYS if k in tokens], "model": self.model,
                "face_limit": FACE_LIMIT}
        try:
            data = self._call("POST", "/generation/multiview-to-model", body=json.dumps(body).encode(),
                              ctype="application/json", timeout=TIMEOUT_S)
        except TripoError as error:
            if error.kind in ("network", "server", "unknown"):
                raise TripoError("uncertain", "Не е ясно дали задачата е създадена в Tripo (" + error.message.rstrip(".")
                                 + "). Не пускай пак, преди да провериш в конзолата на Tripo — иначе кредитите "
                                   "може да се похарчат два пъти.", error.code, error.request_id) from None
            raise
        task_id = data.get("task_id")
        if not isinstance(task_id, str) or not _TASK.match(task_id):
            raise TripoError("uncertain", "Tripo не върна номер на задачата — провери в конзолата на Tripo, "
                                          "преди да пуснеш пак.")
        return task_id

    def task(self, task_id: str) -> dict:
        if not _TASK.match(task_id or ""):
            raise TripoError("bad_request", "Невалиден номер на задача в Tripo.")
        return self._free(lambda: self._call("GET", f"/tasks/{task_id}"))

    def wait(self, task_id: str, on_update=None, timeout: float = POLL_TIMEOUT_S) -> dict:
        """Проверка на всеки 2 s до край. Успехът връща задачата; краят без успех — грешка."""
        начало = self.clock()
        while True:
            t = self.task(task_id)
            status = t.get("status")
            if on_update:
                on_update(t)
            if status == "success":
                return t
            if status == "failed":
                причина = redact(str(t.get("error_message") or "").strip(), self.key)[:200]
                raise TripoError("task_failed", "Задачата в Tripo не стана" + (f": {причина}" if причина else
                                 f" (код {t.get('error_code')})" if t.get("error_code") else "")
                                 + ". За неуспешна задача Tripo не таксува кредити.", t.get("error_code"))
            if status == "banned":
                raise TripoError("content", "Tripo отказа снимките по правилата си за съдържание (banned).")
            if status == "expired":
                raise TripoError("expired", "Задачата в Tripo е изтекла — файловете ѝ вече не са налични.")
            if status == "cancelled":
                raise TripoError("cancelled", "Задачата в Tripo е отменена.")
            if status not in ("queued", "running"):
                raise TripoError("unknown", f"Непознат статус от Tripo: {str(status)[:40]}.")
            if self.clock() - начало >= timeout:
                raise TripoError("timeout", f"Tripo още обработва задачата след {int(timeout // 60)} мин. "
                                            "Провери по-късно с „Провери задачата пак“ — без нова заявка и без нови кредити.")
            self.sleep(POLL_INTERVAL_S)

    def download(self, url: str, dest: Path) -> Path:
        """GLB файлът — веднага след успеха (адресите на Tripo изтичат)."""
        if not isinstance(url, str) or not url.startswith("https://"):
            raise TripoError("no_output", "Tripo не върна адрес на модела.")
        dl = self.downloader or _default_download
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".part")
        try:
            with dl(url, 300) as r, tmp.open("wb") as f:
                общо = 0
                while chunk := r.read(1 << 20):
                    общо += len(chunk)
                    if общо > MAX_MODEL_BYTES:
                        raise TripoError("bad_file", "Моделът от Tripo е над 300 MB — не се сваля.")
                    f.write(chunk)
        except urllib.error.HTTPError as error:
            tmp.unlink(missing_ok=True)
            if error.code in (401, 403, 404, 410):
                raise TripoError("expired", "Адресът за сваляне от Tripo е изтекъл. „Провери задачата пак“ взима "
                                            "нов адрес от същата задача — без нова генерация.") from None
            raise TripoError("network", f"Моделът не се свали от Tripo (HTTP {error.code}).") from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            tmp.unlink(missing_ok=True)
            raise TripoError("network", f"Моделът не се свали от Tripo ({type(error).__name__}).") from None
        except TripoError:
            tmp.unlink(missing_ok=True)
            raise
        with tmp.open("rb") as f:
            начало = f.read(4)
        if начало != b"glTF":
            tmp.unlink(missing_ok=True)
            raise TripoError("bad_file", "Сваленият файл от Tripo не е GLB модел.")
        tmp.replace(dest)
        return dest


def public_task(task: dict) -> dict:
    """Задачата за записа — без временните адреси за сваляне."""
    out = {k: task.get(k) for k in ("task_id", "type", "status", "progress", "credits_consumed", "created_at",
                                     "completed_at", "error_code", "error_message") if task.get(k) is not None}
    if isinstance(task.get("output"), dict):
        out["output_keys"] = sorted(task["output"])
    return out
