"""Снимките на продуктите — през нашия сървър (08.11.2026).

Каталогът пази адреса на снимката в магазина (bauhaus.bg, JYSK, Home Max…).
Ако браузърът я тегли оттам, всеки посетител прави заявка към чужд сървър още
преди да е избрал нещо — магазинът вижда IP адреса му и може да му сложи
бисквитка. Затова страниците показват /img?u=<адрес>, а сървърът тегли
снимката веднъж, смалява я до WebP и я пази в .cache/product-img.

Не е отворен прокси: само http(s), само сървъри, от които каталогът вече има
снимки, само публични адреси (netguard — и при пренасочване), само изображения
и до MAX_BYTES."""
from __future__ import annotations

import hashlib
import io
import json
import threading
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
CATALOGUE = ROOT / "data" / "catalogue.json"
CACHE = ROOT / ".cache" / "product-img"
MAX_BYTES = 8 * 1024 * 1024
MAX_EDGE = 900
РАЗМЕРИ = (480, 900)               # миниатюрата в мрежата и голямата снимка
_hosts: dict = {"stamp": None, "hosts": frozenset()}
_lock = threading.Lock()


def _images(data) -> list[str]:
    """Всички адреси на снимки в каталога (където и да са в записа)."""
    out = []
    if isinstance(data, dict):
        for k, v in data.items():
            if k == "image" and isinstance(v, str):
                out.append(v)
            else:
                out += _images(v)
    elif isinstance(data, list):
        for v in data:
            out += _images(v)
    return out


def catalogue_images() -> list[str]:
    return [u for u in _images(json.loads(CATALOGUE.read_text(encoding="utf-8"))) if u.startswith(("http://", "https://"))]


def allowed_hosts() -> frozenset:
    """Сървърите на магазините — от каталога, наново при промяна на файла."""
    stamp = CATALOGUE.stat().st_mtime_ns
    with _lock:
        if _hosts["stamp"] != stamp:
            _hosts.update(stamp=stamp, hosts=frozenset(urlparse(u).hostname for u in catalogue_images()))
        return _hosts["hosts"]


def allowed(url: str) -> bool:
    try:
        p = urlparse(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.hostname) and p.hostname in allowed_hosts()


def cached_path(url: str, edge: int = MAX_EDGE) -> Path:
    име = hashlib.sha256(url.encode()).hexdigest()[:32]
    return CACHE / (f"{име}.webp" if edge == MAX_EDGE else f"{име}-{edge}.webp")


def get(url: str, timeout: float = 15, edge: int = MAX_EDGE) -> bytes | None:
    """WebP на снимката или None (чужд сървър, не е снимка, не се отваря).
    `edge` — дългата страна: 900 за голямата снимка, 480 за мрежата."""
    if not allowed(url) or edge not in РАЗМЕРИ:
        return None
    path = cached_path(url, edge)
    if path.exists():
        return path.read_bytes()
    if edge != MAX_EDGE:                       # по-малката — от голямата, без втора заявка към магазина
        голяма = get(url, timeout)
        if голяма is None:
            return None
        from PIL import Image

        im = Image.open(io.BytesIO(голяма))
        im.thumbnail((edge, edge))
        buf = io.BytesIO()
        im.save(buf, "WEBP", quality=80, method=4)
        CACHE.mkdir(parents=True, exist_ok=True)
        временен = path.with_suffix(f".{threading.get_ident()}.tmp")
        временен.write_bytes(buf.getvalue())
        временен.replace(path)
        return buf.getvalue()
    from core import netguard

    if not netguard.public_url(url):
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Dometria product images)",
                                                   "Accept": "image/avif,image/webp,image/*;q=0.9"})
        with netguard.open_public(req, timeout) as r:
            if not (r.headers.get("Content-Type") or "").lower().startswith("image/"):
                return None
            data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        from PIL import Image

        im = Image.open(io.BytesIO(data))
        im.load()
        im = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else im.convert("RGB")
        im.thumbnail((MAX_EDGE, MAX_EDGE))
        buf = io.BytesIO()
        im.save(buf, "WEBP", quality=82, method=4)
    except Exception:          # мрежа, магазинът е спрял снимката, развален файл — няма снимка
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    временен = path.with_suffix(f".{threading.get_ident()}.tmp")
    временен.write_bytes(buf.getvalue())
    временен.replace(path)
    return buf.getvalue()


def warm() -> int:
    """Тегли снимките на целия каталог предварително (при пускане на сървъра) —
    първото отваряне на каталога да не чака магазините."""
    done = 0
    for url in dict.fromkeys(catalogue_images()):
        if not cached_path(url).exists() and get(url):
            done += 1
    return done
