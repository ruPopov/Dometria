"""Формата от всички изрязани изгледи — с истинската перспектива на всяка снимка.

Обвивката по силуетите (`core.reconstruct.hull`) приема, че снимката отпред е
точно отпред и без перспектива, и ползва само два изгледа. Снимките на
магазините не са такива: камерата е на 3–5 м и малко над продукта (вижда се
седалката отгоре, задните крака са по-горе и по-навътре от предните). От два
изгледа без перспектива излизат и крака-фантоми: всяка колона от силуета отпред
се пресича с всяка от силуета отстрани — осем крака вместо четири.

Тук всеки изглед има **камера** — ъгъл около продукта, височина, разстояние и
мястото на продукта в кадъра — и тялото е това, което остава вътре във всички
силуети едновременно (отпред, отстрани, отзад, под ъгъл). Камерите не са
известни, затова се напасват: търсят се тези, при които изгледите си
съвпадат най-добре —

    покритие   колко от всеки силует е обяснено от тялото (несъгласувани камери
               изяждат тялото — най-напред тънките крака);
    размери    тялото трябва да стига до шестте стени на обявения габарит —
               иначе всяко малко тяло някъде вътре е „съгласувано“.

Това е цикълът „построй → сравни със снимките → поправи → пак“, но с числа, не
с въпроси към Gemini: всяка стъпка мести една камера и гледа дали оценката
расте. Накъде гледа лицето на снимката отстрани и от коя страна е снимката под
ъгъл, също не се пита — пробват се и двете и остава по-съгласуваното.

Координатите са на продукта, в мм: x — отляво надясно, гледано отпред, y — от
гърба към лицето, z — от пода. Азимут 0° е камера точно отпред, +90° — откъм
дясната страна на гледащия (лицето на продукта тогава е вляво в кадъра),
−90° — откъм лявата (лицето е вдясно), 180° — отзад.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

НОМИНАЛНИ = {"front": (0.0,), "back": (180.0,), "side": (-90.0, 90.0), "three_quarter": (35.0, -35.0)}
ВИСОЧИНА_НАЧАЛО = 6.0           # градуса над хоризонта — обичайно за продуктова снимка
РАЗСТОЯНИЕ_НАЧАЛО = 5.0         # пъти най-големия размер
ГРАНИЦИ = {"elevation": (-4.0, 28.0), "distance": (1.8, 40.0)}
СИМЕТРИЧЕН_ОТ = 0.93            # IoU на силуета отпред с огледалния му
МИН_НАД_СЕДАЛКАТА_MM = 90.0     # под това над седалката е възглавница, не подлакътник
ГУБИ_ОТ_ОГЛЕДАЛОТО = 0.012      # толкова покритие може да струва огледалното тяло, за да се приеме


@dataclass
class Camera:
    azimuth: float
    elevation: float = ВИСОЧИНА_НАЧАЛО
    distance: float = 4000.0      # мм от центъра на продукта
    scale: float = 1.0            # пиксели на мм в равнината през центъра
    ox: float = 0.0               # къде е центърът на продукта в кадъра, пиксели
    oy: float = 0.0

    def axes(self):
        a, e = math.radians(self.azimuth), math.radians(self.elevation)
        към_камерата = np.array([math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)])
        надясно = np.array([math.cos(a), -math.sin(a), 0.0])
        нагоре = np.array([-math.sin(a) * math.sin(e), -math.cos(a) * math.sin(e), math.cos(e)])
        return към_камерата, надясно, нагоре

    def project(self, points: np.ndarray, centre: np.ndarray):
        """Точки (N, 3) в мм → (колона, ред, разстояние от камерата) в кадъра."""
        към, надясно, нагоре = self.axes()
        q = points - centre
        t = self.distance - q @ към
        k = self.distance / np.maximum(t, 1.0)
        return self.scale * (q @ надясно) * k + self.ox, self.oy - self.scale * (q @ нагоре) * k, t

    def as_dict(self) -> dict:
        return {k: round(float(v), 3) for k, v in self.__dict__.items()}


@dataclass
class View:
    kind: str                     # front | back | side | three_quarter
    mask: np.ndarray              # силуетът в кадъра (ред 0 — горе), с дупките
    path: str = ""
    camera: Camera | None = None
    coverage: float = 0.0         # колко от силуета обяснява тялото
    iou: float = 0.0              # готовият модел срещу силуета, в кадъра
    notes: list[str] = field(default_factory=list)


def _bbox(mask: np.ndarray):
    ys, xs = np.where(mask)
    return float(xs.min()), float(xs.max() + 1), float(ys.min()), float(ys.max() + 1)


def small(mask: np.ndarray, side: int) -> tuple[np.ndarray, float]:
    """Силуетът, смален до най-много `side` пиксела, и колко пъти."""
    k = side / max(mask.shape)
    if k >= 1:
        return mask, 1.0
    img = Image.fromarray(mask.astype(np.uint8) * 255).resize(
        (max(1, round(mask.shape[1] * k)), max(1, round(mask.shape[0] * k))), Image.BILINEAR)
    return np.asarray(img) > 127, k


def initial_camera(kind: str, azimuth: float, mask: np.ndarray, size_mm) -> Camera:
    """Камера по подразбиране, нагласена така, че обявеният габарит да застане
    върху силуета в кадъра."""
    размери = np.array(size_mm, float)
    cam = Camera(azimuth, ВИСОЧИНА_НАЧАЛО, РАЗСТОЯНИЕ_НАЧАЛО * float(размери.max()))
    ъгли = np.array([[x, y, z] for x in (0, размери[0]) for y in (0, размери[1]) for z in (0, размери[2])])
    u, v, _ = cam.project(ъгли, размери / 2)
    x0, x1, y0, y1 = _bbox(mask)
    cam.scale = float(((x1 - x0) / (u.max() - u.min()) + (y1 - y0) / (v.max() - v.min())) / 2)
    u, v, _ = cam.project(ъгли, размери / 2)
    cam.ox += (x0 + x1) / 2 - (u.min() + u.max()) / 2
    cam.oy += (y0 + y1) / 2 - (v.min() + v.max()) / 2
    return cam


class Carver:
    """Тялото в решетка и оценката на един набор камери."""

    def __init__(self, size_mm, masks: list[np.ndarray], cells: int = 72, margin_px: float = 1.0,
                 mirror: bool = False):
        self.mirror = mirror              # огледален продукт: тялото се пресича с огледалния си образ
        self.size = np.array(size_mm, float)
        self.centre = self.size / 2
        step = float(self.size.max()) / cells
        self.n = tuple(max(6, int(round(v / step))) for v in self.size)
        оси = [(np.arange(k) + 0.5) * (s / k) for k, s in zip(self.n, self.size)]
        X, Y, Z = np.meshgrid(*оси, indexing="ij")
        self.points = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)
        self.index = np.stack(np.meshgrid(*(np.arange(k) for k in self.n), indexing="ij"), 0).reshape(3, -1)
        self.masks = masks
        # силуетът, леко разширен: остатъчната грешка на камерите иначе изяжда тънките части
        self.loose = [ndimage.binary_dilation(m, iterations=max(1, int(round(margin_px)))) if margin_px > 0 else m
                      for m in masks]
        # тежест на всеки пиксел от силуета: тънките части и ръбът тежат повече от
        # вътрешността — иначе краката (2–3 % от площта) не влияят на напасването
        self.weight = []
        for m in masks:
            навътре = ndimage.distance_transform_edt(m)
            w = (0.15 + np.exp(-навътре / 3.0)) * m
            self.weight.append(w / max(1e-9, w.sum()))
        self.inside: list[np.ndarray | None] = [None] * len(masks)
        self.pixel: list[np.ndarray | None] = [None] * len(masks)

    def place(self, i: int, cam: Camera) -> None:
        """Кои клетки попадат в силуета на изглед i при тази камера."""
        h, w = self.masks[i].shape
        u, v, _ = cam.project(self.points, self.centre)
        col, row = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
        в_кадъра = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        pix = np.where(в_кадъра, row * w + col, 0)
        self.inside[i] = в_кадъра & self.loose[i].ravel()[pix]
        self.pixel[i] = np.where(в_кадъра, pix, -1)

    def recentre(self, i: int, cam: Camera) -> Camera:
        """Същата камера, но с мащаб и място в кадъра такива, че сегашното тяло да
        застане върху силуета (по рамките им). Без това смяната на височината или
        разстоянието само размества тялото спрямо снимката и изглежда по-лоша."""
        if any(x is None for x in self.inside):
            return cam
        occ = self.occupancy()
        if occ.sum() < 50:
            return cam
        u, v, _ = replace(cam, scale=1.0, ox=0.0, oy=0.0).project(self.points[occ], self.centre)
        x0, x1, y0, y1 = _bbox(self.masks[i])
        ширина, височина = float(u.max() - u.min()), float(v.max() - v.min())
        if ширина < 1e-6 or височина < 1e-6:
            return cam
        мащаб = ((x1 - x0) / ширина + (y1 - y0) / височина) / 2
        return replace(cam, scale=мащаб, ox=(x0 + x1) / 2 - мащаб * (u.min() + u.max()) / 2,
                       oy=(y0 + y1) / 2 + мащаб * (v.min() + v.max()) / 2)

    def occupancy(self) -> np.ndarray:
        occ = self.inside[0].copy()
        for ins in self.inside[1:]:
            occ &= ins
        if self.mirror:
            обем = occ.reshape(self.n)
            occ = (обем & обем[::-1]).ravel()
        return occ

    def score(self, weight_size: float = 2.0) -> tuple[float, list[float], float]:
        """(оценка, покритието на всеки изглед, недостигът до габарита)."""
        occ = self.occupancy()
        if not occ.any():
            return -1.0, [0.0] * len(self.masks), 1.0
        покрития = []
        for i, mask in enumerate(self.masks):
            pix = self.pixel[i][occ]
            попадения = np.bincount(pix[pix >= 0], minlength=mask.size).reshape(mask.shape) > 0
            попадения = ndimage.binary_dilation(попадения)          # клетките са по-едри от пикселите
            покрития.append(float(self.weight[i][попадения & mask].sum()))
        недостиг = 0.0
        for ос in range(3):
            заети = np.bincount(self.index[ос][occ], minlength=self.n[ос]) > 0
            къде = np.where(заети)[0]
            недостиг += 1.0 - (къде.max() - къде.min() + 1) / self.n[ос]
        недостиг /= 3
        return float(np.mean(покрития)) - weight_size * недостиг, покрития, недостиг


СТЪПКИ = (("azimuth", 4.0), ("elevation", 3.0), ("distance", 0.25), ("scale", 0.03), ("ox", 2.0), ("oy", 2.0))


def _moved(cam: Camera, name: str, delta: float) -> Camera:
    if name == "distance":
        стойност = cam.distance * math.exp(delta)
    elif name == "scale":
        стойност = cam.scale * math.exp(delta)
    else:
        стойност = getattr(cam, name) + delta
    return replace(cam, **{name: стойност})


def _allowed(cam: Camera, kind: str, nominal: float, size_max: float) -> bool:
    if not ГРАНИЦИ["elevation"][0] <= cam.elevation <= ГРАНИЦИ["elevation"][1]:
        return False
    if not ГРАНИЦИ["distance"][0] * size_max <= cam.distance <= ГРАНИЦИ["distance"][1] * size_max:
        return False
    допуск = 28.0 if kind == "three_quarter" else 12.0
    return abs(cam.azimuth - nominal) <= допуск


def fit(size_mm, masks: list[np.ndarray], kinds: list[str], azimuths: list[float],
        cells: int = 64, side: int = 120, rounds: int = 9, cameras: list[Camera] | None = None,
        step: float = 1.0, sweep: bool = False, mirror: bool = False):
    """Камерите, при които изгледите си съвпадат най-добре (спускане по една
    координата с намаляваща стъпка). Връща (камери в пикселите на подадените
    маски, оценка, покрития, недостиг до габарита)."""
    малки, мащаби = zip(*(small(m, side) for m in masks))
    carver = Carver(size_mm, list(малки), cells, mirror=mirror)
    size_max = float(max(size_mm))
    if cameras is None:
        cams = [initial_camera(k, az, m, size_mm) for k, az, m in zip(kinds, azimuths, малки)]
    else:
        cams = [replace(c, scale=c.scale * k, ox=c.ox * k, oy=c.oy * k) for c, k in zip(cameras, мащаби)]
    for i, cam in enumerate(cams):
        carver.place(i, cam)
    състояние = list(carver.score())                    # [оценка, покрития, недостиг]

    def пробвай(i: int, проба: Camera) -> bool:
        if not _allowed(проба, kinds[i], azimuths[i], size_max):
            return False
        стара = carver.inside[i], carver.pixel[i]
        carver.place(i, проба)
        нова = carver.score()
        if нова[0] > състояние[0] + 1e-5:
            състояние[:] = нова
            cams[i] = проба
            return True
        carver.inside[i], carver.pixel[i] = стара
        return False

    def спускане(стъпка: float) -> None:
        for _ in range(rounds):
            подобрено = False
            for i in range(len(cams)):
                for име, големина in СТЪПКИ:
                    for знак in (1.0, -1.0):
                        проба = _moved(cams[i], име, знак * големина * стъпка)
                        if име in ("azimuth", "elevation", "distance"):
                            # с пренагласяне на мащаба и мястото — и без него: което е по-добро
                            if пробвай(i, carver.recentre(i, проба)) or пробвай(i, проба):
                                подобрено = True
                                break
                        elif пробвай(i, проба):
                            подобрено = True
                            break
            if not подобрено:
                стъпка *= 0.5
                if стъпка < 0.06:
                    break

    спускане(step)
    if sweep:
        # височината на камерата има местни върхове (ниска камера отблизо прилича на
        # висока отдалеч) — обхожда се цялата, с пренагласяне, и остава по-добрата
        for i in range(len(cams)):
            for височина in np.arange(0.0, 22.1, 2.0):
                for разстояние in (cams[i].distance, РАЗСТОЯНИЕ_НАЧАЛО * size_max):
                    пробвай(i, carver.recentre(i, replace(cams[i], elevation=float(височина), distance=разстояние)))
        спускане(step * 0.5)
    оценка, покрития, недостиг = състояние
    върнати = [replace(c, scale=c.scale / k, ox=c.ox / k, oy=c.oy / k) for c, k in zip(cams, мащаби)]
    return върнати, оценка, покрития, недостиг


def symmetric(front_mask: np.ndarray) -> bool:
    """Огледален ли е продуктът (ляво-дясно) — по силуета отпред."""
    ys, xs = np.where(front_mask)
    if not len(xs):
        return False
    m = front_mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    огледало = m[:, ::-1]
    обединение = (m | огледало).sum()
    return bool(обединение and (m & огледало).sum() / обединение >= СИМЕТРИЧЕН_ОТ)


def calibrate(size_mm, views: list[View], quick_rounds: int = 3, fine: bool = True) -> tuple[list[View], dict]:
    """Камера за всеки изглед. Посоките, които снимките не казват (накъде гледа
    лицето отстрани, от коя страна е снимката под ъгъл), се пробват всички —
    кратко — и най-съгласуваната се напасва докрай."""
    import itertools

    masks = [v.mask for v in views]
    kinds = [v.kind for v in views]
    избори = []
    for v in views:
        възможни = НОМИНАЛНИ[v.kind]
        if v.camera is not None:                 # посоката е известна (от човек или от магазина)
            възможни = (v.camera.azimuth,)
        избори.append(възможни)
    съчетания = list(itertools.product(*избори))
    проби = []
    for азимути in съчетания:
        if len(съчетания) > 1:
            cams, оценка, _, _ = fit(size_mm, masks, kinds, list(азимути), cells=44, side=90, rounds=quick_rounds)
        else:
            cams, оценка = None, 0.0
        проби.append((оценка, азимути, cams))
    проби.sort(key=lambda p: -p[0])
    _, азимути, cams = проби[0]
    cams, оценка, покрития, недостиг = fit(size_mm, masks, kinds, list(азимути), cameras=cams, sweep=True)
    # Огледален ли е продуктът (ляво-дясно)? Ако да, тялото трябва да съвпада и с
    # огледалния си образ — все едно има двойно повече изгледи; това нагласява и
    # снимка „отпред“, снета леко встрани. Решава се по числата: огледалното
    # напасване не бива да губи покритие спрямо обикновеното.
    огл, оценка_огл, покрития_огл, недостиг_огл = fit(size_mm, masks, kinds, list(азимути), cameras=cams,
                                                    sweep=True, mirror=True)
    mirror = оценка_огл >= оценка - ГУБИ_ОТ_ОГЛЕДАЛОТО
    if mirror:
        cams, оценка, покрития, недостиг = огл, оценка_огл, покрития_огл, недостиг_огл
    # втори път, на по-ситна решетка и с малки стъпки: краката са 3–4 % от размера и
    # грешка от един-два пиксела на грубата решетка ги реже
    if fine:
        cams, оценка, покрития, недостиг = fit(size_mm, masks, kinds, list(азимути), cells=104, side=230,
                                               rounds=7, cameras=cams, step=0.3, mirror=mirror)
    for v, cam, п in zip(views, cams, покрития):
        v.camera, v.coverage = cam, round(п, 4)
    доклад = {"score": round(оценка, 4), "coverage": [round(п, 4) for п in покрития],
              "size_shortfall": round(недостиг, 4), "mirror": bool(mirror),
              "mirror_score": round(оценка_огл, 4),
              "tried": [{"azimuths": list(a), "score": round(s, 4)} for s, a, _ in проби]}
    return views, доклад


def carve(size_mm, views: list[View], cells: int = 200, margin: float = 0.0025, mirror: bool = False):
    """Заетостта [x, y, z] (0..1) на тялото вътре във всички силуети, с напаснатите
    камери, и стъпките на решетката в мм. `mirror` — огледален продукт: тялото
    се пресича с огледалния си образ (все едно има и огледални камери)."""
    size = np.array(size_mm, float)
    step = float(size.max()) / cells
    n = tuple(max(8, int(round(v / step))) for v in size)
    оси = [(np.arange(k) + 0.5) * (s / k) for k, s in zip(n, size)]
    occ = np.ones(n, np.float32)
    # по слоеве по z — цялата решетка наведнъж е стотици мегабайти координати
    X, Y = np.meshgrid(оси[0], оси[1], indexing="ij")
    for view in views:
        mask = view.mask
        h, w = mask.shape
        запас = max(1, int(round(margin * max(h, w))))
        # Силуетът се размива колкото е една клетка в кадъра: заетостта на клетка на ръба
        # става дял (0..1), не 0 или 1. С рязък ръб полегатите повърхности излизат на
        # тераси — по една на всеки слой от решетката.
        клетка_px = view.camera.scale * step
        мека = ndimage.gaussian_filter(ndimage.binary_dilation(mask, iterations=запас).astype(np.float32),
                                       max(0.8, 0.55 * клетка_px))
        for k, z in enumerate(оси[2]):
            pts = np.stack([X.ravel(), Y.ravel(), np.full(X.size, z)], 1)
            u, v, _ = view.camera.project(pts, size / 2)
            стойност = ndimage.map_coordinates(мека, [v - 0.5, u - 0.5], order=1, mode="constant", cval=0.0)
            occ[:, :, k] = np.minimum(occ[:, :, k], стойност.reshape(n[0], n[1]))
    if mirror:
        occ = np.minimum(occ, occ[::-1])
    return occ, tuple(float(s / k) for s, k in zip(size, n)), bool(mirror)


def mesh_of(occ: np.ndarray, steps, smooth: float = 1.4, taubin: int = 40, relax: int = 220):
    """Повърхността на тялото в мм на продукта (marching cubes + заглаждане);
    трохите по ръба на маските отпадат. `relax` — колко стъпки се отпускат дебелите
    тапицирани части (виж `relax_thick`)."""
    import trimesh
    from skimage.measure import marching_cubes

    обем = np.pad(occ, 3)
    твърдо = обем > 0.5
    if smooth > 0:
        обем = ndimage.gaussian_filter(обем, smooth)
    verts, faces, _, _ = marching_cubes(обем, 0.5, spacing=steps)
    verts -= np.array(steps) * 2.5                 # подложката (3 клетки) и центъра на клетката (½)
    mesh = trimesh.Trimesh(verts, faces, process=True)
    части = mesh.split(only_watertight=False)
    if len(части) > 1:
        голям = max(abs(p.volume) for p in части) or 1.0
        mesh = trimesh.util.concatenate([p for p in части if abs(p.volume) >= 0.004 * голям]
                                        or [max(части, key=lambda p: len(p.faces))])
    # пресечените силуети дават ръбести равнини; Taubin ги заобля, без да свива тялото
    trimesh.smoothing.filter_taubin(mesh, lamb=0.6, nu=0.63, iterations=taubin)
    if relax > 0:
        relax_thick(mesh, твърдо, steps, relax)
    return mesh


def relax_thick(mesh, solid: np.ndarray, steps, iterations: int = 220, depth: float = 7.0) -> None:
    """Отпуска повърхността само на **дебелите** части (на място). Пресечените силуети
    оставят по тапицерията плитки ивици и ръбове на 4–5 см един от друг — следи от
    камерите, не форма на предмета; върху гладко тяло се виждат веднага. Връх е „върху
    дебело“, ако на `depth` клетки навътре по нормалата още е дълбоко в тялото (тяло,
    по-дебело от ~11 см); крак или летва са по-тънки — там се излиза от другата страна
    и върхът не се пипа. Така краката и рамките остават каквито са, без да се късат.

    `solid` — заетостта с подложка от 3 клетки (както в `mesh_of`)."""
    from scipy.sparse import coo_matrix, diags

    навътре = ndimage.distance_transform_edt(solid)
    стъпки = np.array(steps, float)
    v = np.asarray(mesh.vertices, float)
    нормали = np.asarray(mesh.vertex_normals, float) * depth * float(стъпки.mean())
    дълбоко = np.zeros(len(v))
    for посока in (-1.0, 1.0):            # накъдето и да сочат нормалите на мрежата — едната страна е навътре
        индекс = np.round((v + посока * нормали) / стъпки + 2.5).astype(int)
        for ос in range(3):
            индекс[:, ос] = np.clip(индекс[:, ос], 0, solid.shape[ос] - 1)
        дълбоко = np.maximum(дълбоко, навътре[индекс[:, 0], индекс[:, 1], индекс[:, 2]])
    тегло = np.clip((дълбоко - 4.0) / 3.0, 0.0, 1.0)
    if not (тегло > 0).any():
        return
    ръбове = mesh.edges_unique
    n = len(v)
    A = coo_matrix((np.ones(len(ръбове) * 2), (np.r_[ръбове[:, 0], ръбове[:, 1]], np.r_[ръбове[:, 1], ръбове[:, 0]])),
                   shape=(n, n)).tocsr()
    степен = np.asarray(A.sum(1)).ravel()
    средно = diags(1.0 / np.maximum(степен, 1.0)) @ A
    # теглото се заглажда по повърхността: рязка граница между „пипа се“ и „не се пипа“ оставя гънка
    for _ in range(6):
        тегло = np.minimum(тегло, средно @ тегло) * 0.5 + тегло * 0.5
    стъпка = (0.5 * тегло)[:, None]
    for _ in range(iterations):
        v = v + стъпка * (средно @ v - v)
    mesh.vertices = v


def silhouette_of(mesh, camera: Camera, shape, size_mm) -> np.ndarray:
    """Силуетът на мрежа (в мм на продукта) в кадъра на камерата."""
    from PIL import ImageDraw

    h, w = shape
    u, v, _ = camera.project(np.asarray(mesh.vertices, float), np.array(size_mm, float) / 2)
    img = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(img)
    точки = np.stack([u, v], 1)
    for f in np.asarray(mesh.faces):
        draw.polygon([tuple(точки[i]) for i in f], fill=255)
    return np.asarray(img) > 127


def frame_iou(a: np.ndarray, b: np.ndarray) -> float:
    """IoU в самия кадър — без изрязване и разпъване: мястото и мащабът също се броят."""
    обединение = (a | b).sum()
    return round(float((a & b).sum() / обединение), 4) if обединение else 0.0


def measure(mesh, views: list[View], size_mm) -> dict[str, float]:
    """Готовото тяло срещу всяка снимка, от нейната камера."""
    out = {}
    for v in views:
        v.iou = frame_iou(silhouette_of(mesh, v.camera, v.mask.shape, size_mm), v.mask)
        out[v.kind] = v.iou
    return out


def from_gltf(mesh, size_mm):
    """Мрежа в координатите на огледа (glTF, м) → в мм на продукта (обратното на `hull.to_gltf`)."""
    W, D, _ = size_mm
    m = mesh.copy()
    v = np.asarray(m.vertices, float)
    m.vertices = np.stack([W / 2 - v[:, 0] * 1000.0, D / 2 - v[:, 2] * 1000.0, v[:, 1] * 1000.0], 1)
    return m


def cutout_mask(a: np.ndarray, holes: bool = True) -> np.ndarray:
    """Силуетът на изрязан студиен кадър — за ваене. `mask_with_holes` дели по цвят: при
    светла тапицерия на светъл фон осветената страна на плата е точно в цвета на фона,
    минава за фон и ръбът излиза нахапан — а всяка неравност по него става ръб по цялата
    ширина на модела.

    Фонът на студийна снимка обаче е **гладък**, а платът, дървото и плетката имат
    тъкан. Затова фон е само това, което е и в цвета на фона, и гладко наоколо (местното
    отклонение на яркостта в прозорец от около 1 % от кадъра), и е свързано с края на
    кадъра; същото, но затворено вътре в предмета — дупка (пролуката под подлакътника).
    Гладък предмет в цвета на фона (бял лак на бяло) се хваща от стария начин — по
    ръба му; двата силуета се обединяват. Накрая контурът се изглажда на 0,3 % от
    кадъра — колкото са власинките, много под дебелината на крак или летва."""
    from core.reconstruct.views import hsv, mask_with_holes

    h, w = a.shape[:2]
    r = max(2, int(round(0.0022 * max(h, w))))          # малък прозорец: ореолът около предмета е тесен
    яркост = a.mean(axis=2)
    # тъканта е дребна неравност; меката сянка на пода е плавен преход — той се маха
    # (яркостта минус загладената яркост), иначе сянката минава за „не гладко“
    дребно = яркост - ndimage.gaussian_filter(яркост, float(r))
    отклонение = np.sqrt(np.maximum(ndimage.uniform_filter(дребно ** 2, 2 * r + 1), 0.0))
    ръб = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    фон_цвят = np.median(ръб, axis=0)
    s_ = hsv(a)
    # в цвета на фона (както в `product_mask`). „Безцветно и малко по-тъмно“ не се брои за
    # фон: така изглежда меката сянка, но и гладък светлосив плат
    като_фона = (np.abs(a - фон_цвят).max(axis=2) < 0.09) | ((s_[..., 2] > 0.86) & (s_[..., 1] < 0.08))
    шум = float(np.median(np.concatenate([отклонение[0], отклонение[-1], отклонение[:, 0], отклонение[:, -1]])))
    гладко = отклонение < max(0.006, 3.0 * шум)
    кандидат = като_фона & гладко
    етикети, _ = ndimage.label(кандидат)
    по_края = set(np.unique(np.concatenate([етикети[0], етикети[-1], етикети[:, 0], етикети[:, -1]]))) - {0}
    фон = np.isin(етикети, list(по_края))
    # прозорецът „вижда“ ръба на предмета на 2r пиксела от него — фонът се връща дотам,
    # но само през пиксели в неговия цвят (и не по-навътре: осветеният плат остава)
    фон = ndimage.binary_dilation(фон, iterations=2 * r + 2, mask=като_фона)
    # тесните пролуки (между два крака) са изцяло в „ореола“ на ръбовете — там фонът
    # продължава докрай; навътре в осветения плат (далеч от всеки цветен ръб) — не
    ореол = като_фона & ndimage.binary_dilation(~като_фона, iterations=2 * r + 2)
    фон = ndimage.binary_propagation(фон, mask=фон | ореол)
    mask = ndimage.binary_opening(ndimage.binary_fill_holes(~фон), iterations=2)
    if holes:
        вътре = кандидат & ~np.isin(етикети, list(по_края)) & mask
        вътре = ndimage.binary_opening(вътре, iterations=2)
        ет, брой = ndimage.label(вътре)
        if брой:
            големини = ndimage.sum(вътре, ет, range(1, брой + 1))
            дупки = np.isin(ет, [i + 1 for i, g in enumerate(големини) if g >= 0.002 * mask.sum()])
            mask &= ~ndimage.binary_dilation(дупки, iterations=2 * r + 2, mask=като_фона)
    mask |= mask_with_holes(a, holes=holes)
    сигма = max(1.0, 0.003 * max(h, w))
    гладка = ndimage.gaussian_filter(mask.astype(np.float32), сигма) > 0.5
    етикети, брой = ndimage.label(гладка)
    if брой > 1:
        големини = ndimage.sum(гладка, етикети, range(1, брой + 1))
        гладка = етикети == (int(np.argmax(големини)) + 1)
    return гладка


def load_views(images: list[dict], holes: bool = True, max_side: int = 900) -> list[View]:
    """Изрязаните изгледи от записа (по един от вид): силуетът с дупките."""
    from core.reconstruct.views import load_rgb

    out, взети = [], set()
    for kind in ("front", "side", "back", "three_quarter"):
        for img in images:
            if img.get("view_hint") == kind and img.get("path") and Path(img["path"]).exists() and kind not in взети:
                mask = cutout_mask(load_rgb(img["path"], max_side), holes=holes)
                if mask.sum() < 0.02 * mask.size:
                    continue
                out.append(View(kind, mask, img["path"]))
                взети.add(kind)
    return out


# --- седалката: вдлъбнатината, която силуетите не виждат -----------------------------

def seat_cavity(occ: np.ndarray, steps, seat_height_mm: float, seat_depth_mm: float | None = None,
                shell_mm: float | None = None) -> tuple[np.ndarray, dict]:
    """Издълбава мястото за сядане. Отвън кресло с подлакътници е плътно тяло —
    от никой от четирите изгледа не се вижда, че вътре е празно — и обвивката
    излиза буца. Магазинът обаче казва височината на седалката (и дълбочината ѝ):
    над нея, пред облегалката и между подлакътниците няма нищо.

    * облегалката: вътрешната ѝ страна е външната (от силуета отстрани), изместена
      с дебелината ѝ; дебелината е това, което остава зад седалката —
      предният ръб на седалката минус дълбочината ѝ;
    * подлакътниците: вътрешната страна е външната, изместена със същата
      дебелина (корпусът на тапицираните кресла е с една дебелина), най-много
      една пета от ширината;
    * стол без подлакътници: там силуетът отстрани вече е изрязал празното и
      няма какво да се дълбае.

    Връща новата заетост и какво е направено."""
    sx, sy, sz = steps
    nx, ny, nz = occ.shape
    твърдо = occ > 0.5
    k0 = int(round(seat_height_mm / sz))
    if not 2 <= k0 < nz - 3:
        return occ, {"carved": False, "why": "височината на седалката е извън тялото"}
    среда = slice(int(nx * 0.35), int(nx * 0.65) + 1)
    # предният ръб на седалката: най-предната заета клетка малко под горния ѝ край
    под = твърдо[среда, :, max(0, k0 - 3):k0].any(axis=(0, 2))
    if not под.any():
        return occ, {"carved": False, "why": "на височината на седалката няма тяло"}
    j_пред = int(np.where(под)[0].max())
    # гърбът отвън на всяка височина (по средата)
    гръб_вън = np.full(nz, -1)
    for k in range(k0, nz):
        ред = твърдо[среда, :, k].any(axis=0)
        if ред.any():
            гръб_вън[k] = int(np.where(ред)[0].min())
    if гръб_вън[k0] < 0:
        return occ, {"carved": False, "why": "над седалката няма облегалка"}
    # гладка линия на гърба: стъпалата на решетката иначе излизат като ребра по облегалката
    има_гръб = гръб_вън >= 0
    гладък = ndimage.gaussian_filter1d(np.where(има_гръб, гръб_вън, гръб_вън[има_гръб][-1]).astype(float), 2.0)
    if seat_depth_mm:
        j_гръб = j_пред - int(round(seat_depth_mm / sy))
        дебелина = (j_гръб - гръб_вън[k0]) * sy
    else:
        дебелина = shell_mm or 110.0
    D = ny * sy
    дебелина = float(np.clip(дебелина, 55.0, 0.42 * D))
    if shell_mm is None:
        shell_mm = float(np.clip(дебелина * 0.85, 55.0, 0.2 * nx * sx))
    t_гръб, t_ръка = int(round(дебелина / sy)), int(round(shell_mm / sx))
    # Колко високо е плътно над равнината на седалката във всяка отвесна колона. Между
    # подлакътниците обвивката е пълна до тяхната височина — това се дълбае. Издутата
    # среда на възглавницата и меките ръбове стърчат само няколко сантиметра над
    # обявената височина — те са седалката, не се пипат (иначе остават люспи).
    над = твърдо[:, :, k0:]
    пълно_до = np.where(над.any(axis=2), над.shape[2] - np.argmax(над[:, :, ::-1], axis=2), 0)
    висока = пълно_до * sz >= МИН_НАД_СЕДАЛКАТА_MM
    празно = np.zeros(occ.shape, bool)
    for k in range(k0, nz):
        if гръб_вън[k] < 0:
            continue
        j0 = int(round(гладък[k])) + t_гръб               # вътрешната страна на облегалката
        if j0 >= ny:
            continue
        for j in range(j0, ny):
            ред = твърдо[:, j, k]
            if not ред.any():
                continue
            къде = np.where(ред)[0]
            i0, i1 = int(къде.min()) + t_ръка, int(къде.max()) - t_ръка + 1
            if i1 > i0:
                празно[i0:i1, j, k] = висока[i0:i1, j]
    издълбано = int((празно & твърдо).sum())
    # меки ръбове на вдлъбнатината — тапицерията няма остри ръбове
    нова = np.minimum(occ, 1.0 - ndimage.gaussian_filter(празно.astype(np.float32), 1.3))
    дял = издълбано / max(1, int(твърдо.sum()))
    if дял < 0.03:
        return occ, {"carved": False, "why": "над седалката вече е празно — няма подлакътници"}
    return нова, {"carved": True, "seat_height_mm": seat_height_mm, "seat_depth_mm": seat_depth_mm,
                  "back_thickness_mm": round(дебелина, 1), "arm_thickness_mm": round(shell_mm, 1),
                  "removed_share": round(дял, 3)}


# --- материалите: кое от тялото е тапицерия и кое — дърво, по самите снимки -----------

def _lab(rgb: np.ndarray) -> np.ndarray:
    from core.reconstruct.views import lab

    return lab(rgb.reshape(1, -1, 3))[0]


def colour_classes(views: list[View], max_classes: int = 3, min_share: float = 0.01, merge_de: float = 16.0):
    """Основните цветове на продукта по всички изрязани снимки: [(sRGB 0..1, дял)].
    k-средни в Lab; близките се сливат (сянката на същия плат не е друг материал)."""
    from core.reconstruct.views import load_rgb

    px = []
    for v in views:
        a = load_rgb(v.path, max(v.mask.shape))
        if a.shape[:2] != v.mask.shape:
            a = np.asarray(Image.fromarray((a * 255).astype(np.uint8)).resize(v.mask.shape[::-1]), np.float32) / 255
        вътре = ndimage.binary_erosion(v.mask, iterations=3)           # без ръба — там се смесва с фона
        px.append(a[вътре])
    px = np.concatenate(px)
    if len(px) > 40000:
        px = px[np.random.default_rng(0).choice(len(px), 40000, replace=False)]
    L = _lab(px)
    k = 7
    # началото — по наситеността: дървото и платът се различават по нея, не по яркостта
    ред = np.argsort(np.hypot(L[:, 1], L[:, 2]) + 0.25 * L[:, 0])
    центрове = L[ред[np.linspace(0, len(L) - 1, k).astype(int)]].copy()
    for _ in range(25):
        близък = np.argmin(((L[:, None] - центрове[None]) ** 2).sum(-1), axis=1)
        for j in range(k):
            if (близък == j).any():
                центрове[j] = L[близък == j].mean(0)
    # Сливане по центровете на групите (не „верижно“: редица от междинни оттенъци иначе
    # свързва плата с дървото в един клас). Яркостта тежи малко (0,3) — засенчената ниша
    # под седалката е същият плат, а дървото се отличава по наситеността, не по яркостта.
    групи = [[j] for j in range(k) if (близък == j).any()]
    тегла = np.bincount(близък, minlength=k).astype(float)

    def център(група):
        return (центрове[група] * тегла[група, None]).sum(0) / тегла[група].sum()

    def разлика(a, b):
        d = център(a) - център(b)
        return float(np.sqrt((0.3 * d[0]) ** 2 + d[1] ** 2 + d[2] ** 2))

    while len(групи) > 1:
        двойки = [(разлика(групи[a], групи[b]), a, b) for a in range(len(групи)) for b in range(a + 1, len(групи))]
        най, a, b = min(двойки)
        if най >= merge_de:
            break
        групи[a] += групи.pop(b)
    out = []
    for група in групи:
        кои = np.isin(близък, група)
        дял = float(кои.mean())
        if дял >= min_share:
            out.append((np.median(px[кои], axis=0), дял))
    out.sort(key=lambda c: -c[1])
    return out[:max_classes]


def paint(mesh, views: list[View], size_mm, classes) -> np.ndarray:
    """Клас (цвят/материал) за всяка стена на мрежата: стената гледа снимката,
    от която се вижда най-добре, и взима класа на цвета там. Невидимите взимат
    класа на съседите си."""
    from core.reconstruct.views import load_rgb

    n = len(mesh.faces)
    if len(classes) < 2:
        return np.zeros(n, np.int32)
    centre = np.array(size_mm, float) / 2
    центрове = mesh.triangles_center
    нормали = mesh.face_normals
    клас_lab = _lab(np.array([c for c, _ in classes]))
    най_добро = np.full(n, 0.12)              # под това стената е почти с ръба към камерата
    етикет = np.full(n, -1, np.int32)
    for v in views:
        a = load_rgb(v.path, max(v.mask.shape))
        if a.shape[:2] != v.mask.shape:
            a = np.asarray(Image.fromarray((a * 255).astype(np.uint8)).resize(v.mask.shape[::-1]), np.float32) / 255
        a = ndimage.uniform_filter(a, (5, 5, 1))
        h, w = v.mask.shape
        към, _, _ = v.camera.axes()
        u, r, t = v.camera.project(центрове, centre)
        col, row = np.floor(u).astype(int), np.floor(r).astype(int)
        в_кадъра = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        # най-близкото до камерата във всеки пиксел (на едра решетка) — другото е закрито
        едро = 4
        ключ = (row // едро) * (w // едро + 1) + (col // едро)
        ключ = np.where(в_кадъра, ключ, 0)
        най_близо = np.full((h // едро + 1) * (w // едро + 1), np.inf)
        np.minimum.at(най_близо, ключ[в_кадъра], t[в_кадъра])
        допуск = 0.025 * float(max(size_mm))
        вижда_се = в_кадъра & (t <= най_близо[ключ] + допуск)
        вътре = np.zeros(n, bool)
        вътре[в_кадъра] = ndimage.binary_erosion(v.mask, iterations=4)[row[в_кадъра], col[в_кадъра]]
        към_камерата = нормали @ към
        годни = вижда_се & вътре & (към_камерата > най_добро)
        if not годни.any():
            continue
        цвят = a[row[годни], col[годни]]
        d = _lab(цвят)[:, None, :] - клас_lab[None]
        разстояние = np.sqrt((0.5 * d[..., 0]) ** 2 + d[..., 1] ** 2 + d[..., 2] ** 2)
        # По ръба на силуета пробата може да падне върху фона (камерата е напасната до
        # пиксел-два): светлият фон е по-близо до дървото, отколкото до тъмния плат, и
        # по ръба излизат дървени петна. Проба, по-близка до фона, не се брои.
        фон_lab = _lab(np.median(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]), axis=0)[None])[0]
        df = _lab(цвят) - фон_lab[None]
        до_фона = np.sqrt((0.5 * df[:, 0]) ** 2 + df[:, 1] ** 2 + df[:, 2] ** 2)
        свои = до_фона > разстояние.min(1)
        кои = np.where(годни)[0][свои]
        етикет[кои] = разстояние[свои].argmin(1)
        най_добро[кои] = към_камерата[кои]
    # съседите: невидимите взимат класа на видимите; после гласуване срещу петната
    съседи = mesh.face_adjacency
    for _ in range(60):
        няма = етикет < 0
        if not няма.any():
            break
        a_, b_ = съседи[:, 0], съседи[:, 1]
        дай = няма[a_] & ~няма[b_]
        етикет[a_[дай]] = етикет[b_[дай]]
        дай = няма[b_] & ~няма[a_]
        етикет[b_[дай]] = етикет[a_[дай]]
    етикет[етикет < 0] = 0
    k = len(classes)
    for _ in range(8):
        гласове = np.zeros((n, k), np.int32)
        np.add.at(гласове, (съседи[:, 0], етикет[съседи[:, 1]]), 1)
        np.add.at(гласове, (съседи[:, 1], етикет[съседи[:, 0]]), 1)
        гласове[np.arange(n), етикет] += 1
        етикет = гласове.argmax(1).astype(np.int32)
    return _без_острови(етикет, съседи, n)


def _без_острови(етикет: np.ndarray, съседи: np.ndarray, n: int, най_малко: float = 0.004) -> np.ndarray:
    """Малките петна от един клас сред друг (сянка под седалката, отблясък по крака)
    не са друг материал: остров под 0,4 % от стените взима класа, с който граничи най-много."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    етикет = етикет.copy()
    k = int(етикет.max()) + 1
    for _ in range(3):
        a, b = съседи[:, 0], съседи[:, 1]
        същи = етикет[a] == етикет[b]
        граф = coo_matrix((np.ones(int(същи.sum())), (a[същи], b[същи])), shape=(n, n))
        брой, остров = connected_components(граф, directed=False)
        малък = np.bincount(остров, minlength=брой) < най_малко * n
        if not малък.any():
            break
        гласове = np.zeros((брой, k), np.int64)
        различни = ~същи
        np.add.at(гласове, (остров[a[различни]], етикет[b[различни]]), 1)
        np.add.at(гласове, (остров[b[различни]], етикет[a[различни]]), 1)
        нов_клас = гласове.argmax(1)
        за_смяна = малък[остров] & (гласове.sum(1)[остров] > 0)
        if not за_смяна.any():
            break
        етикет[за_смяна] = нов_клас[остров[за_смяна]]
    return етикет


