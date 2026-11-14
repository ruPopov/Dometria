"""Скенерът „като видео“: човекът обикаля стаята свободно, а от кадрите излиза един 3D модел.

Предишните варианти (core/scan3d.py) оценяваха дълбочината на всеки кадър поотделно и после
ги наместваха един спрямо друг — с допускането, че човекът стои на място. На истински телефон
това не издържа: камерата се мести и парчетата се разминават. Тук кадрите се гледат ЗАЕДНО:

1. **Depth Anything 3** (small, Apache-2.0, ONNX на процесора — vendor/depth/da3-small, сваля
   се с tools/get_depth_model.py) приема десетки кадри наведнъж и връща за всички съгласувана
   дълбочина, мястото и посоката на камерата и зрителното ѝ поле. Нищо не се посочва и не се
   предполага за движението.
2. **Един общ пас, не слепени части.** Пробвано върху истински кадри (iPhone, 14.11.2026):
   когато кадрите се обработват на партиди и партидите се наместват една спрямо друга по общи
   кадри, същият кадър излиза с 10–15 % различна геометрия в двете партиди — мрежата „вижда“
   сцената според това кои кадри са заедно. Затова моделът винаги е от ЕДИН пас върху
   подбрани кадри (`избери`: разпръснати по посока и по време). Паметта расте с квадрата на
   броя: 14 кадъра 280×378 — 8 s и 3,5 GB; 24 — 27 s и 6,5 GB; 32 — 10 GB (таванът на този
   сървър). На живо: 14 кадъра, при „Готово“: 24.
3. **Отвесът и метрите.** Мрежата не знае кое е „надолу“ и колко е метър. Отвесът идва от
   сензора на телефона (посоката на всеки кадър срещу тази от мрежата — `_отвес`). Метрите:
   подът е най-ниската плътна хоризонтална равнина, а телефонът е на въведената височина над
   нея — ЕДНО число за цялата сцена (преди беше по едно на кадър и всяко можеше да сбърка).
   Картината върху модела не е усреднен цвят: всяко триъгълниче взема снимката си от ЕДИН
   кадър — този, който го гледа най-отпред, най-отблизо и е най-остър (`текстурирай`; идеята е
   на mvs-texturing / OpenMVS TextureMesh). Усредняването по кубчета размазва и наслагва
   кадрите един върху друг — това видя човекът при първата проба.
4. **Моделът.** Всички кадри се сливат в обем (TSDF, кубчета 4 см): всяка точка от
   дълбочината казва „тук има повърхност“, много кадри се усредняват, шумът се изглажда. От
   обема се вади мрежа от триъгълници (marching cubes) с цвят — това вижда човекът, на живо.

Точност: формата идва от много кадри и е добра; мащабът зависи от въведената височина на
телефона (±3–6 %) — една премерена стена го поправя (calibrate в core/scan.py). Не е лазер.
"""
from __future__ import annotations

import math
import struct
import threading
import time

import numpy as np

from core import scan, scan3d
from core.scan import ScanError

МОДЕЛ = scan.ROOT / "vendor" / "depth" / "da3-small" / "model.onnx"
ДЪЛГА = 378                 # дългата страна на кадъра за мрежата (кратна на 14)
НА_ЖИВО, НАКРАЯ = 14, 24    # колко кадъра влизат в един пас (паметта расте с квадрата — виж горе)
ПЪРВИ_ПАС_ОТ = 6            # под толкова кадъра още няма какво да се строи
НОВ_ПАС_ПРИ = 3             # нов пас на живо — щом има поне толкова нови кадъра
КЛЕТКА = 40.0               # мм — кубчето на обема
ОТРЯЗ = 3                   # на толкова кубчета пред и зад повърхността се пише в обема
НИШКИ = 7
КАДРИ_НАЙ_МНОГО = 120

_мрежа = None
_мрежа_ключ = threading.Lock()


def _да3(снимки: np.ndarray, сведения: list | None = None):
    """Depth Anything 3 за няколко кадъра наведнъж. снимки: (N, H, W, 3) uint8, страните кратни на 14.
    → дълбочина (N, H, W), увереност (N, H, W), свят→камера (N, 3, 4), вътрешни (N, 3, 3).
    Осите на камерата: x надясно, y надолу, z напред; първият кадър е началото."""
    global _мрежа
    with _мрежа_ключ:
        if _мрежа is None:
            if not МОДЕЛ.exists():
                raise ScanError("моделът за 3D от много кадри не е инсталиран на сървъра (tools/get_depth_model.py)")
            import onnxruntime as ort

            so = ort.SessionOptions()
            so.intra_op_num_threads = НИШКИ
            _мрежа = ort.InferenceSession(str(МОДЕЛ), so, providers=["CPUExecutionProvider"])
        x = ((снимки.astype(np.float32) / 255 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]).astype(np.float32)
        дълбочина, увереност, външни, вътрешни = _мрежа.run(None, {"pixel_values": x.transpose(0, 3, 1, 2)[None]})
    return дълбочина[0], увереност[0], външни[0], вътрешни[0]


много_кадри = _да3            # тестовете слагат тук лъчево проследяване на известна стая


# --- геометрия ---------------------------------------------------------------------
def точки_на(D: np.ndarray, K: np.ndarray, c2w: np.ndarray, през: int = 1):
    """Точките на кадъра във вътрешните координати: (h, w, 3) и лъчите им (единични)."""
    H, W = D.shape
    u, v = np.meshgrid(np.arange(0, W, през) + 0.5, np.arange(0, H, през) + 0.5)
    лъч = np.stack([(u - K[0, 2]) / K[0, 0], (v - K[1, 2]) / K[1, 1], np.ones_like(u)], axis=-1)
    return (лъч * D[::през, ::през, None]) @ c2w[:3, :3].T + c2w[:3, 3]


def _ръбове(D: np.ndarray) -> np.ndarray:
    """Пикселите до скок в дълбочината — „висящи“ точки между предмет и фон."""
    лог = np.log(np.maximum(D, 1e-6))
    ръб = np.zeros(D.shape, bool)
    sx, sy = np.abs(np.diff(лог, axis=1)) > 0.06, np.abs(np.diff(лог, axis=0)) > 0.06
    ръб[:, 1:] |= sx
    ръб[:, :-1] |= sx
    ръб[1:, :] |= sy
    ръб[:-1, :] |= sy
    return ръб


