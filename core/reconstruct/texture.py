"""Текстурата на тялото — от самите снимки на магазина.

Тялото от изгледите (`core.reconstruct.carve`) има вярна форма, но едноцветни
материали: по един цвят за тапицерията и един за дървото. Шевовете, тъканта,
жилката на дъба, копчетата и границата между плата и крака ги няма — а точно по
тях човек познава продукта. Те обаче са на снимките, а камерата на всяка снимка
вече е напасната (`carve.calibrate`). Затова снимките се **прожектират обратно**
върху тялото:

1. Blender разгъва тялото (UV, `силует_по_снимки` с `uv`), а тук всяка точка от
   разгъвката (тексел) получава мястото си в пространството и нормалата си;
2. за всяка снимка: вижда ли се точката от нейната камера (Z-буфер от самите
   тексели), под какъв ъгъл и колко навътре от ръба на силуета е. Цветът е
   среднопретеглен по тези три неща — снимката, която гледа стената най-право,
   тежи най-много;
3. огледален продукт (`carve` го решава по числата): страната, която никой не е
   снимал, взима цвета на огледалната си точка;
4. каквото не се вижда отникъде (отдолу, отгоре при ниска камера) взима цвета на
   най-близките видени точки **от същия материал** — не се измисля шарка;
5. картинката се вгражда в GLB като baseColorTexture на материалите на тялото;
   видът им (`archi`: плат, дърво) остава — огледът пази блясъка на плата, но не
   слага своята шарка върху снимката (`archi_photo`).

Светлината на студийната снимка остава запечена в текстурата (меката сянка под
седалката) — това е цената; срещу нея стои истинският вид на продукта. Колко е
близо, се мери: средната цветова разлика ΔE (Lab) между модела и снимката от
същата камера, преди (едноцветен) и след (с текстура) — `apply` я връща, а
`held_out` я мери честно: текстурата се пече **без** един изглед и се сравнява
точно с него.

Нищо тук не ползва външна услуга или видеокарта: numpy, scipy и Pillow.
"""
from __future__ import annotations

import io
import json
import struct
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

TEXTURE_PX = 2048            # страна на текстурата на основния модел
LOD_PX = 1024                # и на модела за отдалеч
PHOTO_SIDE = 1800            # снимките се четат до толкова пиксела по дългата страна
МИН_КОСИНУС = 0.12           # под това стената е почти с ръба към камерата
ВИДЕНО_ОТ = 0.01             # сбор от тегла, под който точката минава за невидена
ОСТРОТА = 2.0                # степен на ъгъла в теглото: по-голяма — печели снимката, която гледа най-право
ОГЛЕДАЛО_ТЕЖИ = 0.5          # огледалната точка тежи наполовина спрямо истинската
ФОН = 0.96                   # фонът на сравненията (както студийните снимки)


# --- GLB: четене и писане без зависимост ---------------------------------------------

def read_glb(path) -> tuple[dict, bytearray]:
    data = Path(path).read_bytes()
    magic, _, length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise ValueError("файлът не е GLB")
    pos, js, двоично = 12, None, bytearray()
    while pos < min(length, len(data)):
        n, kind = struct.unpack_from("<I4s", data, pos)
        къс = data[pos + 8:pos + 8 + n]
        pos += 8 + n
        if kind == b"JSON":
            js = json.loads(къс.decode("utf-8"))
        elif kind == b"BIN\x00":
            двоично = bytearray(къс)
    if js is None:
        raise ValueError("в GLB няма описание (JSON)")
    return js, двоично


