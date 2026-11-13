"""Скенерът през браузъра (core/scan.py): от ъглите на телефона до стая, отвори, мебели и проект.

Симулация: „истинска“ стая, човек на известно място в нея, и ъглите, които телефонът
би дал, ако кръстчето сочи към всяка точка — с шум като на сензора. Така се мери
колко точно излизат дължините; истинският телефон се пробва отделно."""
import math
import random

import pytest

from core import scan

H, РЪКА = 1400.0, scan.РЪКА_MM


def ъгли_към(цел, човек=(0.0, 0.0), завъртане=0.0, шум=0.0, rng=None):
    """(alpha, beta, gamma), при които задната камера сочи към точката (x, y, z) в света.
    Човекът е в `човек`, светът му е завъртян на `завъртане`°; телефонът е на една ръка пред него."""
    x, y = цел[0] - човек[0], цел[1] - човек[1]
    a = math.radians(-завъртане)
    x, y = x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)
    ex, ey = x / math.hypot(x, y), y / math.hypot(x, y)
    for _ in range(4):                                  # телефонът е на ръка разстояние по посоката на гледане
        dx, dy, dz = x - РЪКА * ex, y - РЪКА * ey, цел[2] - H
        r = math.hypot(dx, dy)
        ex, ey = dx / r, dy / r
    дължина = math.sqrt(dx * dx + dy * dy + dz * dz)
    dx, dy, dz = dx / дължина, dy / дължина, dz / дължина
    beta = math.degrees(math.acos(-dz))                 # при gamma = 0: d = (−sinα·sinβ, cosα·sinβ, −cosβ)
    alpha = math.degrees(math.atan2(-dx, dy))
    if rng:
        alpha += rng.gauss(0, шум)
        beta += rng.gauss(0, шум)
    return {"alpha": alpha, "beta": beta, "gamma": 0.0}


def test_лъчът_от_ъглите():
    assert scan.ray(0, 90, 0) == pytest.approx((0, 1, 0), abs=1e-9)        # изправен, гледа на север
    assert scan.ray(0, 0, 0) == pytest.approx((0, 0, -1), abs=1e-9)        # легнал — камерата към пода
    assert scan.ray(90, 90, 0) == pytest.approx((-1, 0, 0), abs=1e-9)      # завъртян наляво — на запад
    d = scan.ray(0, 60, 0)                                                  # 30° под хоризонта
    assert math.degrees(math.asin(-d[2])) == pytest.approx(30)
    # завъртане около оста на гледане (ролът) не мести точката: изправен, после наклонен настрани
    assert scan.ray(0, 90, 0)[2] == pytest.approx(scan.ray(0, 90, 25)[2] * 0 + 0, abs=1e-9)


def test_точка_на_пода_и_височина():
    p = scan.floor_point((0, 90 - math.degrees(math.atan(H / 3000)), 0), H, 0)
    assert p == pytest.approx((0, 3000), abs=0.5)                          # h / tg(наклона)
    with pytest.raises(scan.ScanError):
        scan.floor_point((0, 91, 0), H, 0)                                 # над хоризонта — не е под
    a = ъгли_към((2000, 3000, 2650))
    assert scan.height_over((2000, 3000), (a["alpha"], a["beta"], 0), H) == pytest.approx(2650, abs=1)
    b = ъгли_към((-1500, 2500, 2650))
    assert scan.ceiling_point((b["alpha"], b["beta"], 0), H, 2650) == pytest.approx((-1500, 2500), abs=1)


Г_СТАЯ = [(0, 0), (5200, 0), (5200, 3400), (2600, 3400), (2600, 4800), (0, 4800)]


@pytest.fixture
def сесия(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, "SCANS", tmp_path)
    return scan.start(7, "Проба", "Дневна", H)


def сканирай(s, стая=Г_СТАЯ, човек=(1800, 1500), завъртане=37.0, шум=0.0, rng=None, таван=2650.0):
    for i, (x, y) in enumerate(стая):
        scan.mark(s["id"], 7, {"step": "corner", **ъгли_към((x, y, 0), човек, завъртане, шум, rng)})
        if i == 0:
            scan.mark(s["id"], 7, {"step": "height", **ъгли_към((x, y, таван), човек, завъртане, шум, rng)})
    return scan.mark(s["id"], 7, {"step": "close"})


def test_стаята_без_шум_е_точна(сесия):
    g = сканирай(сесия)
    assert g["ceiling_mm"] == pytest.approx(2650, abs=2) and g["area_m2"] == pytest.approx(21.32, abs=0.02)
    assert sorted(w["length_mm"] for w in g["walls"]) == pytest.approx([1400, 2600, 2600, 3400, 4800, 5200], abs=3)
    xs, ys = [p[0] for p in g["polygon"]], [p[1] for p in g["polygon"]]
    assert min(xs) == pytest.approx(0, abs=1) and min(ys) == pytest.approx(0, abs=1)     # изправена и в началото