# --- сцената на едно сканиране -----------------------------------------------------------
class Сцена:
    def __init__(self, h: float):
        self.h = float(h)
        self.кадри: dict[int, dict] = {}       # номер → D, conf, K, c2w (вътрешни координати), rgb, R_сензор
        self.Q = np.eye(3)                      # вътрешни → свят (отвесът)
        self.мащаб = 1000.0                     # мм на вътрешна единица
        self.изместване = np.zeros(3)
        self.начало = None                      # точката (вътрешни координати), която е над (0, 0) в света
        self.под_приет = False
        self.обем = None
        self.мрежа = b""
        self.версия = 0
        self.точки = np.zeros((0, 3), np.float32)
        self.камери = np.zeros((0, 3))          # местата на камерата в света (мм), по реда на кадрите
        self.места: dict[int, np.ndarray] = {}  # кадър → къде е била камерата (мм) — котвата за следващия пас
        self.дълбочини: dict[int, float] = {}   # кадър → средната му дълбочина в мм — за пренасяне на мащаба
        self.pos = None                         # къде е човекът сега (мм)
        self.покритие = None                    # какво има около него: {пояс: [16 сектора по 22,5°]}
        self.бележки: list[str] = []
        self.ключ = threading.RLock()

    # вътрешни координати → свят в мм (Z нагоре, подът е 0)
    def в_света(self, P):
        return (np.asarray(P) @ self.Q.T) * self.мащаб + self.изместване

    def камера(self, номер: int) -> np.ndarray:
        return self.в_света(self.кадри[номер]["c2w"][:3, 3])

    def _отвес(self) -> None:
        """Q и мащабът от всички кадри: отвесът от сензора, метрите от пода и височината на телефона."""
        кадри = list(self.кадри.values())
        обърни = np.diag([1.0, -1.0, -1.0])          # осите на мрежата (y надолу, z напред) → тези на телефона
        двойки = [(к["c2w"][:3, :3] @ обърни, к["R"]) for к in кадри]
        кои = list(range(len(двойки)))
        Q = np.eye(3)
        for _ in range(3):
            A = sum(двойки[i][1] @ двойки[i][0].T for i in кои)
            U, _, Vt = np.linalg.svd(A)
            Q = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
            ъгли = [math.degrees(math.acos(np.clip((np.trace((Q @ a).T @ b) - 1) / 2, -1, 1))) for a, b in двойки]
            нови = [i for i, ъ in enumerate(ъгли) if ъ < max(12.0, 2.0 * float(np.median(ъгли)))]
            if len(нови) < 3 or нови == кои:
                break
            кои = нови
        self.Q = Q
        # подът: най-ниският ясен връх в хистограмата на височините под камерите
        z = np.concatenate([(точки_на(к["D"], к["K"], к["c2w"], 6)[~к["лоши"][::6, ::6]] @ Q.T)[:, 2] for к in кадри])
        камери = np.array([(Q @ к["c2w"][:3, 3])[2] for к in кадри])
        цк = float(np.median(камери))
        обхват = float(np.percentile(z, 99.5) - np.percentile(z, 0.5)) or 1.0
        ръбове = np.arange(np.percentile(z, 0.5) - 0.02 * обхват, цк, 0.012 * обхват)
        self.бележки = []
        под = None
        if len(ръбове) > 8:
            брой, _ = np.histogram(z, bins=ръбове)
            гладки = np.convolve(брой, np.ones(3), mode="same")
            if гладки.max() > 0.004 * len(z):
                върхове = [i for i in range(len(гладки)) if гладки[i] >= 0.3 * гладки.max() and гладки[i] == гладки[max(0, i - 3):i + 4].max()]
                if върхове:
                    i = върхове[0]                                    # най-ниският: под него е само шум
                    около = z[(z > ръбове[i] - 0.012 * обхват) & (z < ръбове[i + 1] + 0.012 * обхват)]
                    под = float(np.median(около))
        if под is not None and цк - под > 0.08 * обхват:
            self.мащаб = self.h / (цк - под)
            self.под_приет = True
        else:
            # подът не се вижда: приема се таван на 2,60 м над пода
            горе = float(np.percentile(z, 98))
            self.мащаб = (2600.0 - self.h) / max(горе - цк, 1e-6)
            под = цк - self.h / self.мащаб
            self.под_приет = False
            self.бележки.append("подът почти не се вижда — мащабът е приет по таван 2,60 м; снимайте и пода или калибрирайте с премерена стена")
        if self.начало is None:
            self.начало = np.median(np.array([к["c2w"][:3, 3] for к in кадри]), axis=0)
        н = Q @ self.начало
        self._н, self._под = н, под
        self.изместване = -np.array([н[0], н[1], под]) * self.мащаб

    def _дълб(self, номер: int) -> float:
        к = self.кадри[номер]
        return float(np.median(к["D"][~к["лоши"]]))

    def закотви(self, стара: "Сцена") -> None:
        """Всеки пас мрежата решава сцената наново — в свои единици и със свое начало. Без котва моделът
        и мястото на човека скачат на всеки десетина секунди, макар той да стои (видяно на истински телефон).
        Кадрите, общи с предишния пас, държат новия на място: мащабът се пренася по дълбочината им
        (и се смесва с новоизмерения по пода), а изместването — по местата на камерата им."""
        общи = [i for i in self.кадри if i in стара.места]
        if len(общи) < 3:
            return
        пренесен = float(np.median([стара.дълбочини[i] / max(self._дълб(i), 1e-9) for i in общи]))
        if 0.6 < пренесен / self.мащаб < 1.6:
            self.мащаб = 0.7 * пренесен + 0.3 * self.мащаб
            self.изместване = -np.array([self._н[0], self._н[1], self._под]) * self.мащаб
        нови = np.array([self.камера(i) for i in общи])
        стари = np.array([стара.места[i] for i in общи])
        self.изместване[:2] += np.median(стари[:, :2] - нови[:, :2], axis=0)

    # --- обемът ---
    def _нов_обем(self) -> None:
        P = np.concatenate([self.в_света(точки_на(к["D"], к["K"], к["c2w"], 8)[~к["лоши"][::8, ::8]]) for к in self.кадри.values()])
        долу = np.percentile(P, 0.5, axis=0) - 300
        горе = np.percentile(P, 99.5, axis=0) + 300
        долу[2], горе[2] = max(долу[2], -300.0), min(горе[2], 4200.0)
        среда = (долу + горе) / 2
        половина = np.minimum((горе - долу) / 2, [6000.0, 6000.0, 2300.0])
        долу, горе = среда - половина, среда + половина
        размер = np.maximum(np.ceil((горе - долу) / КЛЕТКА).astype(int), 4)
        n = int(размер.prod())
        self.обем = {"долу": долу, "размер": размер, "S": np.zeros(n, np.float32), "W": np.zeros(n, np.float32),
                     "C": np.zeros((n, 3), np.float32), "Wc": np.zeros(n, np.float32), "извън": 0, "общо": 0}

    def _слей(self, к: dict) -> None:
        """Един кадър в обема: по лъча на всеки пиксел, малко пред и зад повърхността, се пише колко остава до нея."""
        о = self.обем
        добри = ~к["лоши"]
        P = self.в_света(точки_на(к["D"], к["K"], к["c2w"]))[добри]
        око = self.в_света(к["c2w"][:3, 3])
        лъч = P - око
        дължина = np.linalg.norm(лъч, axis=1, keepdims=True)
        лъч /= np.maximum(дължина, 1e-6)
        цвят = к["rgb"][добри].astype(np.float32)
        тегло = к["тегло"][добри]
        n = int(о["размер"].prod())
        о["общо"] += len(P)
        for стъпка in range(-ОТРЯЗ, ОТРЯЗ + 1):
            точка = P + лъч * (стъпка * КЛЕТКА)
            q = np.floor((точка - о["долу"]) / КЛЕТКА).astype(np.int64)
            вътре = ((q >= 0) & (q < о["размер"])).all(axis=1)
            if стъпка == 0:
                о["извън"] += int((~вътре).sum())
            i = (q[вътре, 0] * о["размер"][1] + q[вътре, 1]) * о["размер"][2] + q[вътре, 2]
            w = тегло[вътре]
            о["S"] += np.bincount(i, w * (-стъпка / ОТРЯЗ), n).astype(np.float32)      # пред повърхността е +, зад нея −
            о["W"] += np.bincount(i, w, n).astype(np.float32)
            if abs(стъпка) <= 1:
                for канал in range(3):
                    о["C"][:, канал] += np.bincount(i, w * цвят[вътре, канал], n).astype(np.float32)
                о["Wc"] += np.bincount(i, w, n).astype(np.float32)

    def построй(self, нови: list[int], наново: bool) -> None:
        with self.ключ:
            if наново or self.обем is None:
                self._нов_обем()
                нови = sorted(self.кадри)
            for i in нови:
                self._слей(self.кадри[i])
            if not наново and self.обем["извън"] > 0.06 * max(self.обем["общо"], 1):    # сцената е надраснала обема
                return self.построй([], True)
            self._извади_мрежата()

    def _извади_мрежата(self) -> None:
        from skimage.measure import marching_cubes

        о = self.обем
        форма = tuple(int(v) for v in о["размер"])
        W = о["W"].reshape(форма)
        има = W > 1.5
        if има.sum() < 50:
            return
        поле = np.where(W > 0, о["S"].reshape(форма) / np.maximum(W, 1e-6), 1.0)
        try:
            върхове, стени, _, _ = marching_cubes(поле, 0.0, mask=има)
        except (ValueError, RuntimeError):
            return
        # Връх на повърхността лежи между две съседни кубчета; и двете трябва да са видени. Маската на
        # marching_cubes не пази от това: зад всяка стена, където видяното свършва (стойност −1 до
        # „празно“ = +1), излиза лъжлив втори слой на десетина сантиметра.
        долни = np.clip(np.floor(върхове).astype(np.int64), 0, np.array(форма) - 1)
        горни = np.clip(np.ceil(върхове).astype(np.int64), 0, np.array(форма) - 1)
        истински = има[долни[:, 0], долни[:, 1], долни[:, 2]] & има[горни[:, 0], горни[:, 1], горни[:, 2]]
        стени = стени[истински[стени].all(axis=1)]
        if len(стени) < 20:
            return
        # дребните откъснати парченца са шум
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        n = len(върхове)
        ребра = coo_matrix((np.ones(len(стени) * 2), (np.concatenate([стени[:, 0], стени[:, 1]]), np.concatenate([стени[:, 1], стени[:, 2]]))), shape=(n, n))
        _, етикет = connected_components(ребра, directed=False)
        големина = np.bincount(етикет[стени[:, 0]], minlength=етикет.max() + 1)
        стени = стени[големина[етикет[стени[:, 0]]] >= 60]
        ползвани = np.unique(стени)
        ново = np.full(n, -1, np.int64)
        ново[ползвани] = np.arange(len(ползвани))
        върхове, стени = върхове[ползвани], ново[стени]
        q = np.clip(np.rint(върхове).astype(np.int64), 0, np.array(форма) - 1)
        i = (q[:, 0] * форма[1] + q[:, 1]) * форма[2] + q[:, 2]
        цвят = о["C"][i] / np.maximum(о["Wc"][i], 1e-6)[:, None]
        цвят[о["Wc"][i] <= 0] = 150
        свят = (върхове + 0.5) * КЛЕТКА + о["долу"]
        self.точки = свят.astype(np.float32)
        self.стени_, self.цветове = стени.astype(np.int64), np.clip(цвят, 0, 255).astype(np.uint8)
        self.версия += 1
        self._опаковай([], np.full(len(стени), 255, np.uint8), np.zeros((len(стени), 3, 2), np.float32))

    def _опаковай(self, кадри: list[int], етикет: np.ndarray, uv: np.ndarray) -> None:
        """'DSM2', версия, върхове, триъгълници, кадри (u32) | номерата на кадрите u16 | x,y,z i16 (мм) | r,g,b u8 |
        номера на върховете u32 | за всеки триъгълник: от кой кадър е (u8; 255 — от никой) | u,v u16 за трите му върха."""
        self.мрежа = (b"DSM2" + struct.pack("<IIII", self.версия, len(self.точки), len(self.стени_), len(кадри))
                      + np.asarray(кадри, "<u2").tobytes()
                      + np.clip(np.rint(self.точки), -32000, 32000).astype("<i2").tobytes() + self.цветове.tobytes()
                      + self.стени_.astype("<u4").tobytes() + етикет.astype(np.uint8).tobytes()
                      + np.clip(np.rint(uv * 65535), 0, 65535).astype("<u2").tobytes())

    def текстурирай(self, ред: list[int]) -> None:
        """За всяко триъгълниче — от кой кадър да вземе картината си, и къде в него.

        Кадърът трябва да вижда и трите върха (вътре в снимката и на дълбочината, която самият кадър
        е измерил там — иначе нещо го закрива). Измежду такива печели този, който гледа най-отпред,
        най-отблизо, с триъгълника по-близо до средата на снимката, и е по-остър. Накрая съседите се
        изглаждат, за да няма шарена мозайка от кадри с различна светлина."""
        V, F = self.точки.astype(np.float64), self.стени_
        nk, nv, nt = len(ред), len(V), len(F)
        if not nk or not nt:
            return
        UV = np.zeros((nk, nv, 2), np.float32)
        точки = np.zeros((nk, nt), np.float32)
        център = V[F].mean(axis=1)
        нормала = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
        нормала /= np.maximum(np.linalg.norm(нормала, axis=1, keepdims=True), 1e-9)
        острота = np.array([self.кадри[i].get("острота", 1.0) for i in ред])
        острота = np.clip(острота / max(float(np.median(острота)), 1e-6), 0.4, 1.6)
        for k, i in enumerate(ред):
            к = self.кадри[i]
            око = self.в_света(к["c2w"][:3, 3])
            Xc = (V - око) @ (self.Q @ к["c2w"][:3, :3])           # в осите на камерата (мм)
            z = np.where(Xc[:, 2] > 80, Xc[:, 2], np.inf)
            H, W = к["D"].shape
            u, v = к["K"][0, 0] * Xc[:, 0] / z + к["K"][0, 2], к["K"][1, 1] * Xc[:, 1] / z + к["K"][1, 2]
            вътре = np.isfinite(z) & (u > 3) & (u < W - 3) & (v > 3) & (v < H - 3)
            мерено = к["D"][np.clip(v, 0, H - 1).astype(int), np.clip(u, 0, W - 1).astype(int)] * self.мащаб
            видим = вътре & (np.abs(мерено - Xc[:, 2]) < np.maximum(90.0, 0.05 * Xc[:, 2]))
            UV[k] = np.stack([u / W, v / H], axis=1)
            към = око - център
            далеч = np.linalg.norm(към, axis=1)
            отпред = np.abs(np.einsum("ij,ij->i", нормала, към)) / np.maximum(далеч, 1e-6)
            среда = ((UV[k][F].mean(axis=1) - 0.5) ** 2).sum(axis=1) * 2
            точки[k] = np.where(видим[F].all(axis=1), (0.15 + отпред) * (1 - 0.6 * np.clip(среда, 0, 1)) * острота[k] / (1 + далеч / 4000), -1)
        етикет = np.argmax(точки, axis=0)
        има = точки[етикет, np.arange(nt)] > 0
        for _ in range(3):                                         # съседите се разбират: връх → най-честият кадър около него
            гласове = np.zeros((nv, nk), np.float32)
            np.add.at(гласове, (F[има].ravel(), np.repeat(етикет[има], 3)), 1.0)
            на_връх = np.argmax(гласове, axis=1)[F]                # (nt, 3)
            предложен = np.where(на_връх[:, 1] == на_връх[:, 2], на_връх[:, 1], на_връх[:, 0])
            става = точки[предложен, np.arange(nt)] > 0.6 * np.maximum(точки[етикет, np.arange(nt)], 1e-6)
            етикет = np.where(става, предложен, етикет)
            има = точки[етикет, np.arange(nt)] > 0
        uv = UV[етикет[:, None], F]                                # (nt, 3, 2)
        uv[~има] = 0
        self._опаковай(ред, np.where(има, етикет, 255), uv)


