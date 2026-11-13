"""Автоматичният скенер (core/scan3d.py): от кадри с дълбочина до стая и мебели.

Стаята е измислена и точно известна. „Мрежата“ тук е лъчево проследяване, което
връща това, което връща и истинската: относителна ОБРАТНА дълбочина — с непознат
мащаб и отместване, различни за всеки кадър, и с шум. Проверява се, че метрите
идват от пода и височината на телефона, и че грешката не се трупа.
Истинската мрежа се пробва отделно (test_истинската_мрежа — ако моделът е свален)."""
import base64
import io
import math

import numpy as np
import pytest

from core import scan, scan3d

H = 1400.0
ТАВАН = 2640.0
СТАЯ = [(0, 0), (4600, 0), (4600, 3600), (0, 3600)]
Г_СТАЯ = [(0, 0), (5200, 0), (5200, 3400), (2600, 3400), (2600, 4800), (0, 4800)]
ЧОВЕК, ЗАВЪРТАНЕ = (2100.0, 1700.0), 28.0
# мебелите: (x0, y0, x1, y1, височина) — диван, опрян на стената y = 0, и масичка в стаята
ДИВАН = (1300, 0, 3300, 900, 820)
МАСА = (3300, 2100, 4200, 2800, 450)


def към_човека(x, y):
    x, y = x - ЧОВЕК[0], y - ЧОВЕК[1]
    a = math.radians(-ЗАВЪРТАНЕ)
    return x * math.cos(a) - y * math.sin(a), x * math.sin(a) + y * math.cos(a)


def сцена(стая, кутии):
    """Стените като отсечки и кутиите като (център, две оси, полуразмери, височина) — в рамката на човека."""
    стени = [(np.array(към_човека(*стая[i])), np.array(към_човека(*стая[(i + 1) % len(стая)]))) for i in range(len(стая))]
    к = []
    for x0, y0, x1, y1, h in кутии:
        ц = np.array(към_човека((x0 + x1) / 2, (y0 + y1) / 2))
        a = math.radians(-ЗАВЪРТАНЕ)
        u, v = np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])
        к.append((ц, u, v, (x1 - x0) / 2, (y1 - y0) / 2, h))
    return стени, к


def проследи(E, лъчи, стени, кутии):
    """Разстоянието по всеки лъч (параметър t; лъчите са с дълбочина 1 по оста на камерата)."""
    D = лъчи.reshape(-1, 3)
    t = np.full(len(D), np.inf)
    with np.errstate(divide="ignore", invalid="ignore"):
        for z in (0.0, ТАВАН):
            ti = (z - E[2]) / D[:, 2]
            t = np.where((ti > 1e-6) & (ti < t), ti, t)
        стена_t = np.full(len(D), np.inf)
        for p, q in стени:
            e = q - p
            det = D[:, 0] * -e[1] + D[:, 1] * e[0]
            ti = ((p[0] - E[0]) * -e[1] + (p[1] - E[1]) * e[0]) / det
            s = (D[:, 0] * (p[1] - E[1]) - D[:, 1] * (p[0] - E[0])) / det
            става = (ti > 1e-6) & (s >= 0) & (s <= 1)
            стена_t = np.where(става & (ti < стена_t), ti, стена_t)
        t = np.minimum(t, стена_t)
        for ц, u, v, a, b, h in кутии:
            o = np.array([(E[:2] - ц) @ u, (E[:2] - ц) @ v, E[2]])
            d = np.stack([D[:, :2] @ u, D[:, :2] @ v, D[:, 2]], axis=1)
            t1, t2 = (np.array([-a, -b, 0.0]) - o) / d, (np.array([a, b, h]) - o) / d
            вход, изход = np.minimum(t1, t2).max(axis=1), np.maximum(t1, t2).min(axis=1)
            става = (вход < изход) & (вход > 1e-6)
            t = np.where(става & (вход < t), вход, t)
    return t.reshape(лъчи.shape[:2])


