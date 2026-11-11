"""Мащабът до истинските размери и проверката на габарита.

Размерите от страницата са източникът на истина. Каквото и да даде
доставчикът на 3D — строител или реконструкция от снимки — габаритът му
се мери, мащабира се по трите оси до обявеното и се мери пак:

    генериран 2.47 × 1.03 × 0.91 м, истински 2.20 × 0.95 × 0.82 м
    → множители 0.891 × 0.922 × 0.901 → проверка: 2.20 × 0.95 × 0.82 ✓

Строителите на Blender строят почти в габарита (`в_габарит`); остатъкът
(диванът — 890 вместо 950 мм дълбочина) се поправя с `rescale_glb` — нов
коренен възел със скала, без повторен износ. Външен модел минава цялото
нормализиране в Blender (`blender/normalize.py`).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parent.parent.parent
BLENDER = ROOT / "vendor" / "blender" / "blender"
SCRIPT = ROOT / "blender" / "normalize.py"
TOLERANCE = 0.02            # 2 % — над това габаритът не е „истинският"


def measure_glb(path: Path) -> dict:
    """Габаритът (ширина, дълбочина, височина в мм), началото и стените.

    glTF е с Y нагоре: X — ширина, Y — височина, Z — дълбочина."""
    scene = trimesh.load(path, process=False)
    mesh = scene.to_geometry() if hasattr(scene, "geometry") else scene
    lo, hi = mesh.bounds
    ext = (hi - lo) * 1000.0
    centre = (lo + hi) / 2 * 1000.0
    return {"size_mm": [round(float(ext[0]), 1), round(float(ext[2]), 1), round(float(ext[1]), 1)],
            "floor_mm": round(float(lo[1]) * 1000.0, 1),
            "centre_xz_mm": [round(float(centre[0]), 1), round(float(centre[2]), 1)],
            "faces": int(len(mesh.faces)),
            "parts": _parts(mesh) if len(mesh.faces) < 200_000 else -1}


def _parts(mesh) -> int:
    """Броят на несвързаните парчета — по геометрията, не по разгъвката. Модел с
    текстура има върховете си удвоени по шевовете на разгъвката: `mesh.split()` го
    брои като стотици парчета и за всяко копира текстурата (гигабайти памет).
    Затова върховете се сливат по място и се броят само свързаните острови."""
    голо = trimesh.Trimesh(np.asarray(mesh.vertices), np.asarray(mesh.faces), process=False)
    голо.merge_vertices(merge_tex=True, merge_norm=True)
    if not len(голо.faces):
        return 0
    return int(len(trimesh.graph.connected_components(голо.face_adjacency, nodes=np.arange(len(голо.faces)))))


def accuracy(real_mm, got_mm) -> float:
    """1 − най-голямата относителна грешка по трите оси."""
    return round(1.0 - max(abs(g - r) / r for r, g in zip(real_mm, got_mm)), 4)


def geometry_warnings(m: dict, real_mm) -> list[str]:
    out = []
    if accuracy(real_mm, m["size_mm"]) < 1.0 - TOLERANCE:
        out.append(f"габаритът {m['size_mm']} се разминава с истинския {list(real_mm)} с над 2 %")
    if abs(m["floor_mm"]) > 2.0:
        out.append(f"началото не е на пода (долу е на {m['floor_mm']} мм)")
    if max(abs(v) for v in m["centre_xz_mm"]) > 5.0:
        out.append("началото не е в центъра на отпечатъка")
    if m["faces"] > 80_000:
        out.append(f"{m['faces']} стени — тежък за WebGL")
    if m["parts"] > 400:
        out.append(f"{m['parts']} несвързани парчета — вероятно шум")
    return out


def normalize_external(src: Path, out: Path, real_mm, category: str = "", up: str = "", turn: int = 0) -> dict:
    """Външен модел → нормализиран GLB (+LOD1, LOD2) и доклад. `turn` — завъртане
    около вертикалата преди всичко (°), когато генераторът изнася с лице в друга
    посока (Tripo: +X; у нас лицето гледа към −Z)."""
    lod1, lod2 = out.with_suffix(".lod1.glb"), out.with_suffix(".lod2.glb")
    cmd = [str(BLENDER), "--background", "--python", str(SCRIPT), "--",
           "--in", str(src), "--out", str(out), "--lod1", str(lod1), "--lod2", str(lod2),
           "--width", f"{real_mm[0]:.1f}", "--depth", f"{real_mm[1]:.1f}", "--height", f"{real_mm[2]:.1f}",
           "--category", category] + (["--up", up] if up else []) + (["--turn", str(int(turn))] if turn else [])
    run = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    line = next((l for l in run.stdout.splitlines() if l.startswith("NORMALIZE_REPORT ")), None)
    if run.returncode or line is None or not out.exists():
        raise RuntimeError("нормализирането в Blender не мина: " + (run.stderr or run.stdout).strip()[-400:])
    report = json.loads(line[len("NORMALIZE_REPORT "):])
    report["lod1"] = str(lod1) if lod1.exists() else ""
    report["lod2"] = str(lod2) if lod2.exists() else ""
    return report


def scale_to(real_mm, generated_mm) -> list[float]:
    """Множителите по оси — истински / генериран."""
    return [round(r / g, 4) if g else 1.0 for r, g in zip(real_mm, generated_mm)]


def rescale_glb(path: Path, real_mm, out: Path | None = None) -> dict:
    """Мащаб по трите оси до истинските размери и начало на пода в центъра —
    **без** повторен износ: сцената се слага под нов коренен възел със
    скала и отместване. Материалите, имената и extras на модела (видът на
    материала, по който огледът избира текстура) остават непокътнати."""
    import struct

    before = measure_glb(path)
    scene = trimesh.load(path, process=False)
    lo, hi = scene.bounds
    ext = hi - lo
    real = np.array([real_mm[0], real_mm[2], real_mm[1]]) / 1000.0     # glTF: X, Y (нагоре), Z
    k = real / ext
    centre = (lo + hi) / 2
    t = [-centre[0] * k[0], -lo[1] * k[1], -centre[2] * k[2]]

    data = path.read_bytes()
    length = struct.unpack("<I", data[12:16])[0]
    gltf = json.loads(data[20:20 + length])
    rest = data[20 + length:]
    scene_index = gltf.get("scene", 0)
    roots = gltf["scenes"][scene_index]["nodes"]
    gltf["nodes"].append({"name": "ArchiStudio_мащаб", "children": list(roots),
                          "scale": [float(v) for v in k], "translation": [float(v) for v in t]})
    gltf["scenes"][scene_index]["nodes"] = [len(gltf["nodes"]) - 1]
    chunk = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    chunk += b" " * (-len(chunk) % 4)
    body = struct.pack("<I", len(chunk)) + b"JSON" + chunk + rest
    target = out or path
    target.write_bytes(b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body)
    after = measure_glb(target)
    return {"generated_mm": before["size_mm"], "final_mm": after["size_mm"],
            "scale": [round(float(k[0]), 4), round(float(k[2]), 4), round(float(k[1]), 4)],
            "floor_mm": after["floor_mm"]}
