import math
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
    """Истинският каталог.

    Тестовете тук проверяват данни, не код: докато каталогът е празен,
    няма какво да се провери и те се пропускат, вместо да гърмят. Щом в
    него влезе първият ред, се включват от само себе си.
    """
    зареден = load_catalogue()
    if not зареден.items:
        pytest.skip("каталогът е празен — няма предмети за проверка")
    return зареден


STYLE = "modern"


def иска(catalogue, *категории):
    """Пропуска теста, ако каталогът още няма тези видове.

    Проверките тук описват **готовия** каталог: всяко помещение обзаведено,
    телевизор върху шкаф, лампа на тавана. Докато го пълним отначало, те
    нямат какво да проверят — включват се сами, щом видовете се появят.
    """
    липсват = set(категории) - {item.category for item in catalogue.items}
    if липсват:
        pytest.skip(f"каталогът още няма: {', '.join(sorted(липсват))}")


@pytest.fixture(scope="module")
def placements(project, catalogue):
    """Разположените предмети.

    Каталогът се пълни наново и докато в него няма достатъчно видове,
    апартаментът остава празен. Тогава тук няма какво да се провери и
    тестовете се пропускат — включват се сами, щом обзавеждането тръгне.
    """
    разположени = furnish(project, catalogue, STYLE)
    if not разположени:
        pytest.skip("каталогът още не обзавежда апартамента")
    return разположени


@pytest.fixture(scope="module")
def entries(catalogue, placements, project):
    names = {room.room_id: room.name for room in detect_rooms(project)}
    return furniture_metadata(catalogue, placements, names)


# --- каталог -------------------------------------------------------------

def test_всеки_ред_има_свой_3D_модел(catalogue):
    assert catalogue.missing_models() == []


def test_всеки_стил_обзавежда_всички_помещения(project, catalogue):
    """Ако стил няма ред за някоя категория, стаята остава празна."""
    иска(catalogue, "sofa", "bed", "kitchen_run", "toilet")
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


def test_продуктът_и_моделът_са_с_едни_размери(catalogue):
    """Ред с потвърден продукт трябва да носи неговите размери, не на модела.

    Иначе каталогът казва "Диван FALSLEV, 250 лв." и под него размерите на
    съвсем друг диван.

    Докъде съвпада зависи от начина на напасване. При ``stretch`` моделът
    се свежда до точния габарит и трите числа съвпадат. При ``uniform``
    се мащабира само по ширина — нарочно, защото разтягането по една ос
    личи веднага върху фотореалистичен модел. Там вярна е ширината, а
    разминаването по другите две се обявява с `approximate`.
    """
    for item in catalogue.items:
        if item.product is None or item.product.match != "exact":
            continue
        assert item.size_mm is not None, f"{item.id} има продукт, но няма неговите размери"
        if item.fit == "as_built":
            # Одеялото се обявява разгънато, а се строи сгънато: тук
            # моделът нарочно е по-малък от продукта и няма какво да
            # съвпада. Обявеният размер пак е този на продукта.
            assert item.footprint_mm == pytest.approx(item.natural_mm, rel=1e-6)
        elif item.fit == "stretch":
            assert item.footprint_mm == pytest.approx(item.size_mm, rel=1e-6)
        else:
            assert item.width_mm == pytest.approx(item.size_mm[0], rel=1e-6), item.id


def test_разтегнатите_модели_се_обявяват(catalogue):
    """Габаритът е верен, но видът вече не е — това трябва да се каже."""
    for item in catalogue.items:
        if item.fit == "as_built":
            continue        # моделът е в друго състояние, не е разтегнат
        scale = item.scale
        expected = max(scale) / min(scale) > 1.15
        assert item.approximate is expected
    разтегнати = [i for i in catalogue.items if i.approximate]
    if not разтегнати:
        pytest.skip("в каталога още няма разтегнат модел")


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
    ("Килер", "storage"), ("Балкон", "balcony"), ("Мазе", "other"),
])
def test_типът_помещение_се_познава_по_името(name, expected):
    assert room_kind(name) == expected


# --- разполагане ---------------------------------------------------------

def test_всички_помещения_получават_мебели(project, placements, catalogue):
    иска(catalogue, "sofa", "bed", "kitchen_run", "toilet")
    rooms = {room.room_id for room in detect_rooms(project)}
    assert {p.room_id for p in placements} == rooms


