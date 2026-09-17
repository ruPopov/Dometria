"""Тестове за каталога, обзавеждането и вкарването на мебелите в модела."""

import json
import struct
from pathlib import Path

import pytest

from core.build3d import (FURNITURE_PREFIX, RESERVED_IN_THREE, export,
                          furniture_metadata, price_summary)
from core.catalogue import load as load_catalogue
from core.furnish import _footprint, furnish, room_kind
from core.geometry import detect_rooms
from core.schema import Project

PLAN = Path(__file__).parent.parent / "samples" / "demo" / "plan.json"
FLAT = {"rug"}


@pytest.fixture(scope="module")
def project() -> Project:
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def catalogue():
    return load_catalogue()


STYLE = "modern"


@pytest.fixture(scope="module")
def placements(project, catalogue):
    return furnish(project, catalogue, STYLE)


@pytest.fixture(scope="module")
def entries(catalogue, placements, project):
    names = {room.room_id: room.name for room in detect_rooms(project)}
    return furniture_metadata(catalogue, placements, names)


# --- каталог -------------------------------------------------------------

def test_всеки_ред_има_свой_3D_модел(catalogue):
    assert catalogue.missing_models() == []


def test_всеки_стил_обзавежда_всички_помещения(project, catalogue):
    """Ако стил няма ред за някоя категория, стаята остава празна."""
    rooms = {room.room_id for room in detect_rooms(project)}
    for style in catalogue.styles:
        placed = furnish(project, catalogue, style)
        assert {p.room_id for p in placed} == rooms, f"стил {style} пропуска помещение"
        assert len(placed) >= 20, f"стил {style} сложи само {len(placed)} предмета"


def test_стиловете_дават_различна_мебел(project, catalogue):
    """Иначе превключвателят не носи нищо."""
    seen = {}
    for style in catalogue.styles:
        seen[style] = {p.item_id for p in furnish(project, catalogue, style)}
    names = list(seen)
    for index, first in enumerate(names):
        for second in names[index + 1:]:
            assert seen[first] != seen[second], f"{first} и {second} са еднакви"


def test_фотореалистичните_без_продукт_не_се_деформират(catalogue):
    """Разтягането по една ос личи веднага върху фотореалистичен модел.

    Изключение има само когато редът сочи към истински продукт: тогава
    габаритът трябва да е неговият, дори с цената на изкривяване — но то
    се обявява чрез ``approximate``.
    """
    for item in catalogue.items:
        if item.source != "polyhaven":
            continue
        if item.product is not None:
            assert item.approximate or item.fit == "uniform"
            continue
        assert item.fit == "uniform", f"{item.id} ще се деформира без причина"
        sx, sy, sz = item.scale
        assert sx == pytest.approx(sy) == pytest.approx(sz)


def test_продуктът_и_моделът_са_с_едни_размери(catalogue):
    """Ред с истински продукт трябва да показва неговите размери, не на модела.

    Иначе каталогът казва "Диван FALSLEV, 250 лв." и под него размерите на
    съвсем друг диван.
    """
    for item in catalogue.items:
        if item.product is None or item.product.match != "exact":
            continue
        assert item.size_mm is not None, f"{item.id} има продукт, но няма неговите размери"
        assert item.footprint_mm == pytest.approx(item.size_mm, rel=1e-6)


def test_разтегнатите_модели_се_обявяват(catalogue):
    """Габаритът е верен, но видът вече не е — това трябва да се каже."""
    for item in catalogue.items:
        scale = item.scale
        expected = max(scale) / min(scale) > 1.15
        assert item.approximate is expected
    assert any(item.approximate for item in catalogue.items)


def test_схематичните_приемат_точния_габарит(catalogue):
    for item in catalogue.items:
        if item.source == "kenney" and item.size_mm:
            assert item.footprint_mm == pytest.approx(item.size_mm, rel=1e-6)


def test_цените_не_са_измислени(catalogue):
    """Ред без проверена цена трябва да го казва, а не да показва число."""
    for item in catalogue.items:
        if item.product is None:
            assert item.note, f"{item.id} няма нито продукт, нито обяснение"
        elif item.product.price is None:
            assert item.product.price_label == "провери в магазина"
        else:
            assert item.product.checked_on is not None, f"{item.id} има цена без дата"


def test_връзките_са_истински_адреси(catalogue):
    for item in catalogue.items:
        if item.product:
            assert item.product.url.startswith("https://")


# --- разпознаване на помещения -------------------------------------------

@pytest.mark.parametrize("name,expected", [
    ("Дневна", "living"), ("хол", "living"),
    ("Спалня", "bedroom"), ("Детска стая", "bedroom"),
    ("Кухня", "kitchen"), ("Антре", "hall"),
    ("Санузел", "bath"), ("Баня с тоалетна", "bath"),
    ("Килер", "other"),
])
def test_типът_помещение_се_познава_по_името(name, expected):
    assert room_kind(name) == expected


