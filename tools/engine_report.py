"""Докладът за двигателя на 3D моделите: всеки продукт — с числа и със сравнение.

    python tools/engine_report.py --out out/engine-report [--old ../archistudio/products] ID [ID …]

За всеки внесен продукт (вече построен — „Генерирай“ в Studio или
`core.ingest.pipeline.generate`) мери готовия GLB и го сравнява със снимките на
магазина, от напаснатите камери на всяка снимка:

* **размери** — обявените срещу габарита на GLB, в милиметри по трите оси;
* **форма** — IoU на силуета в самия кадър (мястото и мащабът се броят);
* **вид** — ΔE (Lab) спрямо снимката: едноцветен модел и модел с текстурата от
  снимките; и **честната проверка** — текстурата, изпечена без изгледа, срещу
  самия изглед (колко добре предсказва снимка, която не е виждала);
* **тегло** — стени, размер на файла, моделът за отдалеч, текстурата;
* **годност за огледа** — началото в центъра на отпечатъка и на пода, разгъвка,
  вградена текстура, чете ли се файлът наново.

С `--old` до него застава предишният модел на същия продукт (от друга папка
`products/`), премерен със **същите** камери и по същия начин — преди и след.

Нищо не се генерира тук и нищо не се праща навън: докладът само мери. Резултатът
е `report.json` и `report.html` (със сравненията снимка | едноцветен | с текстура).
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.reconstruct import carve, texture  # noqa: E402

ИЗГЛЕДИ = {"front": "отпред", "side": "отстрани", "back": "отзад", "three_quarter": "под ъгъл"}


def views_of(record: dict) -> list:
    """Изгледите с камерите, с които е строен моделът (записани в `model.params`)."""
    from core.reconstruct.views import load_rgb

    params = (record.get("model") or {}).get("params") or {}
    камери = params.get("cameras") or {}
    текст = " ".join([record.get("name") or "", record.get("description") or ""]).lower()
    дупки = not any(w in текст for w in ("стъкл", "огледал", "glass", "mirror"))
    out = []
    for kind in params.get("from_views") or []:
        img = next((i for i in record.get("images") or [] if i.get("view_hint") == kind and i.get("path")
                    and Path(i["path"]).exists()), None)
        if img is None or kind not in камери:
            continue
        mask = carve.cutout_mask(load_rgb(img["path"], 900), holes=дупки or kind == "side")
        out.append(carve.View(kind, mask, img["path"], carve.Camera(**камери[kind])))
    return out


def measure_model(glb: Path, size, views: list, with_texture: bool = True) -> dict:
    """Един GLB срещу снимките: габарит, начало, силует и цвят по изглед."""
    from core.ingest.normalize import measure_glb

    t0 = time.time()
    js, двоично = texture.read_glb(glb)
    body = texture.body_of(js, двоично, size)
    m = measure_glb(glb)
    образ = None
    if with_texture and js.get("textures") and body.uv is not None:
        запис = js["images"][js["textures"][-1]["source"]]
        if "bufferView" in запис:
            къс = js["bufferViews"][запис["bufferView"]]
            начало = къс.get("byteOffset", 0)
            образ = np.asarray(Image.open(io.BytesIO(bytes(двоично[начало:начало + къс["byteLength"]]))).convert("RGB"),
                               np.float32) / 255
    ред = {"file_kb": round(glb.stat().st_size / 1024), "faces": int(len(body.faces)),
           "size_mm": [round(float(v), 1) for v in m["size_mm"]],
           "error_mm": [round(float(a - b), 1) for a, b in zip(m["size_mm"], size)],
           "floor_mm": round(float(m["floor_mm"]), 2),
           "centre_mm": [round(float(v), 2) for v in m["centre_xz_mm"]],
           "uv": body.uv is not None, "texture_px": int(образ.shape[0]) if образ is not None else 0,
           "materials": len(js.get("materials") or []), "views": {}, "read_s": round(time.time() - t0, 2)}
    for v in views:
        плосък, силует = texture.render(body, v.camera, v.mask.shape, size)
        снимка = texture._снимка_за_мерене(v)
        стойности = {"iou": carve.frame_iou(силует, v.mask), "delta_e_flat": texture.delta_e(плосък, силует, снимка, v.mask)}
        картина = плосък
        if образ is not None:
            картина, силует = texture.render(body, v.camera, v.mask.shape, size, образ)
            стойности["delta_e"] = texture.delta_e(картина, силует, снимка, v.mask)
        стойности["_render"] = картина
        стойности["_photo"] = снимка
        ред["views"][v.kind] = стойности
    ред["_body"] = body
    return ред


def _png(a: np.ndarray, height: int = 300) -> str:
    img = Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))
    img = img.resize((max(1, round(img.width * height / img.height)), height), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=84)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def product_report(folder: Path, old_root: Path | None, held: bool = True) -> dict:
    record = json.loads((folder / "product.json").read_text(encoding="utf-8"))
    d = record["dimensions"]
    size = [d["width_mm"], d["depth_mm"], d["height_mm"]]
    model = record.get("model") or {}
    ред = {"id": record["id"], "name": record.get("name"), "category": record.get("category"),
           "declared_mm": size, "dimension_source": d.get("source"), "dimension_confidence": d.get("confidence"),
           "builder": model.get("builder"), "confidence": model.get("model_confidence"),
           "status": record.get("status"), "notes": (model.get("notes") or [])[:6],
           "texture": (model.get("params") or {}).get("texture")}
    if not model.get("path") or not Path(model["path"]).exists():
        ред["error"] = record.get("error") or "няма построен модел"
        return ред
    views = views_of(record)
    ред["views_used"] = [v.kind for v in views]
    нов = measure_model(Path(model["path"]), size, views)
    lod = Path(model.get("lod1") or "")
    нов["lod1_kb"] = round(lod.stat().st_size / 1024) if model.get("lod1") and lod.exists() else None
    if held and нов["uv"] and len(views) >= 2:
        mirror = bool((model.get("params") or {}).get("mirror"))
        нов["held_out"] = texture.held_out(нов["_body"], views, size, mirror)
    ред["new"] = нов
    if old_root is not None:
        стар = old_root / record["id"] / "model" / "product.glb"
        if стар.exists():
            try:
                ред["old"] = measure_model(стар, size, views)
                запис = json.loads((old_root / record["id"] / "product.json").read_text(encoding="utf-8"))
                ред["old"]["builder"] = (запис.get("model") or {}).get("builder")
            except Exception as error:                          # noqa: BLE001
                ред["old_error"] = f"{type(error).__name__}: {error}"
    return ред


def _средно(стойности) -> float | None:
    годни = [v for v in стойности if v is not None]
    return round(float(np.mean(годни)), 2) if годни else None


def summary(ред: dict) -> dict:
    """Числата на продукта на един ред — за таблицата."""
    out = {"id": ред["id"], "name": ред["name"], "category": ред["category"], "builder": ред.get("builder")}
    for кой in ("old", "new"):
        m = ред.get(кой)
        if not m:
            continue
        out[кой] = {"max_error_mm": max(abs(v) for v in m["error_mm"]), "faces": m["faces"], "file_kb": m["file_kb"],
                    "iou": _средно(v["iou"] for v in m["views"].values()),
                    "delta_e": _средно(v.get("delta_e", v["delta_e_flat"]) for v in m["views"].values()),
                    "delta_e_flat": _средно(v["delta_e_flat"] for v in m["views"].values()),
                    "held_out": _средно((m.get("held_out") or {}).values()), "texture_px": m["texture_px"],
                    "builder": m.get("builder", ред.get("builder"))}
    return out


def write_html(редове: list[dict], path: Path) -> None:
    части = ["<!doctype html><meta charset=utf-8><title>Двигателят на 3D моделите — доклад</title>",
             "<style>body{font:15px/1.5 system-ui,sans-serif;margin:24px;color:#24301e;background:#f4f1ea}"
             "table{border-collapse:collapse;margin:8px 0 20px}td,th{border:1px solid #c9c4b6;padding:4px 9px;text-align:right}"
             "th{background:#e6e1d4}td:first-child,th:first-child{text-align:left}img{height:260px;margin:2px;border:1px solid #c9c4b6}"
             "h2{margin-top:34px}.row{display:flex;flex-wrap:wrap;align-items:flex-end;gap:6px}figure{margin:0}"
             "figcaption{font-size:12px;color:#5b6652}</style>", "<h1>Двигателят на 3D моделите — доклад</h1>"]
    for ред in редове:
        части.append(f"<h2>{html.escape(ред.get('name') or ред['id'])}</h2>")
        if ред.get("error"):
            части.append(f"<p>Не е построен: {html.escape(str(ред['error']))}</p>")
            continue
        с = summary(ред)
        части.append("<table><tr><th>модел</th><th>строител</th><th>грешка в габарита, мм</th><th>IoU на силуета</th>"
                     "<th>ΔE едноцветен</th><th>ΔE</th><th>ΔE без изгледа</th><th>стени</th><th>файл, KB</th></tr>")
        for кой, име in (("old", "преди"), ("new", "сега")):
            if кой in с:
                r = с[кой]
                части.append(f"<tr><td>{име}</td><td>{html.escape(str(r['builder']))}</td><td>{r['max_error_mm']}</td>"
                             f"<td>{r['iou']}</td><td>{r['delta_e_flat']}</td><td>{r['delta_e']}</td>"
                             f"<td>{r['held_out'] if r['held_out'] is not None else '—'}</td><td>{r['faces']}</td>"
                             f"<td>{r['file_kb']}</td></tr>")
        части.append("</table>")
        for kind, v in ред["new"]["views"].items():
            части.append('<div class="row">')
            плочки = [("снимката на магазина", v["_photo"])]
            if ред.get("old") and kind in ред["old"]["views"]:
                плочки.append(("преди", ред["old"]["views"][kind]["_render"]))
            плочки.append(("сега", v["_render"]))
            for надпис, a in плочки:
                части.append(f'<figure><img src="{_png(a)}" alt=""><figcaption>{ИЗГЛЕДИ.get(kind, kind)} — {надпис}'
                             "</figcaption></figure>")
            части.append("</div>")
    path.write_text("\n".join(части), encoding="utf-8")


def _чисто(obj):
    if isinstance(obj, dict):
        return {k: _чисто(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, (list, tuple)):
        return [_чисто(v) for v in obj]
    if isinstance(obj, np.generic):
        return obj.item()
    return obj


def main() -> None:
    from core.ingest.record import PRODUCTS

    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("ids", nargs="+")
    p.add_argument("--out", default="out/engine-report")
    p.add_argument("--old", default="", help="папка products/ с предишните модели — за сравнение преди/след")
    p.add_argument("--no-held-out", action="store_true", help="без честната проверка (по-бързо)")
    a = p.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    редове = []
    for pid in a.ids:
        t0 = time.time()
        try:
            ред = product_report(PRODUCTS / pid, Path(a.old) if a.old else None, held=not a.no_held_out)
        except Exception as error:                              # noqa: BLE001
            ред = {"id": pid, "name": pid, "error": f"{type(error).__name__}: {error}"}
        редове.append(ред)
        print(pid, "—", json.dumps(summary(ред), ensure_ascii=False) if not ред.get("error") else ред["error"],
              f"({time.time() - t0:.0f} s)", flush=True)
    write_html(редове, out / "report.html")
    (out / "report.json").write_text(json.dumps(_чисто(редове), ensure_ascii=False, indent=1), encoding="utf-8")
    print("записано:", out / "report.html")


if __name__ == "__main__":
    main()
