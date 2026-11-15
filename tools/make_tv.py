"""Телевизорите са построени в Blender, не от снимки.

Телевизорът е черен панел с рамка — снимката му няма какво да даде на TRELLIS: екранът е огледален,
в него се отразява стаята, а моделът излиза разкъсан, с лилави петна и крива рамка (13.11.2026). Затова
за всеки телевизор в каталога моделът е построен по размерите му от страницата: тънък панел с рамка,
екран от стъкло и две плоски крачета. Цената, магазинът и връзката си остават.

    python tools/make_tv.py            # всички телевизори в каталога
    python tools/make_tv.py --only tv-televizor-crown-32pv11fb
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.catalogue import load  # noqa: E402

BLENDER = ROOT / "vendor" / "blender" / "blender"
СЦЕНАРИЙ = ROOT / "blender" / "furniture.py"
ПАПКА = ROOT / "assets" / "photo"


def построй(item) -> None:
    w, d, h = item.size_mm
    glb = ПАПКА / f"{item.id}.glb"
    (ПАПКА / f"{item.id}.lod1.glb").unlink(missing_ok=True)    # лекият модел няма нужда от LOD; старият е от снимката
    cmd = [str(BLENDER), "--background", "--python", str(СЦЕНАРИЙ), "--", "--kind", "television",
           "--width", f"{w:.1f}", "--depth", f"{min(d, 220.0):.1f}", "--height", f"{h:.1f}",
           "--out", str(glb), "--lod1", str(ПАПКА / f"{item.id}.lod1.glb")]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if result.returncode != 0 or not glb.exists():
        raise RuntimeError(f"{item.id}: {result.stderr[-400:] or result.stdout[-400:]}")
    описание = ПАПКА / f"{item.id}.json"
    сведения = json.loads(описание.read_text(encoding="utf-8")) if описание.exists() else {}
    сведения.update({"builder": "television", "method": "blender", "provider": None, "verdict": "годен",
                     "why": "построен в Blender по размерите от страницата — снимката на екран не става за TRELLIS"})
    описание.write_text(json.dumps(сведения, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", nargs="*", default=None)
    args = parser.parse_args()
    грешки = 0
    for item in load().items:
        if item.category != "tv" or (args.only and item.id not in args.only):
            continue
        try:
            построй(item)
            print("построен", item.id, item.size_mm)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            грешки += 1
            print("ГРЕШКА", error)
    return 1 if грешки else 0


if __name__ == "__main__":
    sys.exit(main())
