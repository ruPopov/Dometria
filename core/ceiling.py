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

from shapely.geometry import LineString, Polygon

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
    вид: str = "cove"       # cove — борд по периметъра; floating — остров; lines — LED линии
    дебелина_mm: float = 0.0
    линии: tuple = ()       # LineString — светещите линии в тавана


def ниши(project: Project, ceiling_id: str = "cove") -> dict[str, Ниша]:
    """Бордът и лентата във всяка стая, която ги получава при този таван."""
    в = вариант(ceiling_id)
    if not в or в.get("kind", "cove" if "band_mm" in в else "") not in ("cove", "floating", "lines"):
        return {}
    вид = в.get("kind", "cove")
    out = {}
    for room in detect_rooms(project):
        if room_kind(room.name) not in в.get("rooms", []):
            continue
        if вид == "floating":
            # островът — стаята, свита с отстоянието; при Г-образна — Г-образен
            остров = room.polygon.buffer(-в["inset_mm"], join_style="mitre")
            if остров.is_empty or остров.geom_type != "Polygon" or остров.area < 2.0e6:
                continue
            out[room.room_id] = Ниша(room.room_id, остров, остров, остров.exterior.length / 1000.0,
                                     float(в["drop_mm"]), float(в.get("glow_mm", 500)), "floating",
                                     float(в.get("thickness_mm", 70)))
            continue
        if вид == "lines":
            линии = _линии(room.polygon, в)
            if not линии:
                continue
            out[room.room_id] = Ниша(room.room_id, room.polygon, room.polygon,
                                     sum(л.length for л in линии) / 1000.0,
                                     float(в["drop_mm"]), 0.0, "lines", 0.0, tuple(линии))
            continue
        поле = room.polygon.buffer(-в["band_mm"], join_style="mitre")
        # стая, по-тясна от два борда, не може да има ниша
        if поле.is_empty or поле.geom_type != "Polygon" or поле.area < 0.5e6:
            continue
        out[room.room_id] = Ниша(room.room_id, room.polygon.difference(поле), поле,
                                 поле.exterior.length / 1000.0,
                                 float(в["drop_mm"]), float(в.get("glow_mm", 400)))
    return out


def _линии(polygon: Polygon, в: dict) -> list[LineString]:
    """Светещите линии: успоредни на дългата страна на стаята, на равни
    разстояния, на `inset_mm` от стените; толкова, колкото събира късата
    страна през `spacing_mm`. Всяка линия е отрязана от контура — в
    Г-образната стая не минава през стената."""
    import math

    from shapely import affinity

    кутия = polygon.minimum_rotated_rectangle
    ъгли = list(кутия.exterior.coords)[:4]
    страни = [(ъгли[i], ъгли[(i + 1) % 4]) for i in range(4)]
    дълга = max(страни, key=lambda s: math.dist(*s))
    ъгъл = math.degrees(math.atan2(дълга[1][1] - дълга[0][1], дълга[1][0] - дълга[0][0]))
    център = polygon.centroid
    изправен = affinity.rotate(polygon, -ъгъл, origin=център)
    x0, y0, x1, y1 = изправен.bounds
    отстъп = в.get("inset_mm", 600)
    къса = (y1 - y0) - 2 * отстъп
    if къса < 0 or (x1 - x0) - 2 * отстъп < 1200:
        return []
    брой = max(1, round(къса / в.get("spacing_mm", 1300)) + 1)
    out = []
    for к in range(брой):
        y = (y0 + y1) / 2 if брой == 1 else y0 + отстъп + къса * к / (брой - 1)
        линия = LineString([(x0 + отстъп, y), (x1 - отстъп, y)]).intersection(
            изправен.buffer(-отстъп, join_style="mitre"))
        парчета = [линия] if линия.geom_type == "LineString" else list(getattr(линия, "geoms", []))
        for парче in парчета:
            if not парче.is_empty and парче.length >= 800:
                out.append(affinity.rotate(парче, ъгъл, origin=център))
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
    if в.get("kind") == "floating":
        # островът — дъното и кантът му
        борд_m2 = sum(н.борд.area + н.борд.exterior.length * н.дебелина_mm for н in по_стаи.values()) / 1e6
    ред(г["name"], борд_m2, "м²", г["price_per_m2"], г.get("url", ""))
    if "slats" in части:
        л = части["slats"]
        ламели_m2 = sum(н.борд.area for н in по_стаи.values()) / 1e6
        ред(л["name"], ламели_m2, "м²", л["price_per_m2"], л.get("url", ""), л.get("shop", ""))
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
        ред = {"id": в["id"], "name": в["name"], "note": в.get("note", ""), "kind": в.get("kind", ""),
               "rooms": sorted(по_стаи), **сметка(project, в["id"])}
        if в.get("kind") == "floating":
            # огледът сваля луните в острова с толкова — те са в него
            ред["drop_m"] = в["drop_mm"] / 1000.0
            ред["islands"] = {r: [[x / 1000.0, -y / 1000.0] for x, y in н.борд.exterior.coords]
                              for r, н in по_стаи.items()}
        out.append(ред)
    return out
