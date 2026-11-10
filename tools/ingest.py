"""Внос на продукт от адрес — от командния ред (същото като страницата
„Добави продукт").

    python -m tools.ingest analyze https://…          # прочита страницата
    python -m tools.ingest edit <id> width_mm=2200 price=899
    python -m tools.ingest confirm <id>               # размерите са верни
    python -m tools.ingest generate <id>              # 3D модел + проверка
    python -m tools.ingest approve <id> --styles modern nordic
    python -m tools.ingest refresh <id>               # страницата наново: всички снимки (големи), спецификации
    python -m tools.ingest list
    python -m tools.ingest tripo-check <id> [--assign source/2.jpg=left …]
                                                      # кои снимки биха отишли към Tripo —
                                                      # без заявка; генерирането е само от Studio
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.ingest import pipeline  # noqa: E402


def _покажи(rec) -> None:
    d = rec.dimensions
    print(f"  {rec.id}  [{rec.status}]")
    print(f"  {rec.name}  ·  {rec.store}  ·  {rec.category or '?'}")
    print(f"  цена: {rec.price} {rec.currency} ({rec.price_source or '—'})")
    print(f"  размери: {d.width_mm} × {d.depth_mm} × {d.height_mm} мм  "
          f"({d.source or '—'}, {d.confidence}, {'потвърдени' if d.verified else 'НЕпотвърдени'})")
    if rec.materials:
        print("  материал: " + ", ".join(m["material_name"] for m in rec.materials))
    if rec.color.get("name"):
        print(f"  цвят: {rec.color['name']}")
    print(f"  снимки: {len(rec.images)} ({sum(1 for i in rec.images if i.get('type') == 'product')} на равен фон)")
    обявени = [f"{i['view_hint']}{'·' + i['facing'] if i.get('facing') else ''} {i.get('width')}×{i.get('height')}"
               for i in rec.images if i.get("view_hint")]
    if обявени:
        print("  изгледи според магазина: " + ", ".join(обявени))
    if rec.features:
        from core.ingest.features import for_model

        print("  от спецификациите: " + "; ".join(f"{k}: {v}" for k, v in for_model(rec.features).items()))
    if rec.variants:
        print("  варианти: " + ", ".join((v.get("colour") or v.get("name") or "?") + (" ←" if v.get("current") else "")
                                        for v in rec.variants))
    if rec.model:
        m = rec.model
        print(f"  модел: {m.provider}/{m.method} · {m.final_mm} мм · {m.faces} стени · увереност {m.model_confidence}")
    if rec.model and rec.model.views:
        print("  изгледи: " + ", ".join(f"{Path(x['path']).name}={x['kind']}" for x in rec.model.views))
    if rec.validation and rec.validation.confidences:
        v = rec.validation
        print("  увереност: " + " · ".join(f"{k} {c:.0%}" for k, c in v.confidences.items())
              + ("  — НУЖЕН ПРЕГЛЕД" if v.review_required else ""))
        for c in v.checks:
            print(f"    {'ГОДНО ' if c['ok'] else 'ГРЕШКА'} {c['what']}: {c['reference']} → {c['generated']}")
    elif rec.validation:
        v = rec.validation
        print(f"  проверка: габарит {v.dimension_accuracy} · силует {v.silhouette_score} ({v.best_view}) · "
              f"цвят {v.colour_match}")
        for w in v.geometry_warnings:
            print(f"    ! {w}")
    for w in rec.warnings:
        print(f"  ! {w}")
    if rec.error:
        print(f"  ГРЕШКА: {rec.error}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze"); a.add_argument("url"); a.add_argument("--no-cache", action="store_true")
    a.add_argument("--no-browser", action="store_true")
    e = sub.add_parser("edit"); e.add_argument("id"); e.add_argument("fields", nargs="+")
    c = sub.add_parser("confirm"); c.add_argument("id")
    g = sub.add_parser("generate"); g.add_argument("id"); g.add_argument("--builder"); g.add_argument("--parts", type=int)
    g.add_argument("--set", nargs="*", default=None, metavar="КЛЮЧ=СТОЙНОСТ",
                   help="поправки на параметрите: doors=3 mirror_door=1 mirror_panes=3 door_type=sliding …")
    p = sub.add_parser("approve"); p.add_argument("id"); p.add_argument("--styles", nargs="+", required=True)
    p.add_argument("--accept-low-confidence", action="store_true")
    r = sub.add_parser("reject"); r.add_argument("id")
    f = sub.add_parser("refresh", help="страницата наново: всички снимки в най-големия размер, спецификации, варианти")
    f.add_argument("id"); f.add_argument("--cache", action="store_true", help="от кеша, ако страницата е четена днес")
    sub.add_parser("list")
    t = sub.add_parser("tripo-check", help="кои снимки биха отишли към Tripo (без заявка и без кредити)")
    t.add_argument("id"); t.add_argument("--assign", nargs="*", default=[], metavar="ПЪТ=ИЗГЛЕД")
    args = ap.parse_args(argv)

    if args.cmd == "tripo-check":
        from core.ingest import candidates, tripo
        from core.ingest.record import ProductRecord

        try:
            rec = ProductRecord.load(args.id)
        except (KeyError, FileNotFoundError):
            print("  няма такъв продукт")
            return 1
        views = candidates.analyse_views(rec)
        rec.save()
        s = candidates.select(rec, views, dict(a.split("=", 1) for a in args.assign))
        print(f"  Tripo: {'настроен' if tripo.config()['configured'] else 'липсва TRIPO_API_KEY'} · модел {tripo.model_version()}")
        for u in s.used:
            print(f"  → {u['view']:<12} {u['path']}  ({u['recognized_by']})")
        for x in s.skipped:
            print(f"    {x['path']}: {x['why']}")
        print("  става" if s.ok else f"  не става: {s.why} {s.suggestion}")
        return 0 if s.ok else 1

    try:
        if args.cmd == "analyze":
            rec = pipeline.analyze(args.url, use_cache=not args.no_cache, allow_browser=not args.no_browser)
        elif args.cmd == "refresh":
            rec = pipeline.refresh(args.id, use_cache=args.cache)
        elif args.cmd == "edit":
            rec = pipeline.edit(args.id, dict(f.split("=", 1) for f in args.fields))
        elif args.cmd == "confirm":
            rec = pipeline.confirm_dimensions(args.id)
        elif args.cmd == "generate":
            opts = {k: v for k, v in (("builder", args.builder), ("parts", args.parts)) if v is not None}
            if args.set is not None:
                поправки = {}
                for f in args.set:
                    k, v = f.split("=", 1)
                    поправки[k] = (v.lower() in ("1", "true", "да", "yes") if k == "mirror"
                                   else v if k == "door_type" else float(v) if "." in v else int(v))
                opts["overrides"] = поправки
            rec = pipeline.generate(args.id, **opts)
        elif args.cmd == "approve":
            rec = pipeline.approve(args.id, args.styles, args.accept_low_confidence)
        elif args.cmd == "reject":
            rec = pipeline.reject(args.id)
        else:
            print(json.dumps(pipeline.history(), ensure_ascii=False, indent=1))
            return 0
    except (ValueError, KeyError) as error:
        print(f"  не става: {error}")
        return 1
    _покажи(rec)
    return 0 if rec.status != "FAILED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
