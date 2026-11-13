#!/usr/bin/env python3
"""CLI: от plan.json до 3D модел + viewer.

    python build.py samples/demo/plan.json -o out/demo
"""

from __future__ import annotations

import argparse
import errno
import json
import shutil
import sys
from pathlib import Path

from core.build3d import export
from core.geometry import validate
from core.schema import Project

VIEWER_DIR = Path(__file__).parent / "viewer"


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Построява 3D модел на апартамент от plan.json")
    parser.add_argument("plan", type=Path, help="път до plan.json")
    parser.add_argument("-o", "--out", type=Path, default=Path("out"), help="изходна папка")
    parser.add_argument("--furnish", action="store_true",
                        help="автоматично обзавеждане по каталога, във всички стилове")
    parser.add_argument("--само-моите", "--only-mine", dest="only_mine",
                        action="store_true",
                        help="обзавежда само с моделите, направени от снимки на "
                             "продукти; останалите места остават празни")
    parser.add_argument("--ai-layout", action="store_true",
                        help="Gemini решава къде да застане всяка мебел; "
                             "проверява се и негодното отстъпва на правилата")
    parser.add_argument("--styles", nargs="*", default=None,
                        help="кои стилове да се построят; празно = всички от каталога")
    parser.add_argument("--serve", action="store_true",
                        help="пуска локален сървър и отваря viewer-а в браузъра")
    parser.add_argument("--port", type=int, default=8765, help="порт за --serve")
    args = parser.parse_args(argv)

    project = Project.model_validate(json.loads(args.plan.read_text(encoding="utf-8")))
    paths = build_output(project, args.out, args.furnish, args.styles, args.ai_layout,
                         {"photo"} if args.only_mine else None)

    print(f"\n  3D модел : {paths['glb']}  ({paths['glb'].stat().st_size / 1024:.0f} KB)")
    print(f"  метаданни: {paths['meta']}")
    print(f"  viewer   : {args.out / 'viewer.html'}")

    if args.serve:
        serve(args.out, args.port)
    else:
        print("\n  За преглед: python build.py ... --serve")
    return 0


def build_output(project, out_dir: Path, furnish: bool = True,
                 wanted_styles: list[str] | None = None, use_ai: bool = False,
                 sources: set[str] | None = None, budget: float | None = None,
                 scanned: list | None = None) -> dict[str, Path]:
    """Целият строеж: обем, обзавеждане, настилки, облицовки, оглед.

    `scanned` — мебелите от сканирането на дома ([(Placement, сведения)], core/scan.py):
    те стават обзавеждането на първия стил („както е сега“), другите стилове са
    предложения за преобзавеждане.

    Извадено от `main`, за да го ползва и уеб сървърът (`server.py`) за
    качените чертежи — един и същ код, един и същ резултат."""
    from core.furnish import kitchen_sills

    project = kitchen_sills(project)        # прозорецът на кухнята е над плота
    print(f"Проект: {project.name}")
    print(f"  {len(project.walls)} стени, {len(project.openings)} отвора, "
          f"{len(project.rooms)} помещения\n")

    rows = validate(project)
    print_table(rows)

    errors = [abs(r["грешка %"]) for r in rows if r["грешка %"] is not None]
    if errors:
        print(f"\nСредна грешка спрямо чертежа: {sum(errors) / len(errors):.2f} %")

    styles = None
    if furnish:
        styles = build_styles(project, out_dir, wanted_styles, use_ai, sources, budget, scanned)

    floors = build_floors(rows)
    walls = build_wall_finishes(project)
    cameras = None
    if styles:
        # камерите гледат към обзавеждането — това на основния стил
        from core.build3d import основен_стил, стайни_камери
        from core.catalogue import load as load_catalogue
        from core.furnish import furnish

        catalogue = load_catalogue()
        cameras = стайни_камери(project, furnish(project, catalogue, основен_стил(styles)), catalogue)
    paths = export(project, out_dir, styles, floors, walls, cameras)
    shutil.copytree(VIEWER_DIR, out_dir, dirs_exist_ok=True)
    за_зрителя(out_dir)
    return paths