_сцени: dict[str, Сцена] = {}
_сцени_ключ = threading.Lock()
_има_работа = threading.Condition()
_ново = threading.Condition()
_работник: threading.Thread | None = None
_заети: set[str] = set()
_пас_ключ = threading.Lock()         # един пас в даден момент — паметта е за един


def _подготви_кадър(scan_id: str, номер: int, размер=None) -> np.ndarray:
    from PIL import Image

    with Image.open(scan.SCANS / scan_id / f"k{номер:03d}.jpg") as снимка:
        снимка = снимка.convert("RGB")
        if размер is None:
            k = ДЪЛГА / max(снимка.size)
            размер = (max(14, round(снимка.size[0] * k / 14) * 14), max(14, round(снимка.size[1] * k / 14) * 14))
        return np.asarray(снимка.resize(размер, Image.BICUBIC))


def сцена_на(s: dict) -> Сцена:
    """Последният построен модел; след рестарт на сървъра се зарежда от диска (само мрежата и камерите)."""
    with _сцени_ключ:
        сцена = _сцени.get(s["id"])
        if сцена is None:
            сцена = Сцена(s["h"])
            файл = scan.SCANS / s["id"] / "model.npz"
            if файл.exists():
                with np.load(файл) as f:
                    сцена.мрежа, сцена.версия = f["mesh"].tobytes(), int(f["version"])
                    сцена.точки, сцена.камери, сцена.под_приет = f["points"], f["cameras"], bool(f["floor"])
                    сцена.pos = сцена.камери[-1] if len(сцена.камери) else None
            _сцени[s["id"]] = сцена
            while len(_сцени) > 6:
                _сцени.pop(next(iter(_сцени)))
        return сцена


