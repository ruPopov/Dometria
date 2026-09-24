"""Сглобява обзаведения апартамент в една мрежа и го рендира.

Огледът сглобява сцената в браузъра: черупката е един файл, всеки
предмет — друг, а разположението е в `model.json`. Оттук няма как
човек — нито аз — да види стаята, без да отвори браузър, а решенията за
дизайн се вземат точно по такъв поглед.

Затова тук се прави същото сглобяване, но наум: черупката плюс всеки
предмет, преместен и завъртян по разположението му, в една мрежа, която
може да се рендира от всеки ъгъл.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import trimesh

from tools.render_views import (материален_цвят, render,
                                с_цветовете_на_материалите)


def предмет(изход: Path, запис: dict):
    """Един предмет, преместен и завъртян на мястото си."""
    файл = изход / запис["model_url"]
    if not файл.exists():
        return None
    мрежа = с_цветовете_на_материалите(trimesh.load(файл))
    мрежа.apply_scale(запис.get("scale") or (1.0, 1.0, 1.0))
    ъгъл = math.radians(запис.get("yaw_deg") or 0.0)
    мрежа.apply_transform(trimesh.transformations.rotation_matrix(ъгъл, (0, 1, 0)))
    мрежа.apply_translation(запис["position"])
    return мрежа


def боядисай(тяло, име: str, покритие):
    """Оцветява облицовката и летвите според избраното покритие.

    Огледът прави същото в браузъра. Тук се повтаря, за да може стаята
    да се види както изглежда наистина — иначе акцентната стена излиза в
    цвета на обикновените стени и цялата работа не личи.
    """
    вид = (покритие or {}).get("kind", "paint")
    цвят = (покритие or {}).get("colour") or "#8a8378"
    if име not in ("Облицовка", "Ламели"):
        # Копието губи материала си и всичко излиза в сиво по
        # подразбиране; цветът се пренася като цвят по стени.
        собствен = материален_цвят(тяло)
        if собствен is not None:
            тяло.visual = trimesh.visual.ColorVisuals(
                тяло, face_colors=np.tile(собствен, (len(тяло.faces), 1)))
        return тяло
    if име in ("Облицовка", "Ламели"):
        if вид == "paint" or (име == "Ламели" and вид != "slats"):
            return None
        тон = цвят if име == "Ламели" or вид != "slats" else _потъмни(цвят, 0.55)
        стойност = np.array([int(тон[1:3], 16), int(тон[3:5], 16),
                             int(тон[5:7], 16), 255], dtype=np.uint8)
        тяло.visual = trimesh.visual.ColorVisuals(
            тяло, face_colors=np.tile(стойност, (len(тяло.faces), 1)))
    return тяло


def _потъмни(hex_цвят: str, дял: float) -> str:
    число = int(hex_цвят[1:], 16)
    канали = [(число >> 16) & 255, (число >> 8) & 255, число & 255]
    return "#" + "".join(f"{max(0, int(к * дял)):02x}" for к in канали)


def сглоби(изход: Path, стил: str, стая: str = "", облицовка: str = "slats-oak"):
    """Целият апартамент, или само една стая без стените ѝ.

    Отгоре стените закриват всичко и стаята изглежда празна, каквато не
    е. Затова с ``стая`` черупката се изпуска и се гледат само предметите
    — това е погледът, по който се съди за обзавеждането.
    """
    данни = json.loads((изход / "model.json").read_text(encoding="utf-8"))
    записи = данни["styles"][стил]
    записи = записи if isinstance(записи, list) else записи.get("items", [])
    if стая:
        записи = [з for з in записи if стая.lower() in з.get("room", "").lower()]

    мебели = []
    for запис in записи:
        тяло = предмет(изход, запис)
        if тяло is not None:
            мебели.append(тяло)

    части = []
    черупка = изход / "apartment-shell.glb"
    if черупка.exists():
        сцена = trimesh.load(черупка)
        покритие = next((п for п in данни.get("walls", [])
                         if п["id"] == облицовка), None)
        # Изгледът на една стая е за подредбата на мебелите: черупката е
        # обща за апартамента и панелите на другите стаи заставаха пред
        # камерата. За акцентната стена се гледа целият апартамент.
        for възел in ([] if стая else сцена.graph.nodes_geometry):
            преобразуване, име = сцена.graph[възел]
            оригинал = сцена.geometry[име]
            тяло = оригинал.copy()
            тяло.visual = оригинал.visual
            # Графът носи мащаба до метри: без него черупката идва в
            # милиметри и мебелите стават невидими до нея.
            тяло.apply_transform(преобразуване)
            тяло = боядисай(тяло, име, покритие)
            if тяло is not None:
                части.append(тяло)
    части.extend(мебели)
    return trimesh.util.concatenate(части), len(записи)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", type=Path, default=Path("out/demo"))
    parser.add_argument("--style", default="modern")
    parser.add_argument("--room", default="", help="само тази стая, без стените")
    parser.add_argument("--cladding", default="slats-oak",
                        help="кое покритие на акцентната стена да се покаже")
    parser.add_argument("--azimuth", type=float, action="append", default=None)
    parser.add_argument("--elevation", type=float, default=22.0)
    parser.add_argument("--size", type=int, default=760)
    parser.add_argument("--save", type=Path, default=Path("out/sverka/staya.png"))
    args = parser.parse_args(argv)

    from PIL import Image

    сцена, брой = сглоби(args.out, args.style, args.room, args.cladding)
    ъгли = args.azimuth or [155.0]
    кадри = [render(сцена, ъгъл, size=args.size, elevation_deg=args.elevation)
             for ъгъл in ъгли]
    лист = Image.new("RGB", (args.size * len(кадри), args.size), (250, 250, 250))
    for номер, кадър in enumerate(кадри):
        лист.paste(кадър, (args.size * номер, 0))
    args.save.parent.mkdir(parents=True, exist_ok=True)
    лист.save(args.save)
    print(f"{брой} предмета · {args.save}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
