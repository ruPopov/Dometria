"""Корпусна мебел по описание: Gemini описва продукта, Blender го строи,
Gemini сравнява снимката с модела и поправя описанието.

    1. описание (`CaseSpec`) — Gemini вижда снимките на продукта, името,
       описанието и размерите (и на частите на комплект) и описва нивата,
       редовете, клетките, дръжките, основата и цветовете;
       поправка от човека (цялото описание) печели;
    2. строеж — `корпус_по_описание` строи каквото е описано, точно в
       обявения габарит (дръжките влизат в дълбочината);
    3. изгледи на модела отпред и под ъгъл;
    4. съдия — Gemini гледа снимката и изгледите и казва колко е същият
       продукт, кои са разликите (малки/големи) и поправеното описание;
       при големи разлики — нов строеж (до 2 пъти), пази се най-добрият;
    5. проверки: габарит ±1 мм, начало на пода, силует отпред (IoU с
       изправената снимка), разликите на съдията; увереност по части.

Без Gemini описанието е грубо, по вида (един ред врати), и моделът винаги
е „нужен преглед“ — не се представя за този продукт.
"""
from __future__ import annotations

import io
import json
import subprocess
import time
from pathlib import Path

import numpy as np

from core.reconstruct.case_spec import CaseSpec, Judgement
from core.reconstruct.reconstructor import (REVIEW_BELOW, TOLERANCE_MM, Check, ReconstructionResult,
                                            _json_ready)

CASE_KINDS = {"cabinet", "nightstand", "tv_stand", "shoe_rack", "bath_cabinet", "wardrobe",
              "kitchen_run", "kitchen_upper"}
GOOD_ENOUGH = 0.85
MAX_BUILDS = 3
MAX_PHOTOS = 10            # толкова снимки вижда описанието
ИЗГЛЕД_С_ДУМИ = {"front": "отпред", "side": "отстрани", "back": "отзад", "three_quarter": "под ъгъл", "top": "отгоре",
                 "detail": "отблизо", "context": "в стая", "function": "отворен/разгънат", "drawing": "чертеж"}

DESCRIBE = """Ти си мебелен конструктор. Опиши ТОЗИ продукт — не типичен от вида му —
така, че да се построи 3D модел, който човек веднага да познае. Гледай всички снимки.

Структура: основа (цокъл/крака/крачета/нищо) и нива ОТДОЛУ НАГОРЕ (напр. бюфет, после
надстройка) — всяко с ширина, дълбочина и височина в мм (без основата). Ако страницата дава
размерите на частите (напр. „Бюфет Ш132 x В88 x Д43, Надстройка Ш132 x В111 x Д36"), ползвай
тях; общите размери са верни. Всяко ниво — редове ОТГОРЕ НАДОЛУ (height_frac, сбор 1), всеки
ред — клетки ОТЛЯВО НАДЯСНО, гледано отпред (width_frac, сбор 1). Клетка: door, glass_door
(брой колони и редове стъкла според летвите, колко рафта се виждат), mirror_door, drawer,
open (колко рафта), panel. Врата: hinge (от коя страна са пантите — дръжката е от другата),
handle (knob — топче, bar — лайсна, cup — мида, recessed — вдлъбната, none), handle_pos
(top/middle/bottom — къде по височината на вратата), style (flat, shaker — рамка с пано,
beadboard — отвесни канали, framed). Плотът на всяко ниво: дебелина, колко излиза
(top_overhang_mm), цвят body/front/accent; cornice — ако има корниз.
Цветове #rrggbb, както изглеждат на снимката: тяло, лица, акцент (напр. дъбов плот),
дръжки, вътрешност. Бъди точен в броя врати, чекмеджета, стъкла и рафтове."""

JUDGE = """Първата снимка е истинският продукт от магазина. Другите са изгледи на 3D
модела (опростено засенчване, без текстури — сравнявай конструкцията, пропорциите и
цветовете, не фотореализма). Кажи колко моделът е СЪЩИЯТ продукт (score 0..1) и изброй
разликите: врати, чекмеджета, стъкла и летви, рафтове, дръжки (вид и място), основа,
плот, корниз, пропорции на нивата и редовете, цветове. Големи (major) са онези, по които
човек не би познал продукта. Ако има големи разлики — върни `corrected`: цялото описание,
поправено. Текущото описание е приложено."""


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _ask(parts: list, schema, key_parts: list, provider=None, cache_dir: Path | None = None,
         леки: bool = True) -> dict:
    """Въпрос към Gemini с кеш и резервни модели (като при вида). `леки=False` —
    без „lite“ моделите: съдията там е твърде снизходителен (72 % за кутия с
    ъгли срещу овална тоалетна) — по-добре без съдия, отколкото с него."""
    from core.ingest.product_type import _providers
    from providers.base import Cache

    cache = Cache(cache_dir) if cache_dir else Cache()
    key = cache.key(*key_parts)
    if (hit := cache.get(key)) is not None:
        return hit | {"cached": True}
    доставчици = ([("подаден", provider)] if provider is not None
                  else [(m, d) for m, d in _providers() if леки or "lite" not in m])
    raw, model, последна = None, "", None
    for model, доставчик in доставчици:
        for опит in range(2):
            try:
                raw = доставчик.ask(parts, schema, temperature=0.0)
                break
            except Exception as error:
                последна = error
                if not getattr(error, "temporary", False):
                    raise
                time.sleep(3 * (опит + 1))
        if raw is not None:
            break
    if raw is None:
        raise последна or RuntimeError("Gemini не отговори")
    answer = schema.model_validate_json(raw).model_dump() | {"model": model}
    if "lite" not in model:              # резервният отговор не се пази — следващия път пита по-силния
        cache.put(key, answer)
    return answer | {"cached": False}