def избери(frames: list, брой: int, окончателен: bool = False) -> list[int]:
    """Кои кадри влизат в паса: разпръснати по посока и по време (при ходене една и съща посока
    от друго място е нов изглед). Първият кадър е винаги вътре — той държи началото на света."""
    # На живо пасът е с малко кадри и понякога отхвърля добър кадър (върху истинска обиколка: 14 от 81 на
    # живо, 0 от същите в окончателния пас). Затова на живо кадър отпада чак след две отхвърляния, а
    # окончателният пас не гледа тези бележки — преценява сам.
    кои = [i for i, к in enumerate(frames) if к["state"] != "rejected"
           and not (к.get("bad") if окончателен else к.get("strikes", 0) >= 2)]
    if len(кои) <= брой:
        return кои
    оси = np.array([-scan3d.матрица(*frames[i]["angles"])[:, 2] for i in кои])
    време = np.arange(len(кои)) / max(len(кои) - 1, 1)
    разст = np.degrees(np.arccos(np.clip(оси @ оси.T, -1, 1))) / 60.0 + 1.5 * np.abs(време[:, None] - време[None, :])
    избрани = [0, len(кои) - 1]                           # и най-новият — човекът да види какво е снимал току-що
    най_близо = np.minimum(разст[0], разст[-1])
    while len(избрани) < брой:
        j = int(np.argmax(най_близо))
        избрани.append(j)
        най_близо = np.minimum(най_близо, разст[j])
    # размазан кадър се сменя с по-остър съсед, гледащ почти същото (до два кадъра встрани, до 16°)
    остри = np.array([frames[i].get("sharp", 1.0) for i in кои])
    заети = set(избрани)
    for място, j in enumerate(избрани[1:], 1):
        съседи = [q for q in range(max(0, j - 2), min(len(кои), j + 3)) if q not in заети and float(оси[q] @ оси[j]) > math.cos(math.radians(16))]
        if съседи:
            най = max(съседи, key=lambda q: остри[q])
            if остри[най] > 1.25 * остри[j]:
                заети.discard(j)
                заети.add(най)
                избрани[място] = най
    return sorted(кои[j] for j in set(избрани))