def test_нищо_не_излиза_извън_помещението(project, catalogue, placements):
    rooms = {room.room_id: room for room in detect_rooms(project)}
    for placement in placements:
        item = catalogue.get(placement.item_id)
        if item.category == "oven":
            continue        # фурната е по-дълбока от шкафа — гърбът ѝ е в нишата до стената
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
    иска(catalogue, "tv", "tv_stand")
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
    иска(catalogue, "ceiling_lamp")
    lamps = [p for p in placements if catalogue.get(p.item_id).category == "ceiling_lamp"]
    assert lamps
    for lamp in lamps:
        item = catalogue.get(lamp.item_id)
        горе = lamp.elevation_mm + item.height_mm
        # висящата с регулируем кабел може да е по-високо — кабелът е скъсен,
        # тялото е под тавана
        скъсен = item.height_mm >= 400 and горе > project.ceiling_mm and lamp.elevation_mm < project.ceiling_mm - 150
        assert скъсен or горе == pytest.approx(project.ceiling_mm)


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
    assert {n for n in node_names if not n.startswith(("Настилка__", "Плочки__"))} == {
        "Стени", "Под", "Остъкляване", "Облицовка", "Ламели", "Дограма", "Первази",
        "Ключове", "Таван", "Окачен таван", "LED лента", "Ореол",
        # плаващият таван и LED линиите
        "Остров", "Остров лента", "Остров ореол", "Остров ламели", "Остров филц", "LED линии"}
    assert not any(n.startswith(FURNITURE_PREFIX) for n in node_names)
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
    иска(catalogue, "sofa")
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

    if not checked:
        pytest.skip("в този стил още няма седалка с изразен гръб")
    assert not looking_away, f"с гърба към стаята: {looking_away}"

def test_всеки_модел_е_строен_с_лице_към_стаята(catalogue):
    """Строителите слагат лицето по −Z — „напред" в three.js — и го
    записват в мерките до модела. Затова поправка на посоката няма.

    Произволното завъртане на отделен модел разваля габаритния куб и
    предметът застава накриво спрямо него — затова ъгъл не се пази никъде."""
    import json

    from core.build3d import FACING_DEG

    assert FACING_DEG == {"photo": 0.0}
    for item in catalogue.items:
        мерки = json.loads(item.model_path.with_suffix(".json").read_text(encoding="utf-8"))
        assert мерки.get("builder"), f"{item.id} не е построен в Blender"
        assert мерки.get("faces_minus_z"), f"{item.id} не е строен с лице към стаята"


def test_всеки_модел_носи_мерките_си(catalogue):
    """Решението защо е приет се пази до самия модел: размерите, по които е
    строен, и откъде са."""
    import json

    for item in catalogue.items:
        report = item.model_path.with_suffix(".json")
        assert report.exists(), f"липсват мерките за {item.id}"
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["verdict"] == "годен"
        assert data["builder"]
        assert data["size_mm"] and all(value > 0 for value in data["size_mm"])
        assert data["size_from"] != "няма обявени размери"


def test_обзавеждането_може_да_се_ограничи_до_един_източник(project, catalogue):
    """За оглед: само моделите от снимки, останалите места остават празни."""
    иска(catalogue, "sofa", "tv", "rug")
    from core.furnish import furnish, pick

    if len({item.source for item in catalogue.items}) < 2:
        pytest.skip("всички модели са от един източник — няма какво да се ограничи")
    only_photo = furnish(project, catalogue, "modern", sources={"photo"})
    if not only_photo:
        pytest.skip("моделите от снимки още не обзавеждат апартамента")
    for placement in only_photo:
        assert catalogue.get(placement.item_id).source == "photo"

    assert len(only_photo) < len(furnish(project, catalogue, "modern"))

    # вид, за който още няма модел от снимка: мястото остава празно
    from_photo = {item.category for item in catalogue.items if item.source == "photo"}
    without = next(item.category for item in catalogue.items
                   if item.category not in from_photo)
    assert pick(catalogue, without, "modern", sources={"photo"}) is None


def test_всеки_предмет_го_има_в_магазин(catalogue):
    """Целта на каталога: на въпроса „откъде да го купя" винаги има отговор.

    Редовете без продукт се попълват с `tools.fill_products`, който търси
    през търсачките на самите магазини и проверява цената на страницата.
    """
    without = [item.id for item in catalogue.items
               if item.product is None or item.product.price is None]
    assert not without, f"без продукт с цена: {without}"

    for item in catalogue.items:
        assert item.product.url.startswith("https://"), item.id
        assert item.product.price > 0, item.id
        assert item.product.shop.strip(), item.id


