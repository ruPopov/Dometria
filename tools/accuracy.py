"""Измерванията на точността — само истински, с дата, метод и брой планове.

Записват се в data/accuracy.json; страницата /tochnost и docs/tochnost.md ги
показват такива, каквито са. Нищо не се пише на ръка: числата излизат от
сравнението на разчетения план с известна истина.

Три вида измерване:

  synthetic  известен plan.json → чертеж (tools/render_plan) → разчитане с Gemini →
             светлата площ на всяка разпозната стая срещу площта ѝ в известния план
  real       истински чертеж → разчитане → площите срещу изписаните на чертежа
             (--truth-areas: JSON {"Кухня": 12.4, …}, преписан от самия чертеж)
  geometry   без разчитане: изчислената светла площ на ръчно въведен план срещу
             площите, изписани в него (stated_area_m2) — проверка на геометрията

    python -m tools.accuracy add --kind synthetic --truth samples/demo/plan.json \\
        --read out/tochnost/demo/plan.json --model gemini-3.7-flash --seconds 27.7 \\
        --files docs/tochnost/2026-10-18/samples-demo-plan
    python -m tools.accuracy add --kind real --truth-areas площи.json --read out/x/plan.json …
    python -m tools.accuracy add --kind geometry --truth samples/demo/plan.json
    python -m tools.accuracy table          # таблицата за docs/tochnost.md

Грешката за една стая: (изчислена − истинска) / истинска × 100 %. Средната е
средното на абсолютните грешки на стаите, които са разпознати (по име).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

from core.accuracy import DATA  # същият файл, който показва /tochnost

ROOT = Path(__file__).resolve().parent.parent
МЕТОД = {
    "synthetic": "известен план → чертеж (tools/render_plan) → Gemini → площите срещу известния план",
    "real": "истински чертеж → Gemini → площите срещу изписаните на чертежа",
    "geometry": "ръчно въведен план → изчислената светла площ срещу изписаната в плана",
}


def load() -> dict:
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"_за_какво": "Измерванията на точността (tools/accuracy.py). Само истински — с дата, метод и брой планове.",
                "measurements": []}


def _areas(plan_path: Path) -> dict[str, float]:
    from core.geometry import detect_rooms
    from core.schema import Project

    project = Project.model_validate_json(plan_path.read_text(encoding="utf-8"))
    return {r.name.strip().lower(): (r.name, r.area_m2, r.stated_area_m2) for r in detect_rooms(project)}


def compare(found: dict[str, float], truth: dict[str, float]) -> dict:
    """{име: площ} разчетено срещу {име: площ} истина — по име, без значение главни/малки."""
    стаи = []
    for ключ, (име, истина) in truth.items():
        площ = found.get(ключ)
        грешка = None if площ is None else (площ - истина) / истина * 100
        стаи.append({"name": име, "area_m2": None if площ is None else round(площ, 2), "truth_m2": round(истина, 2),
                     "error_pct": None if грешка is None else round(грешка, 2)})
    грешки = [abs(с["error_pct"]) for с in стаи if с["error_pct"] is not None]
    return {"rooms_total": len(truth), "rooms_found": len(грешки),
            "mean_error_pct": round(sum(грешки) / len(грешки), 2) if грешки else None,
            "max_error_pct": round(max(грешки), 2) if грешки else None, "per_room": стаи}


def measure(kind: str, truth: Path | None = None, read: Path | None = None, truth_areas: Path | None = None) -> dict:
    if kind == "geometry":
        стаи = _areas(truth)
        истина = {k: (име, изписана) for k, (име, _, изписана) in стаи.items() if изписана}
        if not истина:
            raise SystemExit("планът няма изписани площи (stated_area_m2) — няма с какво да се сравни")
        return compare({k: площ for k, (_, площ, _) in стаи.items()}, истина)
    разчетено = {k: площ for k, (_, площ, _) in _areas(read).items()}
    if kind == "synthetic":
        истина = {k: (име, площ) for k, (име, площ, _) in _areas(truth).items()}
    else:
        данни = json.loads(truth_areas.read_text(encoding="utf-8"))
        истина = {str(k).strip().lower(): (str(k), float(v)) for k, v in данни.items()}
    return compare(разчетено, истина)


def add(args) -> dict:
    резултат = measure(args.kind, args.truth, args.read, args.truth_areas)
    запис = {"date": args.date or dt.date.today().isoformat(), "kind": args.kind, "plans": 1,
             "method": МЕТОД[args.kind], **{k: резултат[k] for k in ("rooms_total", "rooms_found", "mean_error_pct", "max_error_pct")},
             "model": args.model, "seconds": args.seconds,
             "truth": str(args.truth or args.truth_areas or "") or None, "files": args.files, "note": args.note,
             "per_room": резултат["per_room"]}
    данни = load()
    данни["measurements"].append({k: v for k, v in запис.items() if v is not None})
    DATA.write_text(json.dumps(данни, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return запис


def table(data: dict | None = None) -> str:
    редове = ["| Дата | Вид | Планове | Разпознати стаи | Средна грешка | Най-голяма | Модел | Метод |",
              "|---|---|---|---|---|---|---|---|"]
    вид = {"synthetic": "синтетичен чертеж", "real": "истински чертеж", "geometry": "геометрия"}
    for м in sorted((data or load())["measurements"], key=lambda м: м["date"], reverse=True):
        редове.append(f"| {м['date']} | {вид.get(м['kind'], м['kind'])} | {м.get('plans', 1)} | "
                      f"{м['rooms_found']} от {м['rooms_total']} | "
                      f"{'—' if м.get('mean_error_pct') is None else str(м['mean_error_pct']).replace('.', ',') + ' %'} | "
                      f"{'—' if м.get('max_error_pct') is None else str(м['max_error_pct']).replace('.', ',') + ' %'} | "
                      f"{м.get('model', '—')} | {м['method']} |")
    return "\n".join(редове)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Измерванията на точността (data/accuracy.json)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add", help="ново измерване")
    a.add_argument("--kind", choices=sorted(МЕТОД), required=True)
    a.add_argument("--truth", type=Path, help="известният план (synthetic, geometry)")
    a.add_argument("--truth-areas", type=Path, help="JSON {стая: m²} от истинския чертеж (real)")
    a.add_argument("--read", type=Path, help="разчетеният plan.json (synthetic, real)")
    a.add_argument("--model", default=None)
    a.add_argument("--seconds", type=float, default=None)
    a.add_argument("--files", default=None, help="къде са суровите файлове на измерването")
    a.add_argument("--note", default=None)
    a.add_argument("--date", default=None, help="датата на измерването (по подразбиране днес)")
    sub.add_parser("table", help="таблицата за docs/tochnost.md")
    args = parser.parse_args(argv)
    if args.cmd == "table":
        print(table())
        return 0
    if args.kind in ("synthetic", "geometry") and not args.truth:
        parser.error("--truth е задължителен за synthetic и geometry")
    if args.kind in ("synthetic", "real") and not args.read:
        parser.error("--read е задължителен за synthetic и real")
    if args.kind == "real" and not args.truth_areas:
        parser.error("--truth-areas е задължителен за real")
    запис = add(args)
    print(f"записано: {запис['kind']}, {запис['rooms_found']} от {запис['rooms_total']} стаи, "
          f"средна грешка {запис['mean_error_pct']} %")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