def острота(jpeg: bytes) -> float:
    """Колко е остър кадърът (средният модул на лапласиана върху умалено сиво копие) — размазаните от движение са ниско."""
    import io

    from PIL import Image

    with Image.open(io.BytesIO(jpeg)) as снимка:
        g = np.asarray(снимка.convert("L").resize((240, 320) if снимка.size[1] >= снимка.size[0] else (320, 240)), np.float32)
    return round(float(np.abs(g[1:-1, 1:-1] * 4 - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]).mean()), 2)


def разчети(парче: bytes) -> dict:
    """Моделът от `mesh()` обратно в масиви — за тестовете и пробите."""
    версия, nv, nt, nk = struct.unpack("<IIII", парче[4:20])
    от = 20
    кадри = np.frombuffer(парче, "<u2", nk, от)
    от += nk * 2
    V = np.frombuffer(парче, "<i2", nv * 3, от).reshape(-1, 3)
    от += nv * 6
    C = np.frombuffer(парче, np.uint8, nv * 3, от).reshape(-1, 3)
    от += nv * 3
    F = np.frombuffer(парче, "<u4", nt * 3, от).reshape(-1, 3)
    от += nt * 12
    етикет = np.frombuffer(парче, np.uint8, nt, от)
    от += nt
    uv = np.frombuffer(парче, "<u2", nt * 6, от).reshape(-1, 3, 2) / 65535
    return {"version": версия, "V": V, "C": C, "F": F, "frames": кадри, "label": етикет, "uv": uv, "size": от + nt * 12}


# --- пасовете --------------------------------------------------------------------------
def start(owner: int, name: str, room: str, height_mm: float) -> dict:
    return scan.start(owner, name, room, height_mm, auto=True, video=True)


def нов_кадър(scan_id: str) -> None:
    global _работник
    with _има_работа:
        _заети.add(scan_id)
        _има_работа.notify_all()
    with _сцени_ключ:
        if _работник is None or not _работник.is_alive():
            _работник = threading.Thread(target=_върти, name="scan-video", daemon=True)
            _работник.start()


def _върти() -> None:
    while True:
        with _има_работа:
            while not _заети:
                _има_работа.wait()
            scan_id = next(iter(_заети))
        try:
            още = _пас(scan_id, НА_ЖИВО)
        except Exception as error:                      # работникът не бива да умира
            още = False
            _бележка(scan_id, f"грешка при обработката: {error}")
        if not още:
            with _има_работа:
                _заети.discard(scan_id)
        with _ново:
            _ново.notify_all()


def _бележка(scan_id: str, текст: str) -> None:
    with scan._ключ:
        try:
            s = scan.load(scan_id)
        except KeyError:
            return
        s["video_error"] = текст
        scan._save(s)


ДОБАВЕНИ_НАЙ_МНОГО = 32      # още толкова кадри се добавят към окончателния модел (по 8 наведнъж, ~10 s на осем)


def _разшири(scan_id: str, s: dict, сцена: "Сцена", в_модела: list[int]) -> list[int]:
    """Окончателният пас побира 24 кадъра; останалите се добавят към готовия модел на групи по осем.

    Всяка група минава през мрежата заедно с до осем „опори“ — кадри от модела, гледащи в същата
    посока. Опорите са и в двете решения, затова дават прехода между тях: мащабът — от дълбочината
    им, завъртането — от посоките им, изместването — от местата им. Цели партиди, наместени така,
    се разминаваха (виж горе); тук всеки нов кадър се проверява поотделно срещу опорите си
    (`зле_наместени`) и влиза само ако се съгласува с тях."""
    кандидати = [i for i, к in enumerate(s["frames"]) if i not in в_модела and к["state"] != "rejected" and not к.get("bad")]
    if not кандидати or len(в_модела) < 6:
        return в_модела
    if len(кандидати) > ДОБАВЕНИ_НАЙ_МНОГО:
        кандидати = [кандидати[j] for j in избери([s["frames"][i] for i in кандидати], ДОБАВЕНИ_НАЙ_МНОГО, True)]
    оси = {i: -scan3d.матрица(*s["frames"][i]["angles"])[:, 2] for i in в_модела + кандидати}
    H, W = сцена.кадри[в_модела[0]]["D"].shape
    добавени: list[int] = []
    for от in range(0, len(кандидати), 8):
        нови = кандидати[от:от + 8]
        опори: list[int] = []
        for i in нови:
            опори += sorted(в_модела, key=lambda j: -float(оси[i] @ оси[j]))[:2]
        опори = list(dict.fromkeys(опори))[:8]
        ред = опори + нови
        снимки = np.stack([_подготви_кадър(scan_id, i, (W, H)) for i in ред])
        D, conf, външни, K = много_кадри(снимки, [{"номер": i, **s["frames"][i], "h": s["h"]} for i in ред])
        c2w = np.zeros((len(ред), 3, 4))
        for k in range(len(ред)):
            R, tt = външни[k][:, :3], външни[k][:, 3]
            c2w[k, :, :3], c2w[k, :, 3] = R.T, -R.T @ tt
        стари = [сцена.кадри[i] for i in опори]
        m = len(опори)
        мащаб = float(np.median([np.median(ст["D"][~ст["лоши"]]) / max(float(np.median(D[k][~ст["лоши"]])), 1e-9) for k, ст in enumerate(стари)]))
        U, _, Vt = np.linalg.svd(sum(ст["c2w"][:, :3] @ c2w[k, :, :3].T for k, ст in enumerate(стари)))
        R = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
        tt = np.median([ст["c2w"][:, 3] - мащаб * R @ c2w[k, :, 3] for k, ст in enumerate(стари)], axis=0)
        отклонения = [math.degrees(math.acos(np.clip((np.trace((R @ c2w[k, :, :3]).T @ ст["c2w"][:, :3]) - 1) / 2, -1, 1))) for k, ст in enumerate(стари)]
        if not 0.2 < мащаб < 5 or float(np.median(отклонения)) > 6:
            continue                                      # тази група не се върза с модела
        D = D * мащаб
        for k in range(len(ред)):
            c2w[k, :, :3], c2w[k, :, 3] = R @ c2w[k, :, :3], мащаб * R @ c2w[k, :, 3] + tt
        for k, ст in enumerate(стари):                     # опорите — както са в модела: срещу тях се мери
            D[k], K[k], c2w[k] = ст["D"], ст["K"], ст["c2w"]
        # добавен кадър, който не ляга плътно върху модела, прави двоен слой — прагът тук е по-строг
        лоши_тук = зле_наместени([s["frames"][i] for i in ред], D, K, c2w, съгласие=0.7)
        u, v = np.meshgrid(np.linspace(-1, 1, W), np.linspace(-1, 1, H))
        for k in range(m, len(ред)):
            i = ред[k]
            if k in лоши_тук:
                continue
            лоши = _ръбове(D[k]) | (conf[k] < np.percentile(conf[k], 12)) | ~np.isfinite(D[k]) | (D[k] <= 0)
            сцена.кадри[i] = {"D": D[k].astype(np.float32), "K": K[k].astype(np.float64), "c2w": c2w[k].copy(), "rgb": снимки[k], "лоши": лоши,
                              "R": scan3d.матрица(*s["frames"][i]["angles"]), "острота": s["frames"][i].get("sharp", 1.0),
                              "тегло": (0.7 * np.clip(1 - (u * u + v * v) / 2, 0.15, 1.0)        # добавените тежат малко по-малко от основните
                                        * np.clip(conf[k] / max(float(np.median(conf[k])), 1e-6), 0.3, 1.5)).astype(np.float32)}
            добавени.append(i)
    if добавени:
        сцена.построй(добавени, False)
    return sorted(в_модела + добавени)