def default_spec(category: str, size_mm) -> CaseSpec:
    """Без Gemini: грубо описание по вида — само за да има какво да се види."""
    W, D, H = size_mm
    врати = 2 if W < 1300 else 3
    cells = [{"width_frac": 1 / врати, "kind": "door", "hinge": "left" if i < врати / 2 else "right"}
             for i in range(врати)]
    return CaseSpec.model_validate({
        "subtype": f"{category}_generic", "base": "plinth", "base_height_mm": 70,
        "tiers": [{"label": "корпус", "width_mm": W, "depth_mm": D, "height_mm": H - 70,
                   "rows": [{"height_frac": 1.0, "cells": cells}]}],
        "body_colour": "#d9d4cc", "front_colour": "#d9d4cc", "accent_colour": "#b08a60",
        "reasoning": "по вида — без описание от Gemini", "confidence": 0.25})


def normalize(spec: CaseSpec, size_mm, parts: list[dict] | None = None) -> CaseSpec:
    """Дяловете — сбор 1; нивата — в обявената ширина; частите на комплекта
    (от страницата) бият числата на Gemini."""
    W, D, H = size_mm
    s = spec.model_copy(deep=True)
    if parts and len(parts) == len(s.tiers):
        for tier, part in zip(s.tiers, parts):          # отдолу нагоре, както в описанието
            tier.width_mm, tier.depth_mm, tier.height_mm = part["width"], part["depth"], part["height"]
        if parts:
            s.tiers[0].height_mm = max(100.0, parts[0]["height"] - s.base_height_mm)
    for tier in s.tiers:
        tier.width_mm = min(tier.width_mm, W)
        tier.depth_mm = min(tier.depth_mm, D)
        rs = sum(r.height_frac for r in tier.rows) or 1.0
        for r in tier.rows:
            r.height_frac /= rs
            cs = sum(c.width_frac for c in r.cells) or 1.0
            for c in r.cells:
                c.width_frac /= cs
    return s


