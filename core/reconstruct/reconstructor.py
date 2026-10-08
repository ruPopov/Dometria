"""Възстановяване на конкретен продукт: снимки + истински размери → модел.

    ProductReconstructor ─► по вида ─► WardrobeReconstructor (…други видове — по ред)
        1. изгледите: коя снимка какво показва (`views.classify_all`)
        2. всеки изглед отпред — анализ (`wardrobe.analyze_front`)
        3. параметри: врати, тип, огледало, стъкла, дръжки, рамка, цокъл
           (+ поправките на човека)
        4. Blender: `wardrobe_photo` строи от плоскости, врати, стъкла, дръжки
        5. проверка на габарита (±1 мм)
        6. изглед на модела право отпред → същият анализ → еталон / модел /
           разлика по точки; ако нещо се разминава и може да се поправи —
           поправка и нов строеж (до 2 пъти)
        7. увереност по части: размери, структура, геометрия, материали

Вид без възстановяване по снимки (засега всички освен гардероба) минава по
стария път — строител по вида (`core.ingest.providers`), честно отбелязан
като „представяне по вид".
"""
from __future__ import annotations

import json
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from core.reconstruct.views import classify_all, lab
from core.reconstruct.wardrobe import FrontAnalysis, analyze_front, wardrobe_params

ROOT = Path(__file__).resolve().parent.parent.parent
REVIEW_BELOW = 0.75
TOLERANCE_MM = 1.0


@dataclass
class Check:
    what: str
    reference: object
    generated: object
    ok: bool
    note: str = ""


