"""Строи моделите на декора (`data/decor.json`) в Blender — за всеки стил.

Декорът не е продукт от магазин: всеки ред е „декор ArchiStudio", без
цена. Цветовете са роли („textile_mid", „metal_warm"…), които всеки стил
попълва от палитрата си — затова една и съща възглавница се строи
веднъж за модерния стил в тъмно таупе и веднъж за скандинавския в овесено.

    python -m tools.make_decor              # всичко
    python -m tools.make_decor --only pillow-lumbar plant-olive
    python -m tools.make_decor --styles nordic

Моделите отиват в `assets/decor/<стил>/<id>.glb` (и `.lod1.glb`, ако са
тежки), а `assets/decor/manifest.json` пази действителния им габарит и
броя стени — от него build.py знае какво има и колко е голямо.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLENDER = ROOT / "vendor" / "blender" / "blender"
СЦЕНАРИЙ = ROOT / "blender" / "furniture.py"
DECOR = ROOT / "assets" / "decor"
МАНИФЕСТ = DECOR / "manifest.json"

# ролята на втория цвят → от какво е детайлът
ВИД_НА_РОЛЯТА = {
    "metal": "метал", "metal_warm": "метал", "wood": "дърво", "stone": "травертин",
    "ceramic_light": "керамика", "ceramic_dark": "керамика", "towel": "плюш",
    "shade": "абажур", "book_1": "хартия", "book_2": "хартия",
}


def load() -> dict:
    return json.loads((ROOT / "data" / "decor.json").read_text(encoding="utf-8"))


def цвят(data: dict, style: str, роля: str | None):
    if not роля:
        return None
    return data["palettes"][style][роля]


def команда(data: dict, asset: dict, style: str, out: Path, lod1: Path) -> list[str]:
    w, d, h = asset["size_mm"]
    cmd = [str(BLENDER), "--background", "--python", str(СЦЕНАРИЙ), "--",
           "--kind", asset["builder"], "--width", f"{w:.1f}", "--depth", f"{d:.1f}",
           "--height", f"{h:.1f}", "--parts", str(asset.get("parts", 0)),
           "--out", str(out), "--lod1", str(lod1)]
    основен = цвят(data, style, asset.get("colour"))
    if основен:
        cmd += ["--colour", ",".join(f"{v:.3f}" for v in основен)]
    втори = цвят(data, style, asset.get("accent"))
    if втори:
        cmd += ["--accent", ",".join(f"{v:.3f}" for v in втори)]
    if asset.get("variant"):
        cmd += ["--variant", asset["variant"]]
    тяло = asset.get("material")
    детайл = asset.get("accent_material") or ВИД_НА_РОЛЯТА.get(asset.get("accent") or "", тяло)
    if style == "classic" and детайл == "травертин":
        детайл = "мрамор"
    if тяло:
        cmd += ["--body-kind", тяло, "--accent-kind", детайл or тяло]
    return cmd


def построй(data: dict, asset: dict, style: str) -> dict:
    папка = DECOR / style
    папка.mkdir(parents=True, exist_ok=True)
    out = папка / f"{asset['id']}.glb"
    lod1 = папка / f"{asset['id']}.lod1.glb"
    lod1.unlink(missing_ok=True)
    започнато = time.time()
    готово = subprocess.run(команда(data, asset, style, out, lod1), capture_output=True,
                            text=True, timeout=900)
    if готово.returncode or not out.exists() or out.stat().st_mtime < започнато:
        опашка = (готово.stderr or готово.stdout).strip()[-400:]
        raise RuntimeError(f"{style}/{asset['id']}: Blender не изнесе модел: {опашка}")
    import trimesh

    зареден = trimesh.load(out, process=False)
    # с трансформациите на възлите: завъртяна част (торът на огледалото)
    # иначе се мери легнала
    мрежа = зареден.dump(concatenate=True) if hasattr(зареден, "geometry") else зареден
    b = мрежа.bounds
    # glTF е с Y нагоре: (x, y, z) → (ширина, височина, дълбочина)
    ш, в, д = (float(v) * 1000 for v in (b[1] - b[0]))
    return {"natural_mm": [round(ш, 1), round(д, 1), round(в, 1)], "faces": int(len(мрежа.faces)),
            "lod1": lod1.exists()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Строи декора в Blender")
    parser.add_argument("--only", nargs="*", default=None)
    parser.add_argument("--styles", nargs="*", default=None)
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args(argv)
    if not BLENDER.exists():
        print(f"Няма Blender в {BLENDER}")
        return 1
    data = load()
    манифест = json.loads(МАНИФЕСТ.read_text(encoding="utf-8")) if МАНИФЕСТ.exists() else {}
    задачи = [(a, s) for a in data["assets"] for s in a["styles"]
              if (not args.only or a["id"] in args.only) and (not args.styles or s in args.styles)]
    грешки = 0

    def една(задача):
        asset, style = задача
        return задача, построй(data, asset, style)

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for бъдеще in [pool.submit(една, з) for з in задачи]:
            try:
                (asset, style), доклад = бъдеще.result()
            except RuntimeError as error:
                грешки += 1
                print(f"  ГРЕШКА {error}")
                continue
            манифест.setdefault(style, {})[asset["id"]] = доклад
            print(f"  {style}/{asset['id']}: {доклад['natural_mm']} мм, {доклад['faces']} стени"
                  + (" + LOD1" if доклад["lod1"] else ""))
    МАНИФЕСТ.parent.mkdir(parents=True, exist_ok=True)
    МАНИФЕСТ.write_text(json.dumps(манифест, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8")
    print(f"Построени: {len(задачи) - грешки} от {len(задачи)}.")
    return 1 if грешки else 0


if __name__ == "__main__":
    sys.exit(main())