def фалшива_мрежа(стени, кутии, шум=0.0, seed=1):
    rng = np.random.default_rng(seed)

    def мрежа(rgb, кадър):
        Hh, W = rgb.shape[:2]
        R = scan3d.матрица(*кадър["angles"])
        f = (max(W, Hh) / 2) / math.tan(math.radians(кадър["зрение"] / 2))
        X, Y = np.meshgrid((np.arange(W) + 0.5 - W / 2) / f, -(np.arange(Hh) + 0.5 - Hh / 2) / f)
        лъчи = X[..., None] * R[:, 0] + Y[..., None] * R[:, 1] - R[:, 2]
        Z = проследи(scan3d.око(R, кадър["h"], кадър["arm"]), лъчи, стени, кутии)
        q = 1000.0 / Z                                    # 1/m
        if шум:
            q = q * (1 + rng.normal(0, шум, q.shape))
        # непознатият мащаб и отместване на мрежата — различни за всеки кадър
        return (q * rng.uniform(1.5, 4.0) + rng.uniform(0.2, 1.0)).astype(np.float32)

    return мрежа


def ъгли(посока, наклон):
    """Телефон, изправен (gamma = 0), гледащ по `посока`° в плана и `наклон`° над хоризонта."""
    return [(посока - 90) % 360, 90 + наклон, 0.0]


def обиколка(облак, с_таван=True):
    кадър = np.full((392, 294, 3), 128, np.uint8)
    кадър[::7, :, 0] = 200
    хванати = {"под": 0, "съседи": 0, "отказ": 0}
    позиции = [(п, -24.0) for п in range(0, 360, 20)] + ([(п, 32.0) for п in range(0, 360, 30)] if с_таван else [])
    for посока, наклон in позиции:
        try:
            р = scan3d.точки_от_кадър(кадър, ъгли(посока, наклон), H, облак=облак)
        except scan3d.ScanError:
            хванати["отказ"] += 1
            continue
        хванати[р["по"]] += 1
        облак.слей(р["P"], р["C"], р["w"])
    return хванати


def дължини(ъгли_):
    return sorted(round(math.dist(ъгли_[i], ъгли_[(i + 1) % len(ъгли_)])) for i in range(len(ъгли_)))


def test_матрицата_съвпада_с_лъча():
    for a, b, g in [(0, 90, 0), (37, 62, 4), (211, 118, -9), (300, 20, 15)]:
        assert np.allclose(-scan3d.матрица(a, b, g)[:, 2], scan.ray(a, b, g), atol=1e-9)


def test_метрите_идват_от_пода(monkeypatch):
    стени, кутии = сцена(СТАЯ, [ДИВАН, МАСА])
    monkeypatch.setattr(scan3d, "дълбочина", фалшива_мрежа(стени, кутии))
    р = scan3d.точки_от_кадър(np.full((392, 294, 3), 90, np.uint8), ъгли(40, -24), H)
    assert р["по"] == "под"
    P = р["P"]
    под = P[P[:, 2] < 60]
    assert len(под) > 2000 and abs(float(np.median(под[:, 2]))) < 8      # подът е на нулата
    assert P[:, 2].max() < ТАВАН + 30