def write_glb(path, js: dict, двоично: bytearray) -> None:
    двоично = bytes(двоично) + b"\x00" * (-len(двоично) % 4)
    if js.get("buffers"):
        js["buffers"][0]["byteLength"] = len(двоично)
    текст = json.dumps(js, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    текст += b" " * (-len(текст) % 4)
    общо = 12 + 8 + len(текст) + 8 + len(двоично)
    Path(path).write_bytes(struct.pack("<4sII", b"glTF", 2, общо) + struct.pack("<I4s", len(текст), b"JSON") + текст
                           + struct.pack("<I4s", len(двоично), b"BIN\x00") + двоично)


_ТИП = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_БРОЙ = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _accessor(js: dict, двоично: bytearray, номер: int) -> np.ndarray:
    a = js["accessors"][номер]
    изглед = js["bufferViews"][a["bufferView"]]
    dtype = np.dtype(_ТИП[a["componentType"]])
    k = _БРОЙ[a["type"]]
    начало = изглед.get("byteOffset", 0) + a.get("byteOffset", 0)
    ред = dtype.itemsize * k
    стъпка = изглед.get("byteStride") or ред
    if стъпка == ред:
        масив = np.frombuffer(двоично, dtype, a["count"] * k, начало).reshape(a["count"], k)
    else:
        сурово = np.frombuffer(двоично, np.uint8, стъпка * (a["count"] - 1) + ред, начало)
        кои = (np.arange(a["count"])[:, None] * стъпка + np.arange(ред)[None]).ravel()
        масив = сурово[кои].view(dtype).reshape(a["count"], k)
    if a.get("normalized") and dtype.kind in "ui":
        return масив.astype(np.float64) / np.iinfo(dtype).max
    return масив.astype(np.float64) if dtype.kind == "f" else масив.astype(np.int64)


def _matrix(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], float).reshape(4, 4).T
    T, R, S = np.eye(4), np.eye(4), np.eye(4)
    if node.get("translation"):
        T[:3, 3] = node["translation"]
    if node.get("rotation"):
        x, y, z, w = node["rotation"]
        R[:3, :3] = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    if node.get("scale"):
        S[0, 0], S[1, 1], S[2, 2] = node["scale"]
    return T @ R @ S


def _srgb(linear) -> np.ndarray:
    c = np.clip(np.asarray(linear, float), 0.0, 1.0)
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(c, 1 / 2.4) - 0.055)


@dataclass
class Body:
    """Мрежата на модела в координатите на продукта (мм; x — отляво надясно,
    y — от гърба към лицето, z — от пода), с разгъвката си."""
    vertices: np.ndarray          # (N, 3)
    faces: np.ndarray             # (M, 3)
    normals: np.ndarray           # (N, 3), навън
    uv: np.ndarray | None         # (N, 2), 0..1, началото горе вляво (както в glTF)
    material: np.ndarray          # (M,) номер на материала в GLB
    colours: dict                 # номер на материал → sRGB 0..1 (основният му цвят)


