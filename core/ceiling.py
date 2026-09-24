"""Таванът: гладък или окачен, с LED лента в нишата.

Окаченият таван с ниша е най-честият модерен таван в новите жилища:
борд от гипсокартон по периметъра на стаята, спуснат с няколко
сантиметра, а по вътрешния му ръб — ниша, от която скрита LED лента
свети нагоре. Лентата не се вижда; вижда се ореолът по тавана. Луните
стоят в средното, неспуснато поле.

Тук е всичко, което зависи само от формата на стаята: къде е бордът,
колко метра е лентата, колко струва — и източникът на светлина за
сметката на осветеността. Геометрията за огледа е в `core.build3d`,
от същите многоъгълници, за да не се разминат.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import Polygon

from core.furnish import room_kind
from core.geometry import detect_rooms
from core.schema import Project


def варианти() -> list[dict]:
    from core.lighting import данни

    return данни().get("ceilings", [])


def вариант(ceiling_id: str) -> dict | None:
    return next((в for в in варианти() if в["id"] == ceiling_id), None)


@dataclass
class Ниша:
    стая: str               # room_id
    борд: Polygon           # спуснатата ивица по периметъра, в план
    поле: Polygon           # средното поле на тавана, вътре в борда
    лента_m: float          # дължината на лентата по вътрешния ръб
    спускане_mm: float
    ореол_mm: float


def ниши(project: Project, ceiling_id: str = "cove") -> dict[str, Ниша]:
    """Бордът и лентата във всяка стая, която ги получава при този таван."""
    в = вариант(ceiling_id)
    if not в or "band_mm" not in в:
        return {}
    out = {}
    for room in detect_rooms(project):
        if room_kind(room.name) not in в.get("rooms", []):
            continue
        поле = room.polygon.buffer(-в["band_mm"], join_style="mitre")
        # стая, по-тясна от два борда, не може да има ниша
        if поле.is_empty or поле.geom_type != "Polygon" or поле.area < 0.5e6:
            continue
        out[room.room_id] = Ниша(room.room_id, room.polygon.difference(поле), поле,
                                 поле.exterior.length / 1000.0,
                                 float(в["drop_mm"]), float(в.get("glow_mm", 400)))
    return out


def сметка(project: Project, ceiling_id: str) -> dict:
    """Какво струва таванът за този апартамент: редове и общо."""
    from core.lighting import данни

    в = вариант(ceiling_id)
    if not в or "parts" not in в:
        return {"lines": [], "total_eur": 0.0}
    части = в["parts"]
    лента = данни()["cove_strip"]
    по_стаи = ниши(project, ceiling_id)
    борд_m2 = sum(н.борд.area for н in по_стаи.values()) / 1e6
    лента_m = sum(н.лента_m for н in по_стаи.values())

    редове = []

    def ред(име, брой, единица, цена, url="", shop=""):
        редове.append({"name": име, "qty": round(брой, 2), "unit": единица,
                       "price": цена, "total": round(брой * цена, 2),
                       "url": url, "shop": shop})

    г = части["gypsum"]
    ред(г["name"], борд_m2, "м²", г["price_per_m2"], г.get("url", ""))
    ред(лента["name"], math.ceil(лента_m / лента["roll_m"]), "бр.",
        лента["price_per_roll"], лента["url"], лента["shop"])
    п = части["profile"]
    ред(п["name"], math.ceil(лента_m / п["length_m"]), "бр.", п["price"], п["url"], п["shop"])
    з = части["driver"]
    # всяка стая е на свой ключ, значи и на свое захранване
    захранвания = sum(math.ceil(н.лента_m * лента["watts_per_m"] / (з["watts"] * 0.8))
                      for н in по_стаи.values())
    ред(з["name"], захранвания, "бр.", з["price"], з["url"], з["shop"])
    return {"lines": редове, "total_eur": round(sum(р["total"] for р in редове), 2),
            "strip_m": round(лента_m, 2), "band_m2": round(борд_m2, 2)}


def за_огледа(project: Project) -> list[dict]:
    """Вариантите на тавана с цените им — за избора в огледа."""
    out = []
    for в in варианти():
        по_стаи = ниши(project, в["id"])
        out.append({"id": в["id"], "name": в["name"], "note": в.get("note", ""),
                    "rooms": sorted(по_стаи), **сметка(project, в["id"])})
    return out