def test_стаята_и_мебелите_от_една_обиколка(monkeypatch):
    стени, кутии = сцена(СТАЯ, [ДИВАН, МАСА])
    monkeypatch.setattr(scan3d, "дълбочина", фалшива_мрежа(стени, кутии, шум=0.01))
    облак = scan3d.Облак(H)
    хванати = обиколка(облак)
    assert хванати["отказ"] == 0 and хванати["съседи"] >= 8, хванати       # кадрите към тавана — по построеното
    покритие = облак.покритие()
    assert min(покритие["low"]) > 0.6, покритие
    о = scan3d.очертание(облак)
    assert len(о["corners"]) == 4, о["corners"]
    for има, трябва in zip(дължини(о["corners"]), [3600, 3600, 4600, 4600]):
        assert abs(има - трябва) < 0.03 * трябва, (има, трябва)
    assert abs(о["ceiling_mm"] - ТАВАН) < 60
    мебели = {m["category"]: m for m in о["furniture"]}
    assert "sofa" in мебели and "coffee_table" in мебели, [(m["category"], m["top"]) for m in о["furniture"]]
    диван = мебели["sofa"]
    assert abs(math.dist(диван["A"], диван["B"]) - 2000) < 160 and abs(диван["top"] - 820) < 80
    assert abs(math.dist(диван["A"], диван["C"]) - 900) < 150            # дълбочината — до стената зад него
    маса = мебели["coffee_table"]
    assert abs(маса["top"] - 450) < 60


def test_г_образна_стая(monkeypatch):
    стени, кутии = сцена(Г_СТАЯ, [])
    monkeypatch.setattr(scan3d, "дълбочина", фалшива_мрежа(стени, кутии, шум=0.01))
    облак = scan3d.Облак(H)
    обиколка(облак)
    о = scan3d.очертание(облак)
    assert len(о["corners"]) == 6, о
    for има, трябва in zip(дължини(о["corners"]), sorted([5200, 3400, 2600, 1400, 2600, 4800])):
        assert abs(има - трябва) < max(120, 0.035 * трябва), (има, трябва)


def test_празното_е_незаснетото(monkeypatch):
    стени, кутии = сцена(СТАЯ, [])
    monkeypatch.setattr(scan3d, "дълбочина", фалшива_мрежа(стени, кутии))
    облак = scan3d.Облак(H)
    кадър = np.full((392, 294, 3), 128, np.uint8)
    for посока in range(0, 180, 20):                       # само половин обиколка
        р = scan3d.точки_от_кадър(кадър, ъгли(посока, -24), H, облак=облак)
        облак.слей(р["P"], р["C"], р["w"])
    ниско = облак.покритие()["low"]
    assert sum(1 for x in ниско if x > 0.5) <= 14 and sum(1 for x in ниско if x < 0.05) >= 8
    with pytest.raises(scan3d.ScanError, match="липсват"):
        scan3d.очертание(облак)
    # парчето за прегледа на живо: само новото след даден момент
    цяло = облак.парче(0)
    assert цяло[:4] == b"DSC1" and len(облак.парче(облак.tick)) == 16


def test_кадър_само_с_таван_без_построено_се_отказва(monkeypatch):
    стени, кутии = сцена(СТАЯ, [])
    monkeypatch.setattr(scan3d, "дълбочина", фалшива_мрежа(стени, кутии))
    with pytest.raises(scan3d.ScanError, match="под"):
        scan3d.точки_от_кадър(np.full((392, 294, 3), 128, np.uint8), ъгли(0, 50), H, облак=scan3d.Облак(H))


