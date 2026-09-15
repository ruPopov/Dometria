"""Сваля 3D модели от Poly Haven.

Poly Haven раздава фотореалистични модели под CC0 — свободни за всякаква
употреба, без изискване за посочване на автора (ние все пак го посочваме).
Публичното API не иска регистрация и ключ.

Взимат се текстури 1k: около 0.5–1 MB на модел срещу 10 MB при 4k.
За интериорна визуализация в браузър разликата не се вижда, а архивът за
предаване остава разумен.

    python -m tools.fetch_models            # сваля каквото липсва
    python -m tools.fetch_models --list     # само показва какво е нужно
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.polyhaven.com"
# CDN-ът на Poly Haven връща 403 на заявки без User-Agent. Стойността е само
# на латиница: HTTP заглавките се кодират в latin-1 и кирилицата ги чупи.
USER_AGENT = "ArchiStudio/0.1 (school project; +https://polyhaven.com)"
ASSETS = Path(__file__).parent.parent / "assets" / "polyhaven"
RESOLUTION = "1k"
TIMEOUT = 60


def _open(url: str):
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=TIMEOUT
    )


def fetch_json(url: str) -> dict:
    with _open(url) as response:
        return json.load(response)


def download(url: str, target: Path) -> int:
    target.parent.mkdir(parents=True, exist_ok=True)
    with _open(url) as response:
        data = response.read()
    target.write_bytes(data)
    return len(data)


def model_files(slug: str) -> dict:
    """Пътищата на файловете за един модел при избраната разделителна способност."""
    files = fetch_json(f"{API}/files/{slug}")
    gltf = files.get("gltf", {})
    if RESOLUTION not in gltf:
        available = ", ".join(sorted(gltf)) or "нищо"
        raise KeyError(f"{slug}: няма {RESOLUTION} glTF (има: {available})")
    return gltf[RESOLUTION]["gltf"]


def fetch_model(slug: str, force: bool = False) -> tuple[Path, int]:
    """Сваля един модел. Връща пътя до .gltf файла и колко байта са изтеглени."""
    entry = model_files(slug)
    folder = ASSETS / slug
    main_name = entry["url"].rsplit("/", 1)[-1]
    main_path = folder / main_name

    downloaded = 0
    if force or not main_path.exists():
        downloaded += download(entry["url"], main_path)

    for relative, info in entry.get("include", {}).items():
        target = folder / relative
        if force or not target.exists():
            downloaded += download(info["url"], target)

    return main_path, downloaded


def needed_slugs() -> list[str]:
    """Кои модели искат каталогът и стиловете."""
    from core.catalogue import load as load_catalogue

    slugs = set()
    for item in load_catalogue().items:
        source, _, name = item.model.partition(":")
        if source == "polyhaven":
            slugs.add(name)
    return sorted(slugs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сваля CC0 модели от Poly Haven")
    parser.add_argument("slugs", nargs="*", help="кои модели; празно = по каталога")
    parser.add_argument("--force", action="store_true", help="сваля наново дори да ги има")
    parser.add_argument("--list", action="store_true", help="само показва списъка")
    args = parser.parse_args(argv)

    slugs = args.slugs or needed_slugs()
    if not slugs:
        print("Каталогът не иска модели от Poly Haven.")
        return 0

    if args.list:
        for slug in slugs:
            state = "има го" if (ASSETS / slug).exists() else "липсва"
            print(f"  {slug:<32} {state}")
        return 0

    total = 0
    failed = []
    for index, slug in enumerate(slugs, 1):
        try:
            path, size = fetch_model(slug, args.force)
        except (urllib.error.URLError, KeyError, OSError) as error:
            print(f"  [{index}/{len(slugs)}] {slug}: ГРЕШКА — {error}", file=sys.stderr)
            failed.append(slug)
            continue
        total += size
        state = f"{size / 1024:.0f} KB" if size else "вече е свален"
        print(f"  [{index}/{len(slugs)}] {slug:<32} {state}")

    (ASSETS / "LICENSE.txt").parent.mkdir(parents=True, exist_ok=True)
    (ASSETS / "LICENSE.txt").write_text(
        "Моделите в тази папка са от Poly Haven (https://polyhaven.com) и са\n"
        "под лиценз CC0 1.0 — обществено достояние, свободни за всякаква\n"
        "употреба без изискване за посочване на автора.\n"
        f"Текстури: {RESOLUTION}. Свалени с tools/fetch_models.py.\n",
        encoding="utf-8",
    )

    print(f"\nИзтеглени {total / 1048576:.1f} MB в {ASSETS}")
    if failed:
        print(f"Неуспешни: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
