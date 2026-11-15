"""Декорът: каталогът без цени, моделите, правдоподобните размери и мястото
на всеки предмет — на маса, на плот, на пода, на стената, на дивана.

Декорът е за визуализацията и не е продукт: тук се пази и това — да не
се появи цена или адрес на магазин, които никой не е проверил."""
import json
import re
from pathlib import Path

import pytest
from shapely.geometry import Point

from core.build3d import opening_footprint
from core.catalogue import load as load_catalogue
from core.decor import LEVELS, _към_мебелта, decorate, for_viewer, load, model_path, рафтове
from core.furnish import FLAT, _blocked_zones, furnish
from core.geometry import detect_rooms
from core.schema import Project

ROOT = Path(__file__).parent.parent
PLAN = ROOT / "samples" / "demo_apartment" / "plan.json"
СТИЛОВЕ = ("modern", "nordic", "classic")


@pytest.fixture(scope="module")
def data():
    return load()


@pytest.fixture(scope="module")
def project():
    return Project.model_validate(json.loads(PLAN.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def catalogue():
    return load_catalogue()


@pytest.fixture(scope="module")
def подредено(project, catalogue, data):
    out = {}
    for стил in СТИЛОВЕ:
        placements = furnish(project, catalogue, стил)
        out[стил] = (placements, decorate(project, placements, catalogue, стил, data))
    return out


# --- каталогът -------------------------------------------------------------------

def test_декорът_не_е_продукт(data):
    """Декор Dometria: без цена, без адрес — нищо измислено."""
    ids = [a["id"] for a in data["assets"]]
    assert len(ids) == len(set(ids))
    for a in data["assets"]:
        assert a["source"] == "archistudio", a["id"]
        assert a["price"] is None and a["url"] is None, a["id"]


def test_каталогът_с_мебелите_не_е_пипнат(catalogue, data):
    """Декорът е отделен каталог: нито един ред от него не е в catalogue.json."""
    мебели = {i.id for i in catalogue.items}
    assert not мебели & {a["id"] for a in data["assets"]}


def test_ролите_на_цветовете_ги_има_във_всеки_стил(data):
    for a in data["assets"]:
        assert set(a["styles"]) <= set(data["palettes"])
        for роля in (a.get("colour"), a.get("accent")):
            if роля:
                for стил in a["styles"]:
                    assert роля in data["palettes"][стил], (a["id"], роля, стил)


def test_всеки_строител_го_има_в_blender(data):
    текст = (ROOT / "blender" / "furniture.py").read_text(encoding="utf-8")
    видове = set(re.findall(r'"([a-z_]+)":\s*[а-яa-z_(]', текст[текст.index("ВИДОВЕ_ДЕКОР = {"):]))
    for a in data["assets"]:
        assert a["builder"] in видове, (a["id"], a["builder"])


def test_всеки_модел_е_построен_в_габарита_си(data):
    манифест = json.loads((ROOT / "assets" / "decor" / "manifest.json").read_text(encoding="utf-8"))
    for a in data["assets"]:
        for стил in a["styles"]:
            assert model_path(стил, a["id"]).exists(), (стил, a["id"])
            естествен = манифест[стил][a["id"]]["natural_mm"]
            for n, t in zip(естествен, a["size_mm"]):
                assert abs(n - t) <= max(8.0, 0.08 * t), (стил, a["id"], естествен, a["size_mm"])


# Правдоподобни размери по вид (мм): ваза не е метър, книга не е телевизор.
ГРАНИЦИ = {
    "pillow": (300, 700), "throw": (40, 1400), "books": (50, 320), "candle": (80, 320),
    "vase": (90, 650), "sculpture": (60, 250), "bowl": (60, 300), "tray": (15, 400),
    "table_lamp": (200, 600), "kitchen": (50, 450), "towels": (100, 1700), "bath": (60, 250),
    "storage": (50, 1300), "hall": (250, 1200),
    "stool": (300, 500), "plant": (250, 1800), "outdoor": (500, 900), "lantern": (150, 450),
    "rug": (5, 2000), "wall_art": (25, 1300), "mirror": (25, 900), "runner": (4, 1000),
    "shower": (5, 900), "desk": (60, 350),
}


def test_размерите_са_правдоподобни(data):
    for a in data["assets"]:
        low, high = ГРАНИЦИ[a["category"]]
        assert all(low * 0.1 <= v <= high for v in a["size_mm"]), (a["id"], a["size_mm"])
    възглавници = [a for a in data["assets"] if a["category"] == "pillow"]
    assert all(max(a["size_mm"]) <= 700 for a in възглавници)


# --- подредбата -------------------------------------------------------------------

def test_всеки_стил_има_свой_декор(подредено):
    множества = {стил: {d.asset_id for d in декор} for стил, (_, декор) in подредено.items()}
    assert множества["modern"] != множества["nordic"] != множества["classic"]
    assert множества["modern"] != множества["classic"]


def test_нивата_са_с_мярка(подредено):
    """Минималното е наистина малко; луксът — повече, но не склад."""
    for стил, (_, декор) in подредено.items():
        брой = {k: sum(1 for d in декор if d.level <= k) for k in LEVELS.values()}
        assert 5 <= брой[1] <= 14, (стил, брой)
        assert брой[1] < брой[2] < брой[3] <= брой[4] <= 110, (стил, брой)


def test_всичко_е_в_стаята_си(project, подредено):
    стаи = {r.room_id: r.polygon for r in detect_rooms(project)}
    for стил, (_, декор) in подредено.items():
        for d in декор:
            assert стаи[d.room_id].buffer(15).contains(d.footprint), (стил, d.asset_id, d.room_id)


def test_на_масата_стои_върху_нея(catalogue, подредено):
    """Предметът върху мебел е в нейния отпечатък и на нейната горна страна
    (или стъпва на друг предмет от декора — свещта на книгите)."""
    for стил, (placements, декор) in подредено.items():
        по_id = {}
        for p in placements:
            по_id.setdefault(p.item_id, []).append(p)
        върхове = {round(d.top_mm, 1) for d in декор}
        for d in декор:
            if d.host in ("floor", "wall", "") or d.host not in по_id:
                continue
            item = catalogue.get(d.host)
            if item.category in ("sofa", "bed", "armchair"):
                continue
            домакин = min(по_id[d.host], key=lambda p: Point(p.centre_mm).distance(d.footprint.centroid))
            assert домакин.footprint.buffer(6).contains(d.footprint), (стил, d.asset_id, d.host)
            горе = домакин.elevation_mm + item.height_mm * домакин.scale_z
            рафт = any(abs(d.elevation_mm - (домакин.elevation_mm + h + 10.0)) < 1 for h in рафтове(item))
            assert abs(d.elevation_mm - горе) < 1 or round(d.elevation_mm, 1) in върхове or рафт, \
                (стил, d.asset_id, d.elevation_mm, горе)


def test_на_една_повърхност_нищо_не_се_застъпва(подредено):
    for стил, (_, декор) in подредено.items():
        for i, a in enumerate(декор):
            for b in декор[i + 1:]:
                if a.host != b.host or a.host in ("wall",) or abs(a.elevation_mm - b.elevation_mm) > 1:
                    continue
                if a.asset_id.startswith(("pillow", "throw")) or b.asset_id.startswith(("pillow", "throw")):
                    continue                        # възглавниците се наслагват нарочно
                if a.host == "floor" and "rug" in (a.asset_id + b.asset_id):
                    continue                        # масата и столовете стоят на килимчето
                if {a.asset_id, b.asset_id} == {"bistro-table", "bistro-chair"}:
                    continue                        # столът е прибран 4 см под плота
                assert a.footprint.intersection(b.footprint).area < 1.0, (стил, a.asset_id, b.asset_id)


def test_на_пода_не_пречи(project, catalogue, подредено):
    """Растението и кошът стоят извън мебелите и извън прохода пред вратите."""
    стаи = {r.room_id: r for r in detect_rooms(project)}
    for стил, (placements, декор) in подредено.items():
        for d in декор:
            if d.host != "floor" or d.asset_id in ("outdoor-rug",):
                continue
            for p in placements:
                if p.room_id != d.room_id or p.footprint is None or p.elevation_mm > 1200:
                    continue
                if catalogue.get(p.item_id).category in FLAT | {"curtain", "blind"}:
                    continue
                assert d.footprint.intersection(p.footprint).area < 1.0, (стил, d.asset_id, p.item_id)
            for зона in _blocked_zones(project, стаи[d.room_id]):
                assert d.footprint.intersection(зона).area < 1.0, (стил, d.asset_id)


def test_картините_са_на_стена_между_отворите(project, подредено):
    отвори = [opening_footprint(w, o, 0.0) for w in project.walls for o in project.openings_of(w.id)]
    for стил, (_, декор) in подредено.items():
        for d in декор:
            if d.host != "wall":
                continue
            assert all(d.footprint.distance(о) > 100 for о in отвори), (стил, d.asset_id)
            # палтата на закачалката висят по-ниско от картините
            долу = 500 if d.asset_id == "coat-hooks" else 700
            assert d.elevation_mm >= долу and d.top_mm <= project.ceiling_mm - 150, (стил, d.asset_id)


def test_кухненският_плот_остава_за_работа(catalogue, подредено):
    """На модула с мивката няма нищо, а на останалите — само отзад."""
    for стил, (placements, декор) in подредено.items():
        мивки = [p for p in placements if catalogue.get(p.item_id).category == "kitchen_sink"]
        модули = [p for p in placements if catalogue.get(p.item_id).category == "kitchen_run"]
        for d in декор:
            if self_host := next((m for m in модули if m.item_id == d.host
                                  and m.footprint.buffer(6).contains(d.footprint)), None):
                assert not any(self_host.footprint.contains(Point(м.centre_mm)) for м in мивки), \
                    (стил, d.asset_id)
                item = catalogue.get(self_host.item_id)
                for x, y in d.footprint.exterior.coords:
                    _, ly = _към_мебелта(self_host.centre_mm, self_host.rotation_deg, (x, y))
                    assert ly <= -item.depth_mm / 2 + 380, (стил, d.asset_id)


def test_възглавниците_са_на_дивана_и_леглото(catalogue, подредено):
    for стил, (placements, декор) in подредено.items():
        for d in декор:
            if not d.asset_id.startswith("pillow"):
                continue
            item = catalogue.get(d.host)
            assert item.category in ("sofa", "bed", "armchair"), (стил, d.asset_id)
            домакин = next(p for p in placements if p.item_id == d.host
                           and p.footprint.contains(Point(d.centre_mm)))
            assert d.lean_deg > 5, "възглавницата е облегната"
            assert d.elevation_mm > домакин.elevation_mm + 300


def test_огледът_получава_декора_без_цена(project, подредено):
    имена = {r.room_id: r.name for r in detect_rooms(project)}
    placements, декор = подредено["modern"]
    редове = for_viewer(декор, имена, "modern")
    assert len(редове) == len(декор)
    for ред in редове:
        assert ред["decor"] is True and ред["product"] is None
        assert ред["model_url"].startswith("assets/decor/modern/")
        assert 1 <= ред["level"] <= 4
        assert (ROOT / ред["model_url"]).exists()


def test_огледът_има_нивата_на_декора():
    текст = (ROOT / "viewer" / "viewer.html").read_text(encoding="utf-8")
    for ниво in ("Минимален", "Стандартен", "Премиум", "Лукс"):
        assert ниво in текст
    assert "...(style.decor || [])" in текст
    assert "Декор Dometria" in текст
    assert "'table_lamp'" in текст              # настолната лампа свети нощем


def test_следите_от_живот_са_подредени(catalogue, подредено):
    """Лаптоп на бюрото, списания на масичката, чехли до леглото, книги по рафтовете — обитавано, но
    подредено: предметите са завъртени най-много с 30° спрямо мебелта си, а тези на пода са успоредни на нея."""
    живи = {"laptop", "cup", "magazines", "pen-cup", "slippers", "shoes", "wall-clock", "books-row", "books-row-small",
            "throw-basket", "carafe"}
    for стил, (поставени, декор) in подредено.items():
        има = {d.asset_id for d in декор}
        assert len(има & живи) >= 6, (стил, sorted(има & живи))
        мебели = {p.item_id: p for p in поставени}
        for d in декор:
            if d.asset_id not in живи or d.host not in мебели:
                continue
            отклонение = abs((d.rotation_deg - мебели[d.host].rotation_deg + 180) % 360 - 180)
            assert min(отклонение, abs(отклонение - 90), abs(отклонение - 180)) <= 30, (стил, d.asset_id, отклонение)