def jpeg():
    from PIL import Image

    b = io.BytesIO()
    Image.fromarray(np.full((640, 480, 3), 140, np.uint8)).save(b, "JPEG", quality=70)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def test_от_кадрите_до_проект_на_dometria(tmp_path, monkeypatch):
    """Целият път: кадри → опашка → модел → „Готово“ → Project с мебелите."""
    from core.catalogue import load

    стени, кутии = сцена(СТАЯ, [ДИВАН, МАСА])
    monkeypatch.setattr(scan, "SCANS", tmp_path)
    monkeypatch.setattr(scan3d, "дълбочина", фалшива_мрежа(стени, кутии, шум=0.01))
    s = scan3d.start(7, "Проба", "Дневна", H)
    assert s["auto"]["frames"] == [] and not s["auto"]["ready"] and s["auto"]["room"] is None
    # първо ъглите — горе, при тавана (височината му е въведена); после кадрите
    scan.mark(s["id"], 7, {"step": "ceiling", "ceiling_mm": ТАВАН})
    for x, y in СТАЯ:
        a = scan3d._ъгли_към(*към_човека(x, y), ТАВАН, H, scan.РЪКА_MM)
        scan.mark(s["id"], 7, {"step": "corner", "alpha": a[0], "beta": a[1], "gamma": a[2]})
    стая = scan.mark(s["id"], 7, {"step": "close"})
    assert len(стая["auto"]["room"]["corners"]) == 4 and стая["auto"]["room"]["ceiling"] == ТАВАН
    снимка = jpeg()
    for посока, наклон in [(п, -24.0) for п in range(0, 360, 20)] + [(п, 32.0) for п in range(0, 360, 30)]:
        a = ъгли(посока, наклон)
        scan3d.add_frame(s["id"], 7, {"jpeg": снимка, "alpha": a[0], "beta": a[1], "gamma": a[2]})
    with pytest.raises(KeyError):
        scan3d.add_frame(s["id"], 8, {"jpeg": снимка, "alpha": 0, "beta": 60, "gamma": 0})     # чужд профил
    състояние = scan3d.outline(s["id"], 7)
    assert състояние["auto"]["ok"] == 30 and състояние["auto"]["ready"], състояние["auto"]
    assert състояние["polygon"] and abs(състояние["area_m2"] - 16.56) < 0.05      # стените са от ъглите
    кадри = scan.load(s["id"])["frames"]
    assert all(к["by"] == "стаята" for к in кадри)
    assert len(scan3d.cloud(s["id"], 7, 0)) > 100_000
    assert {f["category"] for f in състояние["furniture"]} >= {"sofa", "coffee_table"}
    # видът се поправя на проверката, калибрирането работи както при ръчното
    project, поставени, _ = scan.to_project(scan.load(s["id"]), load())
    assert len(project.walls) == 4 and abs(project.ceiling_mm - ТАВАН) < 60
    assert len(поставени) >= 2


def test_истинската_мрежа():
    """Depth Anything V2 върху снимка на стая — ако моделът е свален на тази машина."""
    from PIL import Image

    снимки = sorted((scan.ROOT / "tests" / "data").glob("room*.jpg"))
    if not scan3d.МОДЕЛ.exists() or not снимки:
        pytest.skip("няма модел за дълбочина или пробна снимка")
    rgb = np.asarray(Image.open(снимки[0]).convert("RGB"))
    р = scan3d.точки_от_кадър(rgb, ъгли(0, -15), H)
    P = р["P"]
    assert р["по"] == "под" and len(P) > 20_000
    assert float(np.mean(np.abs(P[:, 2]) < 80)) > 0.12       # има истински под на нулата
    assert 1500 < float(np.percentile(np.hypot(P[:, 0], P[:, 1]), 95)) < 12000


def стая_от(ъгли_, таван=ТАВАН):
    точки = [към_човека(*p) for p in ъгли_]
    return {"ъгли": точки, "ъгъл": 0.0, "таван": таван,
            "стени": [(np.array(точки[i]), np.array(точки[(i + 1) % len(точки)])) for i in range(len(точки))]}


def test_отбелязаната_стая_държи_кадъра(monkeypatch):
    """Плотът на бюро прилича на под (равен и хоризонтален) — без стаята мащабът се лъже по него.
    С отбелязаните стени кадърът ляга където трябва, а стените излизат точно върху своите."""
    бюро = (300, 300, 2700, 1700, 750)                       # голям плот точно пред човека
    стени, кутии = сцена(СТАЯ, [бюро])
    monkeypatch.setattr(scan3d, "дълбочина", фалшива_мрежа(стени, кутии, шум=0.01))
    кадър = np.full((392, 294, 3), 128, np.uint8)
    a = ъгли(205, -30)                                       # гледа към бюрото; под почти не се вижда
    р = scan3d.точки_от_кадър(кадър, a, H, стая=стая_от(СТАЯ))
    assert р["по"] == "стаята"
    P = р["P"]
    плот = P[(P[:, 2] > 400) & (P[:, 2] < 1100)]
    assert len(плот) > 3000 and abs(float(np.median(плот[:, 2])) - 750) < 45       # плотът е на своите 75 см
    assert P[:, 2].min() > -1 and P[:, 2].max() < ТАВАН + 1                        # нищо под пода и над тавана