def body_of(js: dict, двоично: bytearray, size_mm) -> Body:
    """Всички мрежи на GLB като едно тяло в мм на продукта (обратното на
    `core.reconstruct.hull.to_gltf`)."""
    W, D, _ = (float(v) for v in size_mm)
    върхове, нормали, развивки, стени, материали = [], [], [], [], []
    има_uv, брой = True, 0

    def обходи(номер: int, родител: np.ndarray) -> None:
        nonlocal има_uv, брой
        node = js["nodes"][номер]
        M = родител @ _matrix(node)
        if "mesh" in node:
            for prim in js["meshes"][node["mesh"]]["primitives"]:
                if prim.get("mode", 4) != 4 or "POSITION" not in prim["attributes"]:
                    continue
                p = _accessor(js, двоично, prim["attributes"]["POSITION"])
                p = (np.c_[p, np.ones(len(p))] @ M.T)[:, :3]
                if "indices" in prim:
                    f = _accessor(js, двоично, prim["indices"]).reshape(-1, 3)
                else:
                    f = np.arange(len(p)).reshape(-1, 3)
                if "NORMAL" in prim["attributes"]:
                    n = _accessor(js, двоично, prim["attributes"]["NORMAL"]) @ np.linalg.inv(M[:3, :3])
                else:
                    n = np.zeros_like(p)
                    по_стени = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
                    for k in range(3):
                        np.add.at(n, f[:, k], по_стени)
                if "TEXCOORD_0" in prim["attributes"]:
                    развивки.append(_accessor(js, двоично, prim["attributes"]["TEXCOORD_0"]))
                else:
                    има_uv = False
                    развивки.append(np.zeros((len(p), 2)))
                върхове.append(p)
                нормали.append(n)
                стени.append(f + брой)
                материали.append(np.full(len(f), prim.get("material", -1), np.int64))
                брой += len(p)
        for дете in node.get("children", []):
            обходи(дете, M)

    сцена = js["scenes"][js.get("scene", 0)]
    for корен in сцена["nodes"]:
        обходи(корен, np.eye(4))
    if not върхове:
        raise ValueError("в GLB няма мрежа")
    v, n = np.concatenate(върхове), np.concatenate(нормали)
    # glTF (м; X надясно на огледа, Y нагоре, −Z лицето) → мм на продукта
    v = np.stack([W / 2 - v[:, 0] * 1000.0, D / 2 - v[:, 2] * 1000.0, v[:, 1] * 1000.0], 1)
    n = np.stack([-n[:, 0], -n[:, 2], n[:, 1]], 1)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    f = np.concatenate(стени)
    # нормалите трябва да сочат навън (без NORMAL в GLB посоката им зависи от реда на върховете)
    навън = ((v[f].mean(1) - v.mean(0)) * n[f].mean(1)).sum()
    if навън < 0:
        n = -n
    цветове = {}
    for i, m in enumerate(js.get("materials") or []):
        # с вградена текстура цветът на материала е бял; едноцветният му вид е в archi_flat
        цветове[i] = _srgb((m.get("extras") or {}).get("archi_flat")
                           or (m.get("pbrMetallicRoughness") or {}).get("baseColorFactor", [0.8, 0.8, 0.8, 1])[:3])
    цветове.setdefault(-1, np.array([0.8, 0.8, 0.8]))
    return Body(v.astype(np.float32), f, n.astype(np.float32),
                np.concatenate(развивки).astype(np.float32) if има_uv else None,
                np.concatenate(материали), цветове)