ДЪРВО = ("дърво", "дървен", "дъб", "бук", "бреза", "бор", "орех", "ясен", "каучуково", "шперплат", "фурнир",
         "бамбук", "wood", "oak", "beech", "birch", "pine", "walnut", "plywood", "veneer", "mdf", "мдф", "пдч")
МЕТАЛ = ("стомана", "метал", "желязо", "алуминий", "хром", "steel", "metal", "iron", "aluminium", "chrome")
ТАПИЦЕРИЯ = (("кадифе", "velvet"), ("velvet", "velvet"), ("букле", "boucle"), ("boucle", "boucle"),
             ("кожа", "leather"), ("leather", "leather"), ("лен", "linen"), ("linen", "linen"),
             ("плат", "fabric"), ("текстил", "fabric"), ("полиестер", "fabric"), ("материя", "fabric"),
             ("fabric", "fabric"), ("textile", "fabric"))


def material_of(rgb: np.ndarray, main: bool, text: str) -> str:
    """Материалът на клас по цвета му и по думите на магазина. Основният клас
    е тапицерията, ако магазинът говори за плат; топъл наситен цвят е дърво;
    тъмно и безцветно малко парче — метал, ако магазинът споменава метал."""
    from core.reconstruct.views import hsv

    h, s, v = hsv(np.asarray(rgb, np.float32).reshape(1, 1, 3))[0, 0]
    text = (text or "").lower()
    дървесен = 12.0 <= h <= 52.0 and s >= 0.16 and 0.25 <= v <= 0.95
    # началото на дума: „лен“ не е в „зелен“, но „дъб“ е в „дъбов“
    има = lambda w: re.search(rf"(?<![a-zа-я]){re.escape(w)}", text) is not None      # noqa: E731
    има_дърво = any(има(w) for w in ДЪРВО)
    има_метал = any(има(w) for w in МЕТАЛ)
    плат = next((m for w, m in ТАПИЦЕРИЯ
                 if re.search(rf"(?<![a-zа-я]){re.escape(w)}(?![a-zа-я])" if len(w) <= 4 else
                              rf"(?<![a-zа-я]){re.escape(w)}", text)), "")
    if main and плат:
        return плат
    if дървесен and (има_дърво or not text):
        return "wood"
    if not main and има_метал and s < 0.2 and (v < 0.35 or v > 0.6):
        return "metal"
    if main:
        return "wood" if (дървесен and има_дърво) else ("painted" if not плат else плат)
    return "wood" if има_дърво and дървесен else ("fabric" if плат and s < 0.25 else "painted")


def split(mesh, labels: np.ndarray) -> list:
    """Мрежата на части по клас (всяка — само своите стени)."""
    return [mesh.submesh([np.where(labels == k)[0]], append=True) if (labels == k).any() else None
            for k in range(int(labels.max()) + 1)]