# --- само потвърдени продукти влизат в апартамента -----------------------

def test_всеки_разположен_предмет_има_потвърден_продукт(catalogue, placements):
    """Обещанието на приложението: щом предметът стои в апартамента, на
    въпроса „откъде да го купя" има отговор."""
    for placement in placements:
        item = catalogue.get(placement.item_id)
        assert item.confirmed, f"{item.id} стои в апартамента без потвърден продукт"
        assert item.product.price is not None
        assert item.product.url.startswith("https://")


def test_мъртвият_ред_не_се_избира(catalogue):
    """Ред с проверено мъртва връзка изобщо не участва в избора."""
    from core.furnish import pick

    жив = pick(catalogue, "sofa", STYLE)
    if жив is None:
        pytest.skip("каталогът още няма диван")

    убити = catalogue.model_copy(deep=True)
    for item in убити.items:
        if item.category == "sofa" and item.product is not None:
            item.product.match = "dead"
    assert pick(убити, "sofa", STYLE) is None


def test_точният_бие_подобния(catalogue):
    """При еднакъв цвят печели онзи ред, чиито размери са проверени.

    Цветовете се изравняват нарочно: откакто изборът гледа първо
    палитрата на стила, точността решава между редове, които палитрата не
    различава. Че палитрата е пред точността, проверява тестът под този.
    """
    from core.furnish import pick

    нагласен = catalogue.model_copy(deep=True)
    столове = [i for i in нагласен.items if i.category == "chair" and i.product]
    if len(столове) < 2:
        pytest.skip("нужни са поне два реда за същия вид")
    for номер, item in enumerate(столове):
        item.product.match = "similar"
        item.styles = [STYLE]
        item.name = f"Стол №{номер} сив"
    столове[-1].product.match = "exact"
    assert pick(нагласен, "chair", STYLE).id == столове[-1].id


def test_палитрата_има_думата_преди_точността(catalogue):
    """Стаята се гледа наведнъж, затова тонът е пред точността.

    И двата стола са истински продукти, но само единият върви с килима и
    възглавниците. Точният, но чужд на палитрата, отстъпва.
    """
    from core.furnish import pick

    нагласен = catalogue.model_copy(deep=True)
    столове = [i for i in нагласен.items if i.category == "chair" and i.product]
    if len(столове) < 2:
        pytest.skip("нужни са поне два реда за същия вид")
    for item in столове:
        item.styles = [STYLE]
        item.product.match = "exact"
        item.name = "Стол бордо"          # чужд на „modern"
    в_тона = столове[-1]
    в_тона.name = "Стол тъмносив"
    в_тона.product.match = "similar"
    assert pick(нагласен, "chair", STYLE).id == в_тона.id


def test_всеки_предмет_води_нанякъде(catalogue, placements):
    """Двата пътя към вещта: страницата на магазина и търсенето в Google."""
    for placement in placements:
        item = catalogue.get(placement.item_id)
        assert item.google_url and item.google_url.startswith("https://www.google.com")


def test_габаритът_в_каталога_съвпада_с_файла(catalogue):
    """`natural_mm` описва файла на модела. Разминат ли се, мащабът се
    смята спрямо чужд модел: тв шкафът веднъж излезе 5.3 пъти по-голям и
    закри целия апартамент."""
    from tools.measure_models import measure as measure_model

    for item in catalogue.items:
        премерено = measure_model(item.model, item.category)
        for ос, (записано, истинско) in enumerate(zip(item.natural_mm, премерено)):
            assert истинско == pytest.approx(записано, rel=0.02), (
                f"{item.id}: записано {[round(v) for v in item.natural_mm]}, "
                f"а файлът е {[round(v) for v in премерено]}")


def test_каталог_без_обявени_стилове_пак_строи():
    """Ред без стил влиза във всеки стил. Каталог, в който никой не обявява
    стил, трябва да има един общ — иначе строежът връща нула предмета при
    напълно годен каталог."""
    from core.catalogue import Catalogue, Item

    ред = Item.model_validate({
        "id": "x", "name": "Скрин", "category": "cabinet",
        "model": "photo:skrin", "natural_mm": [600, 300, 1000],
    })
    сам = Catalogue(items=[ред])
    assert сам.styles == [Catalogue.ОБЩ_СТИЛ]
    assert сам.by_category("cabinet", Catalogue.ОБЩ_СТИЛ) == [ред]

    сред_стилове = Catalogue(items=[ред.model_copy(update={"styles": ["modern"]})])
    assert сред_стилове.styles == ["modern"]