def _покритие(сцена: "Сцена") -> dict | None:
    """Какво вече има около човека — за да му се каже накъде е празно. Три пояса (към пода, на височината
    на очите, към тавана) по 16 сектора; сектор е „заснет“, ако в него има достатъчно от модела."""
    if сцена.pos is None or not len(сцена.точки):
        return None
    v = сцена.точки.astype(np.float64) - np.array([сцена.pos[0], сцена.pos[1], сцена.h])
    сектор = np.floor((np.degrees(np.arctan2(v[:, 1], v[:, 0])) + 180) / 22.5).astype(int) % 16
    наклон = np.degrees(np.arctan2(v[:, 2], np.hypot(v[:, 0], v[:, 1])))
    return {име: [bool(x) for x in np.bincount(сектор[(наклон >= от) & (наклон < до)], minlength=16) >= 60]
            for име, от, до in (("low", -90, -15), ("mid", -15, 20), ("high", 20, 90))}


def зле_наместени(кадри: list, D, K, c2w, съгласие: float = 0.35) -> set[int]:
    """Кои кадри мрежата е сложила на грешно място. Върху истинска обиколка (iPhone, 14.11.2026) 9 от 24
    кадъра излязоха завъртени на 55–176° спрямо това, което телефонът казва, че е гледал — оттам
    предметите в модела се удвояваха. Две независими проверки:

    1. посоката на кадъра от мрежата срещу тази от сензора (след общото подравняване по отвеса):
       над 15° и над 2,5 пъти обичайното за тази обиколка — грешен;
    2. точките на кадъра, погледнати от другите кадри: ако стоят „във въздуха“ пред това, което
       другите са измерили там, кадърът не се съгласува с тях (под 35 % съгласие при достатъчно общо)."""
    n = len(кадри)
    if n < 5:
        return set()
    обърни = np.diag([1.0, -1.0, -1.0])
    двойки = [(c2w[k][:, :3] @ обърни, scan3d.матрица(*кадри[k]["angles"])) for k in range(n)]
    ъгли = np.zeros(n)
    кои = np.ones(n, bool)
    for _ in range(3):                                    # подравняването се смята само от съгласните
        A = sum(двойки[k][1] @ двойки[k][0].T for k in range(n) if кои[k])
        U, _, Vt = np.linalg.svd(A)
        Q = U @ np.diag([1, 1, np.linalg.det(U @ Vt)]) @ Vt
        ъгли = np.array([math.degrees(math.acos(np.clip((np.trace((Q @ a).T @ b) - 1) / 2, -1, 1))) for a, b in двойки])
        кои = ъгли <= max(float(np.median(ъгли)), 6.0)
    лоши = {k for k in range(n) if ъгли[k] > max(15.0, 2.5 * float(np.median(ъгли)))}
    H, W = D.shape[1:]
    for a in range(n):
        if a in лоши:
            continue
        Pa = точки_на(D[a], K[a], c2w[a], 6).reshape(-1, 3)
        общо = съвпадат = 0
        for b in range(n):
            if a == b or b in лоши:
                continue
            Xc = (Pa - c2w[b][:, 3]) @ c2w[b][:, :3]
            z = Xc[:, 2]
            with np.errstate(divide="ignore", invalid="ignore"):
                u, v = K[b][0, 0] * Xc[:, 0] / z + K[b][0, 2], K[b][1, 1] * Xc[:, 1] / z + K[b][1, 2]
            вътре = (z > 1e-6) & (u > 2) & (u < W - 2) & (v > 2) & (v < H - 2)
            if вътре.sum() < 60:
                continue
            мерено = D[b][v[вътре].astype(int), u[вътре].astype(int)]
            на_място = np.abs(z[вътре] - мерено) < 0.06 * мерено
            общо += int((z[вътре] < мерено * 0.90).sum() + на_място.sum())     # зад измереното е закрито — не се брои
            съвпадат += int(на_място.sum())
        if общо > 800 and съвпадат < съгласие * общо:
            лоши.add(a)
    return лоши


