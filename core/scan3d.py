"""Автоматичният скенер: човекът се върти с телефона, телефонът сам снима, а тук
от кадрите расте 3D модел на стаята — с мебелите, на живо.

Какво дава браузърът и какво не. Камера и наклона на телефона (DeviceOrientation)
— да. Дълбочина и положение в стаята — не (няма LiDAR, ARKit, ARCore). Затова:

1. **Откъде е дълбочината.** От невронна мрежа за дълбочина по една снимка
   (Depth Anything V2 small, Apache-2.0, ONNX на процесора — `vendor/depth/`,
   сваля се с `tools/get_depth_model.py`). Тя дава *относителна обратна*
   дълбочина: вярна е формата, не метрите.
2. **Откъде са метрите.** От пода. Знаем накъде е „надолу“ (гравитацията от
   сензора) и колко високо е телефонът (въвежда го човекът). За всеки пиксел,
   който гледа надолу, знаем колко далеч би бил подът по неговия лъч. Търси се
   правата 1/Z = a·d + b, на която лягат най-много такива пиксели, без нищо да
   остава под пода (`_напасни`). Мебелите и стените са по-близо от пода по
   същия лъч — те са под правата и не я дърпат.
3. **Защо грешката не се трупа.** Всеки кадър се мащабира сам, срещу пода, а
   посоката му идва направо от сензора — няма верига „кадър към кадър“.
   Кадрите без под (към тавана) се мащабират срещу вече построеното в същата
   посока — едно стъпало, не верига.
4. **Какъв е моделът.** Човекът стои на място, значи стаята е „панорама с
   дълбочина“: за всяка посока — една точка (`Облак`, клетка 0,5°). Новите
   кадри допълват празните посоки и се преливат със старите. Празното в
   модела е точно незаснетото — или скритото зад мебел.

Точността е на оценка от снимки, не на лазер: очаквай 3–8 % в дължините, а
стените излизат леко вълнисти. Контурът на стаята се изправя (`очертание`), а
една премерена с ролетка стена оправя мащаба (calibrate в core/scan.py).

Накрая облакът става отбелязвания за core/scan.py (ъгли на стаята, таван,
мебели като кутии) — оттам нататък е същият път към Project и 3D огледа.
"""
from __future__ import annotations

import math
import queue
import struct
import threading
import time

import numpy as np

from core import scan
from core.scan import ScanError

МОДЕЛ = scan.ROOT / "vendor" / "depth" / "da2-small.onnx"
ЗРЕНИЕ = 66.0              # ° по дългата страна на кадъра — основната камера на телефон при видео
ЗРЕНИЯ = (58.0, 62.0, 66.0, 70.0, 74.0, 78.0)   # търси се кое пасва на отбелязаната стая
ВХОД = 392                 # дългата страна, с която кадърът влиза в мрежата (0,5 s на нашия процесор)
ГРАДУСА = 0.5              # клетка на панорамата
ПАН_W, ПАН_H = 720, 320    # 360° × (−80° … +80°)
НАКЛОН_ОТ = -80.0
ДАЛЕЧ_M = 12.0
КАДРИ_НАЙ_МНОГО = 260
НИШКИ = 6


# --- мрежата за дълбочина ----------------------------------------------------------
_onnx = None
_onnx_ключ = threading.Lock()


def _мрежа(rgb: np.ndarray, кадър: dict | None = None) -> np.ndarray:
    """Depth Anything V2: rgb (H, W, 3; страните кратни на 14) → относителна обратна дълбочина (H, W)."""
    global _onnx
    with _onnx_ключ:
        if _onnx is None:
            if not МОДЕЛ.exists():
                raise ScanError("моделът за дълбочина не е инсталиран на сървъра (tools/get_depth_model.py)")
            import onnxruntime as ort

            so = ort.SessionOptions()
            so.intra_op_num_threads = НИШКИ
            _onnx = ort.InferenceSession(str(МОДЕЛ), so, providers=["CPUExecutionProvider"])
    a = rgb.astype(np.float32) / 255
    a = ((a - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]).astype(np.float32).transpose(2, 0, 1)[None]
    return _onnx.run(None, {_onnx.get_inputs()[0].name: a})[0][0]


дълбочина = _мрежа          # тестовете слагат тук своя (точна) дълбочина


# --- геометрията на един кадър -----------------------------------------------------
def матрица(alpha: float, beta: float, gamma: float, screen: float = 0.0) -> np.ndarray:
    """От осите на екрана (x надясно, y нагоре, z към човека) към света (X изток, Y север,
    Z нагоре). W3C: R = Rz(α)·Rx(β)·Ry(γ) е за изправен телефон; при легнал екранът е
    завъртян на `screen`° (screen.orientation.angle) → R·Rz(−screen). Камерата гледа по −z."""
    a, b, g = (math.radians(v) for v in (alpha, beta, gamma))
    ca, sa, cb, sb, cg, sg = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(g), math.sin(g)
    Rz = np.array([[ca, -sa, 0], [sa, ca, 0], [0, 0, 1.0]])
    Rx = np.array([[1.0, 0, 0], [0, cb, -sb], [0, sb, cb]])
    Ry = np.array([[cg, 0, sg], [0, 1.0, 0], [-sg, 0, cg]])
    R = Rz @ Rx @ Ry
    if screen:
        o = math.radians(-screen)
        R = R @ np.array([[math.cos(o), -math.sin(o), 0], [math.sin(o), math.cos(o), 0], [0, 0, 1.0]])
    return R


def око(R: np.ndarray, h: float, arm: float) -> np.ndarray:
    """Къде е камерата: на една ръка пред оста, около която човекът се върти (както в core/scan.py)."""
    ос = -R[:, 2]
    гор = math.hypot(ос[0], ос[1])
    if гор > 0.3:
        e = ос[:2] / гор
    else:                                              # гледа почти отвесно: посоката е по горния ръб на телефона
        връх = R[:, 1] * (1.0 if ос[2] < 0 else -1.0)
        n = math.hypot(връх[0], връх[1])
        e = връх[:2] / n if n > 1e-6 else np.array([1.0, 0.0])
    return np.array([arm * e[0], arm * e[1], h])


def _напасни(d_s, q_s, d_b, q_b, rng):
    """Правата q = a·d + b (q = 1/Z в 1/m, d — изходът на мрежата).

    S са пикселите, гледащи надолу, с q „ако е под“: истинският под лежи на правата,
    всичко друго е по-близо (под нея). Под пода няма нищо — такива точки се наказват.
    B са двойки с позната дълбочина от вече построеното (двустранен шум)."""
    D = np.concatenate([d_s, d_b]).astype(np.float32)
    Q = np.concatenate([q_s, q_b]).astype(np.float32)
    ns = len(d_s)
    if len(D) < 150:
        return None
    K = 400
    i, j = rng.integers(0, len(D), K), rng.integers(0, len(D), K)
    разлика = D[i] - D[j]
    става = np.abs(разлика) > 0.03
    if not става.any():
        return None
    i, j, разлика = i[става], j[става], разлика[става]
    a = (Q[i] - Q[j]) / разлика
    b = Q[i] - a * D[i]
    става = a > 1e-3
    if not става.any():
        return None
    a, b = a[става], b[става]
    отн = (a[:, None] * D[None, :] + b[:, None] - Q[None, :]) / Q[None, :]
    вътре = np.abs(отн) < 0.05
    точки = вътре[:, :ns].sum(1) + 2.0 * вътре[:, ns:].sum(1) - (отн[:, :ns] < -0.10).sum(1)
    най = int(np.argmax(точки))
    a0, b0 = float(a[най]), float(b[най])
    for _ in range(2):                                  # уточняване с най-малки квадрати по своите
        отн = (a0 * D + b0 - Q) / Q
        свои = np.abs(отн) < 0.05
        if свои.sum() < 30:
            break
        тегло = np.where(np.arange(len(D)) < ns, 1.0, 2.0)[свои] / Q[свои]      # относителна грешка
        A = np.stack([D[свои], np.ones(свои.sum())], axis=1) * тегло[:, None]
        (a1, b1), *_ = np.linalg.lstsq(A, Q[свои] * тегло, rcond=None)
        if a1 <= 1e-3:
            break
        a0, b0 = float(a1), float(b1)
    отн = (a0 * D + b0 - Q) / Q
    свои = np.abs(отн) < 0.05
    под, съседи = свои[:ns], свои[ns:]
    размах = float(np.ptp(np.percentile(D[свои], [5, 95]))) if свои.sum() > 20 else 0.0
    return {"a": a0, "b": b0, "под": int(под.sum()), "съседи": int(съседи.sum()), "размах": размах}


def _стая_q(E, лъчи, стая: dict) -> np.ndarray:
    """Колко далеч е отбелязаната стая (под, стени, таван) по всеки лъч — като 1/Z в 1/m; 0 = не се знае."""
    D = лъчи.reshape(-1, 3)
    таван = стая.get("таван")
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(D[:, 2] < -1e-6, -E[2] / D[:, 2], np.inf)
        if таван:
            t = np.where(D[:, 2] > 1e-6, (таван - E[2]) / D[:, 2], t)
        стена = np.full(len(D), np.inf)
        for p, q in стая["стени"]:
            e = q - p
            det = D[:, 0] * -e[1] + D[:, 1] * e[0]
            ti = ((p[0] - E[0]) * -e[1] + (p[1] - E[1]) * e[0]) / det
            по = (D[:, 0] * (p[1] - E[1]) - D[:, 1] * (p[0] - E[0])) / det
            стена = np.where((ti > 1e-6) & (по >= 0) & (по <= 1) & (ti < стена), ti, стена)
        if not таван:                                   # без измерен таван горната част на стените не се знае
            стена = np.where(E[2] + стена * D[:, 2] > 2300, np.inf, стена)
        t = np.minimum(t, стена)
        q = np.where(np.isfinite(t) & (t > 50), 1000.0 / t, 0.0)
    return q.reshape(лъчи.shape[:2])