# --- разполагане ---------------------------------------------------------

def test_всички_помещения_получават_мебели(project, placements):
    rooms = {room.room_id for room in detect_rooms(project)}
    assert {p.room_id for p in placements} == rooms


def test_нищо_не_излиза_извън_помещението(project, catalogue, placements):
    rooms = {room.room_id: room for room in detect_rooms(project)}
    for placement in placements:
        item = catalogue.get(placement.item_id)
        footprint = _footprint(item, placement.centre_mm, placement.rotation_deg)
        room = rooms[placement.room_id]
        assert room.polygon.buffer(2).contains(footprint), \
            f"{item.name} стърчи извън {room.name}"


def test_мебелите_не_се_застъпват(catalogue, placements):
    standing = [
        (catalogue.get(p.item_id), p) for p in placements
        if p.elevation_mm == 0 and catalogue.get(p.item_id).category not in FLAT
    ]
    for index, (item_a, a) in enumerate(standing):
        for item_b, b in standing[index + 1:]:
            if a.room_id != b.room_id:
                continue
            overlap = (_footprint(item_a, a.centre_mm, a.rotation_deg)
                       .intersection(_footprint(item_b, b.centre_mm, b.rotation_deg)).area)
            assert overlap < 100, f"{item_a.name} се застъпва с {item_b.name}"


def test_пред_вратите_остава_място(project, catalogue, placements):
    """Иначе апартаментът изглежда добре, но не се минава през него."""
    import math
    for opening in project.openings:
        if opening.kind == "window":
            continue
        wall = project.wall_by_id(opening.wall_id)
        (x1, y1), (x2, y2) = wall.start, wall.end
        length = wall.length_mm
        centre = (x1 + (x2 - x1) / length * opening.offset_mm,
                  y1 + (y2 - y1) / length * opening.offset_mm)
        for placement in placements:
            if placement.elevation_mm > 0:
                continue
            item = catalogue.get(placement.item_id)
            if item.category in FLAT:
                continue
            distance = math.dist(centre, placement.centre_mm)
            assert distance > 700, f"{item.name} е на {distance:.0f} mm от отвор {opening.id}"


def test_телевизорът_стои_върху_шкаф(project, catalogue):
    """Опрян на стената телевизор изглежда сякаш виси на нея."""
    for style in catalogue.styles:
        placed = furnish(project, catalogue, style)
        by_category = {}
        for placement in placed:
            by_category.setdefault(catalogue.get(placement.item_id).category, placement)

        tv, stand = by_category.get("tv"), by_category.get("tv_stand")
        assert tv is not None and stand is not None, f"стил {style} няма телевизор с шкаф"
        assert tv.centre_mm == pytest.approx(stand.centre_mm), "телевизорът не е над шкафа"
        assert tv.elevation_mm == pytest.approx(
            catalogue.get(stand.item_id).height_mm
        ), "телевизорът не стъпва върху плота"


def test_таванните_тела_висят_на_тавана(project, catalogue, placements):
    lamps = [p for p in placements if catalogue.get(p.item_id).category == "ceiling_lamp"]
    assert lamps
    for lamp in lamps:
        item = catalogue.get(lamp.item_id)
        assert lamp.elevation_mm + item.height_mm == pytest.approx(project.ceiling_mm)


# --- 3D ------------------------------------------------------------------

def test_описанието_за_viewer_а_е_пълно(entries, catalogue):
    for entry in entries:
        item = catalogue.get(entry["item_id"])
        assert entry["model_url"].startswith("assets/")
        assert (Path(__file__).parent.parent / entry["model_url"]).exists()
        assert len(entry["scale"]) == 3 and all(v > 0 for v in entry["scale"])
        assert entry["size_mm"] == [round(v) for v in item.target_mm]
        assert -180 <= entry["yaw_deg"] <= 180


def test_координатите_са_в_метри_и_Y_нагоре(entries, placements):
    """Планът е в милиметри с Y нагоре в равнината; сцената е в метри с
    Y нагоре във височина, затова Z на сцената е минус Y на плана."""
    for entry, placement in zip(entries, placements):
        assert entry["position"][0] == pytest.approx(placement.centre_mm[0] / 1000)
        assert entry["position"][1] == pytest.approx(placement.elevation_mm / 1000)
        assert entry["position"][2] == pytest.approx(-placement.centre_mm[1] / 1000)