def _пас(scan_id: str, брой: int, задължително: bool = False) -> bool:
    """Един общ пас върху подбраните кадри → нов модел. Връща дали междувременно са дошли още кадри."""
    s = scan.load(scan_id)
    n = len(s["frames"])
    if n < ПЪРВИ_ПАС_ОТ or (not задължително and n - s.get("video_built", 0) < НОВ_ПАС_ПРИ) or s.get("plan"):
        return False
    отпаднали: set[int] = set()
    with _пас_ключ:
        t = time.monotonic()
        # Окончателният пас се повтаря до три пъти: зле наместените кадри отпадат, на тяхно място влизат
        # други и всичко се гледа заедно наново. На живо — веднъж; отпадналите не влизат в следващия пас.
        окончателен = брой >= НАКРАЯ
        for опит in range(3 if окончателен else 1):
            кои = избери(s["frames"], брой, окончателен)
            if len(кои) < 4:
                break
            първи = _подготви_кадър(scan_id, кои[0])
            снимки = np.stack([първи] + [_подготви_кадър(scan_id, i, (първи.shape[1], първи.shape[0])) for i in кои[1:]])
            D, conf, външни, K = много_кадри(снимки, [{"номер": i, **s["frames"][i], "h": s["h"]} for i in кои])
            c2w = np.zeros((len(кои), 3, 4))
            for k in range(len(кои)):
                R, tt = външни[k][:, :3], външни[k][:, 3]
                c2w[k, :, :3], c2w[k, :, 3] = R.T, -R.T @ tt
            лоши_тук = зле_наместени([s["frames"][i] for i in кои], D, K, c2w)
            for k in лоши_тук:
                if окончателен:
                    s["frames"][кои[k]]["bad"] = True
                отпаднали.add(кои[k])
            if len(лоши_тук) < 2 or len(кои) - len(лоши_тук) < 5:
                break
        добри = [k for k in range(len(кои)) if k not in лоши_тук]
        сцена = Сцена(s["h"])
        for k in добри:
            i = кои[k]
            лоши = _ръбове(D[k]) | (conf[k] < np.percentile(conf[k], 12)) | ~np.isfinite(D[k]) | (D[k] <= 0)
            u, v = np.meshgrid(np.linspace(-1, 1, D[k].shape[1]), np.linspace(-1, 1, D[k].shape[0]))
            сцена.кадри[i] = {"D": D[k].astype(np.float32), "K": K[k].astype(np.float64), "c2w": c2w[k], "rgb": снимки[k], "лоши": лоши,
                              "R": scan3d.матрица(*s["frames"][i]["angles"]), "острота": s["frames"][i].get("sharp", 1.0),
                              "тегло": (np.clip(1 - (u * u + v * v) / 2, 0.15, 1.0)
                                        * np.clip(conf[k] / max(float(np.median(conf[k])), 1e-6), 0.3, 1.5)).astype(np.float32)}
        в_модела = [кои[k] for k in добри]
        if len(в_модела) >= 3:
            сцена.начало = сцена.кадри[в_модела[0]]["c2w"][:3, 3].copy()   # първият кадър е над (0, 0) — светът не скача между пасовете
            стара = сцена_на(s)
            сцена._отвес()
            сцена.закотви(стара)
            сцена.построй([], True)
            if окончателен and сцена.мрежа:
                в_модела = _разшири(scan_id, s, сцена, в_модела)
            if сцена.мрежа:
                сцена.текстурирай(в_модела)
            сцена.камери = np.array([сцена.камера(i) for i in в_модела])
            сцена.места = {**стара.места, **{i: сцена.камера(i) for i in в_модела}}
            сцена.дълбочини = {**стара.дълбочини, **{i: сцена._дълб(i) * сцена.мащаб for i in в_модела}}
            # мястото на човека: средното на последните му кадри (един кадър трепти с 10–30 см);
            # ако скорошните кадри не са влезли в модела — остава последното известно
            скорошни = [i for i in в_модела if i >= n - 5][-3:]
            сцена.pos = np.mean([сцена.камера(i) for i in скорошни], axis=0) if скорошни else стара.pos
            # мястото от снимки е вярно до 20–30 см; по-малко преместване е трептене, не ходене — стои се
            if сцена.pos is not None and стара.pos is not None and np.linalg.norm((сцена.pos - стара.pos)[:2]) < 300:
                сцена.pos = стара.pos
        стара = сцена_на(s)
        сцена.покритие = _покритие(сцена)
        сцена.версия = стара.версия + 1 if сцена.мрежа else стара.версия
        if сцена.мрежа:
            сцена.мрежа = сцена.мрежа[:4] + struct.pack("<I", сцена.версия) + сцена.мрежа[8:]
            for к in сцена.кадри.values():                # тежкото не се пази — следващият пас го смята наново
                к.clear()
            сцена.обем = None
            with _сцени_ключ:
                _сцени[scan_id] = сцена
            np.savez(scan.SCANS / scan_id / "model.npz", mesh=np.frombuffer(сцена.мрежа, np.uint8), version=сцена.версия,
                     points=сцена.точки, cameras=сцена.камери, floor=сцена.под_приет)
    with scan._ключ:
        s = scan.load(scan_id)
        for i, к in enumerate(s["frames"][:n]):
            if к["state"] == "queued":
                к["state"] = "ok"
            к["used"] = i in в_модела
            if i in отпаднали:
                if окончателен:
                    к["bad"] = True
                else:
                    к["strikes"] = к.get("strikes", 0) + 1
        s["video_built"], s["video_notes"], s["video_ms"] = n, сцена.бележки, round((time.monotonic() - t) * 1000)
        s.pop("video_error", None)
        scan._save(s)
        return len(s["frames"]) - n >= НОВ_ПАС_ПРИ


def mesh(scan_id: str, owner: int, since: int, seconds: float = 0.0) -> bytes:
    """Моделът (мрежа от триъгълници), ако е по-нов от `since`; със `seconds` — чака да стане.
    Форматът 'DSM2' е описан в Сцена._опаковай."""
    s = scan.load(scan_id)
    if s["owner"] != owner or not s.get("video"):
        raise KeyError(scan_id)
    сцена = сцена_на(s)
    край = time.monotonic() + seconds
    while сцена.версия <= since and time.monotonic() < край:
        with _ново:
            _ново.wait(min(2.0, max(0.05, край - time.monotonic())))
    return сцена.мрежа if сцена.версия > since else b"DSM2" + struct.pack("<IIII", сцена.версия, 0, 0, 0)


def image(scan_id: str, owner: int, номер: int) -> bytes:
    """Кадърът, както е дошъл от телефона — картината върху модела се взима от него."""
    s = scan.load(scan_id)
    if s["owner"] != owner or not s.get("video") or not 0 <= номер < len(s["frames"]):
        raise KeyError(scan_id)
    return (scan.SCANS / scan_id / f"k{номер:03d}.jpg").read_bytes()


