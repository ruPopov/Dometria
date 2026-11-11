"""Визуалният конвейер: материали по вид, текстури, LOD, кухнята, светлината.

Проверява се онова, което не личи в кода, а в огледа — и вече веднъж се е
чупило: видът на материала трябва да стигне от името на продукта до
всеки модел; текстурите трябва да се правят еднакво всеки път; опростеният
модел за отдалеч трябва да е със същия габарит; мивката трябва да е в
шкафа за мивка, а смесителят — на ръба ѝ.
"""
import json
import re
import struct
from pathlib import Path

import pytest

from core.furnish import RoomFurnisher
from core.catalogue import load
from core.colours import МАТЕРИАЛИ, материали_от_името, тяло_и_детайл
from core.schema import Project

ROOT = Path(__file__).parent.parent
ДЕМО = ROOT / "samples" / "demo_apartment" / "plan.json"
ОГЛЕД = ROOT / "viewer"


@pytest.fixture(scope="module")
def catalogue():
    return load()


@pytest.fixture(scope="module")
def project():
    return Project.model_validate(json.loads(ДЕМО.read_text(encoding="utf-8")))


def glb_json(path: Path) -> dict:
    данни = path.read_bytes()
    дължина = struct.unpack("<I", данни[12:16])[0]
    return json.loads(данни[20:20 + дължина])


def видове_в_огледа() -> set[str]:
    """Видовете, за които `viewer/materials.js` знае какво да прави."""
    текст = (ОГЛЕД / "materials.js").read_text(encoding="utf-8")
    блок = текст[текст.index("const KINDS = {"):текст.index("};", текст.index("const KINDS = {"))]
    return set(re.findall(r"'([а-я_]+)':\s*\{", блок))


# --- видът на материала: от името на продукта до огледа -----------------------

@pytest.mark.parametrize("име, вид, очаквано", [
    ("Кресло HUNDESTED зелено кадифе/цвят натурален дъб", "armchair", ("кадифе", "дърво")),
    ("Маса за кафе TRAPPEDAL 50x100 цвят топъл дъб/черно", "coffee_table", ("дърво", "метал")),
    ("Гардероб KORUP 78x176 2 врати бял", "wardrobe", ("лак", "лак")),
    ("Масичка GANDRUP 45x45 цвят бял мрамор", "side_table", ("мрамор", "мрамор")),
    ("Маса за кафе KILDEDAL 60x60 цвят травертин", "coffee_table", ("травертин", "травертин")),
    ("Смесител за кухня Ksanti Inox, инокс/бял", "faucet", ("метал", "лак")),
    ("Кухненска мивка алпака, единична 600х450х200", "kitchen_sink", ("метал", "метал")),
    ("Килим HOSTA 65x140 черно/бежово", "rug", ("килим", "килим")),
    ("Аплик Layla 1xG9 10W месинг/черен", "sconce", ("метал", "метал")),
    ("Ваза VISTI Ø11xВ22см стъкло", "vase", ("стъкло", "стъкло")),
    ("Одеяло DAGLILJE 130x170 полар тъмносиво", "throw", ("полар", "полар")),
    ("Диван SVELVIK 2-местен светлосив текстил/натурал", "sofa", ("плат", "дърво")),
])
def test_видът_на_материала_се_чете_от_името(име, вид, очаквано):
    assert материали_от_името(име, вид) == очаквано


def test_черен_в_мъжки_род_е_метална_рамка():
    """Регресия: „…/черен" не се хващаше — „черен" не съдържа „черн"."""
    assert материали_от_името("Бюфет ODENSE 3 врати + 3 чекмеджета цвят топъл дъб/черен",
                              "cabinet") == ("дърво", "метал")


def test_цветът_на_уреда_е_от_описанието():
    """Уредите на Home Max не пишат цвета в името — add_product го записва
    в бележката, а оттам го взима строителят."""
    цвят, _, дума = тяло_и_детайл("Хладилник с фризер Arielli ARD-265HIX NF",
                                  "цвят „сив“ от описанието")
    assert дума == "сив" and цвят == (0.50, 0.50, 0.51)


def test_огледът_познава_всеки_вид():
    """Всеки вид, който Blender може да запише, огледът знае как да покаже."""
    текст = (ROOT / "blender" / "furniture.py").read_text(encoding="utf-8")
    в_blender = set(re.findall(r'"([а-я_]+)"', текст[текст.index("ВИДОВЕ_МАТЕРИАЛ = ("):
                                                   текст.index(")", текст.index("ВИДОВЕ_МАТЕРИАЛ = ("))]))
    assert в_blender == set(МАТЕРИАЛИ)
    assert set(МАТЕРИАЛИ) <= видове_в_огледа()


