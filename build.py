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
                        help="автоматично обзавеждане по каталога")
    parser.add_argument("--serve", action="store_true",
                        help="пуска локален сървър и отваря viewer-а в браузъра")
    parser.add_argument("--port", type=int, default=8765, help="порт за --serve")
    args = parser.parse_args(argv)

    project = Project.model_validate(json.loads(args.plan.read_text(encoding="utf-8")))
    print(f"Проект: {project.name}")
    print(f"  {len(project.walls)} стени, {len(project.openings)} отвора, {len(project.rooms)} помещения\n")

    rows = validate(project)
    print_table(rows)

    errors = [abs(r["грешка %"]) for r in rows if r["грешка %"] is not None]
    if errors:
        print(f"\nСредна грешка спрямо чертежа: {sum(errors) / len(errors):.2f} %")

    catalogue = placements = None
    if args.furnish:
        from core.catalogue import load as load_catalogue
        from core.furnish import furnish

        catalogue = load_catalogue()
        placements = furnish(project, catalogue)
        print(f"\nОбзавеждане: {len(placements)} предмета")
        totals = {}
        for placement in placements:
            product = catalogue.get(placement.item_id).product
            if product and product.price is not None:
                totals[product.currency] = totals.get(product.currency, 0) + product.price
        if totals:
            amounts = ", ".join(f"{v:.2f} {'лв.' if k == 'BGN' else '€'}" for k, v in totals.items())
            print(f"  с проверена цена: {amounts}")
        print(f"  без цена: {sum(1 for p in placements if not (catalogue.get(p.item_id).product and catalogue.get(p.item_id).product.price))} предмета")

    paths = export(project, args.out, catalogue, placements)
    shutil.copytree(VIEWER_DIR, args.out, dirs_exist_ok=True)

    print(f"\n  3D модел : {paths['glb']}  ({paths['glb'].stat().st_size / 1024:.0f} KB)")
    print(f"  метаданни: {paths['meta']}")
    print(f"  viewer   : {args.out / 'viewer.html'}")

    if args.serve:
        serve(args.out, args.port)
    else:
        print("\n  За преглед: python build.py ... --serve")
    return 0


PORT_ATTEMPTS = 20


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
