"""Тялото от всички изрязани изгледи (core/reconstruct/carve.py): камерите се напасват
сами, краката са четири, седалката се дълбае по обявената височина, материалите са от
снимките. Продуктът е синтетичен стол — снимките му са силуетите на известна мрежа от
известни камери, така че се знае какво трябва да излезе."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import trimesh
from PIL import Image
from scipy import ndimage

from core.reconstruct import carve

SIZE = (600.0, 620.0, 840.0)
BLENDER = Path(__file__).parent.parent / "vendor" / "blender" / "blender"
СИВО, ДЪБ = (88, 90, 96), (190, 150, 105)


def _кутия(x0, x1, y0, y1, z0, z1):
    m = trimesh.creation.box(extents=(x1 - x0, y1 - y0, z1 - z0))
    m.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return m


def _стол():
    """(тялото, краката) в мм на продукта: x отляво, y от гърба, z от пода."""
    тяло = trimesh.util.concatenate([
        _кутия(0, 600, 0, 620, 300, 450),            # седалка
        _кутия(0, 600, 0, 110, 450, 840),            # облегалка
        _кутия(0, 90, 110, 620, 450, 640),           # ляв подлакътник
        _кутия(510, 600, 110, 620, 450, 640)])       # десен
    крака = trimesh.util.concatenate([_кутия(x, x + 50, y, y + 50, 0, 300)
                                      for x in (20, 530) for y in (20, 550)])
    return тяло, крака


ИСТИНСКИ = {"front": (3.0, 9.0, 3600.0), "side": (-88.0, 2.0, 5200.0), "back": (181.0, 6.0, 4000.0),
            "three_quarter": (-32.0, 11.0, 3800.0)}


@pytest.fixture(scope="module")
def снимки(tmp_path_factory):
    """Четирите „снимки“ на стола: силуетите от истинските камери, оцветени — сиво тяло, дъбови крака."""
    папка = tmp_path_factory.mktemp("stol")
    тяло, крака = _стол()
    views = []
    for kind, (az, el, dist) in ИСТИНСКИ.items():
        cam = carve.Camera(az, el, dist, scale=0.30, ox=165.0, oy=160.0)
        форма = (320, 330)
        m_тяло = carve.silhouette_of(тяло, cam, форма, SIZE)
        m_крака = carve.silhouette_of(крака, cam, форма, SIZE)
        img = np.full((*форма, 3), 245, np.uint8)
        img[m_крака] = ДЪБ
        img[m_тяло] = СИВО
        path = папка / f"{kind}.png"
        Image.fromarray(img).save(path)
        views.append(carve.View(kind, m_тяло | m_крака, str(path)))
    return views


@pytest.fixture(scope="module")
def напаснати(снимки):
    views, доклад = carve.calibrate(SIZE, [carve.View(v.kind, v.mask, v.path) for v in снимки], fine=False)
    return views, доклад


def test_камерата_знае_къде_е_ляво_горе_и_лицето():
    c = np.array(SIZE) / 2
    отпред = carve.Camera(0.0, 0.0, 4000.0, scale=1.0)
    u, v, _ = отпред.project(np.array([[0.0, 310, 420], [600, 310, 420], [300, 310, 840]]), c)
    assert u[0] < u[1] and v[2] < v[0]                    # x расте надясно; по-високото е по-горе в кадъра
    отстрани = carve.Camera(-90.0, 0.0, 4000.0, scale=1.0)
    u, _, _ = отстрани.project(np.array([[300.0, 0, 420], [300, 620, 420]]), c)
    assert u[1] > u[0]                                    # −90°: лицето (y голямо) е вдясно в кадъра
    близо = carve.Camera(0.0, 0.0, 2000.0).project(np.array([[0.0, 620, 420], [0.0, 0, 420]]), c)[0]
    assert abs(близо[0]) > abs(близо[1])                  # перспектива: предното изглежда по-голямо


def test_камерите_се_напасват_сами(напаснати):
    views, доклад = напаснати
    assert доклад["score"] >= 0.95 and доклад["size_shortfall"] <= 0.03
    страна = next(v for v in views if v.kind == "side")
    под_ъгъл = next(v for v in views if v.kind == "three_quarter")
    assert страна.camera.azimuth < 0 and под_ъгъл.camera.azimuth < 0      # посоките не са казани — намерени са
    assert доклад["tried"][0]["azimuths"] == [0.0, -90.0, 180.0, -35.0]
    отпред = next(v for v in views if v.kind == "front")
    assert 3.0 <= отпред.camera.elevation <= 16.0                           # камерата е над продукта, не на нивото му
    assert доклад["mirror"] is True


def test_тялото_съвпада_със_снимките_и_има_четири_крака(напаснати):
    views, доклад = напаснати
    occ, steps, _ = carve.carve(SIZE, views, cells=110, mirror=доклад["mirror"])
    mesh = carve.mesh_of(occ, steps)
    ious = carve.measure(mesh, views, SIZE)
    assert min(ious.values()) >= 0.88, ious
    размери = mesh.bounds[1] - mesh.bounds[0]
    assert np.allclose(размери, SIZE, rtol=0.05)
    на_150_мм = occ[:, :, int(150 / steps[2])] > 0.5
    _, крака = ndimage.label(на_150_мм)
    assert крака == 4                                                       # не осем: краката-фантоми ги няма


def test_седалката_се_дълбае_по_обявената_височина():
    steps = (10.0, 10.0, 10.0)
    occ = np.zeros((60, 62, 84), np.float32)
    occ[:, :, 30:64] = 1.0                    # плътно тяло от 300 до 640 мм — както го виждат силуетите
    occ[:, :11, 64:] = 1.0                    # облегалката нагоре
    нова, какво = carve.seat_cavity(occ, steps, 450.0, 400.0)
    assert какво["carved"] and какво["removed_share"] > 0.1
    assert нова[30, 40, 55] < 0.5             # над седалката, в средата — празно
    assert нова[30, 40, 40] > 0.5             # под горния край на седалката — плътно
    assert нова[2, 40, 55] > 0.5 and нова[57, 40, 55] > 0.5      # подлакътниците остават
    assert нова[30, 5, 70] > 0.5              # облегалката остава
    assert какво["back_thickness_mm"] == pytest.approx(220.0, abs=15)        # 620 − 400 дълбочина на седалката
    # стол без подлакътници: силуетът отстрани вече е изрязал празното
    стол = np.zeros_like(occ)
    стол[:, :, 30:45] = 1.0
    стол[:, :11, 45:] = 1.0
    същата, какво = carve.seat_cavity(стол, steps, 450.0, 400.0)
    assert not какво["carved"] and "подлакътници" in какво["why"] and (същата == стол).all()
    assert not carve.seat_cavity(occ, steps, 5000.0)[1]["carved"]


def test_материалите_са_от_снимките(напаснати):
    views, доклад = напаснати
    occ, steps, _ = carve.carve(SIZE, views, cells=110, mirror=доклад["mirror"])
    mesh = carve.mesh_of(occ, steps)
    класове = carve.colour_classes(views)
    assert len(класове) == 2
    сив, дъб = класове[0][0], класове[1][0]
    assert np.allclose(сив * 255, СИВО, atol=12) and np.allclose(дъб * 255, ДЪБ, atol=12)
    етикети = carve.paint(mesh, views, SIZE, класове)
    z = mesh.triangles_center[:, 2]
    assert (етикети[z < 240] == 1).mean() > 0.9           # краката са дъб
    assert (етикети[z > 340] == 0).mean() > 0.9           # тялото е тапицерия; границата с краката е до 10 см нагоре
    assert (етикети[z > 460] == 0).mean() > 0.99          # (грубо напасване в теста) — над нея всичко е плат
    assert carve.material_of(дъб, False, "Крака: масивен дъб. Текстил.") == "wood"
    assert carve.material_of(сив, True, "Крака: масивен дъб. Текстил.") == "fabric"
    assert carve.material_of(сив, True, "зелен цвят, полиестер") == "fabric"      # „лен“ не е в „зелен“
    assert carve.material_of(сив, True, "Естествен лен") == "linen"


def test_изгледите_идват_от_магазина_без_gemini(снимки):
    from core.reconstruct.assembly import AssemblyReconstructor

    class НеСеПита:
        def ask(self, *a, **k):
            raise AssertionError("изгледите са обявени — Gemini не се пита")

    images = [{"path": v.path, "view_hint": v.kind, "label": f"cut out {v.kind}"} for v in снимки]
    rec = SimpleNamespace(name="Стол", images=images, dimensions=SimpleNamespace(size=SIZE))
    notes: list[str] = []
    r = AssemblyReconstructor(provider=НеСеПита())
    views = r.views(rec, notes)
    assert [v.kind for v in views] == ["front", "side", "back", "three_quarter"]
    assert "обявени от магазина (4 от 4" in notes[0]
    photos = r.photos(views)
    assert r.can_carve(photos) and not r.box_like(photos)
    assert not r.can_carve({"front": 1, "back": 2})


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_от_снимките_до_модел_с_два_материала(снимки, tmp_path):
    """През Blender: едно тяло с два материала (тапицерия и дърво), точно в габарита,
    с издълбана седалка — и без нито един въпрос към Gemini."""
    from core.reconstruct.assembly import AssemblyReconstructor

    class Мълчи:
        def ask(self, *a, **k):
            raise RuntimeError("няма Gemini")

    images = [{"path": v.path, "view_hint": v.kind, "label": f"cut out {v.kind}"} for v in снимки]
    rec = SimpleNamespace(name="Кресло PROBA сив текстил/цвят дъб", description="Текстил. Крака от масивен дъб.",
                          images=images, specs={"Крака": "Масивен дъб"}, category=None,
                          features={"seat_height_mm": 450.0, "seat_depth_mm": 420.0},
                          dimensions=SimpleNamespace(size=SIZE, verified=True, confidence=0.97, parts=[]))
    res = AssemblyReconstructor(provider=Мълчи(), cache_dir=tmp_path / "cache").reconstruct(rec, tmp_path / "model")
    assert res.notes[0].startswith("избран: изгледи")
    assert all(c.ok for c in res.checks if c.what.startswith(("габарит", "силует", "начало"))), \
        [(c.what, c.generated) for c in res.checks if not c.ok]
    сцена = trimesh.load(res.glb, process=False)
    видове = sorted(m.name.split("-м-")[0] for m in (g.visual.material for g in сцена.geometry.values()))
    assert видове == ["дърво", "плат"]
    assert res.params["seat"]["carved"] and res.params["candidate"] == "изгледи"
    assert not any("сглобка" in n and "строеж" in n for n in res.notes)        # описание от части не е правено
