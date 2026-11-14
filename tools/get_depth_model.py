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
# Depth Anything 3 small (Apache-2.0) — много кадри наведнъж, за сканирането „като видео“ (core/scan_video.py)
ДА3 = "https://huggingface.co/onnx-community/depth-anything-v3-small/resolve/main/onnx/"
ДА3_ПАПКА = ФАЙЛ.parent / "da3-small"


def да3() -> int:
    ДА3_ПАПКА.mkdir(parents=True, exist_ok=True)
    for име, най_малко in (("model.onnx", 100_000), ("model.onnx_data", 50_000_000)):
        файл = ДА3_ПАПКА / име
        if файл.exists() and файл.stat().st_size > най_малко:
            continue
        print("свалям", ДА3 + име)
        urllib.request.urlretrieve(ДА3 + име, файл.with_suffix(файл.suffix + ".part"))
        файл.with_suffix(файл.suffix + ".part").replace(файл)
        if файл.stat().st_size < най_малко:
            print("файлът е твърде малък — свалянето не е успяло", file=sys.stderr)
            return 1
    print("готово:", ДА3_ПАПКА)
    return 0


def main() -> int:
    if да3():
        return 1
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
