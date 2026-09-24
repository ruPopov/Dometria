"""Модел от снимка през Tripo — същият екип, който направи TripoSR, но по-силен.

Защо изобщо: TripoSR върви на тази карта и е безплатен, но дава обла мрежа
с цвят **по върхове**. Дванайсет хиляди върха значи цветова разделителност
колкото картинка 110×110, размазана по цяла мебел — оттам идва сивотата.
Панелните модели (`tools/make_panel.py`) изглеждат добре именно защото
носят самата снимка като текстура.

Tripo връща и по-добра геометрия, и истинска текстура. Цената е, че иска
интернет при строенето — но не и после: моделът се записва в `assets/` и
на защитата не е нужна връзка.

Редът на заявките:

1. снимката се качва и се получава нейният белег (`image_token`);
2. пуска се задача `image_to_model` с този белег;
3. задачата се допитва, докато излезе `success`;
4. готовият `.glb` се сваля по адреса от отговора.

Ключът се чете от ``TRIPO_API_KEY`` в `.env`, както ключът за Gemini.
Нищо не се измисля: няма ключ — няма модел, не се подменя с друго.
"""
from __future__ import annotations

import json
import mimetypes
import os
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path

BASE = "https://api.tripo3d.ai/v2/openapi"
UPLOAD, TASKS = f"{BASE}/upload/sts", f"{BASE}/task"

# „V2 се спира" се отнася за **версиите на модела**, не за адресите: пътят
# си остава /v2/openapi. Старите модели спират да приемат заявки на
# 1 ноември 2026, затова версията се подава изрично, вместо да се разчита
# на подразбирането — иначе проектът ще спре да работи от само себе си.
MODEL_VERSION = "v3.1-20260211"

# Колко стени да върне Tripo. Без таван диванът излезе 1.4 милиона стени и
# 40 MB — неизползваемо за апартамент с трийсет предмета. Орязването тук е
# по-добро от нашето: сървърът знае текстурните координати и ги пази, а
# `simplify_quadric_decimation` ги изхвърля и моделът остава без текстура.
FACE_LIMIT = 30_000

POLL_SECONDS = 5.0        # по-често няма смисъл: задачата отнема минути
POLL_LIMIT = 240          # двайсет минути таван на една задача
DOWNLOAD_LIMIT = 80_000_000


class TripoError(RuntimeError):
    """Нещо в общуването с Tripo не мина."""


@dataclass(frozen=True)
class Result:
    """Готовият модел и какво е струвал."""

    path: Path
    task_id: str
    seconds: float


def api_key() -> str:
    key = os.environ.get("TRIPO_API_KEY")
    if not key:
        raise TripoError(
            "липсва ключ за Tripo. Вземи безплатен от https://platform.tripo3d.ai "
            "и го сложи в .env:\n    TRIPO_API_KEY=твоят_ключ")
    return key


def _request(url: str, data: bytes | None = None, headers: dict | None = None,
             method: str = "GET", timeout: int = 60) -> dict:
    """Една заявка, чийто отговор е JSON."""
    head = {"Authorization": f"Bearer {api_key()}"}
    head.update(headers or {})
    request = urllib.request.Request(url, data=data, headers=head, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "ignore")[:200]
        raise TripoError(f"{method} {url.rsplit('/', 1)[-1]}: {error.code} {body}") from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise TripoError(f"{method} {url}: {type(error).__name__}") from None

    if payload.get("code") not in (0, None):
        raise TripoError(f"Tripo отказа: {payload.get('code')} {payload.get('message', '')}")
    return payload.get("data", payload)


def _multipart(field: str, filename: str, blob: bytes) -> tuple[bytes, str]:
    """Тяло на multipart заявка — без външна зависимост."""
    boundary = uuid.uuid4().hex
    kind = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    body = b"".join([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'.encode(),
        f"Content-Type: {kind}\r\n\r\n".encode(),
        blob,
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    return body, f"multipart/form-data; boundary={boundary}"


def upload(photo: bytes, filename: str = "product.png") -> str:
    """Качва снимката и връща белега ѝ."""
    body, kind = _multipart("file", filename, photo)
    data = _request(UPLOAD, data=body, headers={"Content-Type": kind},
                    method="POST", timeout=120)
    token = data.get("image_token") or data.get("file_token")
    if not token:
        raise TripoError(f"качването не върна белег: {str(data)[:120]}")
    return token


def start(token: str, filename: str = "product.png",
          model_version: str = MODEL_VERSION, texture: bool = True,
          face_limit: int = FACE_LIMIT) -> str:
    """Пуска задача за модел по качената снимка и връща номера ѝ.

    ``texture`` носи цената: 30 кредита с текстура, 20 без. Без нея обаче
    моделът се връща със същия недостатък, заради който тръгнахме насам —
    затова по подразбиране е включена.
    """
    kind = Path(filename).suffix.lstrip(".").lower() or "png"
    task: dict = {"type": "image_to_model",
                  "file": {"type": "jpeg" if kind in ("jpg", "jpeg") else kind,
                           "file_token": token},
                  "model_version": model_version,
                  "texture": texture,
                  "face_limit": face_limit}
    data = _request(TASKS, data=json.dumps(task).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST", timeout=60)
    task_id = data.get("task_id")
    if not task_id:
        raise TripoError(f"пускането не върна номер: {str(data)[:120]}")
    return task_id


def model_url(task_id: str, on_progress=None) -> str:
    """Изчаква задачата и връща адреса на готовия модел."""
    for _ in range(POLL_LIMIT):
        data = _request(f"{TASKS}/{task_id}", timeout=60)
        status = data.get("status")
        if on_progress:
            on_progress(status, data.get("progress", 0))
        if status == "success":
            output = data.get("output") or {}
            for field in ("pbr_model", "model", "base_model"):
                if output.get(field):
                    return output[field]
            raise TripoError(f"задачата успя, но няма модел: {str(output)[:120]}")
        if status in ("failed", "cancelled", "banned", "expired", "unknown"):
            raise TripoError(f"задачата свърши със „{status}“")
        time.sleep(POLL_SECONDS)
    raise TripoError(f"задачата не свърши за {POLL_LIMIT * POLL_SECONDS / 60:.0f} минути")


def fetch(url: str, target: Path) -> Path:
    """Сваля готовия модел."""
    request = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            blob = response.read(DOWNLOAD_LIMIT)
    except (urllib.error.URLError, OSError) as error:
        raise TripoError(f"свалянето не мина: {type(error).__name__}") from None
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(blob)
    return target


def build(photo: bytes, target: Path, filename: str = "product.png",
          model_version: str = MODEL_VERSION, texture: bool = True,
          face_limit: int = FACE_LIMIT, on_progress=None) -> Result:
    """Целият път: снимка → готов `.glb` на диска."""
    began = time.monotonic()
    task_id = start(upload(photo, filename), filename, model_version,
                    texture, face_limit)
    fetch(model_url(task_id, on_progress), target)
    return Result(path=target, task_id=task_id, seconds=round(time.monotonic() - began, 1))
