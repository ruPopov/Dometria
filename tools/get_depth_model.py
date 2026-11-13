"""Сваля мрежата за дълбочина на автоматичния скенер (core/scan3d.py).

Depth Anything V2 small, ONNX (Apache-2.0), ~99 MB → vendor/depth/da2-small.onnx.
Безплатна е и върви на процесора (около 0,5 s на кадър). Пуска се веднъж на сървъра:

    python tools/get_depth_model.py
"""
import sys
import urllib.request
from pathlib import Path

АДРЕС = "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx"
ФАЙЛ = Path(__file__).resolve().parent.parent / "vendor" / "depth" / "da2-small.onnx"


def main() -> int:
    if ФАЙЛ.exists() and ФАЙЛ.stat().st_size > 50_000_000:
        print("вече е свален:", ФАЙЛ)
        return 0
    ФАЙЛ.parent.mkdir(parents=True, exist_ok=True)
    временен = ФАЙЛ.with_suffix(".part")
    print("свалям", АДРЕС)
    urllib.request.urlretrieve(АДРЕС, временен)
    if временен.stat().st_size < 50_000_000:
        print("файлът е твърде малък — свалянето не е успяло", file=sys.stderr)
        return 1
    временен.replace(ФАЙЛ)
    print("готово:", ФАЙЛ)
    return 0


if __name__ == "__main__":
    sys.exit(main())