class CaseReconstructor:
    kind = "case"
    builder = "case_spec"
    spec_cls, judgement_cls = CaseSpec, Judgement
    describe_prompt, judge_prompt = DESCRIBE, JUDGE
    cache_tag = "case"

    def __init__(self, provider=None, cache_dir: Path | None = None):
        self.provider, self.cache_dir = provider, cache_dir

    # --- 1. описание ---------------------------------------------------------------
    def describe(self, record, image_paths: list[str]) -> tuple[CaseSpec, dict]:
        size = record.dimensions.size
        parts = getattr(record.dimensions, "parts", None) or []
        from core.ingest.features import for_model

        данни = for_model(getattr(record, "features", None) or {})
        payload = json.dumps({"заглавие": record.name, "описание": (record.description or "")[:1200],
                              **self.payload(record), "размери_мм_ШxДxВ": list(size),
                              "части_на_комплекта": parts or None,
                              # обявеното от магазина е вярно: височината на седалката, материалите по части
                              "от_спецификациите_на_магазина": данни or None}, ensure_ascii=False)
        # всички снимки, не само първите три: изгледът отзад и кадрите отблизо показват
        # краката, шевовете и дръжките; всяка — с това, което показва
        обявени = {i.get("path"): i.get("view_hint", "") for i in (getattr(record, "images", None) or [])}
        части: list = []
        for n, p in enumerate(image_paths[:MAX_PHOTOS], start=1):
            какво = ИЗГЛЕД_С_ДУМИ.get(обявени.get(p, ""), "")
            части += [f"Снимка {n}" + (f" — {какво}" if какво else "") + ":", Path(p).read_bytes()]
        answer = _ask([self.describe_prompt, payload, *части], self.spec_cls,
                      [f"{self.cache_tag}-describe-v3", self.describe_prompt, payload, *части], self.provider, self.cache_dir)
        meta = {k: answer.pop(k) for k in ("model", "cached") if k in answer}
        return self.spec_cls.model_validate(answer), meta

    def payload(self, record) -> dict:
        return {"вид": record.category}

    def fallback(self, record, size) -> tuple:
        return default_spec(record.category or "cabinet", size), "грубо описание по вида"

    def fit(self, spec, size, parts):
        return normalize(spec, size, parts)

    def extra_evidence(self, spec) -> dict:
        return {}

    def extra_notes(self, spec) -> list[str]:
        return []

    def extra_checks(self, spec) -> list[Check]:
        return []

    # --- 2. строеж -----------------------------------------------------------------
    def build(self, spec: CaseSpec, size_mm, out_dir: Path) -> tuple[Path, Path | None]:
        from tools.make_furniture import BLENDER, СЦЕНАРИЙ

        out_dir.mkdir(parents=True, exist_ok=True)
        glb, lod1 = out_dir / "product.glb", out_dir / "product.lod1.glb"
        lod1.unlink(missing_ok=True)
        params = out_dir / "spec.json"
        params.write_text(spec.model_dump_json(indent=1), encoding="utf-8")
        W, D, H = size_mm
        cmd = [str(BLENDER), "--background", "--python", str(СЦЕНАРИЙ), "--", "--kind", self.builder,
               "--width", f"{W:.1f}", "--depth", f"{D:.1f}", "--height", f"{H:.1f}",
               "--params", str(params), "--out", str(glb), "--lod1", str(lod1)]
        started = time.time()
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if run.returncode or not glb.exists() or glb.stat().st_mtime < started:
            raise RuntimeError("Blender не построи мебелта: " + (run.stderr or run.stdout).strip()[-500:])
        return glb, (lod1 if lod1.exists() else None)

    # --- 3–4. изгледи и съдия ---------------------------------------------------------
    def renders(self, glb: Path, folder: Path) -> dict[str, Path]:
        import trimesh

        from tools.render_views import render

        from tools.render_views import load_mesh

        mesh = load_mesh(glb)
        folder.mkdir(parents=True, exist_ok=True)
        out = {}
        for name, (az, el) in {"compare_front": (180.0, 0.0), "compare_34": (148.0, 14.0)}.items():
            path = folder / f"{name}.png"
            render(mesh, az, size=700, elevation_deg=el, разсеяна=0.75, контури_mm=8.0).save(path)
            out[name] = path
        return out

    def judge(self, photo: Path, renders: dict[str, Path], spec):
        parts = [self.judge_prompt, photo.read_bytes(), *(p.read_bytes() for p in renders.values()),
                 "Текущото описание: " + spec.model_dump_json()]
        answer = _ask(parts, self.judgement_cls, [f"{self.cache_tag}-judge-v1", *parts],
                      self.provider, self.cache_dir)
        answer.pop("model", None)
        answer.pop("cached", None)
        return self.judgement_cls.model_validate(answer)

    # --- 5. проверки ------------------------------------------------------------------
    def silhouette(self, photo: Path | None, front: Path, size_mm) -> float | None:
        """IoU на силуета отпред — изправената снимка срещу изгледа на модела."""
        if photo is None:
            return None
        from core.ingest.validate import iou
        from core.reconstruct.views import load_rgb, product_mask

        # маските се вписват в квадрат със запазени пропорции (`iou`) —
        # сравнява се формата, не мястото в кадъра
        return iou(product_mask(load_rgb(photo, 1000)), product_mask(load_rgb(front, 1000)))

    def reconstruct(self, record, out_dir: Path, overrides: dict | None = None) -> ReconstructionResult:
        from core.reconstruct.views import classify_all

        size = record.dimensions.size
        paths = [i["path"] for i in record.images if i.get("path")]
        views = classify_all(paths, size) if paths else []
        измерими = [v.path for v in views if v.kind in ("front", "three_quarter", "side", "front_open")]
        първа = next((v.path for v in views if v.kind == "front"), измерими[0] if измерими else None)
        notes: list[str] = []
        ov = overrides or {}
        gemini_ok = True
        if isinstance(ov.get("spec"), dict):
            spec, meta = self.spec_cls.model_validate(ov["spec"]), {"source": "човек"}
            notes.append("описанието е поправено от човек")
        else:
            try:
                spec, meta = self.describe(record, измерими or paths)
                notes.append(f"описано от Gemini ({meta.get('model', '')}{', кеш' if meta.get('cached') else ''})")
            except Exception as error:
                gemini_ok = False
                spec, как = self.fallback(record, size)
                meta = {"source": как}
                notes.append(f"Gemini не описа продукта ({type(error).__name__}: {str(error)[:100]}) — {как}")
        parts = getattr(record.dimensions, "parts", None) or []
        spec = self.fit(spec, size, parts)

        best = None
        for строеж in range(1, MAX_BUILDS + 1):
            glb, lod1 = self.build(spec, size, out_dir)
            renders = self.renders(glb, out_dir.parent / "previews")
            judgement = None
            if gemini_ok and първа:
                try:
                    judgement = self.judge(Path(първа), renders, spec)
                except Exception as error:
                    gemini_ok = False
                    notes.append(f"съдията не отговори ({type(error).__name__}) — сравнение само по силует")
            score = judgement.score if judgement else 0.0
            if best is None or score > best[0]:
                best = (score, spec, judgement, glb.read_bytes(), lod1.read_bytes() if lod1 else None, renders)
            if not judgement or score >= GOOD_ENOUGH or not judgement.corrected or строеж == MAX_BUILDS:
                break
            notes.append(f"строеж {строеж}: {score:.0%} — поправка от съдията")
            spec = self.fit(judgement.corrected, size, parts)
        score, spec, judgement, glb_bytes, lod_bytes, renders = best
        glb.write_bytes(glb_bytes)          # най-добрият строеж остава
        if lod_bytes:
            (out_dir / "product.lod1.glb").write_bytes(lod_bytes)
        (out_dir / "spec.json").write_text(spec.model_dump_json(indent=1), encoding="utf-8")
        renders = self.renders(glb, out_dir.parent / "previews")      # изгледите — на избрания

        checks = self.checks(glb, size, първа, renders, judgement)
        checks += self.extra_checks(spec)
        conf = self.confidences(record, spec, judgement, checks, gemini_ok)
        evidence = {"spec_source": {"value": meta, "confidence": spec.confidence,
                                    "source": "Gemini по снимките" if "model" in meta else meta.get("source", "")}}
        if judgement:
            evidence["judge"] = {"value": judgement.score, "confidence": judgement.score,
                                 "source": f"{len(judgement.differences)} разлики"}
        evidence |= self.extra_evidence(spec)
        notes.extend(self.extra_notes(spec))
        params = _json_ready(spec.model_dump()) | {"width": size[0], "depth": size[1], "height": size[2]}
        return ReconstructionResult(glb, (out_dir / "product.lod1.glb") if lod_bytes else None, params, evidence,
                                    [v.as_dict() for v in views], checks, conf, строеж, notes)

    def checks(self, glb: Path, size, photo, renders, judgement) -> list[Check]:
        import trimesh

        mesh = trimesh.load(glb, process=False).to_geometry()
        lo, hi = mesh.bounds
        ext = (hi - lo) * 1000
        got = [round(float(ext[0]), 1), round(float(ext[2]), 1), round(float(ext[1]), 1)]
        out = [Check("габарит, мм", list(size), got, all(abs(a - b) <= TOLERANCE_MM for a, b in zip(size, got)),
                     f"допуск ±{TOLERANCE_MM:.0f} мм"),
               Check("начало на пода", 0.0, round(float(lo[1]) * 1000, 1), abs(lo[1]) * 1000 <= TOLERANCE_MM)]
        s = self.silhouette(Path(photo) if photo else None, renders["compare_front"], size)
        if s is not None:
            out.append(Check("силует отпред (IoU)", "снимката", round(s, 3), s >= 0.8, "изправена снимка срещу модела"))
        if judgement:
            out.append(Check("съдия: същият продукт", "≥ 0,85", round(judgement.score, 2),
                             judgement.score >= GOOD_ENOUGH, "Gemini по снимката и изгледите"))
            for d in judgement.differences:
                out.append(Check(d.aspect, d.reference, d.generated, d.severity == "minor",
                                 "малка разлика" if d.severity == "minor" else "голяма разлика"))
        return out

    def confidences(self, record, spec, judgement, checks, gemini_ok) -> dict:
        d = record.dimensions
        дим = max(0.95, d.confidence) if d.verified else min(d.confidence, 0.7)
        структура = (judgement.score if judgement else spec.confidence * (1.0 if gemini_ok else 0.5))
        геом = [c for c in checks if c.what in ("габарит, мм", "начало на пода", "силует отпред (IoU)")]
        геометрия = sum(c.ok for c in геом) / max(1, len(геом))
        цветни = [c for c in checks if "цвят" in c.what.lower() or "colour" in c.what.lower()]
        материал = 0.9 if not цветни else sum(c.ok for c in цветни) / len(цветни)
        if not gemini_ok:
            материал = 0.4
        out = {"dimension": round(дим, 3), "structure": round(структура, 3), "geometry": round(геометрия, 3),
               "material": round(материал, 3)}
        out["overall"] = round(0.25 * out["dimension"] + 0.35 * out["structure"] + 0.25 * out["geometry"]
                               + 0.15 * out["material"], 3)
        if not gemini_ok or not d.verified:
            out["overall"] = min(out["overall"], REVIEW_BELOW - 0.01)
        return out