def подготви(rgb: np.ndarray, сведения: dict | None = None):
    """Кадърът, умален за мрежата, и дълбочината му (относителна обратна, 99-ият процентил = 1)."""
    from PIL import Image

    H0, W0 = rgb.shape[:2]
    k = ВХОД / max(H0, W0)
    W, H = max(14, round(W0 * k / 14) * 14), max(14, round(H0 * k / 14) * 14)
    малък = np.asarray(Image.fromarray(rgb).resize((W, H), Image.BICUBIC)) if (W, H) != (W0, H0) else rgb
    d = np.asarray(дълбочина(малък, сведения or {}), dtype=np.float32)
    if d.shape != (H, W):
        d = np.asarray(Image.fromarray(d).resize((W, H), Image.BILINEAR))
    if not np.isfinite(d).all():
        raise ScanError("мрежата за дълбочина върна невалиден кадър")
    return малък, d / max(float(np.percentile(d, 99)), 1e-6)


def _лъчи(форма, angles, зрение: float, h: float, arm: float):
    """Лъчите на пикселите (дълбочина 1 по оста на камерата) и окото."""
    H, W = форма
    R = матрица(*angles)
    f = (max(W, H) / 2) / math.tan(math.radians(зрение / 2))
    X, Y = np.meshgrid((np.arange(W) + 0.5 - W / 2) / f, -(np.arange(H) + 0.5 - H / 2) / f)
    return X[..., None] * R[:, 0] + Y[..., None] * R[:, 1] - R[:, 2], око(R, h, arm)


ГОРЕ_ДЯЛ, ДОЛУ_ДЯЛ = 0.45, 0.28    # толкова от пикселите нагоре/надолу да лягат на тавана/пода, за да му се вярва


def опори(d: np.ndarray, angles, h: float, arm: float, зрение: float = ЗРЕНИЕ) -> dict:
    """Двете хоризонтални равнини, за които кадърът може да се хване.

    „up“ — таванът: за пиксел нагоре 1/t = D_z, ако разстоянията се мерят в „таван − телефон“
    (височината на тавана не се знае, но формата на стаята — да). „down“ — подът, в метри.
    Връща {име: [a, b, дял на пикселите върху равнината]}. Таванът почти не се закрива от
    мебели, а най-високата равнина няма с какво да се сбърка; подът се бърка с плот на маса."""
    D, _ = _лъчи(d.shape, angles, зрение, h, arm)
    наклон = D[..., 2] / np.linalg.norm(D, axis=2)
    rng = np.random.default_rng(0)
    празно = np.zeros(0, np.float32)
    изход = {}
    праг = math.sin(math.radians(8))
    for име, маска, цел in (("up", наклон > праг, D[..., 2]), ("down", наклон < -праг, -D[..., 2] / (h / 1000))):
        n = int(маска.sum())
        if n < 0.05 * d.size:
            continue
        кои = rng.choice(n, min(5000, n), replace=False)
        г = _напасни(d[маска][кои], цел[маска][кои], празно, празно, rng)
        if г is not None and г["размах"] > 0.05:
            изход[име] = [round(г["a"], 5), round(г["b"], 5), round(г["под"] / len(кои), 3)]
    return изход


def точки_от_кадър(rgb: np.ndarray, angles, h: float, arm: float = scan.РЪКА_MM, зрение: float = ЗРЕНИЕ,
                   облак: "Облак | None" = None, rng=None, стая: dict | None = None,
                   готова=None, права=None, позиция=None, цели: bool = False) -> dict:
    """Един кадър → точки в света (мм; подът е Z = 0, човекът е над началото).

    Връща P (n, 3), C (n, 3; цвят), w (n; тегло — близо до средата на кадъра е по-сигурно)
    и какво е държало мащаба. ScanError — когато кадърът няма за какво да се хване.
    `готова` — (умаленият кадър, дълбочината) от по-рано, за да не се пуска мрежата пак;
    `права` — (a, b, име): мащабът вече е решен другаде (1/Z в 1/m = a·d + b);
    `позиция` — къде е камерата (мм), когато човекът не е на оста си (core/scan_walk.py);
    `цели` — върни и картата на всички пиксели: "карта" (H, W, 3) и "валидни" (H, W)."""
    rng = rng or np.random.default_rng(0)
    H0, W0 = rgb.shape[:2]
    малък, d = готова if готова is not None else подготви(rgb, {"angles": list(angles), "h": h, "arm": arm, "зрение": зрение})
    H, W = d.shape

    def гледка(отместване=0.0, зр=зрение, през=1):
        R = матрица(angles[0] + отместване, *angles[1:])
        f0 = (max(W0, H0) / 2) / math.tan(math.radians(зр / 2))
        fx, fy = f0 * W / W0, f0 * H / H0
        X, Y = np.meshgrid((np.arange(0, W, през) + 0.5 - W / 2) / fx, -(np.arange(0, H, през) + 0.5 - H / 2) / fy)
        къде = око(R, h, arm) if позиция is None else np.asarray(позиция, dtype=np.float64)
        return R, fx, fy, X, Y, X[..., None] * R[:, 0] + Y[..., None] * R[:, 1] - R[:, 2], къде   # дълбочина 1 по оста

    избрано = {"отместване": 0.0, "зрение": зрение}
    празно = np.zeros(0, np.float32)
    върху_стая = None                                    # кои пиксели лежат на стена, под или таван (точни)
    if стая is not None:
        # Стаята е отбелязана: за всеки пиксел се знае колко далеч са стената, подът или таванът.
        # Те лежат на правата; мебелите са по-близо. Отвъд стените няма нищо.
        рядък = d[::4, ::4].ravel()

        def проба(отм, зр):
            *_, л, E_ = гледка(отм, зр, 4)
            q = _стая_q(E_, л, стая).ravel()
            има = q > 0
            if има.sum() < 150:
                return 0, None, 0
            г_ = _напасни(рядък[има], q[има], празно, празно, np.random.default_rng(0))
            if г_ is None:
                return 0, None, int(има.sum())
            # колко пиксела лягат плътно (2 %) върху стаята — това различава зрителното поле и посоката;
            # по-широкото „свои“ (5 %) почти не ги усеща, защото правата поема разликата
            г_["плътно"] = int((np.abs((г_["a"] * рядък[има] + г_["b"] - q[има]) / q[има]) < 0.02).sum())
            return г_["плътно"], г_, int(има.sum())

        основа = float(стая.get("отместване", 0.0))
        най = (*проба(основа, зрение), основа, зрение)
        праг = 1.05 * най[0]                             # без ясна полза остава приетото
        # Търсенето е изключено в работа: върху истински кадри (iPhone, 13.11.2026) прилягането почти
        # не различава зрителните полета и избираше крайното. Остава за проби и за теста със синтетика.
        for зр in (ЗРЕНИЯ if стая.get("търси_зрение") else (зрение,)):
            for стъпка in ((-4.0, -2.0, 0.0, 2.0, 4.0) if стая.get("търси_посока") else (0.0,)):
                if (зр, стъпка) == (зрение, 0.0):
                    continue
                р_ = проба(основа + стъпка, зр)
                if р_[0] > max(праг, най[0]):
                    най = (*р_, основа + стъпка, зр)
        _, г, брой, отм, зр = най
        свои = г["под"] if г else 0
        if г is None or свои < max(150, 0.12 * брой) or г["размах"] < 0.04:
            raise ScanError("кадърът не съвпадна с отбелязаната стая — стойте на мястото, от което посочихте ъглите")
        избрано = {"отместване": отм, "зрение": зр}
        R, fx, fy, X, Y, лъчи, E = гледка(отм, зр)
        q_стая = _стая_q(E, лъчи, стая)
        обратна = г["a"] * d + г["b"]
        # Каквото е до стената, пода или тавана — или уж отвъд тях — ляга точно върху тях. Мрежата
        # не е точна до процент: по гола стена оставя петна „малко пред нея“. Мебел е само
        # свързано парче, което е ясно по-близо (над 12 %) и е достатъчно голямо; останалото е стена.
        from scipy import ndimage

        пред = (q_стая > 0) & (обратна >= q_стая * 1.12)
        пред = ndimage.binary_opening(пред, structure=np.ones((5, 5), bool))
        парчета, брой_парчета = ndimage.label(пред)
        if брой_парчета:
            големи = np.flatnonzero(np.bincount(парчета.ravel()) >= 0.004 * пред.size)
            пред = np.isin(парчета, големи[големи > 0])
        пред = ndimage.binary_dilation(пред, structure=np.ones((3, 3), bool)) & (обратна >= q_стая * 1.04)
        върху_стая = (q_стая > 0) & ~пред
        обратна = np.where(върху_стая, q_стая, обратна)
        по = "стаята"
    elif права is not None:
        R, fx, fy, X, Y, лъчи, E = гледка()
        г = {"a": float(права[0]), "b": float(права[1]), "под": 0, "съседи": 0}
        обратна = г["a"] * d + г["b"]
        по = права[2]
    else:
        R, fx, fy, X, Y, лъчи, E = гледка()
        # пикселите, които гледат поне 8° надолу: колко далеч би бил подът по техния лъч
        надолу = лъчи[..., 2] / np.linalg.norm(лъчи, axis=2) < -math.sin(math.radians(8))
        ds, qs = d[надолу], -лъчи[..., 2][надолу] / (h / 1000)
        if len(ds) > 5000:
            избор = rng.choice(len(ds), 5000, replace=False)
            ds, qs = ds[избор], qs[избор]
        db, qb = облак.познати(R, E, fx, fy, d) if облак is not None else (празно, празно)
        if len(db) > 3000:
            избор = rng.choice(len(db), 3000, replace=False)
            db, qb = db[избор], qb[избор]
        г = _напасни(ds, qs, db, qb, rng)
        по_пода = г is not None and г["под"] >= max(150, 0.04 * len(ds)) and г["размах"] > 0.06
        по_съседи = г is not None and г["съседи"] >= 250 and г["размах"] > 0.04
        if not (по_пода or по_съседи):
            raise ScanError("в кадъра не се вижда под — наклонете телефона леко надолу" if len(db) < 250 or not len(ds)
                            else "кадърът не се хвана за пода — повторете тук по-бавно")
        обратна = г["a"] * d + г["b"]
        по = "под" if по_пода else "съседи"
    добри = обратна > 1 / ДАЛЕЧ_M
    Z = 1000.0 / np.maximum(обратна, 1e-6)
    лог = np.log(Z)
    ръб = np.zeros_like(добри)                                                   # висящи точки по ръбовете на предметите
    скок_x, скок_y = np.abs(np.diff(лог, axis=1)) > 0.05, np.abs(np.diff(лог, axis=0)) > 0.05
    ръб[:, 1:] |= скок_x
    ръб[:, :-1] |= скок_x
    ръб[1:, :] |= скок_y
    ръб[:-1, :] |= скок_y
    P = E + Z[..., None] * лъчи
    добри &= ~ръб & (P[..., 2] > -150) & (P[..., 2] < 4500)
    радиус = np.hypot(X * fx / (W / 2), Y * fy / (H / 2)) / math.sqrt(2)
    w = np.clip(1 - радиус ** 2, 0.05, 1.0)
    return {"P": P[добри].astype(np.float32), "C": малък[добри], "w": w[добри].astype(np.float32),
            "под": г["под"], "съседи": г["съседи"], "a": г["a"], "b": г["b"], "по": по, **избрано,
            **({"карта": P.astype(np.float32), "валидни": добри, "око": E,
                "повърхност": върху_стая if върху_стая is not None else np.zeros_like(добри)} if цели else {})}