def test_зрителното_поле_и_плаването_се_намират_по_стаята(monkeypatch):
    стени, кутии = сцена(СТАЯ, [ДИВАН])
    истинска = фалшива_мрежа(стени, кутии, шум=0.005)
    # камерата всъщност е с 74°, а жироскопът е избягал с 4° около отвеса
    monkeypatch.setattr(scan3d, "дълбочина", lambda rgb, к: истинска(
        rgb, {**к, "зрение": 74.0, "angles": [к["angles"][0] + 4.0, *к["angles"][1:]]}))
    кадър = np.full((392, 294, 3), 128, np.uint8)
    зрения, отместване = [], []
    for посока in (20, 110, 200, 290):                       # към ъглите на стаята — там се вижда най-добре
        р = scan3d.точки_от_кадър(кадър, ъгли(посока, -5), H, стая=стая_от(СТАЯ) | {"търси_зрение": True, "търси_посока": True})
        зрения.append(р["зрение"])
        отместване.append(р["отместване"])
    assert sorted(зрения)[1] == 74.0 and sorted(зрения)[2] == 74.0, зрения
    assert sorted(отместване)[1] == 4.0, отместване


def test_стаята_се_очертава_сама_от_тавана(tmp_path, monkeypatch):
    """Без нито един посочен ъгъл: формата идва от кадрите към тавана, мащабът — от тези към пода.
    Таванът тук е на 3,00 м (приетото по подразбиране е 2,60) — ако мащабът не се мери, стаята излиза с 25 % по-малка."""
    import sys

    monkeypatch.setattr(sys.modules[__name__], "ТАВАН", 3000.0)
    стени, кутии = сцена(СТАЯ, [ДИВАН, МАСА])
    monkeypatch.setattr(scan, "SCANS", tmp_path)
    monkeypatch.setattr(scan3d, "дълбочина", фалшива_мрежа(стени, кутии, шум=0.01))
    s = scan3d.start(7, "Проба", "Дневна", H)
    снимка = jpeg()

    def кадри(позиции):
        for посока, наклон in позиции:
            a = ъгли(посока, наклон)
            scan3d.add_frame(s["id"], 7, {"jpeg": снимка, "alpha": a[0], "beta": a[1], "gamma": a[2]})
        scan3d._изчакай(s["id"])
        scan3d._опашка.join()

    кадри([(п, 42.0) for п in range(0, 360, 30)])                 # обиколка към тавана
    след_тавана = scan.load(s["id"])
    assert след_тавана.get("room_auto") and scan3d.стая_на(след_тавана) is not None     # очерта се сама, на живо
    assert all(к["by"] == "стаята" for к in след_тавана["frames"]) and след_тавана["epoch"] == 1
    кадри([(п, -24.0) for п in range(0, 360, 20)])                # надолу: мебелите и подът
    състояние = scan3d.outline(s["id"], 7)
    assert len(състояние["polygon"]) == 4
    for има, трябва in zip(sorted(w["length_mm"] for w in състояние["walls"]), [3600, 3600, 4600, 4600]):
        assert abs(има - трябва) < 0.05 * трябва, състояние["walls"]
    assert abs(състояние["ceiling_mm"] - 3000) < 150, състояние["ceiling_mm"]
    assert състояние["auto"]["found"] and состояние_мебели(състояние) >= {"sofa", "coffee_table"}
    assert all(m.get("auto") for m in scan.load(s["id"])["marks"])            # нищо не е посочено на ръка