def test_всеки_модел_носи_вида_на_материалите_си(catalogue):
    """Регресия: моделите бяха само цвят — огледът нямаше по какво да сложи
    жилка на дървото и нишка на плата. Всеки материал във всеки построен
    модел има `archi` (glTF extras) от познатите видове."""
    познати = видове_в_огледа()
    for item in catalogue.items:
        if not item.built:
            continue
        # Моделите от външен генератор (TRELLIS, Tripo — Dometria Studio) идват със
        # собствена текстура от снимките на продукта; огледът ги показва както са
        # (viewer/materials.js: без `archi` материалът не се пипа).
        описание = item.model_path.with_suffix(".json")
        if описание.exists() and json.loads(описание.read_text(encoding="utf-8")).get("builder") in ("trellis", "tripo"):
            continue
        gltf = glb_json(item.model_path)
        for материал in gltf.get("materials", []):
            вид = (материал.get("extras") or {}).get("archi")
            assert вид in познати, f"{item.id}: {материал.get('name')} → {вид}"


def test_картината_има_отпечатък_с_развивка(catalogue):
    """Регресия: отпечатъкът беше вътре в плътната рамка, а после взимаше
    развивката на рамката — на стената висяха тъмни квадрати."""
    for item in catalogue.items:
        if item.category != "wall_art" or not item.built:
            continue
        gltf = glb_json(item.model_path)
        имена = [m.get("name", "") for m in gltf["materials"]]
        # в рамка — „отпечатък“, върху канава — „платно“
        assert any(и.startswith(("отпечатък", "платно")) for и in имена), item.id
        for mesh in gltf["meshes"]:
            for примитив in mesh["primitives"]:
                assert "TEXCOORD_1" not in примитив["attributes"], item.id


# --- текстурите ---------------------------------------------------------------

def test_текстурите_се_правят_еднакво_всеки_път(tmp_path):
    """Същото семе — същият файл, байт по байт; и файловете в огледа са
    точно тези, които инструментът прави."""
    from tools.make_textures import main

    main(["--out", str(tmp_path / "a")])
    main(["--out", str(tmp_path / "b")])
    for файл in sorted((tmp_path / "a").iterdir()):
        assert файл.read_bytes() == (tmp_path / "b" / файл.name).read_bytes(), файл.name
        assert файл.read_bytes() == (ОГЛЕД / "textures" / файл.name).read_bytes(), \
            f"{файл.name}: viewer/textures е остарял — пусни tools.make_textures"


def test_описът_на_текстурите_сочи_съществуващи_файлове():
    опис = json.loads((ОГЛЕД / "textures" / "textures.json").read_text(encoding="utf-8"))
    for вид, запис in опис["materials"].items():
        assert (ОГЛЕД / "textures" / запис["file"]).exists(), вид
        assert 0.05 <= запис["meters"] <= 2.0
    for вид, запис in опис["floors"].items():
        assert (ОГЛЕД / "textures" / запис["file"]).exists(), вид
        assert (ОГЛЕД / "textures" / запис["rh"]).exists(), вид
    # всеки вид с текстура в огледа има запис в описа
    # абажурът и восъкът ползват текстурата на друг вид (`texture:` в KINDS)
    assert видове_в_огледа() - {"стъкло", "огледало", "хартия"} <= \
        set(опис["materials"]) | {"абажур", "восък"}


# --- габаритът: моделът е с обявените размери ----------------------------------

# Строителите, които пазят обявения габарит точно (до 6 %). Креслата-черупки
# и диванът EGEDAL са по-плитки от обявеното още отпреди и огледът ги
# разпъва — това е отбелязано в каталога като приблизително.
ТОЧНИ = {"kitchen_run", "kitchen_upper", "wardrobe", "cabinet", "nightstand", "tv_stand",
         "desk", "shoe_rack", "bed", "plant", "plant_small", "wall_art", "rug",
         "kitchen_sink", "faucet", "fridge", "stove", "dining_table", "coffee_table",
         "side_table", "floor_lamp", "ceiling_lamp", "toilet", "sink", "shower", "cushion",
         "blind", "vase", "tray"}


def test_моделът_е_с_обявения_габарит(catalogue):
    """Регресия: дръжките, растенията и щората излизаха извън обявения
    размер и огледът свиваше или разпъваше целия предмет, за да го вкара."""
    for item in catalogue.items:
        if item.category not in ТОЧНИ or not item.built or item.fit == "as_built":
            continue
        for ос, (n, t) in zip("шдв", zip(item.natural_mm, item.target_mm)):
            assert abs(n - t) <= max(6.0, 0.06 * t), f"{item.id} по {ос}: {n:.0f} срещу {t:.0f}"


def test_опростеният_модел_е_със_същия_габарит(catalogue):
    """LOD1: същият габарит (до 5 мм), по-малко стени, и само за тежките."""
    import trimesh

    for item in catalogue.items:
        if not item.built:
            continue
        пълен = trimesh.load(item.model_path, force="mesh", process=False)
        if not item.lod1_path.exists():
            assert len(пълен.faces) <= 3000 * 1.1, f"{item.id}: тежък, а без LOD"
            continue
        прост = trimesh.load(item.lod1_path, force="mesh", process=False)
        assert len(прост.faces) < len(пълен.faces), item.id
        assert (abs(прост.extents - пълен.extents) < 0.005).all(), item.id
        assert item.lod1_url and item.lod1_url.endswith(".lod1.glb")


