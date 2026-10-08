#!/usr/bin/env python3
"""CLI: от изображение на чертеж до ``plan.json``.

    python read.py чертеж.png -o out/обект
    python read.py чертеж.png --compare-with samples/demo/plan.json
    python read.py --check
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from core.geometry import detect_rooms
from core.plan_reader import read_plan
from core.schema import Project
from providers.base import PROVIDERS, СЪВЕТ, ProviderError, get_provider


def report(error: ProviderError) -> int:
    """Грешката и какво да се направи — вместо traceback. Връща кода за изход."""
    print(f"Грешка: {error}", file=sys.stderr)
    if съвет := СЪВЕТ.get(error.kind):
        print(f"  → {съвет}", file=sys.stderr)
    return 2


def print_table(rows: list[dict]) -> None:
    if not rows:
        return
    headers = list(rows[0])
    widths = [max(len(str(r[h])) for r in [*rows, dict(zip(headers, headers))]) for h in headers]
    line = lambda cells: " | ".join(str(c).ljust(widths[i]) for i, c in enumerate(cells))
    print(line(headers))
    print("-+-".join("-" * w for w in widths))
    for row in rows:
        print(line([row[h] for h in headers]))


def compare(recognised: Project, truth_path: Path) -> None:
    """Сравнява разпознатото с известната истина — мярка за качеството на модела."""
    truth = Project.model_validate(json.loads(truth_path.read_text(encoding="utf-8")))
    truth_areas = {r.name.lower(): r.area_m2 for r in detect_rooms(truth)}

    rows, errors = [], []
    for room in detect_rooms(recognised):
        expected = truth_areas.get(room.name.lower())
        error = None if expected is None else (room.area_m2 - expected) / expected * 100
        if error is not None:
            errors.append(abs(error))
        rows.append({
            "разпознато": room.name,
            "площ m²": round(room.area_m2, 2),
            "истина m²": "—" if expected is None else round(expected, 2),
            "грешка %": "—" if error is None else round(error, 2),
        })

    print(f"\nСравнение с {truth_path}:")
    print_table(rows)
    missed = len(truth.rooms) - len([r for r in rows if r["истина m²"] != "—"])
    print(f"\n  разпознати помещения : {len(rows)} от {len(truth.rooms)}")
    if missed:
        print(f"  непопаднали          : {missed}")
    if errors:
        print(f"  средна грешка в площ : {sum(errors) / len(errors):.2f} %")
        print(f"  най-голяма грешка    : {max(errors):.2f} %")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Разчита чертеж на планировка в plan.json")
    parser.add_argument("images", type=Path, nargs="*", help="изображения на чертежа")
    parser.add_argument("-o", "--out", type=Path, default=Path("out/read"))
    parser.add_argument("--provider", default="google", choices=sorted(PROVIDERS))
    parser.add_argument("--model", default=None, help="име на модела, ако е различно от подразбиращото се")
    parser.add_argument("--hint", default="", help="подсказка към модела за този чертеж")
    parser.add_argument("--area", type=float, default=None,
                        help="известна застроена площ в m² — резервен мащаб, ако няма размери")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--compare-with", type=Path, default=None,
                        help="еталонен plan.json за измерване на точността")
    parser.add_argument("--check", action="store_true", help="само проверява ключа и модела")
    args = parser.parse_args(argv)

    try:
        provider = get_provider(args.provider, model=args.model, use_cache=not args.no_cache)
    except ProviderError as error:
        return report(error)

    if args.check:
        try:
            print(provider.check())
        except ProviderError as error:
            return report(error)
        return 0

    if not args.images:
        parser.error("подай поне едно изображение (или --check)")
    missing = [p for p in args.images if not p.exists()]
    if missing:
        print(f"Няма такива файлове: {', '.join(map(str, missing))}", file=sys.stderr)
        return 2

    print(f"Разчитам {len(args.images)} изображение(я) с {provider.name}/{provider.model}…")
    try:
        raw = provider.read_plan(args.images, hint=args.hint)
    except ProviderError as error:
        return report(error)

    args.out.mkdir(parents=True, exist_ok=True)
    # суровият отговор се пази винаги — и когато от него не става план,
    # за да се види какво е прочел моделът
    (args.out / "raw-plan.json").write_text(raw.model_dump_json(indent=2), encoding="utf-8")
    бележки: list[str] = []
    if len(args.images) == 1:           # стените — уточнени по самата картинка (core/wall_trace.py)
        from core.wall_trace import trace_walls

        raw, бележки = trace_walls(raw, args.images[0])
    try:
        result = read_plan(raw, known_area_m2=args.area)
        result.warnings[:0] = бележки
    except ValueError as error:
        print(f"От прочетеното не става план: {error}", file=sys.stderr)
        print(f"  суровият отговор е в {args.out / 'raw-plan.json'}", file=sys.stderr)
        print("  → Опитай с --area (известна площ за мащаба) или с --hint.", file=sys.stderr)
        return 1

    calibration = result.calibration
    print(f"\nМащаб: {calibration.mm_per_px:.4f} mm/px  (метод: {calibration.method})")
    if calibration.used:
        print(f"  използвани размери: {len(calibration.used)}, изхвърлени: {len(calibration.rejected)}")
        print(f"  разсейване: {calibration.rms_error_pct:.2f} % средно, {calibration.max_error_pct:.2f} % най-много")

    print(f"\nРазпознати: {len(result.project.walls)} стени, "
          f"{len(result.project.openings)} отвора, {len(result.project.rooms)} помещения")

    if result.warnings:
        print("\nПредупреждения:")
        for warning in result.warnings:
            print(f"  · {warning}")

    plan_path = args.out / "plan.json"
    plan_path.write_text(
        result.project.model_dump_json(indent=2, exclude_none=True), encoding="utf-8"
    )
    print(f"\n  план     : {plan_path}")
    print(f"  суров вид: {args.out / 'raw-plan.json'}")

    try:
        rooms = detect_rooms(result.project)
        print(f"  обща светла площ: {sum(r.area_m2 for r in rooms):.2f} m²")
    except ValueError as error:
        print(f"\n  Геометрията още не е годна: {error}")
        print("  Поправи plan.json ръчно и пусни: python build.py " + str(plan_path))
        return 1

    if args.compare_with:
        compare(result.project, args.compare_with)

    print(f"\nСледваща стъпка: python build.py {plan_path} -o {args.out} --serve")
    return 0


if __name__ == "__main__":
    sys.exit(main())
