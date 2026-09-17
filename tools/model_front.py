"""Пита Gemini коя е предната страна на модел, направен от снимка.

TripoSR възстановява предмета така, както го вижда обективът. Снимките в
магазините са под ъгъл, затова лицето на готовия модел сочи накъде да е —
измерено, креслото гледа на −45°. Геометрията познава гърба само когато
предметът има изразена облегалка; при маси и шкафове мярката е шум.

Затова тук решава ИИ: моделът се снима от осем страни и Gemini казва на
кой изглед се вижда лицето. Ъгълът се пази в каталога като
`model_yaw_deg` — мрежата остава непокътната, за да си пази габарита.
"""
from __future__ import annotations

import argparse
import io
import math
import sys
from pathlib import Path

from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import catalogue as catalogue_module          # noqa: E402
from core.catalogue import load, patch_item             # noqa: E402
from tools.photo_to_3d import back_angle                # noqa: E402
from tools.render_views import render                   # noqa: E402

ANGLES = (0, 45, 90, 135, 180, 225, 270, 315)

PROMPT = """Виждаш осем изгледа на един и същ мебел, завъртян около
отвесната си ос. Изглед 1 е на 0°, всеки следващ е с 45° повече.

Кажи на кой изглед предметът се вижда **отпред** — страната, към която
сяда или гледа човек:
- стол и кресло: отпред седалката е отворена към теб, облегалката е зад нея
- диван: виждаш възглавниците и седалката
- шкаф, скрин, хладилник: виждаш вратите, дръжките или чекмеджетата
- бюро, маса с чекмедже: страната, от която се сяда
- легло: страната, от която се качваш, без табла

Ако предметът е симетричен и няма предна страна (кръгла маса, табуретка,
пуф, ваза), върни front_view = 0.

Отговори само с исканите полета. В `reason` напиши едно кратко изречение
на български по какво позна."""


class FrontView(BaseModel):
    front_view: int = Field(description="номер на изгледа отпред, 1..8; 0 ако няма предна страна")
    confidence: str = Field(description="високо, средно или ниско")
    reason: str = Field(description="едно изречение на български")


def views_of(mesh, size: int = 320) -> list[bytes]:
    images = []
    for angle in ANGLES:
        buffer = io.BytesIO()
        render(mesh, angle, size=size).save(buffer, format="PNG")
        images.append(buffer.getvalue())
    return images


def yaw_from_view(view: int) -> float:
    """Ъгълът, с който моделът да се завърти, за да гледа към −Z.

    Камерата на изглед с азимут *a* стои от страната, към която гледа
    лицето, тоест лицето сочи на ъгъл (в равнината XZ) `a - 90`. Търсената
    поправка е разликата до −90°, тоест до посоката −Z.
    """
    azimuth = ANGLES[view - 1]
    facing = 90.0 - azimuth          # ъгъл на лицето, atan2(z, x)
    return round((facing + 90.0 + 180) % 360 - 180, 1)


def ask_gemini(provider, mesh) -> FrontView:
    parts: list[bytes | str] = [PROMPT]
    for index, image in enumerate(views_of(mesh), start=1):
        parts.append(f"изглед {index}:")
        parts.append(image)
    answer = provider.ask(parts, FrontView, temperature=0.0)
    return FrontView.model_validate_json(answer)


def main(argv: list[str] | None = None) -> int:
    import trimesh

    from providers.base import get_provider

    parser = argparse.ArgumentParser(description="Разпознава предната страна с Gemini")
    parser.add_argument("--only", nargs="*", default=None, help="кои предмети (id)")
    parser.add_argument("--model", default=None, help="модел на Gemini")
    parser.add_argument("--write", action="store_true", help="записва в каталога")
    parser.add_argument("--views", type=Path, default=None,
                        help="папка, в която да се запишат изгледите за преглед")
    args = parser.parse_args(argv)

    provider = get_provider("google", model=args.model)
    catalogue = load()
    items = [item for item in catalogue.items
             if item.source == "generated" and (not args.only or item.id in args.only)]
    if not items:
        print("Няма генерирани модели за проверка.")
        return 1

    print(f"Gemini модел: {provider.model}\n")
    for item in items:
        mesh = trimesh.load(item.model_path, force="mesh")
        measured, strength = back_angle(mesh)
        answer = ask_gemini(provider, mesh)

        if answer.front_view == 0:
            verdict, yaw = "няма предна страна", 0.0
        else:
            yaw = yaw_from_view(answer.front_view)
            verdict = f"изглед {answer.front_view} → завъртане {yaw:+.0f}°"

        print(f"  {item.id:18s} {verdict}   доверие: {answer.confidence}")
        print(f"      {answer.reason}")
        if strength >= 0.12:
            geometric = round((measured - 90 + 180) % 360 - 180, 1)
            agrees = abs(((yaw - geometric) + 180) % 360 - 180) <= 46
            print(f"      геометрията казва {geometric:+.0f}° "
                  f"({'съвпада' if agrees else 'РАЗМИНАВА СЕ'})")

        if args.views:
            args.views.mkdir(parents=True, exist_ok=True)
            from tools.render_views import contact_sheet
            contact_sheet(mesh).save(args.views / f"{item.id}.png")

        if args.write:
            patch_item(item.id, {"front_yaw_deg": int(round(yaw)),
                                 "photo_note": answer.reason,
                                 "photo_ok": True})

    if args.write:
        print("\nЗаписано в каталога. Пусни строежа наново.")
    else:
        print("\nНищо не е записано — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