def embed(js: dict, двоично: bytearray, image: bytes, mime: str = "image/jpeg") -> int:
    """Вгражда картинката като основен цвят на всеки материал, чиято мрежа има
    разгъвка. Старият цвят остава в `extras.archi_flat` (линеен, както в glTF) —
    за сравнение и за връщане. Връща броя на облечените материали."""
    двоично.extend(b"\x00" * (-len(двоично) % 4))
    js.setdefault("bufferViews", []).append({"buffer": 0, "byteOffset": len(двоично), "byteLength": len(image)})
    двоично.extend(image)
    двоично.extend(b"\x00" * (-len(двоично) % 4))
    js.setdefault("images", []).append({"bufferView": len(js["bufferViews"]) - 1, "mimeType": mime,
                                        "name": "от-снимките"})
    # размазване по разстояние (mipmap), без повторение — разгъвката е в 0..1
    js.setdefault("samplers", []).append({"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071})
    js.setdefault("textures", []).append({"sampler": len(js["samplers"]) - 1, "source": len(js["images"]) - 1})
    номер = len(js["textures"]) - 1
    с_uv = {prim.get("material") for mesh in js.get("meshes", []) for prim in mesh["primitives"]
            if "TEXCOORD_0" in prim["attributes"] and prim.get("material") is not None}
    for i in sorted(с_uv):
        m = js["materials"][i]
        pbr = m.setdefault("pbrMetallicRoughness", {})
        стар = list(pbr.get("baseColorFactor", [1.0, 1.0, 1.0, 1.0]))
        extras = m.setdefault("extras", {})
        extras.setdefault("archi_flat", [round(float(c), 4) for c in стар[:3]])
        extras["archi_photo"] = 1
        pbr["baseColorFactor"] = [1.0, 1.0, 1.0, float(стар[3]) if len(стар) > 3 else 1.0]
        pbr["baseColorTexture"] = {"index": номер}
    return len(с_uv)


# --- разгъвката: къде в пространството е всеки тексел -----------------------------------

def _барицентрични(tri: np.ndarray, p: np.ndarray) -> np.ndarray:
    """Теглата на точка p (K, 2) в триъгълниците tri (K, 3, 2), прибрани вътре."""
    a, v0, v1 = tri[:, 0], tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    v2 = p - a
    знаменател = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
    изроден = np.abs(знаменател) < 1e-9
    знаменател = np.where(изроден, 1.0, знаменател)
    w1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / знаменател
    w2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / знаменател
    w = np.clip(np.stack([1.0 - w1 - w2, w1, w2], 1), 0.0, 1.0)
    w[изроден] = 1.0 / 3.0
    return (w / w.sum(1, keepdims=True)).astype(np.float32)


def _номера(точки: np.ndarray, стени: np.ndarray, ред, shape) -> np.ndarray:
    """Картинка с номера на стената във всеки пиксел (0 — празно). `ред` — в какъв
    ред се рисуват стените (последната остава отгоре)."""
    h, w = shape
    img = Image.new("I", (w, h), 0)
    draw = ImageDraw.Draw(img)
    tri = точки[стени]
    for i in ред:
        draw.polygon(tri[i].ravel().tolist(), fill=int(i) + 1, outline=int(i) + 1)
    return np.asarray(img, dtype=np.int32)


def atlas(body: Body, px: int):
    """За всеки зает тексел: ред, колона, стената му, мястото в пространството (мм)
    и нормалата."""
    xy = np.clip(body.uv, 0.0, 1.0) * px
    номера = _номера(xy, body.faces, range(len(body.faces)), (px, px))
    редове, колони = np.nonzero(номера)
    f = номера[редове, колони] - 1
    w = _барицентрични(xy[body.faces[f]], np.stack([колони + 0.5, редове + 0.5], 1).astype(np.float32))
    кои = body.faces[f]
    P = np.einsum("kj,kjc->kc", w, body.vertices[кои])
    N = np.einsum("kj,kjc->kc", w, body.normals[кои])
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
    return редове, колони, f, P, N


# --- снимките ---------------------------------------------------------------------------

def _снимка(view, side: int = PHOTO_SIDE):
    """Снимката в по-голям размер от този, на който е напасната камерата, и
    камерата и силуетът, пренесени в нейните пиксели."""
    from core.reconstruct.views import load_rgb

    a = load_rgb(view.path, side)
    k = a.shape[1] / view.mask.shape[1]
    cam = replace(view.camera, scale=view.camera.scale * k, ox=view.camera.ox * k, oy=view.camera.oy * k)
    if a.shape[:2] == view.mask.shape:
        mask = view.mask
    else:
        mask = np.asarray(Image.fromarray(view.mask.astype(np.uint8) * 255).resize(
            (a.shape[1], a.shape[0]), Image.BILINEAR)) > 127
    return a, cam, mask


def _тегла(P: np.ndarray, N: np.ndarray, cam, centre: np.ndarray, навътре: np.ndarray, допуск_mm: float,
           ръб_px: float):
    """Колко тежи тази снимка за всяка точка (0 — не я вижда) и къде е точката в кадъра."""
    h, w = навътре.shape
    към, _, _ = cam.axes()
    око = centre + към * cam.distance
    u, v, t = cam.project(P, centre)
    col, row = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    в_кадъра = (col >= 0) & (col < w) & (row >= 0) & (row < h)
    към_окото = око[None] - P
    към_окото /= np.maximum(np.linalg.norm(към_окото, axis=1, keepdims=True), 1e-9)
    косинус = (N * към_окото).sum(1)
    # Z-буфер от самите тексели, на едри клетки: най-близкото до камерата закрива другото
    g = 3
    ключ = np.where(в_кадъра, (row // g) * (w // g + 1) + col // g, 0)
    най_близо = np.full((h // g + 1) * (w // g + 1), np.inf)
    np.minimum.at(най_близо, ключ[в_кадъра], t[в_кадъра])
    вижда_се = в_кадъра & (t <= най_близо[ключ] + допуск_mm)
    навътре_px = np.zeros(len(P), np.float32)
    навътре_px[в_кадъра] = навътре[row[в_кадъра], col[в_кадъра]]
    # по ръба на силуета пикселът е смес с фона — тежи по-малко, на самия ръб — нищо
    от_ръба = np.clip((навътре_px - ръб_px) / (3.0 * ръб_px), 0.0, 1.0)
    право = np.clip((косинус - МИН_КОСИНУС) / (1.0 - МИН_КОСИНУС), 0.0, 1.0) ** ОСТРОТА
    return (право * от_ръба * вижда_се).astype(np.float32), u, v


def _проба(a: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    return np.stack([ndimage.map_coordinates(a[..., c], [v - 0.5, u - 0.5], order=1, mode="nearest")
                     for c in range(3)], 1)


def bake(body: Body, views: list, size_mm, mirror: bool = False, px: int = TEXTURE_PX,
         skip: str | None = None) -> tuple[Image.Image, dict]:
    """Текстурата на тялото от снимките. `skip` — изглед, който не се ползва
    (за честната проверка `held_out`). Връща (картинката, доклада)."""
    if body.uv is None:
        raise ValueError("моделът няма UV разгъвка — текстура от снимките не става")
    size = np.array(size_mm, np.float32)
    centre = size / 2
    редове, колони, f, P, N = atlas(body, px)
    if not len(f):
        raise ValueError("разгъвката е празна")
    сбор = np.zeros((len(f), 3), np.float32)
    тегло = np.zeros(len(f), np.float32)
    огледално = np.zeros(len(f), np.float32)
    допуск = 0.015 * float(size.max())
    дял = {}
    ползвани = [v for v in views if v.kind != skip and v.camera is not None and v.path]
    if not ползвани:
        raise ValueError("няма снимка с напасната камера")
    for view in ползвани:
        a, cam, mask = _снимка(view)
        навътре = ndimage.distance_transform_edt(mask).astype(np.float32)
        ръб = max(1.5, 0.0016 * max(mask.shape))
        w, u, v = _тегла(P, N, cam, centre, навътре, допуск, ръб)
        кои = w > 0
        сбор[кои] += w[кои, None] * _проба(a, u[кои], v[кои])
        тегло[кои] += w[кои]
        дял[view.kind] = round(float((w > ВИДЕНО_ОТ).mean()), 3)
        if mirror:
            # огледалната точка: все едно има и огледална камера
            Pm = P * np.array([-1.0, 1.0, 1.0], np.float32) + np.array([size[0], 0.0, 0.0], np.float32)
            Nm = N * np.array([-1.0, 1.0, 1.0], np.float32)
            w, u, v = _тегла(Pm, Nm, cam, centre, навътре, допуск, ръб)
            w *= ОГЛЕДАЛО_ТЕЖИ
            кои = w > 0
            сбор[кои] += w[кои, None] * _проба(a, u[кои], v[кои])
            огледално[кои] += w[кои]
    пряко = тегло > ВИДЕНО_ОТ
    видено = (тегло + огледално) > ВИДЕНО_ОТ
    цвят = np.zeros((len(f), 3), np.float32)
    цвят[видено] = сбор[видено] / (тегло + огледално)[видено, None]
    запълнено = _запълни(цвят, видено, P, body.material[f], body.colours, float(size.max()))
    картина = np.zeros((px, px, 3), np.float32)
    заето = np.zeros((px, px), bool)
    картина[редове, колони] = цвят
    заето[редове, колони] = True
    # полето между островите взима най-близкия тексел — иначе на разстояние (mipmap)
    # по шевовете на разгъвката се просмуква черно
    близък = ndimage.distance_transform_edt(~заето, return_distances=False, return_indices=True)
    картина = картина[близък[0], близък[1]]
    доклад = {"px": px, "texels": int(len(f)), "views": [v.kind for v in ползвани], "seen_by_view": дял,
              "seen": round(float(пряко.mean()), 3), "mirrored": round(float((видено & ~пряко).mean()), 3),
              "filled": round(float((~видено).mean()), 3), "filled_flat": round(запълнено, 3), "mirror": bool(mirror)}
    return Image.fromarray((np.clip(картина, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)), доклад


def _запълни(цвят: np.ndarray, видено: np.ndarray, P: np.ndarray, материал: np.ndarray, цветове: dict,
             най_дълго: float) -> float:
    """Невидените точки взимат цвета на най-близките видени от **същия** материал
    (на място). Материал, от който нищо не се вижда, остава с цвета си. Връща дела
    на точките, останали с едноцветния материал."""
    from scipy.spatial import cKDTree

    плоски = 0
    rng = np.random.default_rng(0)
    for m in np.unique(материал):
        от_материала = материал == m
        липсват = np.where(от_материала & ~видено)[0]
        if not len(липсват):
            continue
        извори = np.where(от_материала & видено)[0]
        if len(извори) < 20:
            цвят[липсват] = np.asarray(цветове.get(int(m), цветове[-1]), np.float32)
            плоски += len(липсват)
            continue
        if len(извори) > 150000:
            извори = rng.choice(извори, 150000, replace=False)
        разстояние, кой = cKDTree(P[извори]).query(P[липсват], k=min(8, len(извори)), workers=-1)
        if разстояние.ndim == 1:
            разстояние, кой = разстояние[:, None], кой[:, None]
        w = 1.0 / (разстояние + 0.004 * най_дълго) ** 2
        цвят[липсват] = (цвят[извори][кой] * w[..., None]).sum(1) / w.sum(1, keepdims=True)
    return плоски / max(1, len(цвят))


# --- мерене: моделът срещу снимката, от нейната камера -----------------------------------

def render(body: Body, cam, shape, size_mm, texture: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Моделът в кадъра на камерата, без осветление: с текстурата (0..1, HxWx3) или,
    без нея, с едноцветните материали. Връща (картинка 0..1, силует)."""
    h, w = shape
    centre = np.array(size_mm, np.float32) / 2
    u, v, t = cam.project(body.vertices.astype(np.float64), centre.astype(np.float64))
    точки = np.stack([u, v], 1).astype(np.float32)
    към, _, _ = cam.axes()
    око = centre + към * cam.distance
    по_стени = body.normals[body.faces].mean(1)
    среди = body.vertices[body.faces].mean(1)
    с_лице = np.where(((око[None] - среди) * по_стени).sum(1) > 0)[0]
    ред = с_лице[np.argsort(-t[body.faces[с_лице]].mean(1))]            # далечните първи
    номера = _номера(точки, body.faces, ред, (h, w))
    редове, колони = np.nonzero(номера)
    f = номера[редове, колони] - 1
    картина = np.full((h, w, 3), ФОН, np.float32)
    if texture is None or body.uv is None:
        палитра = np.array([body.colours.get(int(m), body.colours[-1]) for m in body.material], np.float32)
        картина[редове, колони] = палитра[f]
    else:
        тегла = _барицентрични(точки[body.faces[f]], np.stack([колони + 0.5, редове + 0.5], 1).astype(np.float32))
        uv = np.einsum("kj,kjc->kc", тегла, body.uv[body.faces[f]])
        th, tw = texture.shape[:2]
        картина[редове, колони] = _проба(texture, np.clip(uv[:, 0], 0, 1) * tw, np.clip(uv[:, 1], 0, 1) * th)
    return картина, номера > 0


def delta_e(картина: np.ndarray, силует: np.ndarray, снимка: np.ndarray, маска: np.ndarray) -> float | None:
    """Средната цветова разлика (ΔE в Lab) между модела и снимката там, където и
    двете показват продукта. Под ~2 окото не различава; над 10 е друг цвят."""
    from core.reconstruct.views import lab

    общо = силует & ndimage.binary_erosion(маска, iterations=3)
    if общо.sum() < 50:
        return None
    d = lab(картина[общо][None]) - lab(снимка[общо][None])
    return round(float(np.sqrt((d ** 2).sum(-1)).mean()), 2)


def _снимка_за_мерене(view) -> np.ndarray:
    from core.reconstruct.views import load_rgb

    a = load_rgb(view.path, max(view.mask.shape))
    if a.shape[:2] != view.mask.shape:
        a = np.asarray(Image.fromarray((a * 255).astype(np.uint8)).resize(view.mask.shape[::-1]), np.float32) / 255
    return a


def compare(body: Body, views: list, size_mm, texture: np.ndarray | None, folder: Path | None = None,
            prefix: str = "texture") -> dict:
    """ΔE по изглед: едноцветният модел и моделът с текстурата срещу снимката. С
    `folder` записва и сравненията: снимка | едноцветен | с текстура."""
    out = {}
    for view in views:
        if view.camera is None or not view.path:
            continue
        снимка = _снимка_за_мерене(view)
        плосък, силует = render(body, view.camera, view.mask.shape, size_mm)
        ред = {"flat": delta_e(плосък, силует, снимка, view.mask)}
        плочки = [снимка, плосък]
        if texture is not None:
            облечен, силует = render(body, view.camera, view.mask.shape, size_mm, texture)
            ред["textured"] = delta_e(облечен, силует, снимка, view.mask)
            плочки.append(облечен)
        out[view.kind] = ред
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=True)
            Image.fromarray((np.clip(np.concatenate(плочки, 1), 0, 1) * 255 + 0.5).astype(np.uint8)).save(
                folder / f"{prefix}_{view.kind}.png")
    return out


def held_out(body: Body, views: list, size_mm, mirror: bool = False, px: int = 1024) -> dict:
    """Честната проверка: за всеки изглед текстурата се пече **без** него и моделът
    се сравнява точно с него — колко добре текстурата предсказва снимка, която не
    е виждала. Иска поне два изгледа. Връща ΔE по изглед."""
    out = {}
    годни = [v for v in views if v.camera is not None and v.path]
    if len(годни) < 2:
        return out
    for view in годни:
        try:
            image, _ = bake(body, годни, size_mm, mirror, px, skip=view.kind)
        except ValueError:
            continue
        облечен, силует = render(body, view.camera, view.mask.shape, size_mm, np.asarray(image, np.float32) / 255)
        out[view.kind] = delta_e(облечен, силует, _снимка_за_мерене(view), view.mask)
    return out


def _jpeg(image: Image.Image, quality: int) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=quality, optimize=True, subsampling=1)
    return buf.getvalue()


def apply(glb: Path, views: list, size_mm, mirror: bool = False, lod1: Path | None = None,
          previews: Path | None = None, px: int = TEXTURE_PX, quality: int = 88) -> dict:
    """Пече текстурата от снимките и я вгражда в готовия GLB (и в модела за
    отдалеч, в половин размер). Връща доклада: колко от повърхността се вижда
    пряко, колко е от огледалото и колко е запълнено, ΔE преди и след, размерът."""
    js, двоично = read_glb(glb)
    body = body_of(js, двоично, size_mm)
    image, доклад = bake(body, views, size_mm, mirror, px)
    доклад["delta_e"] = compare(body, views, size_mm, np.asarray(image, np.float32) / 255, previews)
    данни = _jpeg(image, quality)
    доклад["materials"] = embed(js, двоично, данни)
    write_glb(glb, js, двоично)
    доклад["bytes"] = len(данни)
    if lod1 is not None and Path(lod1).exists():
        js1, двоично1 = read_glb(lod1)
        if any("TEXCOORD_0" in p["attributes"] for m in js1.get("meshes", []) for p in m["primitives"]):
            малка = image.resize((min(px, LOD_PX),) * 2, Image.LANCZOS)
            embed(js1, двоично1, _jpeg(малка, quality))
            write_glb(lod1, js1, двоично1)
            доклад["lod1_px"] = малка.size[0]
    return доклад