@dataclass
class ReconstructionResult:
    glb: Path
    lod1: Path | None
    params: dict
    evidence: dict
    views: list[dict]
    checks: list[Check]
    confidences: dict
    iterations: int
    notes: list[str] = field(default_factory=list)

    @property
    def review_required(self) -> bool:
        return self.confidences.get("overall", 0.0) < REVIEW_BELOW or any(not c.ok for c in self.checks)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["glb"], d["lod1"] = str(self.glb), str(self.lod1 or "")
        d["review_required"] = self.review_required
        return d


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c: float) -> float:
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def _json_ready(obj):
    if isinstance(obj, dict):
        return {k: _json_ready(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_ready(v) for v in obj]
    if isinstance(obj, np.generic):
        return obj.item()
    return obj


class WardrobeReconstructor:
    """Гардероб: тяло от плоскости, врати (плъзгащи или отварящи се),
    огледало от стъкла с летви, вдлъбнати дръжки — по снимките."""

    kind = "wardrobe"
    builder = "wardrobe_photo"

    def analyze(self, record, overrides: dict | None = None):
        size = record.dimensions.size
        paths = [i["path"] for i in record.images if i.get("path")]
        views = classify_all(paths, size)
        fronts = [v for v in views if v.kind == "front"]
        if not fronts:
            raise ValueError("няма снимка на гардероба отпред на равен фон — възстановяване по снимки не става")
        analyses = [analyze_front(v.path, size) for v in fronts]
        from core.ingest.product_type import TypeDecision, structure_hints

        gemini = (getattr(record, "type_decision", None) or {}).get("gemini")
        hints = structure_hints(TypeDecision(None, "", 0.0, gemini=gemini)) if gemini else {}
        params = wardrobe_params(analyses, size, record.name, record.description, overrides, hints)
        # цветът на дървото — от снимката (основния изглед). Снимката е в
        # sRGB, а цветът на материала в glTF е линеен: без превръщане огледът
        # го изсветлява втори път и дъбът излиза блед, почти розов.
        primary = max(analyses, key=lambda a: a.frontal)
        params["body_rgb"] = [round(srgb_to_linear(c), 3) for c in primary.body_rgb]
        params["evidence"]["body_rgb"] = {"value": params["body_rgb"], "confidence": 0.7,
                                          "source": f"основният цвят на основния изглед {primary.body_rgb} "
                                                    f"(sRGB → линеен)"}
        return views, analyses, params

    def build(self, params: dict, out_dir: Path) -> tuple[Path, Path | None]:
        from tools.make_furniture import BLENDER, СЦЕНАРИЙ

        out_dir.mkdir(parents=True, exist_ok=True)
        glb, lod1 = out_dir / "product.glb", out_dir / "product.lod1.glb"
        lod1.unlink(missing_ok=True)
        params_path = out_dir / "params.json"
        строеж = {k: v for k, v in params.items() if k != "evidence"}
        params_path.write_text(json.dumps(_json_ready(строеж), ensure_ascii=False, indent=1), encoding="utf-8")
        cmd = [str(BLENDER), "--background", "--python", str(СЦЕНАРИЙ), "--",
               "--kind", self.builder, "--width", f"{params['width']:.1f}", "--depth", f"{params['depth']:.1f}",
               "--height", f"{params['height']:.1f}", "--parts", str(params.get("doors", 2)),
               "--params", str(params_path), "--out", str(glb), "--lod1", str(lod1)]
        started = time.time()
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if run.returncode or not glb.exists() or glb.stat().st_mtime < started:
            raise RuntimeError("Blender не построи гардероба: " + (run.stderr or run.stdout).strip()[-500:])
        return glb, (lod1 if lod1.exists() else None)

    def compare(self, glb: Path, params: dict, analyses: list[FrontAnalysis], folder: Path) -> tuple[list[Check], FrontAnalysis]:
        """Моделът право отпред, прочетен със същия анализ като снимката."""
        import trimesh

        from tools.render_views import render

        scene = trimesh.load(glb, process=False)
        mesh = scene.to_geometry() if hasattr(scene, "geometry") else scene
        folder.mkdir(parents=True, exist_ok=True)
        front = folder / "compare_front.png"
        # с контури по скоковете в дълбочина: стъпалото рамка/врата е сянка на снимката
        render(mesh, 180.0, size=900, elevation_deg=0.0, разсеяна=0.8, контури_mm=8.0).save(front)
        size = (params["width"], params["depth"], params["height"])
        gen = analyze_front(str(front), size)
        ref = max(analyses, key=lambda a: a.frontal)
        checks: list[Check] = []

        def add(what, r, g, ok, note=""):
            checks.append(Check(what, _json_ready(r), _json_ready(g), bool(ok), note))

        # габаритът
        lo, hi = mesh.bounds
        ext = (hi - lo) * 1000
        got = [round(float(ext[0]), 1), round(float(ext[2]), 1), round(float(ext[1]), 1)]
        add("габарит, мм", list(size), got, all(abs(a - b) <= TOLERANCE_MM for a, b in zip(size, got)),
            f"допуск ±{TOLERANCE_MM:.0f} мм")
        add("начало на пода", 0.0, round(float(lo[1]) * 1000, 1), abs(lo[1]) * 1000 <= TOLERANCE_MM)
        # структурата
        add("дръжки", params.get("handle_count"), len(gen.handles), len(gen.handles) == params.get("handle_count"))
        add("огледало", params.get("mirror"), bool(gen.mirrors), bool(gen.mirrors) == bool(params.get("mirror")))
        if params.get("mirror") and gen.mirrors:
            r_w, g_w = params["mirror_width_mm"], gen.mirrors[0]["x1"] - gen.mirrors[0]["x0"]
            add("ширина на огледалото, мм", r_w, round(g_w, 1), abs(r_w - g_w) <= 0.15 * r_w + 10)
            # мястото: вратите се плъзгат — сравнява се с мястото, където го
            # слага параметърът (вратата с огледало + отстъпа в нея)
            d = params["mirror_door"]
            r_x = params["door_edges"][d] + params.get("mirror_offset_mm", 0) + r_w / 2
            g_x = (gen.mirrors[0]["x0"] + gen.mirrors[0]["x1"]) / 2
            add("огледалото по x (среда), мм", round(r_x, 1), round(g_x, 1), abs(r_x - g_x) <= 60,
                "отляво надясно, гледано отпред")
            add("стъкла в огледалото", params.get("mirror_panes"), len(gen.mirrors[0]["panes"]),
                len(gen.mirrors[0]["panes"]) == params.get("mirror_panes"))
        if gen.handles:
            r_hx = [round(params["door_edges"][i] + off, 1) for i, off in enumerate(params.get("door_handles", []))]
            g_hx = [round(h["x"], 1) for h in gen.handles]
            близо = len(r_hx) == len(g_hx) and all(abs(a - b) <= 60 for a, b in zip(sorted(r_hx), sorted(g_hx)))
            add("дръжките по x, мм", sorted(r_hx), sorted(g_hx), близо, "отляво надясно, гледано отпред")
        if gen.handles and ref.handles:
            ry = float(np.median([h["y"] for h in ref.handles]))
            gy = float(np.median([h["y"] for h in gen.handles]))
            add("височина на дръжките, мм", round(ry, 1), round(gy, 1), abs(ry - gy) <= 40)
        # горната рамка и цокълът: има ли в модела хоризонтален ръб там,
        # където е на снимката (най-близкият от откритите ръбове)
        for key, cand, name in (("top_mm", gen.top_candidates, "горна рамка, мм"),
                                ("plinth_mm", gen.plinth_candidates, "цокъл, мм")):
            r = params.get(key)
            if r is None:
                continue
            g = min(cand, key=lambda c: abs(c - r)) if cand else None
            add(name, r, g, g is not None and abs(r - g) <= max(15.0, 0.25 * r),
                "най-близкият хоризонтален ръб в изгледа на модела")
        # пропорциите на силуета отпред
        r_ratio = size[0] / size[2]
        add("пропорции отпред (Ш/В)", round(r_ratio, 3), round(got[0] / got[2], 3), abs(r_ratio - got[0] / got[2]) < 0.01)
        return checks, gen

    def correct(self, params: dict, checks: list[Check], gen: FrontAnalysis) -> list[str]:
        """Поправимото: ширината на огледалото и височината на дръжките."""
        fixes = []
        for c in checks:
            if c.ok:
                continue
            if c.what == "ширина на огледалото, мм" and c.generated:
                k = c.reference / c.generated
                params["mirror_width_mm"] = round(params["mirror_width_mm"] * k, 1)
                fixes.append(f"огледалото ×{k:.2f}")
            if c.what == "височина на дръжките, мм":
                params["handle_y_mm"] = round(params["handle_y_mm"] + (c.reference - c.generated), 1)
                fixes.append("дръжките преместени по височина")
        return fixes

    def confidences(self, record, params: dict, checks: list[Check], gen: FrontAnalysis) -> dict:
        ev = params["evidence"]
        структура = [ev[k]["confidence"] for k in ("doors", "door_type", "mirror", "mirror_panes", "mirror_door",
                                                   "handle_count", "door_handles") if k in ev]
        дим = record.dimensions.confidence if not record.dimensions.verified else max(0.95, record.dimensions.confidence)
        геометрия = sum(c.ok for c in checks) / max(1, len(checks))
        # материалите: цветът на дървото в модела срещу снимката
        ref = np.asarray([linear_to_srgb(c) for c in params["body_rgb"]])
        цвят = 1.0 - min(1.0, float(np.linalg.norm(lab(ref[None, None])[0, 0]
                                                   - lab(np.asarray(gen.body_rgb)[None, None])[0, 0])) / 60.0)
        материали = round(0.5 * цвят + 0.5 * (1.0 if bool(gen.mirrors) == bool(params.get("mirror")) else 0.3), 3)
        out = {"dimension": round(дим, 3), "structure": round(float(np.mean(структура)) if структура else 0.3, 3),
               "geometry": round(геометрия, 3), "material": материали}
        out["overall"] = round(0.25 * out["dimension"] + 0.3 * out["structure"] + 0.3 * out["geometry"]
                               + 0.15 * out["material"], 3)
        return out

    def reconstruct(self, record, out_dir: Path, overrides: dict | None = None) -> ReconstructionResult:
        views, analyses, params = self.analyze(record, overrides)
        notes: list[str] = []
        iterations = 0
        for iterations in range(1, 4):
            glb, lod1 = self.build(params, out_dir)
            checks, gen = self.compare(glb, params, analyses, out_dir.parent / "previews")
            if all(c.ok for c in checks) or iterations == 3:
                break
            fixes = self.correct(params, checks, gen)
            if not fixes:
                break
            notes.append(f"поправка {iterations}: " + ", ".join(fixes))
        conf = self.confidences(record, params, checks, gen)
        return ReconstructionResult(glb, lod1, _json_ready({k: v for k, v in params.items() if k != "evidence"}),
                                    _json_ready(params["evidence"]), [v.as_dict() for v in views], checks,
                                    conf, iterations, notes)


RECONSTRUCTORS = {"wardrobe": WardrobeReconstructor}


def reconstructor_for(category: str | None):
    """Гардеробът — по анализа на снимките (плъзгащи врати, огледало);
    корпусните мебели — по описание (`core.reconstruct.case`)."""
    from core.reconstruct.case import CASE_KINDS, CaseReconstructor

    cls = RECONSTRUCTORS.get(category or "")
    if cls:
        return cls()
    return CaseReconstructor() if category in CASE_KINDS else None