# gltfpack (meshoptimizer, vendor/gltfpack): мебелите в пакета се свиват с
# meshopt; нормалите с 10 бита. Позициите и UV остават в метри и в [0, 1]
# (`-vpf`, `-vtf`): шарката на дървото и плата се нанася по позицията на
# върха, а картините в рамките — по UV, които огледът ползва без текстура във
# файла (`-kv` ги пази) — с целочислените кадрите се разминаваха. Имената на
# възлите, материалите и extras (видът на материала, `archi`) остават.
# Огледът ги разчита с MeshoptDecoder.
GLTFPACK = Path(__file__).resolve().parent / "vendor" / "gltfpack"
GLTFPACK_ARGS = ["-cc", "-kn", "-km", "-ke", "-kv", "-vpf", "-vtf", "-vn", "10"]
GLTFPACK_CACHE = Path(__file__).resolve().parent / ".cache" / "gltfpack"


def свит_модел(път: Path) -> bytes:
    """Моделът за пакета — свит, ако има gltfpack и го може; иначе какъвто е.
    Свитото се пази по съдържанието: нов строеж на същите модели е мигновен."""
    import hashlib
    import subprocess
    import tempfile

    байтове = път.read_bytes()
    if not GLTFPACK.exists() or байтове[:4] != b"glTF":
        return байтове
    ключ = hashlib.sha1(байтове)
    ключ.update(" ".join(GLTFPACK_ARGS).encode())
    ключ.update(str(GLTFPACK.stat().st_size).encode())          # друга версия — наново
    кеш = GLTFPACK_CACHE / f"{ключ.hexdigest()}.glb"
    if кеш.exists():
        return кеш.read_bytes()
    with tempfile.TemporaryDirectory() as папка:
        изход = Path(папка) / "out.glb"
        try:
            резултат = subprocess.run([str(GLTFPACK), "-i", str(път), "-o", str(изход), *GLTFPACK_ARGS],
                                      capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            return байтове
        if резултат.returncode or not изход.exists():
            return байтове
        свито = изход.read_bytes()
    if len(свито) >= len(байтове):
        свито = байтове
    GLTFPACK_CACHE.mkdir(parents=True, exist_ok=True)
    кеш.write_bytes(свито)
    return свито


def за_зрителя(out_dir: Path) -> dict:
    """Готовото за браузъра — тежкото е тук, на сървъра, веднъж.

    * Мебелите на всеки стил стават един файл (`bundles/<стил>.bin`): 130
      заявки за модели се свеждат до една, а редът и мястото на всеки модел
      в него са в `model.json` (`styles[стил].bundle`). Моделите в него са
      свити с gltfpack (`свит_модел`) — около два пъти по-малко за сваляне.
    * Печатът на строежа (`build`) — от съдържанието: огледът добавя `?v=`
      с него към адресите, а сървърът казва на браузъра да ги пази; нов
      строеж — нов печат, старото не се показва.
    * Свитите копия (`.gz`) на описанието, обвивката и пакетите — сървърът
      ги праща готови, не свива при всяка заявка.
    """
    import gzip
    import hashlib

    описание = out_dir / "model.json"
    meta = json.loads(описание.read_text(encoding="utf-8"))
    отпечатък = hashlib.sha1()
    обвивка = out_dir / "apartment-shell.glb"
    if обвивка.exists():
        отпечатък.update(обвивка.read_bytes())
    пакети = out_dir / "bundles"
    пакети.mkdir(exist_ok=True)
    for стил, данни in (meta.get("styles") or {}).items():
        адреси = []
        вариантите = [d for в in данни.get("budgets", []) for d in в.get("decor", [])]
        for предмет in данни.get("items", []) + данни.get("decor", []) + данни.get("budget_items", []) + вариантите:
            for ключ in ("model_url", "lod1_url"):
                адрес = предмет.get(ключ)
                if адрес and адрес not in адреси and (out_dir / адрес).exists():
                    адреси.append(адрес)
        файлове, части, отместване = {}, [], 0
        for адрес in адреси:
            байтове = свит_модел(out_dir / адрес)
            файлове[адрес] = [отместване, len(байтове)]
            части.append(байтове)
            отместване += len(байтове)
            # glb е подравнен на 4 байта — следващият също
            остатък = (-отместване) % 4
            if остатък:
                части.append(b"\0" * остатък)
                отместване += остатък
        тяло = b"".join(части)
        (пакети / f"{стил}.bin").write_bytes(тяло)
        отпечатък.update(тяло)
        данни["bundle"] = {"url": f"bundles/{стил}.bin", "bytes": len(тяло), "files": файлове}
    meta.pop("build", None)
    отпечатък.update(json.dumps(meta, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    meta["build"] = отпечатък.hexdigest()[:12]
    описание.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    for път in [описание, обвивка, *пакети.glob("*.bin")]:
        if път.exists():
            път.with_name(път.name + ".gz").write_bytes(gzip.compress(път.read_bytes(), compresslevel=6, mtime=0))
    return {"build": meta["build"], "bundles": {s: d["bundle"]["bytes"] for s, d in (meta.get("styles") or {}).items()}}


PORT_ATTEMPTS = 20


def build_wall_finishes(project) -> list[dict]:
    """Облицовките с цената им за акцентните участъци на този апартамент."""
    from core.build3d import cladding_area_m2
    from core.materials import for_viewer, load as load_materials

    area = cladding_area_m2(project)
    if not area:
        return []
    покрития = for_viewer(load_materials(), area, "walls")
    с_цена = [п for п in покрития if п["product"]]
    if с_цена:
        print(f"\nОблицовка за {area:.2f} m² акцентна стена:")
        for покритие in с_цена:
            product = покритие["product"]
            print(f"  {покритие['name']:<26} {product['price_per_m2']:>6.2f} {product['symbol']}/m²"
                  f"  →  {product['total']:>8.2f} {product['symbol']}   {product['shop']}")
    return покрития


def build_floors(rows: list[dict]) -> list[dict]:
    """Настилките с цената им точно за този апартамент."""
    from core.materials import for_viewer, load as load_materials

    area = sum(row["изчислена m²"] for row in rows)
    floors = for_viewer(load_materials(), area)

    priced = [f for f in floors if f["product"]]
    if priced:
        print(f"\nНастилки за {area:.2f} m²:")
        for floor in priced:
            product = floor["product"]
            print(f"  {floor['name']:<24} {product['price_per_m2']:>6.2f} {product['symbol']}/m²"
                  f"  →  {product['total']:>8.2f} {product['symbol']}   {product['shop']}")
    return floors


def ai_placements(project, catalogue, style):
    """Разполагане с Gemini; при отказ се връща само правилата."""
    from providers.base import Cache, ProviderError, get_provider

    from core.layout_ai import plan_layout

    provider = get_provider("google")
    try:
        placements, report = plan_layout(provider, project, catalogue, style, Cache())
    except ProviderError as error:
        print(f"    Gemini не отговори ({error}); остават правилата", flush=True)
        return None
    print(f"    Gemini разположи {report.from_ai}, правилата {report.from_rules}"
          f"{', отказани ' + str(len(report.rejected)) if report.rejected else ''}")
    for item_id, why in report.rejected[:4]:
        print(f"      {item_id}: {why}")
    return placements


def build_styles(project, out_dir: Path, wanted: list[str] | None,
                 use_ai: bool = False, sources: set[str] | None = None,
                 budget: float | None = None, scanned: list | None = None) -> dict:
    """Обзавежда апартамента във всеки стил и копира нужните модели.

    Бюджетът (евро, core/budget.py) избира обзавеждането, което се събира в
    сумата; без бюджет — обзавеждането по стила. И в двата случая стилът носи
    и вариантите за сравнение с други суми (`budgets`): огледът сменя между
    тях. Избраният вариант е и в самия стил (`items`, `decor`, `total`…) —
    всичко, което чете стила, си работи както досега."""
    from core.build3d import furniture_metadata, price_summary, гръб_за_огледа, гръб_на_плота
    from core.materials import backsplash_for_viewer, load as load_materials
    from core.catalogue import load as load_catalogue
    from core.decor import decorate, for_viewer as decor_for_viewer
    from core.furnish import furnish
    from core.geometry import detect_rooms

    catalogue = load_catalogue()
    missing = catalogue.missing_models()
    if missing:
        print(f"\n  {len(missing)} реда още нямат модел и не влизат в апартамента. "
              "Построй ги: python -m tools.make_furniture --write",
              file=sys.stderr)

    names = {room.room_id: room.name for room in detect_rooms(project)}
    materials = load_materials()
    chosen = wanted or catalogue.styles
    styles, used_items = {}, set()

    print()
    def за_мебелите(placements, ключ_на_осветлението: str | None) -> dict:
        """Всичко, което зависи от мебелите: декор, сметка, осветеност, кухня."""
        # декорът — книги, свещи, възглавници, растения; без цена, по нива
        decor = decorate(project, placements, catalogue, style)
        return {
            "decor": decor_for_viewer(decor, names, style),
            "total": price_summary(catalogue, placements),
            "lighting": (lighting_report(project, catalogue, placements, out_dir, ключ_на_осветлението)
                         if ключ_на_осветлението else None),
            "under_cabinet": under_cabinet(catalogue, placements),
            # плочката между плота и горните шкафове — по мебелите на стила
            "backsplash": backsplash_for_viewer(
                materials, гръб_за_огледа(гръб_на_плота(project, catalogue, placements)), style),
        }

    for style in chosen:
        placements = use_ai and ai_placements(project, catalogue, style)
        if scanned is not None and style == chosen[0]:
            # сканираният дом: мебелите са тези, които са там — най-близките от каталога,
            # на измерените места; всеки ред носи измереното и колко близък е предметът
            placements = [p for p, _ in scanned]
            редове = furniture_metadata(catalogue, placements, names)
            for ред, (_, сведения) in zip(редове, scanned):
                ред["scan"] = сведения
            styles[style] = {"items": редове, "scanned": True, **за_мебелите(placements, style)}
        elif placements:
            styles[style] = {"items": furniture_metadata(catalogue, placements, names),
                             **за_мебелите(placements, style)}
        else:
            styles[style] = стил_с_бюджет(project, catalogue, style, budget, sources, names, за_мебелите)
            placements = styles[style].pop("_placements")
        used_items.update(styles[style].pop("_item_ids", None) or {p.item_id for p in placements})
        total = styles[style]["total"]
        amount = (f"  ·  {total['total_eur']:.2f} € ({total['total_bgn']:.2f} лв.)"
                  if total.get("total_eur") else "")
        print(f"  Стил {style:<9} {len(placements):>3} предмета"
              f"{amount}   {total['unpriced_items']} без цена")
        for вариант in styles[style].get("budgets", []):
            сума = f"{вариант['amount']:>7.0f} €" if вариант["amount"] else "без ограничение"
            print(f"      бюджет {сума}: {вариант['total']['total_eur']:>8.2f} €, {len(вариант['items']):>3} предмета"
                  + ("" if вариант["fits"] else "  — не стига") + ("  ← избран" if вариант["chosen"] else ""))

    copied = copy_models(catalogue, used_items, out_dir, styles)
    print(f"  Копирани {copied[0]} модела ({copied[1] / 1048576:.1f} MB)")
    return styles


def стил_с_бюджет(project, catalogue, style: str, budget: float | None, sources, names, за_мебелите) -> dict:
    """Стилът с вариантите по бюджет. Мебелите на всички варианти са в един
    списък (`budget_items`); вариантът е списък от номера в него, с декора,
    сметката и осветеността си (`lighting` е null, ако лампите са като на
    избрания). Осветеността се смята веднъж за всеки различен набор лампи."""
    from core.budget import варианти, ключ, лампов_подпис
    from core.build3d import furniture_metadata

    избран, всички, граници = варианти(project, catalogue, style, budget, sources)
    общи, индекс = [], {}
    for вариант in [избран] + [в for в in всички if в is not избран]:
        for p in вариант.placements:
            if ключ(p) not in индекс:
                индекс[ключ(p)] = len(общи)
                общи.append(p)
    редове = furniture_metadata(catalogue, общи, names)

    основа = за_мебелите(избран.placements, style)
    подпис_на_избрания = лампов_подпис(catalogue, избран.placements)
    осветления = {подпис_на_избрания: основа["lighting"]}
    вариантите = []
    for вариант in всички:
        if вариант is избран:
            данни = {k: v for k, v in основа.items() if k != "lighting"}
            данни["lighting"] = None
        else:
            подпис = лампов_подпис(catalogue, вариант.placements)
            нов = подпис not in осветления
            данни = за_мебелите(вариант.placements,
                                f"{style}-{int(вариант.сума or 0)}" if нов else None)
            if нов:
                осветления[подпис] = данни["lighting"]
            данни["lighting"] = None if подпис == подпис_на_избрания else осветления[подпис]
        вариантите.append({"amount": вариант.сума, "fits": вариант.побира, "chosen": вариант is избран,
                           "items": [индекс[ключ(p)] for p in вариант.placements], **данни})
    return {
        "items": [редове[индекс[ключ(p)]] for p in избран.placements],
        **основа,
        "budget": {"amount": budget, "fits": избран.побира, **граници},
        "budget_items": редове,
        "budgets": вариантите,
        "_placements": избран.placements,
        "_item_ids": {p.item_id for p in общи},
    }


def lighting_report(project, catalogue, placements, out_dir: Path, style: str) -> dict:
    """Осветеността по стаи за всеки таван — и кратък ред в конзолата."""
    from core.lighting import за_огледа

    доклад = за_огледа(project, catalogue, placements, out_dir, style)
    for таван, стаи in доклад.items():
        print(f"      {таван:<6} " + "  ".join(
            f"{с['room']} {с['lux_avg']} lx {с['verdict']}" for с in стаи))
    return доклад


def under_cabinet(catalogue, placements) -> dict:
    from core.lighting import под_шкафовете

    return под_шкафовете(catalogue, placements)


def copy_models(catalogue, item_ids: set[str], out_dir: Path,
                styles: dict | None = None) -> tuple[int, int]:
    """Копира само моделите, които някой стил наистина ползва."""
    import shutil

    from core.catalogue import ROOT

    sources = set()
    for item_id in item_ids:
        item = catalogue.get(item_id)
        sources.add(item.model_path)
        if item.lod1_path.exists():
            sources.add(item.lod1_path)
    # декорът — моделите на стила, които някоя композиция ползва
    for style, data in (styles or {}).items():
        for entry in data.get("decor", []) + [d for в in data.get("budgets", []) for d in в.get("decor", [])]:
            for url in (entry["model_url"], entry.get("lod1_url")):
                if url:
                    sources.add(ROOT / url)

    total = 0
    for source in sources:
        target = out_dir / "assets" / source.relative_to(ROOT / "assets")
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True)
            total += sum(f.stat().st_size for f in source.rglob("*") if f.is_file())
        else:
            shutil.copy2(source, target)
            total += source.stat().st_size
    return len(sources), total


def serve(directory: Path, port: int) -> None:
    """Локален HTTP сървър.

    Нужен е, защото viewer-ът ползва ES модули и fetch — браузърите ги
    забраняват при отваряне през file:// (CORS за opaque origin).

    Ако портът е зает — обикновено от предишен, забравен сървър — се
    търси следващият свободен, вместо програмата да се срине.
    """
    import http.server
    import webbrowser

    class QuietHandler(http.server.SimpleHTTPRequestHandler):
        """Без ред в конзолата за всеки файл — грешките остават видими.

        Заглушаването трябва да е в подклас: подмяната на log_message върху
        functools.partial не стига до самия клас и няма никакъв ефект.
        """

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(directory), **kwargs)

        def log_message(self, *args):
            pass

    httpd, actual = open_server(port, QuietHandler)
    if httpd is None:
        print(
            f"\n  Портовете от {port} до {port + PORT_ATTEMPTS - 1} са заети.\n"
            f"  Спри стария сървър с Ctrl+C в неговия прозорец, или задай друг: --port 9000",
            file=sys.stderr,
        )
        return

    with httpd:
        if actual != port:
            print(f"\n  Порт {port} е зает — минавам на {actual}.", flush=True)
        url = f"http://127.0.0.1:{actual}/viewer.html"
        # flush: иначе при пренасочване към файл адресът се появява чак накрая
        print(f"\n  Сървър: {url}   (Ctrl+C за спиране)", flush=True)
        webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n  Спрян.")


def open_server(port: int, handler):
    """Първият свободен порт от ``port`` нататък."""
    import http.server

    for candidate in range(port, port + PORT_ATTEMPTS):
        try:
            return http.server.ThreadingHTTPServer(("127.0.0.1", candidate), handler), candidate
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
    return None, port


if __name__ == "__main__":
    sys.exit(main())