def состояние_мебели(състояние):
    return {f["category"] for f in състояние["furniture"]}


def test_без_таван_няма_стая(tmp_path, monkeypatch):
    стени, кутии = сцена(СТАЯ, [])
    monkeypatch.setattr(scan, "SCANS", tmp_path)
    monkeypatch.setattr(scan3d, "дълбочина", фалшива_мрежа(стени, кутии))
    s = scan3d.start(7, "Проба", "Дневна", H)
    for посока in range(0, 360, 30):
        a = ъгли(посока, -24.0)
        scan3d.add_frame(s["id"], 7, {"jpeg": jpeg(), "alpha": a[0], "beta": a[1], "gamma": a[2]})
    with pytest.raises(scan3d.ScanError, match="таванът"):
        scan3d.outline(s["id"], 7)


# --- разходка из стаята -----------------------------------------------------------------
def шарка(точки):
    """Цвят на точка от света: случайни плочки по 15 и по 5 см — за да има какво да се разпознава."""
    цвят = np.zeros((*точки.shape[:-1], 3), np.float64)
    for страна, тежест in ((150.0, 0.65), (50.0, 0.35)):
        q = np.floor((точки + 37.3) / страна).astype(np.int64)
        for канал, (a, b, c) in enumerate(((73856093, 19349663, 83492791), (12582917, 4256249, 6291469), (50331653, 24593, 786433))):
            цвят[..., канал] += тежест * (((q[..., 0] * a) ^ (q[..., 1] * b) ^ (q[..., 2] * c)) % 256)
    return цвят.astype(np.uint8)