def test_имената_на_възлите_оцеляват_в_three_js(entries):
    """Регресия: three.js прекарва имената през sanitizeNodeName, който маха
    ':', '.', '/', '[', ']' и заменя интервалите. С двоеточие в името
    viewer-ът не разпознаваше нито една мебел и щракането мълчеше."""
    names = [entry["node"] for entry in entries]
    assert len(set(names)) == len(names), "имената трябва да са уникални"
    for name in names:
        assert not (set(name) & set(RESERVED_IN_THREE)), f"{name!r} ще бъде орязано"
        assert " " not in name
        assert name.startswith(FURNITURE_PREFIX)


def test_обвивката_не_съдържа_мебели(project, tmp_path, catalogue, placements):
    """Мебелите се зареждат от viewer-а, за да могат да се сменят и местят."""
    import struct

    names = {room.room_id: room.name for room in detect_rooms(project)}
    styles = {"modern": {"items": furniture_metadata(catalogue, placements, names),
                         "total": price_summary(catalogue, placements)}}
    export(project, tmp_path, styles)

    data = (tmp_path / "apartment-shell.glb").read_bytes()
    length = struct.unpack("<I", data[12:16])[0]
    gltf = json.loads(data[20:20 + length])
    node_names = {n.get("name") for n in gltf["nodes"]}
    assert node_names == {"Стени", "Под", "Остъкляване"}
    assert len(data) < 200_000, "обвивката трябва да остане лека"

    meta = json.loads((tmp_path / "model.json").read_text(encoding="utf-8"))
    assert meta["default_style"] == "modern"
    assert len(meta["styles"]["modern"]["items"]) == len(placements)


def test_сборът_на_цените_е_по_валути(catalogue, placements):
    totals = price_summary(catalogue, placements)
    priced = sum(1 for p in placements
                 if (item := catalogue.get(p.item_id)).product and item.product.price is not None)
    assert totals["unpriced_items"] + priced == len(placements)
    assert totals["total_items"] == len(placements)


def test_сборът_е_в_една_валута(catalogue, placements):
    """Сбор от вида „2643 € + 663 лв." не е използваемо число за сметка."""
    from core.build3d import BGN_PER_EUR, price_summary

    totals = price_summary(catalogue, placements)
    by_currency = totals["by_currency"]
    expected = sum(value / (BGN_PER_EUR if currency == "BGN" else 1.0)
                   for currency, value in by_currency.items())

    assert totals["total_eur"] == pytest.approx(expected, abs=0.01)
    assert totals["total_bgn"] == pytest.approx(totals["total_eur"] * BGN_PER_EUR, abs=0.01)


def test_курсът_е_фиксираният():
    """Не е приблизителен и не се мени — затова превръщането е точно."""
    from core.build3d import BGN_PER_EUR, to_eur

    assert BGN_PER_EUR == 1.95583
    assert to_eur(1.95583, "BGN") == pytest.approx(1.0)
    assert to_eur(10.0, "EUR") == 10.0


def test_моделът_и_продуктът_са_на_едно_и_също_нещо(project, catalogue):
    """Регресия: на екрана стоеше една мебел, а щракването показваше друга.

    Когато за дадена категория има ред с 3D модел, направен от снимката на
    неговия продукт, той трябва да се предпочете — иначе се вижда мебел от
    библиотека, а картата описва съвсем различен продукт.
    """
    from core.furnish import pick

    for style in catalogue.styles:
        for category in {i.category for i in catalogue.items}:
            options = catalogue.by_category(category, style)
            from_photo = [i for i in options if i.source == "generated"]
            if not from_photo:
                continue
            chosen = pick(catalogue, category, style)
            assert chosen.source == "generated", \
                f"{style}/{category}: избран е {chosen.id} вместо модел от снимка"


def test_поправката_за_завъртане_е_според_източника(catalogue):
    """three.js смята за „напред" посоката -Z.

    Kenney и Poly Haven изнасят от Blender с лице към +Z — трябват им
    180°. Моделите от снимки излизат с лице към -Z и поправка не им
    трябва. Проверява се и по самите мешове: облегалката, тоест плътната
    и висока част, стои към +Z.
    """
    import numpy as np
    import trimesh

    from core.build3d import FACING_DEG

    assert FACING_DEG == {"kenney": 180.0, "polyhaven": 180.0, "generated": 0.0}

    seats = [i for i in catalogue.items
             if i.source == "generated" and i.category in ("armchair", "chair", "sofa")]
    assert seats, "няма генериран модел със седалка, за да се провери"

    for item in seats:
        mesh = trimesh.load(item.model_path, force="mesh", process=False)
        points = mesh.vertices
        low, high = points.min(axis=0), points.max(axis=0)
        upper = points[points[:, 1] > low[1] + 0.55 * (high[1] - low[1])]
        back = upper[:, 2].mean() - (low[2] + high[2]) / 2
        assert back > 0, f"{item.id}: облегалката не е към +Z, поправката ще е грешна"


SEATS = {"sofa", "armchair", "chair", "dining_chair", "bed", "desk", "tv"}
BACK_SIGNAL = 0.12