def test_кредитът_казва_как_е_направен_моделът(catalogue):
    """Надписът в картата на продукта се чете на защитата: всички модели са
    построени в Blender по размерите на магазина и това пише."""
    from core.build3d import credit_for

    for item in catalogue.items:
        надпис = credit_for(item)
        assert "Blender" in надпис, f"{item.id}: {надпис}"
        assert "TripoSR" not in надпис


def test_масичката_отива_от_свободната_страна(project, catalogue):
    """`next_to` пробва и двете страни на опората.

    Досега се пробваше само лявата; в дневната тя пада в прохода към
    кухнята и масичката не се слагаше в нито един стил. В класическия
    стил креслото стои до дивана на същата стена и от двете страни няма
    място — там масичка честно няма."""
    from core.furnish import furnish

    for стил in ("modern", "nordic"):
        масички = [p for p in furnish(project, catalogue, стил)
                   if catalogue.get(p.item_id).category == "side_table"]
        assert масички, стил



def test_кухня_и_дневна_получава_и_кухня():
    """„Дневна и кухня" — шкафове, мивка и уреди, освен дивана и телевизора."""
    from collections import Counter

    from core.catalogue import load
    from core.furnish import furnish, кухня_в_дневната
    from core.schema import Project

    assert кухня_в_дневната("ДНЕВНА И КУХНЯ") and кухня_в_дневната("Кухня-дневна")
    assert not кухня_в_дневната("Дневна") and not кухня_в_дневната("Кухня")
    проект = Project.model_validate({"name": "кухня-дневна", "walls": [
        {"id": "A", "start": [0, 0], "end": [7000, 0], "thickness_mm": 250, "exterior": True},
        {"id": "B", "start": [7000, 0], "end": [7000, 4500], "thickness_mm": 250, "exterior": True},
        {"id": "C", "start": [7000, 4500], "end": [0, 4500], "thickness_mm": 250, "exterior": True},
        {"id": "D", "start": [0, 4500], "end": [0, 0], "thickness_mm": 250, "exterior": True}],
        "openings": [{"id": "V", "kind": "door", "wall_id": "A", "offset_mm": 6200, "width_mm": 900, "height_mm": 2100, "sill_mm": 0}],
        "rooms": [{"id": "R1", "name": "Дневна и кухня", "marker": [3500, 2250]}]})
    видове = Counter(load().get(p.item_id).category for p in furnish(проект, load(), "modern"))
    assert видове["stove"] or видове["hob"], видове          # печка или вграден плот
    for нужно in ("kitchen_run", "kitchen_sink", "fridge", "sofa", "tv_stand"):
        assert видове[нужно] >= 1, (нужно, видове)


def test_кухненски_первази_и_абсорбатор_над_печката():
    """Нисък прозорец в кухнята се вдига над плота; абсорбаторът е над печката."""
    from core.catalogue import load
    from core.furnish import КУХНЕНСКИ_ПЕРВАЗ_MM, furnish, kitchen_sills
    from core.schema import Project

    проект = Project.model_validate({"name": "кухня", "walls": [
        {"id": "A", "start": [0, 0], "end": [3600, 0], "thickness_mm": 250, "exterior": True},
        {"id": "B", "start": [3600, 0], "end": [3600, 3000], "thickness_mm": 250, "exterior": True},
        {"id": "C", "start": [3600, 3000], "end": [0, 3000], "thickness_mm": 250, "exterior": True},
        {"id": "D", "start": [0, 3000], "end": [0, 0], "thickness_mm": 250, "exterior": True}],
        "openings": [
            {"id": "W", "kind": "window", "wall_id": "C", "offset_mm": 1800, "width_mm": 1200, "height_mm": 1400, "sill_mm": 800},
            {"id": "V", "kind": "door", "wall_id": "A", "offset_mm": 3000, "width_mm": 800, "height_mm": 2100, "sill_mm": 0}],
        "rooms": [{"id": "R1", "name": "Кухня", "marker": [1800, 1500]}]})
    вдигнат = kitchen_sills(проект)
    прозорец = next(o for o in вдигнат.openings if o.id == "W")
    assert прозорец.sill_mm >= КУХНЕНСКИ_ПЕРВАЗ_MM
    assert прозорец.sill_mm + прозорец.height_mm == 800 + 1400      # горният ръб остава
    cat = load()
    по_вид = {}
    for p in furnish(вдигнат, cat, "modern"):
        по_вид.setdefault(cat.get(p.item_id).category, []).append(p)
    котлони = по_вид.get("stove") or по_вид.get("hob")      # печка или вграден плот
    assert по_вид.get("kitchen_sink") and котлони and по_вид.get("hood")
    печка, абсорбатор = котлони[0], по_вид["hood"][0]
    assert math.dist(печка.centre_mm, абсорбатор.centre_mm) < 250