def снимка_от(E, angles, стени, кутии, W=480, Hh=640, зрение=66.0):
    """Какво вижда камера на място E с тези ъгли — JPEG като от телефона."""
    from PIL import Image

    R = scan3d.матрица(*angles)
    f = (max(W, Hh) / 2) / math.tan(math.radians(зрение / 2))
    X, Y = np.meshgrid((np.arange(W) + 0.5 - W / 2) / f, -(np.arange(Hh) + 0.5 - Hh / 2) / f)
    лъчи = X[..., None] * R[:, 0] + Y[..., None] * R[:, 1] - R[:, 2]
    t = проследи(np.asarray(E, float), лъчи, стени, кутии)
    b = io.BytesIO()
    Image.fromarray(шарка(np.asarray(E, float) + t[..., None] * лъчи)).save(b, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def test_разходка_мястото_се_намира_по_заснетото(tmp_path, monkeypatch):
    """Човекът първо снима от място (стаята се очертава), после се разхожда. Сензорът не казва къде
    е телефонът — намира се от снимката, спрямо вече заснетото; жироскопът междувременно е избягал с 3°."""
    стени, кутии = сцена(СТАЯ, [ДИВАН, МАСА])
    места = {}                                               # ъглите от „сензора“ → (истинско място, истински ъгли)

    def мрежа(rgb, кадър):
        ключ = tuple(round(float(v), 3) for v in кадър["angles"][:3])
        R0 = scan3d.матрица(*кадър["angles"])
        E, истински = места.get(ключ, (scan3d.око(R0, кадър["h"], кадър["arm"]), кадър["angles"]))
        Hh, W = rgb.shape[:2]
        R = scan3d.матрица(*истински)
        f = (max(W, Hh) / 2) / math.tan(math.radians(66.0 / 2))
        X, Y = np.meshgrid((np.arange(W) + 0.5 - W / 2) / f, -(np.arange(Hh) + 0.5 - Hh / 2) / f)
        Z = проследи(np.asarray(E, float), X[..., None] * R[:, 0] + Y[..., None] * R[:, 1] - R[:, 2], стени, кутии)
        return (1000.0 / Z * 2.3 + 0.4).astype(np.float32)

    monkeypatch.setattr(scan, "SCANS", tmp_path)
    monkeypatch.setattr(scan3d, "дълбочина", мрежа)
    s = scan3d.start(7, "Проба", "Дневна", H)
    for посока, наклон in [(п, 38.0) for п in range(0, 360, 30)] + [(п, -24.0) for п in range(0, 360, 20)]:
        a = ъгли(посока, наклон)
        E = scan3d.око(scan3d.матрица(*a), H, scan.РЪКА_MM)
        scan3d.add_frame(s["id"], 7, {"jpeg": снимка_от(E, a, стени, кутии), "alpha": a[0], "beta": a[1], "gamma": a[2]})
    scan3d._опашка.join()
    assert scan3d.стая_на(scan.load(s["id"])) is not None

    диван = np.array([*към_човека(2300, 450), 500.0])        # към него се гледа от различни страни
    истини = []
    for x, y, z in [(900, 300, 1350), (-700, 600, 1500), (500, -500, 1250), (-900, 200, 1450), (1100, -200, 1400)]:
        E = np.array([x, y, z], float)
        към = диван - E
        посока, наклон = math.degrees(math.atan2(към[1], към[0])), math.degrees(math.atan2(към[2], math.hypot(към[0], към[1])))
        истински, от_сензора = ъгли(посока, наклон), ъгли(посока - 3.0, наклон)      # жироскопът изостава с 3°
        места[tuple(round(float(v), 3) for v in от_сензора)] = (E, истински)
        scan3d.add_frame(s["id"], 7, {"jpeg": снимка_от(E, истински, стени, кутии), "walk": True,
                                      "alpha": от_сензора[0], "beta": от_сензора[1], "gamma": от_сензора[2]})
        истини.append(E)
    scan3d._опашка.join()
    кадри = scan.load(s["id"])["frames"][-len(истини):]
    assert all(к["state"] == "ok" and к["by"] == "разходка" for к in кадри), [(к["state"], к.get("why")) for к in кадри]
    q = scan.load(s["id"])
    assert q.get("room_final") and abs(q["lever"] - 1.24) < 0.06              # стаята е уточнена преди разходката
    assert abs(q.get("fov", 66.0) - 66.0) <= 2.0                              # полето на камерата не е изкривено от ръката
    грешки = [float(np.linalg.norm(np.array(к["pos"]) - E)) for к, E in zip(кадри, истини)]
    # опорните точки идват от оценена дълбочина: мястото е вярно до десетина-двайсет сантиметра, не до милиметър
    assert max(грешки) < 200 and sorted(грешки)[2] < 130, грешки
    assert all(-1.5 <= к["dyaw"] <= 5.0 for к in кадри), [к["dyaw"] for к in кадри]
    състояние = scan.state(scan.load(s["id"]))
    assert състояние["auto"]["walk"] == {"tried": 5, "ok": 5, "pos": кадри[-1]["pos"], "last": True}
    обем = scan3d.решетка_на(scan.load(s["id"]))
    assert len(обем.точки()) > 3000
    парче = scan3d.cloud(s["id"], 7, 0)
    assert парче[:4] == b"DSC1" and b"DSV1" in парче
    # кадър към нищо познато (навън през „стената“) не се приема за намерен
    a = ъгли(10, -89.0)
    места[tuple(round(float(v), 3) for v in a)] = (np.array([9000.0, 9000.0, 1400.0]), a)
    scan3d.add_frame(s["id"], 7, {"jpeg": jpeg(), "walk": True, "alpha": a[0], "beta": a[1], "gamma": a[2]})
    scan3d._опашка.join()
    последен = scan.load(s["id"])["frames"][-1]
    assert последен["state"] == "rejected" and "pos" not in последен
    # „Готово“ ползва и обема; мебелите са намерени
    готово = scan3d.outline(s["id"], 7)
    assert "sofa" in {f["category"] for f in готово["furniture"]}