def back_in_model(mesh):
    """Накъде сочи гърбът в самия файл: ъгъл в равнината XZ и сила.

    Мери се по центровете на стените в горната половина, претеглени по
    площ — облегалката е плътна и висока, седалката отпред е отворена.
    """
    import math

    import numpy as np

    low, high = mesh.bounds
    centres, areas = mesh.triangles_center, mesh.area_faces
    top = centres[:, 1] > low[1] + 0.55 * (high[1] - low[1])
    if top.sum() < 20 or areas[top].sum() <= 0:
        return 0.0, 0.0
    weight = areas[top] / areas[top].sum()
    middle = (low + high) / 2
    size = np.maximum(high - low, 1e-9)
    dx = ((centres[top, 0] * weight).sum() - middle[0]) / size[0]
    dz = ((centres[top, 2] * weight).sum() - middle[2]) / size[2]
    return math.degrees(math.atan2(dz, dx)), math.hypot(dx, dz)


def test_седалките_гледат_навътре_в_помещението(project, catalogue, entries):
    """Мери мрежата, а не метаданните: къде е гърбът във файла, завърта го
    с ъгъла от плана и проверява, че лицето сочи към средата на стаята.

    Нарочно не ползва `facing_deg`, защото `yaw_deg` вече я съдържа —
    сумата им е неизменна спрямо поправката за източника и точно това ме
    подведе да сложа 180° срещу собственото си измерване.
    """
    import math

    import trimesh

    centres = {room.name: room.polygon.centroid for room in detect_rooms(project)}
    checked, looking_away = [], []
    for entry in entries:
        if entry["category"] not in SEATS:
            continue
        centre = centres.get(entry["room"])
        if centre is None:
            continue
        mesh = trimesh.load(catalogue.get(entry["item_id"]).model_path, force="mesh")
        back, strength = back_in_model(mesh)
        if strength < BACK_SIGNAL:      # предмет без изразен гръб
            continue

        angle = math.radians(entry["yaw_deg"])
        bx, bz = math.cos(math.radians(back)), math.sin(math.radians(back))
        # завъртане около Y, както го прилага viewer-ът
        wx = bx * math.cos(angle) + bz * math.sin(angle)
        wz = -bx * math.sin(angle) + bz * math.cos(angle)
        # във glTF рамката оста сочи обратно: z = -y
        tx = centre.x / 1000 - entry["position"][0]
        tz = -centre.y / 1000 - entry["position"][2]
        span = math.hypot(tx, tz)
        if span < 0.5:       # мебел в средата — посоката към центъра е шум
            continue
        dot = (-wx * tx - wz * tz) / span
        checked.append(entry["item_id"])
        if dot < -0.35:
            looking_away.append((entry["item_id"], entry["category"], round(dot, 2)))

    assert checked, "нито един модел с изразен гръб не беше проверен"
    assert not looking_away, f"с гърба към стаята: {looking_away}"


def test_негодните_модели_от_снимки_не_влизат(catalogue):
    """Отхвърленото възстановяване отстъпва на библиотечния модел.

    От шест модела, направени от снимки, три излязоха негодни: една маса
    стана каменна стена, друга е с наклонен плот, трета — кръгла гъба
    вместо квадратна маса 80/80/42. Решението се пази в каталога, за да
    се вижда защо, и да не се върне мълчаливо назад.
    """
    for item in catalogue.items:
        if item.photo_ok is False:
            assert item.source != "generated", f"{item.id} е отхвърлен, но още се ползва"
            assert item.photo_note, f"{item.id} е отхвърлен без причина"
        if item.photo_ok is True:
            assert item.source == "generated", f"{item.id} е приет, но не сочи модел от снимка"


def test_поправката_за_лицето_е_отделна_от_изправянето(catalogue):
    """`model_yaw_deg` е за изправяне на файла, `front_yaw_deg` — за лицето.

    Смесени в едно поле, `tools.measure_models` изтриваше поправката при
    всяко премерване. Сега полето стои празно: поправките са махнати по
    искане на потребителя, защото завъртените модели изглеждаха наклонени.
    Проверката пази двете да не се смесят пак, когато полето се напълни.
    """
    from core.build3d import FACING_DEG

    assert all(item.front_yaw_deg == 0 for item in catalogue.items
               if item.source != "generated"), "поправката е само за модели от снимки"
    for item in [item for item in catalogue.items if item.front_yaw_deg]:
        assert item.source == "generated", f"{item.id} не е от снимка"
        assert item.photo_ok, f"{item.id} има поправка, но не е прегледан"
        assert -180 < item.front_yaw_deg <= 180
        # поправката за източника и тази за отделния файл се събират
        assert FACING_DEG[item.source] == 0.0