# --- кухнята -------------------------------------------------------------------

@pytest.fixture(scope="module")
def подредби(project, catalogue):
    from core.furnish import furnish

    return {стил: furnish(project, catalogue, стил) for стил in ("modern", "nordic", "classic")}


@pytest.mark.parametrize("стил", ["modern", "nordic", "classic"])
def test_кухнята_е_с_мивка_смесител_печка_и_хладилник(catalogue, подредби, стил):
    кухня = [p for p in подредби[стил] if p.room_id == "R3"]
    вид = lambda p: catalogue.get(p.item_id)
    по_вид = {}
    for p in кухня:
        по_вид.setdefault(вид(p).category, []).append(p)
    for нужно in ("kitchen_sink", "faucet", "fridge"):
        assert len(по_вид.get(нужно, [])) == 1, нужно
    # котлоните — печка или вграден плот над фурната
    assert len(по_вид.get("stove", []) + по_вид.get("hob", [])) == 1

    мивка = по_вид["kitchen_sink"][0]
    шкаф = next(p for p in по_вид["kitchen_run"] if RoomFurnisher._роля(вид(p)) == "мивка")
    # мивката е по средата на шкафа за мивка, ръбът ѝ — 2 мм над плота
    assert мивка.centre_mm == pytest.approx(шкаф.centre_mm)
    горе = шкаф.elevation_mm + вид(шкаф).height_mm
    assert мивка.elevation_mm + вид(мивка).height_mm == pytest.approx(горе + 2.0)
    # смесителят стои на ръба ѝ, зад коритото
    смесител = по_вид["faucet"][0]
    assert смесител.elevation_mm == pytest.approx(мивка.elevation_mm + вид(мивка).height_mm)
    assert мивка.footprint.contains(смесител.footprint.centroid)
    # печката и хладилникът са в редицата, на същата стена
    for уред in ("stove" if "stove" in по_вид else "hob", "fridge"):
        assert по_вид[уред][0].rotation_deg == pytest.approx(шкаф.rotation_deg)


def test_демото_е_без_проблеми_в_трите_стила(project, catalogue, подредби):
    from core.layout_check import check

    for стил, подредба in подредби.items():
        assert check(project, catalogue, подредба) == [], стил


# --- светлината и обвивката ------------------------------------------------------

def test_прозорците_стигат_до_огледа(project):
    """Дневната светлина влиза през прозорците и вратата към балкона —
    и „навътре" на всеки отвор сочи към стая, не към балкона."""
    from shapely.geometry import Point

    from core.build3d import прозорци
    from core.furnish import room_kind
    from core.geometry import detect_rooms

    стаи = [r for r in detect_rooms(project) if room_kind(r.name) != "balcony"]
    отвори = прозорци(project)
    assert sum(o["kind"] == "window" for o in отвори) == 5
    assert sum(o["kind"] == "door" for o in отвори) == 1          # балконската врата
    for o in отвори:
        x, _, z = o["center"]
        nx, _, nz = o["inward"]
        проба = Point((x + nx * 0.6) * 1000, -(z + nz * 0.6) * 1000)
        assert any(с.polygon.contains(проба) for с in стаи), o["id"]


def test_ключовете_са_по_стените_на_стаите(project):
    """Ключовете и контактите са пластини по лицето на стената, вътре в стая,
    на 1,1 м и на 0,3 м."""
    from shapely.geometry import Point

    from core.build3d import КЛЮЧ_В_MM, КОНТАКТ_В_MM, build_switches
    from core.geometry import detect_rooms

    ключове = build_switches(project)
    стаи = detect_rooms(project)
    части = ключове.split(only_watertight=False)
    assert len(части) >= len(стаи)
    for част in части:
        (x0, y0, z0), (x1, y1, z1) = част.bounds
        assert (z0 + z1) / 2 == pytest.approx(КЛЮЧ_В_MM) or \
            (z0 + z1) / 2 == pytest.approx(КОНТАКТ_В_MM)
        център = Point((x0 + x1) / 2, (y0 + y1) / 2)
        assert any(с.polygon.buffer(20).contains(център) for с in стаи)


# --- огледът ---------------------------------------------------------------------

def test_огледът_ползва_материалите_засенчването_и_lod():
    текст = (ОГЛЕД / "viewer.html").read_text(encoding="utf-8")
    assert "from './materials.js'" in текст and "from './ao.js'" in текст
    assert "dressPiece" in (ОГЛЕД / "furniture.js").read_text(encoding="utf-8")
    assert "new THREE.LOD()" in (ОГЛЕД / "furniture.js").read_text(encoding="utf-8")


def test_заснемането_не_чака_таймери():
    """Регресия: в скрит раздел таймерите идват веднъж в минута и
    заснемането на седем кадъра отнемаше четири минути (или спираше)."""
    текст = (ОГЛЕД / "viewer.html").read_text(encoding="utf-8")
    начало = текст.index("const nextFrames")
    тяло = текст[начало:текст.index("};", начало)]
    assert "setTimeout" not in тяло and "requestAnimationFrame" not in тяло
    assert "whenTexturesReady" in тяло
