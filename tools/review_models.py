"""Преглед на моделите, направени от снимки: годен ли е и накъде гледа.

TripoSR не се справя с всяка снимка. От шест модела два излязоха отлични
(креслото и столът), барбаронът е приемлив, а три са негодни: масата
„Сима" излиза като каменна стена, „Венеция" е с наклонен плот и крака
на кръст, а „Равен 80/80/42" е гъба вместо квадратна маса.

Затова всеки модел се преглежда и решението се **записва в каталога** —
`photo_ok` и `photo_note`. Негодният отстъпва на библиотечния модел,
който се пази в `library_model`. Преглеждащият може да е Gemini
(`tools.model_front`) или човек, който е видял изгледите от
`tools.render_views`.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.catalogue import load, patch_item      # noqa: E402


def accept(item_id: str, yaw: float, note: str) -> None:
    patch_item(item_id, {"photo_ok": True, "photo_note": note,
                         "front_yaw_deg": int(round(yaw))})


def reject(item_id: str, note: str) -> None:
    """Връща библиотечния модел, но пази пътя до този от снимка.

    Връща и начина на напасване: моделът от снимка се разтяга до
    размерите на продукта, а фотореалистичният библиотечен модел не бива
    да се деформира — той пази своя мащаб.
    """
    catalogue = load()
    item = catalogue.get(item_id)
    if item.source != "generated":
        raise SystemExit(f"{item_id} и сега не ползва модел от снимка")
    if not item.library_model:
        raise SystemExit(
            f"{item_id} няма запомнен библиотечен модел — подай го с --library"
        )
    patch_item(item_id, {"model": item.library_model, "photo_ok": False,
                         "photo_note": note, "front_yaw_deg": 0,
                         "fit": "uniform"})


def show(catalogue) -> None:
    print(f"{'предмет':20s} {'модел':36s} преглед")
    for item in catalogue.items:
        if item.source != "generated" and not item.library_model:
            continue
        mark = {True: "годен", False: "отхвърлен", None: "непрегледан"}[item.photo_ok]
        print(f"{item.id:20s} {item.model:36s} {mark}"
              f"{'  лице ' + str(item.front_yaw_deg) + '°' if item.front_yaw_deg else ''}")
        if item.photo_note:
            print(f"{'':20s} {item.photo_note}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Преглед на моделите от снимки")
    parser.add_argument("--accept", nargs="*", default=[],
                        metavar="ID=ЪГЪЛ", help="приема модел и задава завъртането")
    parser.add_argument("--reject", nargs="*", default=[],
                        metavar="ID=ПРИЧИНА", help="отхвърля модел")
    parser.add_argument("--library", nargs="*", default=[],
                        metavar="ID=МОДЕЛ", help="запомня библиотечния модел")
    parser.add_argument("--note", default="", help="обща бележка за приетите")
    args = parser.parse_args(argv)

    for pair in args.library:
        item_id, _, model = pair.partition("=")
        patch_item(item_id, {"library_model": model})
        print(f"  {item_id}: библиотечен модел {model}")

    for pair in args.accept:
        item_id, _, yaw = pair.partition("=")
        accept(item_id, float(yaw or 0), args.note or "прегледан по изгледите")
        print(f"  {item_id}: годен, завъртане {float(yaw or 0):+.0f}°")

    for pair in args.reject:
        item_id, _, note = pair.partition("=")
        reject(item_id, note or "негодно възстановяване")
        print(f"  {item_id}: отхвърлен — {note}")

    if not (args.accept or args.reject or args.library):
        show(load())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