# --- панорамата с дълбочина ---------------------------------------------------------
class Облак:
    """За всяка посока от мястото на човека — една точка с цвят. Клетка ГРАДУСА°."""

    def __init__(self, h: float):
        n = ПАН_W * ПАН_H
        self.h = float(h)
        self.P = np.zeros((n, 3), np.float32)
        self.C = np.zeros((n, 3), np.uint8)
        self.Wt = np.zeros(n, np.float32)              # 0 — празна клетка
        self.T = np.zeros(n, np.uint32)                # кога е сменена последно (за парчетата на живо)
        self.tick = 0
        self.ключ = threading.Lock()

    def _клетки(self, P):
        v = P - np.array([0.0, 0.0, self.h], np.float32)
        колона = np.floor((np.degrees(np.arctan2(v[:, 1], v[:, 0])) + 180.0) / ГРАДУСА).astype(np.int64) % ПАН_W
        ред = np.floor((np.degrees(np.arctan2(v[:, 2], np.hypot(v[:, 0], v[:, 1]))) - НАКЛОН_ОТ) / ГРАДУСА).astype(np.int64)
        return ред * ПАН_W + колона, (ред >= 0) & (ред < ПАН_H), np.linalg.norm(v, axis=1)

    def слей(self, P, C, w) -> int:
        """Точките от един кадър влизат в панорамата. Връща колко клетки са се променили."""
        клетка, става, _ = self._клетки(P)
        P, C, w, клетка = P[става], C[става].astype(np.float32), w[става], клетка[става]
        if not len(P):
            return 0
        n = ПАН_W * ПАН_H
        сума_w = np.bincount(клетка, w, n)
        има = np.flatnonzero(сума_w > 0)
        нов_P = np.stack([np.bincount(клетка, w * P[:, i], n)[има] / сума_w[има] for i in range(3)], axis=1)
        нов_C = np.stack([np.bincount(клетка, w * C[:, i], n)[има] / сума_w[има] for i in range(3)], axis=1)
        нов_w = np.bincount(клетка, w * w, n)[има] / сума_w[има]
        O = np.array([0.0, 0.0, self.h])
        with self.ключ:
            стар_w = self.Wt[има]
            празни = стар_w == 0
            р_стар, р_нов = np.linalg.norm(self.P[има] - O, axis=1), np.linalg.norm(нов_P - O, axis=1)
            същото = ~празни & (np.abs(р_нов - р_стар) < 0.10 * np.maximum(р_стар, 1))
            дял = np.where(празни, 1.0, np.where(същото, нов_w / (стар_w + нов_w + 1e-9),
                                                 (нов_w > стар_w).astype(np.float64)))
            сменени = дял > 0.02
            if not сменени.any():
                return 0
            кои, дял = има[сменени], дял[сменени][:, None]
            self.P[кои] = (self.P[кои] * (1 - дял) + нов_P[сменени] * дял).astype(np.float32)
            self.C[кои] = np.clip(self.C[кои] * (1 - дял) + нов_C[сменени] * дял, 0, 255).astype(np.uint8)
            self.Wt[кои] = np.maximum(self.Wt[кои], нов_w[сменени])
            self.tick += 1
            self.T[кои] = self.tick
            return int(len(кои))

    def познати(self, R, E, fx, fy, d):
        """Вече построеното, видяно от новия кадър: (изходът на мрежата в пиксела, 1/Z в 1/m)."""
        H, W = d.shape
        with self.ключ:
            кои = np.flatnonzero(self.Wt > 0.15)
            точки = self.P[кои].astype(np.float64)
        if len(кои) < 400:
            return np.zeros(0, np.float32), np.zeros(0, np.float32)
        X = (точки - E) @ R                                                     # в осите на телефона
        Zc = -X[:, 2]
        пред = Zc > 300
        u = W / 2 + fx * X[:, 0] / np.where(пред, Zc, 1)
        v = H / 2 - fy * X[:, 1] / np.where(пред, Zc, 1)
        пред &= (u >= 1) & (u < W - 1) & (v >= 1) & (v < H - 1)
        return d[v[пред].astype(int), u[пред].astype(int)], (1000.0 / Zc[пред]).astype(np.float32)

    def парче(self, since: int) -> bytes:
        """Клетките, сменени след `since`, за телефона и компютъра:
        'DSC1', tick u32, W u16, H u16, n u32 | клетка u32[n] | x,y,z i16[3n] (мм) | r,g,b u8[3n]."""
        with self.ключ:
            кои = np.flatnonzero(self.T > since).astype(np.uint32)
            xyz = np.clip(np.rint(self.P[кои]), -32000, 32000).astype("<i2")
            цвят = self.C[кои].copy()
            tick = self.tick
        return (b"DSC1" + struct.pack("<IHHI", tick, ПАН_W, ПАН_H, len(кои)) + кои.astype("<u4").tobytes()
                + xyz.tobytes() + цвят.tobytes())

    def покритие(self) -> dict:
        """Колко е заснето в 24 сектора по 15°: долният пояс (под и стени) и горният (към тавана)."""
        with self.ключ:
            пълни = (self.Wt > 0).reshape(ПАН_H, ПАН_W)

        def пояс(от, до):
            r0, r1 = int((от - НАКЛОН_ОТ) / ГРАДУСА), int((до - НАКЛОН_ОТ) / ГРАДУСА)
            return [round(float(x), 2) for x in пълни[r0:r1].reshape(r1 - r0, 24, ПАН_W // 24).mean(axis=(0, 2))]

        return {"low": пояс(-35, 8), "high": пояс(18, 45)}

    def запази(self, път) -> None:
        with self.ключ:
            np.savez(път, P=self.P, C=self.C, Wt=self.Wt, T=self.T, tick=self.tick, h=self.h)

    @classmethod
    def зареди(cls, път) -> "Облак":
        with np.load(път) as f:
            о = cls(float(f["h"]))
            о.P, о.C, о.Wt, о.T, о.tick = f["P"], f["C"], f["Wt"], f["T"], int(f["tick"])
        return о


# --- от облака към стая -------------------------------------------------------------
def _ъгли_към(x: float, y: float, z: float, h: float, arm: float) -> list[float]:
    """Ъглите на телефона, при които кръстчето би сочило точката — обратното на scan.floor_point."""
    r = math.hypot(x, y)
    ex, ey = (x / r, y / r) if r > 1e-6 else (1.0, 0.0)
    гор = max(r - arm, 60.0)
    dx, dy, dz = ex * гор, ey * гор, z - h
    n = math.sqrt(dx * dx + dy * dy + dz * dz)
    return [math.degrees(math.atan2(-dx, dy)) % 360, math.degrees(math.acos(max(-1.0, min(1.0, -dz / n)))), 0.0]


def _поредици(етикети) -> list[tuple[int, int, int]]:
    """Кръгови поредици от еднакви етикети: (начало, дължина, етикет)."""
    n = len(етикети)
    граници = [i for i in range(n) if етикети[i] != етикети[i - 1]]
    if not граници:
        return [(0, n, int(етикети[0]))]
    return [(g, (граници[(k + 1) % len(граници)] - g) % n or n, int(етикети[g])) for k, g in enumerate(граници)]


def _раздели(стойности, праг=400.0, най_малко=8) -> list[tuple[int, int]]:
    """Една поредица по една стена може да крие стъпало (чупка, чиято свързваща стена не се вижда)."""
    n = len(стойности)
    най, къде = 0.0, None
    for i in range(най_малко, n - най_малко + 1):
        разлика = abs(float(np.median(стойности[:i])) - float(np.median(стойности[i:])))
        if разлика > най:
            най, къде = разлика, i
    if къде is None or най < праг:
        return [(0, n)]
    return _раздели(стойности[:къде], праг, най_малко) + [(a + къде, b + къде) for a, b in
                                                          _раздели(стойности[къде:], праг, най_малко)]


def _контур(рад, бележки: list) -> tuple[list, np.ndarray]:
    """От „колко далеч е стената във всяка посока“ (360 стойности, мм) → ъглите на стаята в рамка,
    завъртяна по стените, и самото завъртане. Стаите са под прав ъгъл; видяното през врата се прибира."""
    from shapely.geometry import Polygon

    посока = np.radians(np.arange(360) - 180 + 0.5)
    точки = np.stack([рад * np.cos(посока), рад * np.sin(посока)], axis=1)

    # главната посока на стените (стаите са под прав ъгъл) и завъртане към нея
    t = np.roll(точки, -3, axis=0) - np.roll(точки, 3, axis=0)
    ъгъл4 = 4 * np.arctan2(t[:, 1], t[:, 0])
    тегло = np.hypot(t[:, 0], t[:, 1])
    кошове = np.floor((ъгъл4 % (2 * np.pi)) / (2 * np.pi) * 45).astype(int) % 45
    хист = np.bincount(кошове, тегло, 45)
    хист = хист + np.roll(хист, 1) + np.roll(хист, -1)
    връх = (int(np.argmax(хист)) + 0.5) / 45 * 2 * np.pi
    близо = np.cos(ъгъл4 - връх) > math.cos(math.radians(40))                   # ±10° около върха
    theta = math.atan2(float((тегло * np.sin(ъгъл4))[близо].sum()), float((тегло * np.cos(ъгъл4))[близо].sum())) / 4
    c, s = math.cos(-theta), math.sin(-theta)
    завърти = np.array([[c, -s], [s, c]])
    т = точки @ завърти.T
    tt = t @ завърти.T

    # рамката на стаята: от всяка страна — най-далечната стена, която се вижда в достатъчно
    # посоки. През отворена врата или прозорец се вижда далеч, но в малко посоки.
    по_y = np.abs(tt[:, 0]) >= np.abs(tt[:, 1])          # посоката лежи на стена „y = const“

    def страна(ос, знак):
        стойности = знак * т[(по_y if ос == 1 else ~по_y) & (знак * т[:, ос] > 200), ос]
        if len(стойности) < 8:
            return знак * float(np.percentile(знак * т[:, ос], 90))
        брой = np.bincount((стойности // 100).astype(int))
        гладки = np.convolve(брой, np.ones(3), mode="same")
        върхове = [i for i in range(len(гладки)) if гладки[i] >= 8 and гладки[i] == гладки[max(0, i - 2):i + 3].max()]
        if not върхове:
            return знак * float(np.median(стойности))
        праг = 0.5 * max(гладки[i] for i in върхове)
        i = max(i for i in върхове if гладки[i] >= праг)
        return знак * float(np.median(стойности[np.abs(стойности - (i * 100 + 50)) <= 150]))

    x0, x1, y0, y1 = страна(0, -1), страна(0, 1), страна(1, -1), страна(1, 1)
    # видяното отвъд рамката се прибира по лъча до нея
    свий = np.minimum(1.0, np.minimum(np.where(т[:, 0] > 0, x1 + 250, x0 - 250) / np.where(т[:, 0] == 0, 1, т[:, 0]),
                                      np.where(т[:, 1] > 0, y1 + 250, y0 - 250) / np.where(т[:, 1] == 0, 1, т[:, 1])))
    навън = свий < 1.0
    if навън.any():
        до_рамката = np.minimum(np.where(т[:, 0] > 0, x1, x0) / np.where(т[:, 0] == 0, 1, т[:, 0]),
                                np.where(т[:, 1] > 0, y1, y0) / np.where(т[:, 1] == 0, 1, т[:, 1]))
        т = np.where(навън[:, None], т * до_рамката[:, None], т)
        tt = np.roll(т, -3, axis=0) - np.roll(т, 3, axis=0)
        if навън.sum() > 12:
            бележки.append("през отворена врата или прозорец се вижда извън стаята — стената там е затворена по права")

    def правоъгълник():
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]

    # всяка посока е по стена „x = const“ (0) или „y = const“ (1); кратките поредици са шум
    етикети = (np.abs(tt[:, 0]) >= np.abs(tt[:, 1])).astype(int)
    етикети = (np.stack([np.roll(етикети, s) for s in range(-4, 5)]).sum(axis=0) >= 5).astype(int)
    for _ in range(60):
        поредици = _поредици(етикети)
        къси = [p for p in поредици if p[1] < 8]
        if len(поредици) <= 2 or not къси:
            break
        начало, дължина, ет = min(къси, key=lambda p: p[1])
        етикети[(начало + np.arange(дължина)) % 360] = 1 - ет
    ъгли = None
    поредици = _поредици(етикети)
    if len(поредици) >= 2:
        отсечки = []                                    # (етикет, стойност, първа точка, последна точка)
        for начало, дължина, ет in поредици:
            кои = (начало + np.arange(дължина)) % 360
            стойности = т[кои, ет]
            for a, b in _раздели(стойности):
                отсечки.append((ет, float(np.median(стойности[a:b])), т[кои[a]], т[кои[b - 1]]))
        if len(отсечки) >= 4:
            ъгли = []
            for i, (ет, ст, _, край) in enumerate(отсечки):
                ет2, ст2, първа, _ = отсечки[(i + 1) % len(отсечки)]
                if ет != ет2:
                    ъгли.append((ст, ст2) if ет == 0 else (ст2, ст))
                else:                                   # стъпало: две успоредни стени една след друга
                    през = float((край[1 - ет] + първа[1 - ет]) / 2)
                    ъгли += [(ст, през), (ст2, през)] if ет == 0 else [(през, ст), (през, ст2)]
            ъгли = [p for i, p in enumerate(ъгли) if math.dist(p, ъгли[i - 1]) > 80]
            многоъгълник = Polygon(ъгли) if len(ъгли) >= 4 else None
            if многоъгълник is None or not многоъгълник.is_valid or многоъгълник.area < 1.5e6 or len(ъгли) > 16:
                ъгли = None
    if ъгли is None:
        ъгли = правоъгълник()
        бележки.append("стаята е приближена с правоъгълник — проверете дължините на стените")
    if Polygon(ъгли).area < 1.5e6:
        raise ScanError("стаята излезе под 1,5 м² — заснемете я пак, с телефона наклонен леко надолу")
    if Polygon(ъгли).exterior.is_ccw is False:
        ъгли = ъгли[::-1]
    return ъгли, завърти


def очертание(облак: Облак) -> dict:
    """Контурът на стаята (в мм, спрямо човека), таванът и мебелите — от панорамата."""
    from shapely.geometry import Polygon

    h = облак.h
    with облак.ключ:
        пълни = np.flatnonzero(облак.Wt > 0)
        P = облак.P[пълни].astype(np.float64)
    if len(P) < 3000:
        raise ScanError("заснето е твърде малко — завъртете се бавно на място, докато моделът се запълни")
    наклон = (пълни // ПАН_W + 0.5) * ГРАДУСА + НАКЛОН_ОТ
    бележки = []

    # таванът: най-населената височина сред точките, гледани нагоре
    таван = None
    горе = P[(наклон > 22) & (P[:, 2] > 1900), 2]
    if len(горе) >= 300:
        брой, ръбове = np.histogram(горе, bins=np.arange(1900, 4540, 40))
        i = int(np.argmax(брой))
        около = горе[np.abs(горе - (ръбове[i] + 20)) < 80]
        if len(около) >= 0.25 * len(горе):
            таван = float(np.median(около))
    if таван is None:
        бележки.append("таванът не е заснет — приета е височина 2,60 м; поправете я, ако е друга")

    # стените: най-далечното във всяка посока, на височина над мебелите
    лента = (P[:, 2] > 1100) & (P[:, 2] < (min(2100.0, таван - 150) if таван else 2000.0))
    Q = P[лента]
    кош = np.floor(np.degrees(np.arctan2(Q[:, 1], Q[:, 0])) + 180).astype(int) % 360
    разст = np.hypot(Q[:, 0], Q[:, 1])
    ред = np.argsort(кош, kind="stable")
    кош, разст = кош[ред], разст[ред]
    от = np.searchsorted(кош, np.arange(361))
    рад = np.array([np.median(разст[от[i]:от[i + 1]]) if от[i + 1] - от[i] >= 3 else np.nan for i in range(360)])
    липсват = int(np.isnan(рад).sum())
    if липсват > 50:
        raise ScanError(f"не е заснета цялата стая — липсват около {липсват}° от обиколката; "
                        "завъртете се към празното в модела")
    има = np.flatnonzero(~np.isnan(рад))
    рад = np.interp(np.arange(360), има, рад[има], period=360)
    рад = np.median(np.stack([np.roll(рад, s) for s in range(-2, 3)]), axis=0)
    ъгли, завърти = _контур(рад, бележки)

    мебели = _мебели(P, ъгли, завърти, h, таван)
    назад = завърти.T                                    # обратно в рамката на човека
    def върни(p):
        v = np.array(p) @ назад.T
        return float(v[0]), float(v[1])

    return {"corners": [върни(p) for p in ъгли], "ceiling_mm": таван,
            "furniture": [{**m, **{k: върни(m[k]) for k in ("A", "B", "C") if m.get(k) is not None}} for m in мебели],
            "notes": бележки}


def _вид(w: float, d: float | None, t: float) -> str:
    """Груба догадка за вида по размерите — човекът я поправя на екрана за проверка."""
    дълга, къса = max(w, d or 0), min(w, d or w)
    if t >= 1500:
        return "wardrobe" if w >= 800 else "cabinet"
    if t >= 950:
        return "cabinet"
    if d and дълга >= 1800 and къса >= 1300:
        return "bed"
    if w >= 1300 and t >= 600:
        return "sofa"
    if t < 560:
        return "coffee_table" if w >= 600 else "nightstand"
    if w >= 1000:
        return "dining_table" if (d or 0) >= 750 else "desk"
    return "armchair" if w >= 700 else "chair"


def _мебели(P, ъгли, завърти, h: float, таван: float | None) -> list[dict]:
    """Купчините точки вътре в стаята, над пода и под тавана → кутии (в завъртяната рамка)."""
    import shapely
    from scipy import ndimage
    from shapely.geometry import Point, Polygon

    стая = Polygon(ъгли)
    вътре = стая.buffer(-220)                          # стените от снимки са вълнисти с десетина сантиметра
    if вътре.is_empty:
        return []
    кои = (P[:, 2] > 250) & (P[:, 2] < min(2200.0, (таван or 2600.0) - 250))
    xy, z = P[кои, :2] @ завърти.T, P[кои, 2]
    в = shapely.contains_xy(вътре, xy[:, 0], xy[:, 1])
    xy, z = xy[в], z[в]
    if len(xy) < 60:
        return []
    стъпка = 60.0
    x0, y0 = xy.min(axis=0)
    ix, iy = ((xy[:, 0] - x0) // стъпка).astype(int), ((xy[:, 1] - y0) // стъпка).astype(int)
    брой = np.zeros((iy.max() + 1, ix.max() + 1), int)
    np.add.at(брой, (iy, ix), 1)
    заети = ndimage.binary_closing(np.pad(брой >= 2, 1), iterations=1)[1:-1, 1:-1] | (брой >= 2)
    етикет, n = ndimage.label(заети, structure=np.ones((3, 3)))
    на_точка = етикет[iy, ix]
    човек = np.zeros(2) @ завърти.T
    намерени = []
    for номер in range(1, n + 1):
        т = на_точка == номер
        if т.sum() < 60:
            continue
        (xa, xb), (ya, yb) = np.percentile(xy[т, 0], [1, 99]), np.percentile(xy[т, 1], [1, 99])
        връх = float(np.percentile(z[т], 97))
        if max(xb - xa, yb - ya) < 350 or връх < 300:
            continue
        if max(xb - xa, yb - ya) > 3200 or (xb - xa) * (yb - ya) > 0.4 * стая.area:      # половин стая не е мебел
            continue
        # четирите страни: (среда, двата края, посока навън)
        страни = [(((xa + xb) / 2, ya), ((xa, ya), (xb, ya)), (0, -1)), (((xa + xb) / 2, yb), ((xa, yb), (xb, yb)), (0, 1)),
                  ((xa, (ya + yb) / 2), ((xa, ya), (xa, yb)), (-1, 0)), ((xb, (ya + yb) / 2), ((xb, ya), (xb, yb)), (1, 0))]
        до_стена = [стая.exterior.distance(Point(с[0])) for с in страни]
        плитка = min(xb - xa, yb - ya) + min(до_стена)
        if min(до_стена) < 400 and (плитка < 380 or (плитка < 520 and връх > 1700)):   # завеса, радиатор, вълна по стената
            continue
        if min(до_стена) < 400:
            гръб = int(np.argmin(до_стена))
        else:                                           # свободно стояща: гърбът е страната, обърната от човека
            ц = np.array([(xa + xb) / 2, (ya + yb) / 2])
            гръб = int(np.argmax([np.dot(с[2], ц - човек) for с in страни]))
        лице = гръб ^ 1
        ниска = връх < h - 150                          # горната ѝ страна се вижда — дълбочината е измерена
        опряна = до_стена[гръб] < 400
        нав = np.array(страни[гръб][2], float)
        дълбочина = (yb - ya if гръб < 2 else xb - xa) + (до_стена[гръб] if опряна else 0.0)
        A, B = страни[лице][1]
        C = None
        if ниска or опряна:
            C = tuple(np.array(A) + нав * дълбочина)
        ширина = math.dist(A, B)
        if ширина < 250:
            continue
        намерени.append({"A": A, "B": B, "C": C, "top": връх, "category": _вид(ширина, дълбочина if C else None, връх),
                         "точки": int(т.sum())})
    намерени.sort(key=lambda m: -m["точки"])
    return намерени[:12]


# --- сесиите: опашка, работник, състояние ---------------------------------------------
_облаци: dict[str, Облак] = {}
_облаци_ключ = threading.Lock()
_опашка: "queue.Queue[tuple[str, int]]" = queue.Queue()
_работник: threading.Thread | None = None
_ново = threading.Condition()


class Решетка:
    """Обемът от разходката: светът на кубчета по 4 см, във всяко — средната точка и цвят на попадналото.
    За разлика от панорамата (една точка на посока от мястото на човека) тук една мебел може да е
    видяна от всичките си страни."""

    КЛЕТКА = 40.0
    НАЙ_МНОГО = 700_000

    def __init__(self):
        self.K = np.zeros(0, np.int64)
        self.P = np.zeros((0, 3), np.float32)
        self.C = np.zeros((0, 3), np.float32)
        self.N = np.zeros(0, np.float32)
        self.T = np.zeros(0, np.uint32)
        self.ред = np.zeros(0, np.int64)                  # номерата, подредени по ключ — за търсене
        self.tick = 0
        self.ключ = threading.Lock()

    def добави(self, P, C) -> int:
        if not len(P):
            return 0
        q = np.floor(np.asarray(P, np.float64) / self.КЛЕТКА).astype(np.int64) + 2048
        става = ((q >= 0) & (q < 4096)).all(axis=1)
        q, P, C = q[става], np.asarray(P, np.float64)[става], np.asarray(C, np.float64)[става]
        ключове, обратно, брой = np.unique((q[:, 0] << 24) | (q[:, 1] << 12) | q[:, 2], return_inverse=True, return_counts=True)
        нP = np.stack([np.bincount(обратно, P[:, i], len(ключове)) / брой for i in range(3)], axis=1)
        нC = np.stack([np.bincount(обратно, C[:, i], len(ключове)) / брой for i in range(3)], axis=1)
        with self.ключ:
            self.tick += 1
            подредени = self.K[self.ред]
            къде = np.searchsorted(подредени, ключове)
            има = (къде < len(подредени)) & (подредени[np.minimum(къде, max(len(подредени) - 1, 0))] == ключове) if len(подредени) else np.zeros(len(ключове), bool)
            стари = self.ред[къде[има]]
            тегло = (брой[има] / (self.N[стари] + брой[има]))[:, None]
            self.P[стари] = (self.P[стари] * (1 - тегло) + нP[има] * тегло).astype(np.float32)
            self.C[стари] = (self.C[стари] * (1 - тегло) + нC[има] * тегло).astype(np.float32)
            self.N[стари] = np.minimum(self.N[стари] + брой[има], 40.0)
            self.T[стари] = self.tick
            нови = ~има
            свободни = max(0, self.НАЙ_МНОГО - len(self.K))
            if нови.sum() > свободни:
                нови[np.flatnonzero(нови)[свободни:]] = False
            if нови.any():
                self.K = np.concatenate([self.K, ключове[нови]])
                self.P = np.concatenate([self.P, нP[нови].astype(np.float32)])
                self.C = np.concatenate([self.C, нC[нови].astype(np.float32)])
                self.N = np.concatenate([self.N, брой[нови].astype(np.float32)])
                self.T = np.concatenate([self.T, np.full(int(нови.sum()), self.tick, np.uint32)])
                self.ред = np.argsort(self.K, kind="stable")
            return int(има.sum() + нови.sum())

    def точки(self, най_малко: float = 3.0) -> np.ndarray:
        with self.ключ:
            return self.P[self.N >= най_малко].astype(np.float64)

    def парче(self, since: int) -> bytes:
        """'DSV1', tick u32, n u32 | номер u32[n] | x,y,z i16[3n] (мм) | r,g,b u8[3n]."""
        with self.ключ:
            кои = np.flatnonzero(self.T > since).astype("<u4")
            xyz = np.clip(np.rint(self.P[кои]), -32000, 32000).astype("<i2")
            цвят = np.clip(self.C[кои], 0, 255).astype(np.uint8)
            return b"DSV1" + struct.pack("<II", self.tick, len(кои)) + кои.tobytes() + xyz.tobytes() + цвят.tobytes()

    def запази(self, път) -> None:
        with self.ключ:
            np.savez(път, K=self.K, P=self.P, C=self.C, N=self.N, T=self.T, tick=self.tick)

    @classmethod
    def зареди(cls, път) -> "Решетка":
        р = cls()
        with np.load(път) as f:
            р.K, р.P, р.C, р.N, р.T, р.tick = f["K"], f["P"], f["C"], f["N"], f["T"], int(f["tick"])
        р.ред = np.argsort(р.K, kind="stable")
        return р


_решетки: dict[str, Решетка] = {}
_опорни: dict[str, dict] = {}        # сканиране → {номер на кадър: чертите му с точките им в света}
_черти_кеш: dict[tuple, tuple] = {}


def решетка_на(s: dict) -> Решетка:
    with _облаци_ключ:
        р = _решетки.get(s["id"])
        if р is None:
            файл = scan.SCANS / s["id"] / "voxels.npz"
            р = Решетка.зареди(файл) if файл.exists() else Решетка()
            _решетки[s["id"]] = р
            while len(_решетки) > 6:
                _решетки.pop(next(iter(_решетки)))
        return р


def _с_поправка(angles, поправка: float) -> list:
    return [angles[0] + поправка, *angles[1:]]


def _черти(scan_id: str, номер: int, rgb):
    from core import scan_walk

    ключ = (str(scan.SCANS), scan_id, номер)
    if ключ not in _черти_кеш:
        if len(_черти_кеш) > 1500:
            _черти_кеш.clear()
        _черти_кеш[ключ] = (*scan_walk.черти(rgb), (rgb.shape[1], rgb.shape[0]))
    return _черти_кеш[ключ]


def _опорен(scan_id: str, номер: int, s: dict, стая: dict) -> dict | None:
    """Чертите на вече построен кадър с точките им в света — по тях се намират кадрите от разходката."""
    кеш = _опорни.setdefault(scan_id, {})
    if номер in кеш:
        return кеш[номер]
    к = s["frames"][номер]
    if к["state"] != "ok" or (к.get("walk") and "pos" not in к):
        return None
    try:
        rgb, готова = _кадър(scan_id, номер, к, s)
        ъгли = _с_поправка(к["angles"], к.get("dyaw", 0.0)) if к.get("walk") else к["angles"]
        р = точки_от_кадър(rgb, ъгли, s["h"], s["arm"], s.get("fov", ЗРЕНИЕ), стая=стая, готова=готова,
                           позиция=к.get("pos") if к.get("walk") else None, цели=True)
    except (ScanError, OSError):
        return None
    xy, описания, размер = _черти(scan_id, номер, rgb)
    H, W = р["валидни"].shape
    u = np.clip((xy[:, 0] * W / размер[0]).astype(int), 0, W - 1)
    v = np.clip((xy[:, 1] * H / размер[1]).astype(int), 0, H - 1)
    има = р["валидни"][v, u]
    кеш[номер] = {"ос": -матрица(*ъгли)[:, 2], "оп": описания[има], "X": р["карта"][v, u][има].astype(np.float64),
                  "върху": р["повърхност"][v, u][има], "xy": xy[има], "размер": размер, "R": матрица(*ъгли),
                  "око": np.asarray(р["око"], np.float64)}
    return кеш[номер]


def _намери_кадъра(scan_id: str, номер: int, s: dict, кадър: dict, rgb, стая: dict):
    """Къде е камерата на кадър от разходката (мм) и поправката на посоката му (°). Виж core/scan_walk.py."""
    from shapely.geometry import Point, Polygon

    from core import scan_walk

    xy, описания, размер = _черти(scan_id, номер, rgb)
    R = матрица(*кадър["angles"])
    ос = -R[:, 2]
    л, X, върху = [], [], []
    for j in range(номер):
        if float(ос @ -матрица(*s["frames"][j]["angles"])[:, 2]) < math.cos(math.radians(scan_walk.ПОСОКА_ДО + 12)):
            continue
        опорен = _опорен(scan_id, j, s, стая)
        if опорен is None or float(ос @ опорен["ос"]) < math.cos(math.radians(scan_walk.ПОСОКА_ДО)):
            continue
        двойки = scan_walk.съвпадения(описания, опорен["оп"])
        if len(двойки):
            л.append(scan_walk.лъчи(xy[двойки[:, 0]], размер, R, s.get("fov", ЗРЕНИЕ)))
            X.append(опорен["X"][двойки[:, 1]])
            върху.append(опорен["върху"][двойки[:, 1]])
    отказ = ScanError("не разпознах откъде е сниман кадърът — насочете към нещо вече заснето, с повече детайли")
    if not л:
        raise отказ
    л, X, върху = np.concatenate(л), np.concatenate(X), np.concatenate(върху)
    C, поправка, свои, _ = scan_walk.намери(л, X, s.get("drift", 0.0))
    if върху.sum() >= 60:                                 # точките по стените, пода и тавана са точни — с предимство
        C2, поправка2, свои2, _ = scan_walk.намери(л[върху], X[върху], s.get("drift", 0.0))
        if C2 is not None and свои2 >= max(40, 0.5 * свои):
            C, поправка, свои = C2, поправка2, свои2
    if C is None or свои < scan_walk.СВОИ_НАЙ_МАЛКО or not 300 <= C[2] <= 2300 \
            or not Polygon(стая["ъгли"]).buffer(250).contains(Point(C[0], C[1])):
        raise отказ
    return C, поправка


def _калибрирай_зрението(scan_id: str) -> None:
    """Зрителното поле на тази камера — от детайлите, които се виждат в два кадъра от едно място
    (при вярно поле лъчите към тях съвпадат). После опорите и стаята се смятат наново с него."""
    from core import scan_walk

    s = scan.load(scan_id)
    стая = стая_на(s)
    if s.get("fov_done") or стая is None:
        return
    кадри = [о for о in (_опорен(scan_id, i, s, стая) for i, к in enumerate(s["frames"]) if not к.get("walk")) if о is not None]
    двойки = []
    for a in range(len(кадри)):
        for b in range(len(кадри)):
            if a == b or float(кадри[a]["ос"] @ кадри[b]["ос"]) < math.cos(math.radians(35)):
                continue
            м = scan_walk.съвпадения(кадри[a]["оп"], кадри[b]["оп"])
            if len(м) >= 20:
                A, B = кадри[a], кадри[b]
                двойки.append((A["xy"][м[:, 0]], A["размер"], A["R"], A["око"], np.linalg.norm(A["X"][м[:, 0]] - A["око"], axis=1),
                               B["xy"][м[:, 1]], B["размер"], B["R"], B["око"]))
    зрение = None
    if len(двойки) >= 8:
        # сменя се само при ясна полза: върху истински кадри кривата е плитка (iPhone: 66° — 3,6°, 68° — 3,7°)
        ново, грешка = scan_walk.зрение_от_кадрите(двойки)
        if грешка < 0.92 * scan_walk.грешка_при(двойки, float(s.get("fov", ЗРЕНИЕ))):
            зрение = ново
    _опорни.pop(scan_id, None)                           # точките им са смятани със старото поле
    with scan._ключ:
        s = scan.load(scan_id)
        s["fov_done"] = True
        сменено = зрение is not None and 54 <= зрение <= 78 and abs(зрение - s.get("fov", ЗРЕНИЕ)) >= 2
        if сменено:
            s["fov"] = float(зрение)
            for i, к in enumerate(s["frames"]):               # опорите зависят от полето
                файл = scan.SCANS / scan_id / f"k{i:03d}.npy"
                if "fit" in к and файл.exists():
                    к["fit"] = опори(np.load(файл).astype(np.float32), к["angles"], s["h"], s["arm"], s["fov"])
        scan._save(s)
    if сменено:
        try:
            _приеми_стаята(scan_id, стая_от_тавана(scan.load(scan_id)))
        except ScanError:
            pass


def стая_на(s: dict) -> dict | None:
    """Отбелязаната стая (core/scan.py), както се вижда от мястото на човека: ъглите, стените, таванът.
    None — докато контурът не е затворен. Без мащаба от калибрирането (кадрите са в същите единици)."""
    g = scan.compute(s)
    if not g["polygon"]:
        return None
    k = s["scale"]
    ъгъл, (ox, oy) = g["frame"]
    c, sn = math.cos(ъгъл), math.sin(ъгъл)
    точки = [((x / k + ox) * c - (y / k + oy) * sn, (x / k + ox) * sn + (y / k + oy) * c) for x, y in g["polygon"]]
    return {"ъгли": точки, "ъгъл": ъгъл, "таван": g["ceiling_mm"] / k if g["ceiling_mm"] else None,
            "стени": [(np.array(точки[i]), np.array(точки[(i + 1) % len(точки)])) for i in range(len(точки))]}


def облак_на(s: dict) -> Облак:
    with _облаци_ключ:
        о = _облаци.get(s["id"])
        if о is None:
            файл = scan.SCANS / s["id"] / "cloud.npz"
            о = Облак.зареди(файл) if файл.exists() else Облак(s["h"])
            _облаци[s["id"]] = о
            while len(_облаци) > 6:                      # последните няколко сканирания стоят в паметта
                _облаци.pop(next(iter(_облаци)))
        return о


def start(owner: int, name: str, room: str, height_mm: float) -> dict:
    return scan.start(owner, name, room, height_mm, auto=True)


def add_frame(scan_id: str, owner: int, data: dict) -> dict:
    """Кадър от телефона: JPEG + трите ъгъла. Обработва се на опашка; отговорът е веднага."""
    import base64

    try:
        ъгли = [float(data[k]) for k in ("alpha", "beta", "gamma")]
    except (KeyError, TypeError, ValueError):
        raise ScanError("няма данни от сензора за наклон — позволи достъпа до движението") from None
    if not all(math.isfinite(v) for v in ъгли):
        raise ScanError("сензорът върна невалиден наклон")
    адрес = str(data.get("jpeg", ""))
    if not адрес.startswith("data:image/jpeg;base64,"):
        raise ScanError("кадърът не е JPEG")
    try:
        байтове = base64.b64decode(адрес.split(",", 1)[1], validate=True)
    except ValueError:
        raise ScanError("кадърът не е JPEG") from None
    if not байтове.startswith(b"\xff\xd8") or len(байтове) > 600_000:
        raise ScanError("кадърът е твърде голям или не е снимка")
    with scan._ключ:
        s = scan.load(scan_id)
        if s["owner"] != owner or not s.get("auto"):
            raise KeyError(scan_id)
        if s.get("plan"):
            raise ScanError("сканирането е завършено")
        if len(s["frames"]) >= (120 if s.get("video") else КАДРИ_НАЙ_МНОГО):
            raise ScanError("кадрите са достатъчно — натиснете „Готово“")
        папка = scan.SCANS / scan_id
        папка.mkdir(parents=True, exist_ok=True)
        номер = len(s["frames"])
        (папка / f"k{номер:03d}.jpg").write_bytes(байтове)
        try:
            екран = float(data.get("screen") or 0.0)
        except (TypeError, ValueError):
            екран = 0.0
        s["frames"].append({"angles": ъгли + ([екран] if екран in (90.0, 180.0, 270.0, -90.0) else []), "state": "queued",
                            **({"walk": True} if data.get("walk") else {})})
        if s.get("video"):                               # размазаните кадри не влизат в модела (scan_video.избери)
            from core import scan_video

            s["frames"][-1]["sharp"] = scan_video.острота(байтове)
        scan._save(s)
    if s.get("video"):                                   # „като видео“: кадрите се обработват заедно, на партиди
        from core import scan_video

        scan_video.нов_кадър(scan_id)
        return scan.state(s)
    _опашка.put((scan_id, номер))
    _пусни()
    return scan.state(s)


def _пусни() -> None:
    global _работник
    with _облаци_ключ:
        if _работник is None or not _работник.is_alive():
            _работник = threading.Thread(target=_върти, name="scan3d", daemon=True)
            _работник.start()


def _върти() -> None:
    while True:
        scan_id, номер = _опашка.get()
        try:
            _обработи(scan_id, номер)
        except Exception as error:                      # работникът не бива да умира от един кадър
            _отбележи(scan_id, номер, {"state": "rejected", "why": f"грешка при обработката: {error}"})
        finally:
            _опашка.task_done()


def _кадър(scan_id: str, номер: int, кадър: dict, s: dict):
    """Снимката и (умаленият кадър, дълбочината). Дълбочината се пази до кадъра — стаята се
    преизчислява от всички кадри, без мрежата да се пуска пак."""
    from PIL import Image

    папка = scan.SCANS / scan_id
    with Image.open(папка / f"k{номер:03d}.jpg") as снимка:
        rgb = np.asarray(снимка.convert("RGB"))
    файл = папка / f"k{номер:03d}.npy"
    if файл.exists():
        d = np.load(файл).astype(np.float32)
        H, W = d.shape
        малък = np.asarray(Image.fromarray(rgb).resize((W, H), Image.BICUBIC)) if rgb.shape[:2] != (H, W) else rgb
        return rgb, (малък, d)
    готова = подготви(rgb, {"angles": list(кадър["angles"]), "h": s["h"], "arm": s["arm"], "зрение": s.get("fov", ЗРЕНИЕ)})
    np.save(файл, готова[1].astype(np.float16))
    return rgb, готова


def _профил(точки, z_от: float, z_до: float, стъпка: float = 2.0, най_малко: int = 20) -> np.ndarray:
    """Колко далеч е най-далечното (85-ият процентил) във всяка посока, в лента по височина."""
    n = int(360 / стъпка)
    if not точки:
        return np.full(n, np.nan)
    Pт = np.concatenate(точки)
    Pт = Pт[(Pт[:, 2] > z_от) & (Pт[:, 2] < z_до)]
    кош = np.floor((np.degrees(np.arctan2(Pт[:, 1], Pт[:, 0])) + 180) / стъпка).astype(int) % n
    r = np.hypot(Pт[:, 0], Pт[:, 1])
    ред = np.argsort(кош, kind="stable")
    кош, r = кош[ред], r[ред]
    от = np.searchsorted(кош, np.arange(n + 1))
    return np.array([np.percentile(r[от[i]:от[i + 1]], 85) if от[i + 1] - от[i] >= най_малко else np.nan for i in range(n)])


def стая_от_тавана(s: dict) -> dict:
    """Стаята без посочване на ъгли: формата — от кадрите към тавана, мащабът — от кадрите към пода.

    В кадър нагоре таванът е равнина на неизвестна височина; мерено в „таван − телефон“, всичко в
    кадъра си идва на мястото, и там, където таванът свършва, са стените. Таванът не се закрива
    от мебели, затова контурът излиза и в пълна стая. Колко е „таван − телефон“ в метри казват
    посоките, в които същата стена се вижда и от кадър, хванат за истинския под (той е в метри,
    по височината на телефона): отношението на двете разстояния, медианата по всички посоки.
    Проверено върху истински кадри (iPhone, детска стая, 13.11.2026). ScanError — ако не стига."""
    from shapely.geometry import Polygon

    h, arm, зр = s["h"], s["arm"], s.get("fov", ЗРЕНИЕ)
    горе, долу, очи = [], [], []
    for i, к in enumerate(s["frames"]):
        оп = к.get("fit") or {}
        файл = scan.SCANS / s["id"] / f"k{i:03d}.npy"
        if not оп or not файл.exists():
            continue
        d = np.load(файл).astype(np.float32)
        D, E = _лъчи(d.shape, к["angles"], зр, h, arm)
        for име, праг, най_близо in (("up", ГОРЕ_ДЯЛ, 0.05), ("down", ДОЛУ_ДЯЛ, 1 / ДАЛЕЧ_M)):
            if име in оп and оп[име][2] >= праг:
                обратна = оп[име][0] * d + оп[име][1]
                става = обратна > най_близо
                т = ((1.0 / np.maximum(обратна, 1e-6))[..., None] * D)[става][::5]
                if име == "up":
                    горе.append(т)
                    очи.append(E)
                else:
                    долу.append(т)
    if len(горе) < 6:
        raise ScanError("таванът още не е заснет — вдигнете телефона, така че да се виждат таванът и горният край на стените, и се завъртете")
    бележки = []
    # „таван − телефон“ в метри: същата стена, видяна от кадър към тавана (в единици) и към пода (в метри)
    в_единици, в_метри = _профил(горе, 0.25, 0.9), _профил(долу, -0.2, 0.9)
    общи = ~np.isnan(в_единици) & ~np.isnan(в_метри)
    if общи.sum() >= 15:
        лост = float(np.clip(np.median(в_метри[общи] / в_единици[общи]), 0.5, 2.6))
    else:
        лост = (2600.0 - h) / 1000
        бележки.append("подът се вижда твърде малко, за да се измери мащабът — приет е таван 2,60 м; "
                       "премерете една стена и калибрирайте")
    # формата: най-далечното във всяка посока, вече в мм и с мястото на телефона (на една ръка от оста)
    свят = [т * (лост * 1000) + np.array([E[0], E[1], 0.0]) for т, E in zip(горе, очи)]
    рад = _профил(свят, 0.25 * лост * 1000, 0.9 * лост * 1000, стъпка=1.0, най_малко=8)
    липсват = int(np.isnan(рад).sum())
    if липсват > 50:
        raise ScanError(f"таванът не е заснет от всички страни — липсват около {липсват}° от обиколката; "
                        "завъртете се с телефона, вдигнат към тавана")
    има = np.flatnonzero(~np.isnan(рад))
    рад = np.interp(np.arange(360), има, рад[има], period=360)
    рад = np.median(np.stack([np.roll(рад, k) for k in range(-2, 3)]), axis=0)
    ъгли, завърти = _контур(рад, бележки)
    if Polygon(ъгли).area < 3e6:
        raise ScanError("стаята излезе под 3 м² — заснемете тавана пак, по-бавно")
    return {"corners": [tuple(float(v) for v in np.array(p) @ завърти) for p in ъгли], "ceiling": h + лост * 1000,
            "lever": лост, "notes": бележки}


def _приеми_стаята(scan_id: str, о: dict) -> None:
    """Намерената стая става отбелязвания за core/scan.py — оттам нататък е като посочена на ръка."""
    with scan._ключ:
        s = scan.load(scan_id)
        h, arm = s["h"], s["arm"]
        стари = [м for м in s["marks"]]
        s["ceiling_manual"] = float(о["ceiling"])
        s["marks"] = ([{"step": "corner", "angles": _ъгли_към(x, y, о["ceiling"], h, arm), "auto": True} for x, y in о["corners"]]
                      + [{"step": "close", "auto": True}])
        s["scale"] = 1.0
        if not scan.compute(s)["polygon"]:
            s["marks"] = стари
            raise ScanError("от тавана не излезе затворена стая — завъртете се още веднъж, по-бавно")
        s["lever"], s["room_auto"], s["auto_notes"] = round(о["lever"], 3), True, о["notes"]
        scan._save(s)


def _построи_наново(scan_id: str) -> None:
    """Всички кадри — наново в очертаната стая (дълбочината е запазена, мрежата не се пуска)."""
    s = scan.load(scan_id)
    стая = стая_на(s)
    нов, нова_решетка = Облак(s["h"]), Решетка()
    съдби = {}
    for i, к in enumerate(s["frames"]):
        if к["state"] == "queued" or (к.get("walk") and "pos" not in к):
            continue
        try:
            rgb, готова = _кадър(scan_id, i, к, s)
            if к.get("walk"):                            # мястото му вече е намерено — само точките наново
                р = точки_от_кадър(rgb, _с_поправка(к["angles"], к.get("dyaw", 0.0)), s["h"], s["arm"], s.get("fov", ЗРЕНИЕ),
                                   стая=стая, готова=готова, позиция=к["pos"])
                нова_решетка.добави(р["P"], р["C"])
                съдби[i] = {"state": "ok", "by": "разходка"}
                continue
            р = точки_от_кадър(rgb, к["angles"], s["h"], s["arm"], s.get("fov", ЗРЕНИЕ), стая=стая, готова=готова)
            нов.слей(р["P"], р["C"], р["w"])
            съдби[i] = {"state": "ok", "by": р["по"]}
        except (ScanError, OSError) as error:
            съдби[i] = {"state": "rejected", "why": str(error)}
    with _облаци_ключ:
        _облаци[scan_id] = нов
        _решетки[scan_id] = нова_решетка
        _опорни.pop(scan_id, None)
    нов.запази(scan.SCANS / scan_id / "cloud.npz")
    нова_решетка.запази(scan.SCANS / scan_id / "voxels.npz")
    with scan._ключ:
        s = scan.load(scan_id)
        for i, съдба in съдби.items():
            s["frames"][i].pop("why", None)
            s["frames"][i].update(съдба)
        s["epoch"] = s.get("epoch", 0) + 1               # гледащите хвърлят стария модел и теглят новия
        scan._save(s)
    with _ново:
        _ново.notify_all()


def _опитай_стаята(scan_id: str) -> None:
    """Щом таванът е заснет наоколо — стаята се очертава сама и моделът се построява в нея."""
    s = scan.load(scan_id)
    нагоре = sum(1 for к in s["frames"] if (к.get("fit") or {}).get("up", [0, 0, 0])[2] >= ГОРЕ_ДЯЛ)
    if стая_на(s) is not None or нагоре < 8 or нагоре == s.get("room_tried"):
        return
    try:
        _приеми_стаята(scan_id, стая_от_тавана(s))
    except ScanError:
        with scan._ключ:
            s = scan.load(scan_id)
            s["room_tried"] = нагоре                     # пак — когато има нов кадър към тавана
            scan._save(s)
        return
    _калибрирай_зрението(scan_id)
    _построи_наново(scan_id)


def _обработи(scan_id: str, номер: int) -> None:
    s = scan.load(scan_id)
    кадър = s["frames"][номер]
    облак = облак_на(s)
    допълнително = {}
    try:
        t = time.monotonic()
        rgb, готова = _кадър(scan_id, номер, кадър, s)
        стая = стая_на(s)
        # за какво може да се хване кадърът — пази се за всеки: от тавана е формата на стаята, от пода — мащабът
        оп = опори(готова[1], кадър["angles"], s["h"], s["arm"], s.get("fov", ЗРЕНИЕ))
        допълнително["fit"] = оп
        if стая is not None and кадър.get("walk") and s.get("room_auto") and not s.get("room_final"):
            # преди разходката стаята се уточнява с всичко заснето от място (мащабът идва от кадрите към пода):
            # местата при разходката се мерят спрямо нея и после тя не бива да се мести
            try:
                _приеми_стаята(scan_id, стая_от_тавана(s))
            except ScanError:
                pass
            with scan._ключ:
                s = scan.load(scan_id)
                s["room_final"] = True
                scan._save(s)
            _построи_наново(scan_id)
            s = scan.load(scan_id)
            кадър, облак, стая = s["frames"][номер], облак_на(s), стая_на(s)
        if стая is not None and кадър.get("walk"):
            # човекът се разхожда: първо къде е камерата (по вече заснетото), после точките ѝ в обема
            място_, поправка = _намери_кадъра(scan_id, номер, s, кадър, rgb, стая)
            допълнително |= {"pos": [round(float(v), 1) for v in място_], "dyaw": round(поправка, 1)}
            р = точки_от_кадър(rgb, _с_поправка(кадър["angles"], поправка), s["h"], s["arm"], s.get("fov", ЗРЕНИЕ),
                               стая=стая, готова=готова, позиция=място_)
            решетка_на(s).добави(р["P"], р["C"])
            р = {**р, "P": р["P"][:0], "C": р["C"][:0], "w": р["w"][:0], "по": "разходка"}
        elif стая is not None:
            р = точки_от_кадър(rgb, кадър["angles"], s["h"], s["arm"], s.get("fov", ЗРЕНИЕ), стая=стая, готова=готова)
        else:
            # стаята още не е очертана: кадърът се хваща за тавана или за пода
            лост = s.get("lever") or (2600.0 - s["h"]) / 1000          # таван − телефон, m; докато не се измери
            if оп.get("up", [0, 0, 0])[2] >= ГОРЕ_ДЯЛ:
                права = (оп["up"][0] / лост, оп["up"][1] / лост, "таван")
            elif оп.get("down", [0, 0, 0])[2] >= ДОЛУ_ДЯЛ:
                права = (оп["down"][0], оп["down"][1], "под")
            else:
                raise ScanError("в кадъра не се вижда нито таванът, нито подът — насочете телефона по-нагоре или по-надолу")
            р = точки_от_кадър(rgb, кадър["angles"], s["h"], s["arm"], s.get("fov", ЗРЕНИЕ), готова=готова, права=права)
        облак.слей(р["P"], р["C"], р["w"])
        резултат = {"state": "ok", "by": р["по"], "ms": round((time.monotonic() - t) * 1000)}
    except ScanError as error:
        резултат = {"state": "rejected", "why": str(error)}
    if _опашка.unfinished_tasks <= 1 or номер % 4 == 3:
        облак.запази(scan.SCANS / scan_id / "cloud.npz")
        if кадър.get("walk"):
            решетка_на(s).запази(scan.SCANS / scan_id / "voxels.npz")
    if резултат["state"] != "ok":
        допълнително.pop("pos", None)
    _отбележи(scan_id, номер, резултат | допълнително)
    if "pos" in допълнително:
        with scan._ключ:                                 # плаването на жироскопа се следи от кадър на кадър
            s = scan.load(scan_id)
            s["drift"] = round(0.6 * s.get("drift", 0.0) + 0.4 * допълнително["dyaw"], 2)
            scan._save(s)
    if "fit" in допълнително and not кадър.get("walk"):
        _опитай_стаята(scan_id)


def _отбележи(scan_id: str, номер: int, резултат: dict) -> None:
    with scan._ключ:
        try:
            s = scan.load(scan_id)
        except KeyError:
            return
        s["frames"][номер].update(резултат)
        scan._save(s)
    with _ново:
        _ново.notify_all()


def cloud(scan_id: str, owner: int, since: int, seconds: float = 0.0, vsince: int = 0) -> bytes:
    """Парчето от модела след `since` (панорамата от мястото) и след `vsince` (обемът от разходката);
    със `seconds` — чака, докато има ново (преглед на живо)."""
    s = scan.load(scan_id)
    if s["owner"] != owner or not s.get("auto"):
        raise KeyError(scan_id)
    облак, решетка = облак_на(s), решетка_на(s)
    край = time.monotonic() + seconds
    while (облак.tick <= since and решетка.tick <= vsince and time.monotonic() < край
           and _облаци.get(scan_id) is облак):           # сменен — при построяване наново
        with _ново:
            _ново.wait(min(2.0, max(0.05, край - time.monotonic())))
    return облак.парче(since) + решетка.парче(vsince)


def summary(s: dict) -> dict:
    """За телефона и компютъра: кадрите (посока и съдба), покритието и готово ли е."""
    if s.get("video"):
        from core import scan_video

        return scan_video.summary(s)
    кадри = []
    for к in s.get("frames", []):
        d = scan.ray(*к["angles"][:3])
        кадри.append({"yaw": round(math.degrees(math.atan2(d[1], d[0])), 1),
                      "pitch": round(math.degrees(math.asin(max(-1.0, min(1.0, d[2])))), 1),
                      "state": к["state"], **({"why": к["why"]} if к.get("why") else {}),
                      **({"walk": True} if к.get("walk") else {})})
    облак = облак_на(s)
    покритие = облак.покритие()
    добри = sum(1 for к in кадри if к["state"] == "ok" and not к.get("walk"))
    стая = стая_на(s)
    разходка = [к for к in s.get("frames", []) if к.get("walk") and к["state"] != "queued"]
    намерени = [к for к in разходка if "pos" in к and к["state"] == "ok"]
    return {"frames": кадри, "tick": облак.tick, "coverage": покритие, "ok": добри,
            "epoch": s.get("epoch", 0), "found": bool(s.get("room_auto")),
            "walk": {"tried": len(разходка), "ok": len(намерени), "pos": намерени[-1]["pos"] if намерени else None,
                     "last": (разходка[-1]["state"] == "ok") if разходка else None},
            "room": {"corners": [[round(x), round(y)] for x, y in стая["ъгли"]],
                     "ceiling": round(стая["таван"]) if стая["таван"] else None} if стая else None,
            "queued": sum(1 for к in кадри if к["state"] == "queued"),
            "ready": добри >= 8 and sum(1 for x in покритие["low"] if x >= 0.45) >= 21,
            "outlined": bool(s.get("outlined"))}


def _изчакай(scan_id: str, seconds: float = 45.0) -> dict:
    край = time.monotonic() + seconds
    while True:
        s = scan.load(scan_id)
        if not any(к["state"] == "queued" for к in s["frames"]) or time.monotonic() > край:
            return s
        with _ново:
            _ново.wait(1.0)


def outline(scan_id: str, owner: int) -> dict:
    """„Готово“: от модела — контурът, таванът и мебелите, като отбелязвания за core/scan.py."""
    s = scan.load(scan_id)
    if s.get("video") and s["owner"] == owner:
        from core import scan_video

        return scan_video.outline(scan_id, owner)
    if s["owner"] != owner or not s.get("auto"):
        raise KeyError(scan_id)
    if s.get("plan"):
        raise ScanError("сканирането е завършено")
    s = _изчакай(scan_id)
    # отхвърлените се пробват още веднъж — вече има повече построено, за което да се хванат
    отхвърлени = [i for i, к in enumerate(s["frames"]) if к["state"] == "rejected" and not к.get("retried")]
    if отхвърлени:
        with scan._ключ:
            s = scan.load(scan_id)
            for i in отхвърлени:
                s["frames"][i].update({"state": "queued", "retried": True})
            scan._save(s)
        for i in отхвърлени:
            _опашка.put((scan_id, i))
        _пусни()
        s = _изчакай(scan_id)
    h, arm = s["h"], s["arm"]
    if стая_на(s) is None or (s.get("room_auto") and not s.get("room_final")):
        # стаята се очертава сама (или наново, вече с всички кадри — мащабът идва от тези към пода)
        try:
            _приеми_стаята(scan_id, стая_от_тавана(s))
            _построи_наново(scan_id)
        except ScanError:
            if стая_на(s) is None:
                raise
        s = scan.load(scan_id)
    облак = облак_на(s)
    стая = стая_на(s)
    if True:
        # стените са известни (от тавана или посочени на ръка) — от модела идват само мебелите
        with облак.ключ:
            P = облак.P[облак.Wt > 0].astype(np.float64)
        if len(P) < 3000:
            raise ScanError("заснето е твърде малко — завъртете се бавно на място, докато моделът се запълни")
        P = np.concatenate([P, решетка_на(s).точки()])       # и заснетото при разходката — мебелите от другите им страни
        c, sn = math.cos(-стая["ъгъл"]), math.sin(-стая["ъгъл"])
        завърти = np.array([[c, -sn], [sn, c]])
        прави = [tuple(float(v) for v in np.array(p) @ завърти.T) for p in стая["ъгли"]]

        def върни(p):
            v = np.array(p) @ завърти
            return float(v[0]), float(v[1])

        о = {"corners": None, "ceiling_mm": None, "notes": [],
             "furniture": [{**м, **{k: върни(м[k]) for k in ("A", "B", "C") if м.get(k) is not None}}
                           for м in _мебели(P, прави, завърти, h, стая["таван"])]}
        отбелязвания = [м for м in s["marks"] if not (м.get("auto") and м["step"].startswith("furniture"))]
    облак.запази(scan.SCANS / scan_id / "cloud.npz")
    for м in о["furniture"]:
        A, B = м["A"], м["B"]
        отбелязвания += [
            {"step": "furniture", "category": м["category"], "angles": _ъгли_към(*A, 0.0, h, arm), "auto": True},
            {"step": "furniture", "angles": _ъгли_към(*B, 0.0, h, arm), "auto": True},
            {"step": "furniture", "angles": _ъгли_към((A[0] + B[0]) / 2, (A[1] + B[1]) / 2, м["top"], h, arm), "auto": True}]
        if м.get("C") is not None:
            отбелязвания.append({"step": "furniture-back", "angles": _ъгли_към(*м["C"], 0.0, h, arm), "auto": True})
    with scan._ключ:
        s = scan.load(scan_id)
        s["marks"] = отбелязвания
        if о["corners"] is not None:
            s["ceiling_manual"] = о["ceiling_mm"] if о["ceiling_mm"] and 2000 <= о["ceiling_mm"] <= 6000 else None
            s["scale"] = 1.0
        s["outlined"] = True
        g = scan.compute(s)
        if not g["polygon"]:
            raise ScanError("от заснетото не излезе затворена стая — завъртете се още веднъж, по-бавно")
        scan._save(s)
    return scan.state(s)