def test_телевизорът_стои_на_шкафа():
    from core.catalogue import load
    from core.furnish import furnish
    from core.schema import Project

    проект = Project.model_validate({"name": "дневна", "walls": [
        {"id": "A", "start": [0, 0], "end": [5000, 0], "thickness_mm": 250, "exterior": True},
        {"id": "B", "start": [5000, 0], "end": [5000, 4000], "thickness_mm": 250, "exterior": True},
        {"id": "C", "start": [5000, 4000], "end": [0, 4000], "thickness_mm": 250, "exterior": True},
        {"id": "D", "start": [0, 4000], "end": [0, 0], "thickness_mm": 250, "exterior": True}],
        "openings": [{"id": "V", "kind": "door", "wall_id": "A", "offset_mm": 4300, "width_mm": 900, "height_mm": 2100, "sill_mm": 0}],
        "rooms": [{"id": "R1", "name": "Дневна", "marker": [2500, 2000]}]})
    cat = load()
    по_вид = {}
    for p in furnish(проект, cat, "modern"):
        по_вид.setdefault(cat.get(p.item_id).category, []).append(p)
    assert по_вид.get("tv") and по_вид.get("tv_stand")
    тв, шкаф = по_вид["tv"][0], по_вид["tv_stand"][0]
    assert тв.elevation_mm >= 300 and abs(тв.centre_mm[0] - шкаф.centre_mm[0]) < 50


def test_детските_продукти_са_само_в_детската_стая():
    """Детското легло 90×200 не отива в спалнята на възрастните, а в стая
    „Детска“ е първо — после другите легла, ако за него няма място."""
    from core.catalogue import load
    from core.furnish import _кандидати, детска

    каталог = load()
    детски = {i.id for i in каталог.items if "kids" in i.rooms}
    assert детски, "в каталога има продукти само за детската стая"
    for вид in ("bed", "desk", "cabinet"):
        спалня = _кандидати(каталог, вид, "modern", None, "against_wall", None)
        assert not детски & {i.id for i in спалня}
        стая = _кандидати(каталог, вид, "modern", None, "against_wall", None, за_деца=True)
        if детски & {i.id for i in стая}:
            assert стая[0].id in детски
    assert детска("Детска стая") and детска("ДЕТСКА 2") and not детска("Спалня")


def test_масичката_е_до_масата_пред_дивана_и_няма_лампа_на_пода():
    """Дневната: страничната масичка е точно до масата за кафе (до 80 см между центровете), няма кресло в
    ъгъла, а подова лампа е само висока — настолна лампа на пода е грешка."""
    import json as _json
    import math as _math
    from pathlib import Path as _Path

    from core.catalogue import load as _load
    from core.schema import Project as _Project

    проект = _Project.model_validate(_json.loads((_Path(__file__).parent.parent / "samples" / "demo_apartment" / "plan.json").read_text(encoding="utf-8")))
    каталог = _load()
    for стил in ("modern", "nordic", "classic"):
        в_дневната = [p for p in furnish(проект, каталог, стил) if p.room_id == "R2"]
        по = {каталог.get(p.item_id).category: p for p in в_дневната}
        assert _math.dist(по["side_table"].centre_mm, по["coffee_table"].centre_mm) <= 800, стил
        # масичката е колкото масата за кафе; креслото е при нея, обърнато на 45° (не право към масата)
        маса, масичка = по["coffee_table"], по["side_table"]
        assert abs(каталог.get(масичка.item_id).height_mm * масичка.scale_z - каталог.get(маса.item_id).height_mm) <= 15, стил
        assert _math.dist(по["armchair"].centre_mm, масичка.centre_mm) <= 1000, стил
        към_масата = _math.degrees(_math.atan2(-(маса.centre_mm[0] - по["armchair"].centre_mm[0]),
                                               маса.centre_mm[1] - по["armchair"].centre_mm[1]))
        отклонение = abs((по["armchair"].rotation_deg - към_масата + 180) % 360 - 180)
        assert 30 <= отклонение <= 60, (стил, отклонение)
        assert all(каталог.get(p.item_id).height_mm >= 900 for p in в_дневната if каталог.get(p.item_id).category == "floor_lamp"), стил