def summary(s: dict) -> dict:
    кадри = [{"state": к["state"], **({"why": к["why"]} if к.get("why") else {})} for к in s.get("frames", [])]
    сцена = сцена_на(s)
    добри = [i for i, к in enumerate(кадри) if к["state"] == "ok"]
    стая = scan3d.стая_на(s) if s.get("outlined") else None
    начало = s.get("video_origin") or [0.0, 0.0]
    return {"video": True, "frames": кадри, "ok": len(добри), "queued": sum(1 for к in кадри if к["state"] == "queued"),
            "mesh": сцена.версия, "pos": [round(float(v)) for v in сцена.pos] if сцена.pos is not None else None,
            "floor": сцена.под_приет, "ready": len(добри) >= 12 and bool(сцена.мрежа), "outlined": bool(s.get("outlined")),
            "notes": list(s.get("video_notes", [])), **({"error": s["video_error"]} if s.get("video_error") else {}),
            "cover": сцена.покритие,
            "dropped": sum(1 for к in s.get("frames", []) if к.get("bad") or к.get("strikes", 0) >= 2),
            "room": {"corners": [[round(x + начало[0]), round(y + начало[1])] for x, y in стая["ъгли"]],
                     "ceiling": round(стая["таван"]) if стая["таван"] else None} if стая else None,
            "epoch": 0, "tick": 0, "found": bool(s.get("outlined")), "coverage": {"low": [], "high": []},
            "walk": {"tried": 0, "ok": 0, "pos": None, "last": None}}


def outline(scan_id: str, owner: int) -> dict:
    """„Готово“: остатъкът от кадрите се обработва и от модела се вадят стените, таванът и мебелите —
    като отбелязвания за core/scan.py, оттам е обикновен план на Dometria."""
    from shapely.geometry import Polygon

    s = scan.load(scan_id)
    if s["owner"] != owner or not s.get("video"):
        raise KeyError(scan_id)
    if s.get("plan"):
        raise ScanError("сканирането е завършено")
    if len(s.get("frames", [])) < 8:
        raise ScanError("заснето е твърде малко — обиколете стаята бавно, докато моделът се запълни")
    with _има_работа:                                     # пасовете на живо спират; следва окончателният, с повече кадри
        _заети.discard(scan_id)
    _пас(scan_id, НАКРАЯ, задължително=True)
    s = scan.load(scan_id)
    сцена = сцена_на(s)
    if not сцена.мрежа:
        raise ScanError("от заснетото не излезе модел — обиколете стаята пак, по-бавно и на по-светло")
    P = сцена.точки.astype(np.float64)
    камери = сцена.камери
    бележки = list(s.get("video_notes", []))
    # таванът: най-високият ясен слой
    горни = P[P[:, 2] > 1800, 2]
    таван = None
    if len(горни) > 200:
        брой, ръбове = np.histogram(горни, bins=np.arange(1800, 4240, 40))
        i = int(np.argmax(брой))
        if брой[i] > 0.1 * len(горни):
            таван = float(np.median(горни[np.abs(горни - (ръбове[i] + 20)) < 80]))
    if таван is None:
        таван = 2600.0
        бележки.append("таванът не е заснет — приета е височина 2,60 м; поправете я, ако е друга")
    # стените: най-далечното във всяка посока от средата на обиколката, в лента над мебелите
    начало = np.median(камери[:, :2], axis=0)
    def профил(от, до):
        лента = P[(P[:, 2] > от) & (P[:, 2] < до)]
        v = лента[:, :2] - начало
        кош = np.floor(np.degrees(np.arctan2(v[:, 1], v[:, 0])) + 180).astype(int) % 360
        r = np.hypot(v[:, 0], v[:, 1])
        ред = np.argsort(кош, kind="stable")
        кош, r = кош[ред], r[ред]
        край_ = np.searchsorted(кош, np.arange(361))
        return np.array([np.percentile(r[край_[k]:край_[k + 1]], 85) if край_[k + 1] - край_[k] >= 5 else np.nan for k in range(360)])

    рад = профил(max(1300.0, таван - 1100), таван - 150)          # над мебелите стената се вижда чисто
    ниско = профил(300.0, таван - 150)                            # където горната част не е заснета — каквото има
    рад = np.where(np.isnan(рад), ниско, рад)
    липсват = int(np.isnan(рад).sum())
    if липсват > 70:
        raise ScanError(f"стените не са заснети от всички страни — липсват около {липсват}° от обиколката; снимайте и горната част на стените")
    има = np.flatnonzero(~np.isnan(рад))
    рад = np.interp(np.arange(360), има, рад[има], period=360)
    рад = np.median(np.stack([np.roll(рад, k) for k in range(-2, 3)]), axis=0)
    ъгли, завърти = scan3d._контур(рад, бележки)
    if Polygon(ъгли).area < 3e6:
        raise ScanError("стаята излезе под 3 м² — обиколете я пак, по-бавно")
    мебели = scan3d._мебели(np.column_stack([P[:, :2] - начало, P[:, 2]]), ъгли, завърти, s["h"], таван)

    def върни(p):
        q = np.array(p) @ завърти
        return float(q[0]), float(q[1])

    h, arm = s["h"], s["arm"]
    отбелязвания = [{"step": "corner", "angles": scan3d._ъгли_към(*върни(p), таван, h, arm), "auto": True} for p in ъгли]
    отбелязвания.append({"step": "close", "auto": True})
    for м in мебели:
        A, B = върни(м["A"]), върни(м["B"])
        отбелязвания += [
            {"step": "furniture", "category": м["category"], "angles": scan3d._ъгли_към(*A, 0.0, h, arm), "auto": True},
            {"step": "furniture", "angles": scan3d._ъгли_към(*B, 0.0, h, arm), "auto": True},
            {"step": "furniture", "angles": scan3d._ъгли_към((A[0] + B[0]) / 2, (A[1] + B[1]) / 2, м["top"], h, arm), "auto": True}]
        if м.get("C") is not None:
            отбелязвания.append({"step": "furniture-back", "angles": scan3d._ъгли_към(*върни(м["C"]), 0.0, h, arm), "auto": True})
    with scan._ключ:
        s = scan.load(scan_id)
        s["marks"], s["ceiling_manual"], s["scale"] = отбелязвания, float(таван), 1.0
        s["outlined"], s["room_auto"], s["auto_notes"] = True, True, бележки
        s["video_origin"] = [float(начало[0]), float(начало[1])]
        if not scan.compute(s)["polygon"]:
            raise ScanError("от заснетото не излезе затворена стая — обиколете я още веднъж, по-бавно")
        scan._save(s)
    return scan.state(s)