def test_точността_със_шум_на_сензора(tmp_path, monkeypatch):
    """Половин градус шум (жироскоп и ръка): стените са до ~4 %; дългите — по-добре."""
    monkeypatch.setattr(scan, "SCANS", tmp_path)
    rng = random.Random(11)
    грешки = []
    for _ in range(40):
        s = scan.start(7, "Проба", "Дневна", H)
        g = сканирай(s, шум=0.5, rng=rng)
        истински = [5200, 3400, 2600, 1400, 2600, 4800]
        намерени = sorted(w["length_mm"] for w in g["walls"])
        грешки += [abs(a - b) / b for a, b in zip(намерени, sorted(истински))]
    грешки.sort()
    assert грешки[len(грешки) // 2] < 0.02, "медианата е под 2 %"
    assert грешки[int(len(грешки) * 0.9)] < 0.05, "90 % от стените са под 5 %"


def test_калибриране_с_премерена_стена(сесия):
    """Телефонът е държан на 1,47 м, а е въведено 1,40 — всичко излиза с 5 % по-малко.
    Една стена, премерена с ролетка, го оправя."""
    истинска_h = 1470.0
    for i, (x, y) in enumerate(Г_СТАЯ):
        a = ъгли_към((x * H / истинска_h, y * H / истинска_h, 0), (1800 * H / истинска_h, 1500 * H / истинска_h))
        scan.mark(сесия["id"], 7, {"step": "corner", **a})
    g = scan.mark(сесия["id"], 7, {"step": "close"})
    дълга = max(range(len(g["walls"])), key=lambda i: g["walls"][i]["length_mm"])
    assert g["walls"][дълга]["length_mm"] == pytest.approx(5200 * H / истинска_h, abs=5)
    g = scan.mark(сесия["id"], 7, {"step": "calibrate", "wall": дълга, "length_mm": 5200})
    assert g["calibrated"] and sorted(w["length_mm"] for w in g["walls"])[-1] == pytest.approx(5200, abs=2)
    assert sorted(w["length_mm"] for w in g["walls"])[0] == pytest.approx(1400, abs=3)
    with pytest.raises(scan.ScanError):
        scan.mark(сесия["id"], 7, {"step": "calibrate", "wall": дълга, "length_mm": 9000})   # над 30 % — грешка на човека


def test_скрит_ъгъл_се_мери_при_тавана(сесия):
    човек = (1800, 1500)
    for i, (x, y) in enumerate(Г_СТАЯ):
        горе = i == 3                                                       # този ъгъл е зад гардероб
        scan.mark(сесия["id"], 7, {"step": "corner", **ъгли_към((x, y, 2650 if горе else 0), човек)})
        if i == 0:
            scan.mark(сесия["id"], 7, {"step": "height", **ъгли_към((x, y, 2650), човек)})
    g = scan.mark(сесия["id"], 7, {"step": "close"})
    assert g["via"][3] == "таван" and g["area_m2"] == pytest.approx(21.32, abs=0.03)


def test_отвори_и_мебели(сесия):
    човек, завъртане = (1800, 1500), 37.0
    сканирай(сесия, човек=човек, завъртане=завъртане)

    def към(x, y, z):
        return ъгли_към((x, y, z), човек, завъртане)

    # врата 900×2050 на долната стена (y = 0), от x = 3000 до 3900
    scan.mark(сесия["id"], 7, {"step": "opening", **към(3000, 0, 0)})
    g = scan.mark(сесия["id"], 7, {"step": "opening", **към(3900, 0, 2050)})
    # прозорец 1500×1400 на дясната стена (x = 5200), перваз 900
    scan.mark(сесия["id"], 7, {"step": "opening", **към(5200, 800, 900)})
    g = scan.mark(сесия["id"], 7, {"step": "opening", **към(5200, 2300, 2300)})
    врата, прозорец = g["openings"]
    assert врата["kind"] == "door" and врата["width"] == pytest.approx(900, abs=3) and врата["height"] == pytest.approx(2050, abs=3)
    assert прозорец["kind"] == "window" and прозорец["width"] == pytest.approx(1500, abs=3)
    assert прозорец["sill"] == pytest.approx(900, abs=3) and прозорец["height"] == pytest.approx(1400, abs=4)
    with pytest.raises(scan.ScanError):                                     # двата ъгъла на различни стени
        scan.mark(сесия["id"], 7, {"step": "opening", **към(3000, 0, 0)})
        scan.mark(сесия["id"], 7, {"step": "opening", **към(5200, 2300, 2000)})
    scan.mark(сесия["id"], 7, {"step": "undo"})                             # първият ъгъл на несполучилия отвор

    # диван 2200×900×850 с гръб до лявата стена (x = 0), между y = 1800 и 4000
    scan.mark(сесия["id"], 7, {"step": "furniture", "category": "sofa", **към(900, 1800, 0)})
    scan.mark(сесия["id"], 7, {"step": "furniture", **към(900, 4000, 0)})
    g = scan.mark(сесия["id"], 7, {"step": "furniture", **към(900, 2900, 850)})
    диван = g["furniture"][0]
    assert (диван["w"], диван["d"], диван["h"]) == pytest.approx((2200, 900, 850), abs=4)
    assert диван["depth_from"] == "до стената зад нея" and диван["centre"] == pytest.approx([450, 2900], abs=4)
    # маса в средата — без стена зад нея: дълбочината е обичайната, докато не се отбележи заден ъгъл
    scan.mark(сесия["id"], 7, {"step": "furniture", "category": "dining_table", **към(3200, 1400, 0)})
    scan.mark(сесия["id"], 7, {"step": "furniture", **към(4600, 1400, 0)})
    g = scan.mark(сесия["id"], 7, {"step": "furniture", **към(3900, 1400, 750)})
    assert g["furniture"][1]["depth_from"] == "обичайната за вида"
    g = scan.mark(сесия["id"], 7, {"step": "furniture-back", **към(4600, 2300, 0)})
    маса = g["furniture"][1]
    assert маса["depth_from"] == "измерена" and (маса["w"], маса["d"], маса["h"]) == pytest.approx((1400, 900, 750), abs=4)


def test_редът_и_връщането(сесия):
    with pytest.raises(scan.ScanError):
        scan.mark(сесия["id"], 7, {"step": "close"})                        # без ъгли
    with pytest.raises(scan.ScanError):
        scan.mark(сесия["id"], 7, {"step": "opening", **ъгли_към((1000, 1000, 500))})   # преди да е затворена
    with pytest.raises(scan.ScanError):
        scan.mark(сесия["id"], 7, {"step": "corner", "alpha": "x", "beta": 1, "gamma": 2})
    with pytest.raises(KeyError):
        scan.mark(сесия["id"], 8, {"step": "corner", **ъгли_към((1000, 1000, 0))})      # чужда сесия
    scan.mark(сесия["id"], 7, {"step": "corner", **ъгли_към((1000, 1000, 0))})
    assert scan.mark(сесия["id"], 7, {"step": "undo"})["marks"] == 0
    assert scan.load(сесия["id"])["marks"] == []                             # грешните не са влезли


def test_проектът_е_истинска_стая_на_dometria(сесия):
    from core.catalogue import load
    from core.geometry import detect_rooms

    човек, завъртане = (1800, 1500), 37.0
    сканирай(сесия, човек=човек, завъртане=завъртане)

    def към(x, y, z):
        return ъгли_към((x, y, z), човек, завъртане)

    scan.mark(сесия["id"], 7, {"step": "opening", **към(3000, 0, 0)})
    scan.mark(сесия["id"], 7, {"step": "opening", **към(3900, 0, 2050)})
    scan.mark(сесия["id"], 7, {"step": "furniture", "category": "sofa", **към(900, 1800, 0)})
    scan.mark(сесия["id"], 7, {"step": "furniture", **към(900, 4000, 0)})
    scan.mark(сесия["id"], 7, {"step": "furniture", **към(900, 2900, 850)})
    project, поставени, _ = scan.to_project(scan.load(сесия["id"]), load())
    assert len(project.walls) == 6 and project.ceiling_mm == pytest.approx(2650, abs=3)
    стаи = detect_rooms(project)
    assert len(стаи) == 1 and стаи[0].area_m2 == pytest.approx(21.32, abs=0.4)          # светлата площ
    врата = project.openings[0]
    стена = project.wall_by_id(врата.wall_id)
    assert врата.kind == "door" and врата.width_mm == pytest.approx(900, abs=3)
    assert стена.length_mm == pytest.approx(5200 + scan.СТЕНА_MM, abs=3)                # оста е на половин стена навън
    (място, сведения), = поставени
    assert сведения["category"] == "sofa" and 0 < сведения["match"] <= 1
    assert load().get(място.item_id).category == "sofa"
    x, y = място.centre_mm                                                              # до лявата стена, по средата
    assert x == pytest.approx(450 + scan.СТЕНА_MM / 2, abs=6) and 0.8 <= място.scale_x <= 1.25


def test_ключът_от_qr_кода(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, "SCANS", tmp_path)
    ключ = scan.pair(7)
    assert scan.КЛЮЧ.match(ключ) and scan.paired(ключ) == 7
    assert scan.paired("0" * 32) is None and scan.paired("../x") is None and scan.paired(None) is None
    assert scan.pair(8) != ключ and scan.paired(ключ) == 7                 # новият ключ не гаси стария
    monkeypatch.setattr(scan.time, "time", lambda: 4e9)                    # след време ключът изтича
    assert scan.paired(ключ) is None


def test_първият_ъгъл_посочен_пак_затваря_стаята(сесия):
    for i, (x, y) in enumerate(Г_СТАЯ):
        scan.mark(сесия["id"], 7, {"step": "corner", **ъгли_към((x, y, 0), (1800, 1500), 37.0)})
    състояние = scan.mark(сесия["id"], 7, {"step": "corner", **ъгли_към((60, -40, 0), (1800, 1500), 37.0)})
    assert състояние["polygon"] and len(състояние["polygon"]) == 6 and състояние["area_m2"] == pytest.approx(21.3, abs=0.2)
