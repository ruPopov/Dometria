"""Модел без вид: Gemini описва предмета като сглобка от части, Blender го
сглобява, Gemini-съдия сравнява снимката с модела и поправя описанието.

Видът („диван", „шкаф") не участва никъде в строежа — нито в описанието,
нито в строителя. Той е нужен само на подреждането в стаята и го избира
човекът при одобрението (`core.ingest.pipeline.approve`).

Описанието (`AssemblySpec`) се вписва в обявения габарит преди строежа:
обхватът на частите се мащабира по всяка ос до истинските размери. Колко е
трябвало да се мащабира, се пише в доказателствата; над 10 % по някоя ос
описанието не пасва на размерите и проверката го показва.

Без Gemini остава само габаритът — една кутия — и моделът винаги е „нужен
преглед“: не се представя за този предмет.
"""
from __future__ import annotations

import math

from pathlib import Path

import numpy as np

from core.reconstruct.assembly_spec import AssemblyJudgement, AssemblySpec
from core.reconstruct.case import GOOD_ENOUGH, MAX_BUILDS, CaseReconstructor
from core.reconstruct.reconstructor import (REVIEW_BELOW, TOLERANCE_MM, Check, ReconstructionResult,
                                            _json_ready)

FIT_LIMIT = 0.10
SILHOUETTE_OK = 0.8
ИМЕ_НА_ИЗГЛЕД = {"front": "отпред", "side": "отстрани", "back": "отзад", "three_quarter": "под ъгъл"}
CARVE_CELLS = 190           # клетки по най-дългата ос на решетката за тялото от изгледите
CARVE_FACES = 60000         # стени в готовия модел (преди LOD)
CARVED_ENOUGH = 0.90        # над това (IoU в кадъра, по всеки изглед) тялото от изгледите стига и без сглобка
BOX_FILL = 0.92             # силует, който запълва рамката си: кутия — лицата ѝ не личат в силуета
ОБЯВЕН_ИЗГЛЕД = {"front": "front", "side": "side", "back": "back", "three_quarter": "three_quarter", "top": "top",
                 "detail": "detail", "context": "context", "function": "context", "drawing": "drawing"}

DESCRIBE = """Ти си 3D моделиер на мебели и предмети за дома. Опиши ТОЗИ предмет — не
типичен представител на някакъв вид — като сглобка от части, така че от тях да се
построи 3D модел, който човек веднага да познае. Снимките са подредени: първо отпред,
после отстрани, под ъгъл, отзад (каквито има), после другите. Не избирай вид или шаблон:
описвай формата, която виждаш — особено профила отстрани.

Координати в мм: x — отляво надясно, гледано отпред (0 … ширината); y — отзад напред
(0 = гърбът, дълбочината = лицето); z — от пода. x_mm и y_mm са центърът на частта,
z_mm — долният ѝ край. w_mm/d_mm/h_mm — кутията на частта. Целият предмет трябва да е в
обявените размери (те са верни).

Форми: box — плоча, плот, правоъгълен крак; rounded_box — тяло със заоблени ръбове;
soft_box — натъпкана възглавница (седалка, облегалка, матрак); cylinder — кръгъл крак,
кръгъл плот; cone — абажур, конусовиден крак (taper = горе/долу); sphere — кълбо;
case — корпус с лица отпред (шкаф, скрин, бюфет, гардероб): rows ОТГОРЕ НАДОЛУ
(height_frac, сбор 1), във всеки ред cells ОТЛЯВО НАДЯСНО (width_frac, сбор 1): door,
glass_door, mirror_door, drawer, open, panel — с дръжка, панти, стъкла, рафтове, стил;
band — ИЗВИТА ПЛОЧА: средната ѝ линия, гледана отстрани, като points [y, z] (дялове
0..1 от кутията на частта: y 0 = гръб → 1 = лице, z 0 = долу → 1 = горе), thickness_mm —
дебелината; изтегля се по цялата ширина w_mm. С нея се правят извити кресла и столове
от едно парче (S- или Z-профил), конзолни столове, извити облегалки, шезлонги;
profile — затворен контур отстрани [y, z], изтеглен по ширината (странична табла с
изрязана форма); tube — тръба по път points [x, y, z] (дялове 0..1), thickness_mm —
диаметърът (метална рамка, извит крак);
body — ПЛЪТНО ИЗВИТО ТЯЛО, гледано от три страни: points — затвореният контур ОТСТРАНИ
[y, z], top_points — затвореният контур ОТГОРЕ [x, y], front_points — по желание, контурът
ОТПРЕД [x, z] (всички — дялове 0..1 от кутията на частта). Тялото е сечението на трите,
загладено. С него — керамика (тоалетна, мивка, вана, бидé), заоблени тапицирани тела и
табуретки, абажури, вази: всичко, което е извито едновременно отстрани и отгоре. Давай
12–32 точки на контур и следвай ТОЧНО очертанието на снимката: заобления, скосявания,
плоския гръб до стената, издадената предна част. Не прави кутия там, където снимката
показва овал. Давай front_points ВИНАГИ, когато тялото се стеснява надолу или нагоре,
гледано отпред (тоалетна и мивка са по-тесни долу; кресло — горе).
Наклон: tilt_deg — наклон назад; rotate_deg — около отвесната ос. Всеки крак е отделна
част; наклонен или разкрачен крак — tube с две точки (горе при седалката, долу на пода). Ако предметът е едно извито парче — опиши го с band, не с кутии. Бъди точен в броя
крака, възглавници, врати, чекмеджета и рафтове и в пропорциите. Цветът #rrggbb е както
изглежда на снимката; materials: wood, painted, fabric, velvet, boucle, linen, leather,
metal, glass, mirror, ceramic, stone, plastic, rattan.

summary — с няколко думи какво е предметът. suggested_category — по желание, само за
справка; формата не зависи от него."""

JUDGE = """Сравни истинския продукт с 3D модела му. Дадени са снимките на продукта и
изгледите на модела от СЪЩИТЕ ъгли, в същия ред (опростено засенчване, без текстури —
сравнявай формата, частите, пропорциите и цветовете, не фотореализма).
Първо опиши формата на продукта по снимките (photo_shape) — особено профила отстрани,
извивките, дупките и откъде стъпва на пода; после формата на модела (model_shape).
После score 0..1 — колко моделът е СЪЩИЯТ продукт. Бъди строг: над 0,85 — само ако човек,
който гледа снимката отстрани и отпред, би казал „това е той“; ако профилът отстрани е
друг (напр. извито S-парче срещу две кутии) — под 0,4. Изброй разликите (major — по тях
човек не би познал продукта). Ако има описание и големи разлики — върни `corrected`:
цялото описание, поправено (същите координати: x отляво, y от гърба, z от пода, мм)."""


def _обхват(p) -> tuple[float, float, float, float, float, float]:
    """Габаритът на частта с наклона и завъртането — по ъглите на кутията."""
    w, d, h = p.w_mm, p.d_mm, p.h_mm
    t, r = math.radians(p.tilt_deg or 0.0), math.radians(p.rotate_deg or 0.0)
    xs, ys, zs = [], [], []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                x, y, z = sx * w / 2, sy * d / 2, sz * h / 2
                y, z = y * math.cos(t) - z * math.sin(t), y * math.sin(t) + z * math.cos(t)
                x, y = x * math.cos(r) - y * math.sin(r), x * math.sin(r) + y * math.cos(r)
                xs.append(p.x_mm + x)
                ys.append(p.y_mm + y)
                zs.append(p.z_mm + h / 2 + z)
    return min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)


def normalize(spec: AssemblySpec, size_mm) -> AssemblySpec:
    """Обхватът на частите — точно в обявения габарит, по всяка ос; дяловете
    в корпусите — сбор 1. Мащабът се записва в `spec._fit`."""
    W, D, H = size_mm
    s = spec.model_copy(deep=True)
    if not s.parts:
        s = default_spec(size_mm)[0]
    for p in s.parts:
        if p.shape == "case":
            rs = sum(r.height_frac for r in p.rows) or 1.0
            for r in p.rows:
                r.height_frac /= rs
                cs = sum(c.width_frac for c in r.cells) or 1.0
                for c in r.cells:
                    c.width_frac /= cs
    обх = [_обхват(p) for p in s.parts]
    x0, x1 = min(o[0] for o in обх), max(o[1] for o in обх)
    y0, y1 = min(o[2] for o in обх), max(o[3] for o in обх)
    z0, z1 = min(o[4] for o in обх), max(o[5] for o in обх)
    описано = [x1 - x0, y1 - y0, z1 - z0]
    мащаб = [W / max(описано[0], 1.0), D / max(описано[1], 1.0), H / max(описано[2], 1.0)]
    for p in s.parts:
        p.x_mm, p.w_mm = (p.x_mm - x0) * мащаб[0], p.w_mm * мащаб[0]
        p.y_mm, p.d_mm = (p.y_mm - y0) * мащаб[1], p.d_mm * мащаб[1]
        p.z_mm = (p.z_mm - z0) * мащаб[2]
        p.h_mm = p.h_mm * мащаб[2]
    s._fit = {"described_mm": [round(v, 1) for v in описано], "scale": [round(v, 3) for v in мащаб],
              "ok": all(abs(k - 1) <= FIT_LIMIT for k in мащаб)}
    s._fit["closed_gaps"] = close_gaps(s)
    return s


GAP_MM = 30.0


def close_gaps(spec: AssemblySpec) -> int:
    """Частите не висят: ако долният край на част е до GAP_MM над горния край
    на друга, под нея по отпечатък, слиза върху нея. Gemini слага капака на
    тоалетната 2 см над седалката, облегалката — над седалката на креслото;
    Blender ги строи точно така, а съдията от снимката отпред не вижда
    пролуката. Наклонените и завъртените части не се пипат."""
    затворени = 0
    for p in sorted(spec.parts, key=lambda q: q.z_mm):
        if p.z_mm <= 1.0 or p.tilt_deg or p.rotate_deg:
            continue
        опори = [q.z_mm + q.h_mm for q in spec.parts if q is not p and not q.tilt_deg and not q.rotate_deg
                 and q.z_mm + q.h_mm <= p.z_mm + 0.5 and p.z_mm - (q.z_mm + q.h_mm) <= GAP_MM
                 and abs(q.x_mm - p.x_mm) < (q.w_mm + p.w_mm) / 2 and abs(q.y_mm - p.y_mm) < (q.d_mm + p.d_mm) / 2]
        if опори and p.z_mm - max(опори) > 0.5:
            p.z_mm = max(опори)
            затворени += 1
    return затворени


def default_spec(size_mm) -> tuple[AssemblySpec, str]:
    """Без Gemini: само габаритът — за да има какво да се види, нищо повече."""
    W, D, H = size_mm
    return AssemblySpec.model_validate({
        "summary": "само габаритът — без описание", "parts": [
            {"name": "габарит", "shape": "box", "x_mm": W / 2, "y_mm": D / 2, "z_mm": 0, "w_mm": W, "d_mm": D,
             "h_mm": H, "colour": "#d9d4cc", "material": "painted"}],
        "reasoning": "без описание от Gemini", "confidence": 0.1}), "само габаритът, без описание"


def _chaikin(pts: list, rounds: int = 3) -> list:
    """Заоблени ъгли на затворен контур: всяка страна се заменя с точки на ¼ и ¾
    от нея. Контурът от 9 точки на Gemini иначе дава фасети и стъпала."""
    for _ in range(rounds):
        out = []
        for i, a in enumerate(pts):
            b = pts[(i + 1) % len(pts)]
            out += [(0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]),
                    (0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1])]
        pts = out
    return pts


def _poly_mask(points, cols: int, rows: int) -> np.ndarray:
    """Затворен контур в дялове 0..1 → маска [ред от пода/гърба, колона]."""
    from PIL import Image, ImageDraw

    img = Image.new("L", (cols, rows), 0)
    pts = [(min(max(float(p[0]), 0.0), 1.0) * (cols - 1), (1.0 - min(max(float(p[1]), 0.0), 1.0)) * (rows - 1))
           for p in points if len(p) >= 2]
    if len(pts) < 3:
        return np.ones((rows, cols), bool)
    pts = _chaikin(pts)
    ImageDraw.Draw(img).polygon(pts, fill=255)
    return (np.asarray(img) > 127)[::-1]


def _без_перспектива(снимка: np.ndarray, сглобка: np.ndarray, size_mm, запас: float = 0.04) -> np.ndarray:
    """Профилът отстрани от снимка, която е леко отгоре или под ъгъл: на нея
    се вижда и горната повърхност, затова хоризонталният капак излиза като
    скосен покрив. Профилът на сглобката (капакът — хоризонтален) е втора
    граница, разширена със `запас` от размера: пресечени, снимката дава
    извивките, а сглобката маха изкривяването от перспективата."""
    from PIL import Image
    from scipy import ndimage

    _, D, H = size_mm
    cols, rows = max(32, round(D / 2)), max(32, round(H / 2))
    до = lambda m: np.asarray(Image.fromarray(m.astype(np.uint8) * 255).resize((cols, rows), Image.BILINEAR)) > 127
    а, б = до(снимка), до(сглобка)
    б = ndimage.binary_dilation(б, iterations=max(1, round(запас * max(cols, rows))))
    # само горната трета — там е видимата горна повърхност; долу и отпред
    # снимката е по-вярна от описанието (резервният Gemini слага ъгли и вдлъбнатини)
    горе = np.zeros_like(а)
    горе[:int(rows / 3)] = True                 # маските са като снимката — ред 0 е горе
    общо = а & (б | ~горе)
    return общо if общо.sum() > 0.8 * а.sum() else а           # сглобката не съвпада — само снимката


def body_mesh(part, cells: int = 200):
    """Тялото на частта `body`: контурите отстрани, отгоре и отпред, изтеглени
    и пресечени (както обвивката по силуетите — `core.reconstruct.hull`),
    после гладка повърхност (marching cubes) и заглаждане. В координатите на
    предмета, мм: x отляво (гледано отпред), y от гърба, z от пода."""
    import trimesh
    from scipy import ndimage
    from skimage.measure import marching_cubes

    w, d, h = part.w_mm, part.d_mm, part.h_mm
    step = max(w, d, h) / cells
    nx, ny, nz = (max(8, round(v / step)) for v in (w, d, h))
    обем = np.ones((nx, ny, nz), np.float32)
    if len(part.points) >= 3:
        обем = np.minimum(обем, _poly_mask(part.points, ny, nz).T[None, :, :])        # [y, z]
    if len(part.top_points) >= 3:
        отгоре = _poly_mask(part.top_points, nx, ny)                                   # [y от гърба, x]
        обем = np.minimum(обем, отгоре.T[:, :, None])                                  # [x, y]
    if len(part.front_points) >= 3:
        обем = np.minimum(обем, _poly_mask(part.front_points, nx, nz).T[:, None, :])    # [x, z]
    обем = ndimage.gaussian_filter(np.pad(обем, 3), 1.6)     # без стъпалата на решетката
    стъпки = (w / nx, d / ny, h / nz)
    verts, faces, _, _ = marching_cubes(обем, 0.5, spacing=стъпки)
    verts -= np.array(стъпки) * 3
    mesh = trimesh.Trimesh(verts, faces, process=True)
    trimesh.smoothing.filter_taubin(mesh, iterations=25)
    # заоблянето отрязва крайните точки — тялото се връща точно в кутията на частта
    lo, hi = mesh.bounds
    mesh.apply_translation(-lo)
    mesh.apply_scale(np.array([w, d, h]) / np.maximum(hi - lo, 1e-6))
    mesh.apply_translation([part.x_mm - w / 2, part.y_mm - d / 2, part.z_mm])
    return mesh


class AssemblyReconstructor(CaseReconstructor):
    """Кандидатите, сравнени със снимките по всеки изглед:

    * **изгледи** — тялото, изваяно от всички изрязани изгледи с истинската им
      перспектива (`carve`): камерите се напасват сами, седалката се дълбае по
      обявената височина, материалите са от самите снимки. Без Gemini. Строи
      се пръв, щом има поне два изрязани изгледа (отпред/отзад + отстрани/под ъгъл);
    * **сглобка** — Gemini описва предмета от части, съдията поправя — за
      корпусните мебели (врати, чекмеджета, стъкла не личат в силуета) и когато
      изгледите не стигат;
    * **силуети** — старата обвивка по снимките отпред и отстрани (`hull`), с
      липсващия изглед от сглобката — когато за „изгледи“ няма достатъчно снимки.

    Всеки кандидат се рендира от ъглите на снимките; мерят се силуетите
    (IoU на формата отпред и отстрани) и съдията гледа всички снимки до
    изгледите от същите ъгли. Печели по-високото от ½ съдия + ½ силуети.
    `only` — само единия кандидат (избор на човека)."""

    kind = "assembly"
    builder = "assembly"
    spec_cls, judgement_cls = AssemblySpec, AssemblyJudgement
    describe_prompt, judge_prompt = DESCRIBE, JUDGE
    cache_tag = "assembly"

    def __init__(self, provider=None, cache_dir=None, only: str | None = None):
        super().__init__(provider, cache_dir)
        self.only = only

    def payload(self, record) -> dict:
        return {}                     # без вид — Gemini описва каквото вижда

    def fallback(self, record, size):
        return default_spec(size)

    def fit(self, spec, size, parts):
        return normalize(spec, size)

    # --- изгледите ---------------------------------------------------------------------
    def views(self, record, notes: list[str]):
        from core.reconstruct.view_labels import label_views
        from core.reconstruct.views import classify_all

        paths = [i["path"] for i in record.images if i.get("path")]
        views = classify_all(paths, record.dimensions.size) if paths else []
        # магазинът сам казва какво показва кадърът (core.ingest.gallery) — това бие и
        # пропорциите, и Gemini; пита се само за снимките без обявен изглед
        обявени = {i["path"]: i for i in record.images if i.get("path") and i.get("view_hint")}
        за_питане = []
        for v in views:
            обявен = обявени.get(v.path)
            if not обявен:
                за_питане.append(v)
                continue
            вид = ОБЯВЕН_ИЗГЛЕД.get(обявен["view_hint"], "detail")
            v.reasons.append(f"магазинът: „{обявен.get('label') or обявен['view_hint']}“"
                             + (f" (по пропорциите беше {v.kind})" if v.kind != вид else ""))
            v.kind = вид
        if за_питане:
            try:
                label_views(record.name, за_питане, self.provider, self.cache_dir)     # сменя ги на място
            except Exception as error:
                notes.append(f"изгледите — само по пропорциите (Gemini: {type(error).__name__})")
        if обявени:
            notes.append(f"изгледите са обявени от магазина ({len(обявени)} от {len(views)} снимки)")
        return views

    @staticmethod
    def photos(views) -> dict:
        """По една снимка от изглед: отпред, отстрани, под ъгъл, отзад —
        само такава, чийто силует става за мерене (не чертеж от контури)."""
        from core.reconstruct.views import load_rgb, mask_with_holes, outline_only

        out = {}
        for v in views:
            if v.kind in ("front", "side", "three_quarter", "back") and v.kind not in out:
                if outline_only(mask_with_holes(load_rgb(v.path, 500))):
                    v.reasons.append("силуетът е само от контури — чертеж, не се мери")
                    v.kind = "drawing"
                    continue
                out[v.kind] = v
        return out

    @staticmethod
    def snap_colours(spec: AssemblySpec, photo) -> AssemblySpec:
        """Цветовете — премерени от снимките, не налучкани: всеки цвят от
        описанието отива към най-близкия от общата палитра на студийните
        снимки (ΔE < 30); по-далечен остава — частта може да не се вижда.
        Общата — защото на една снимка може да е предимно вътрешността
        (синята вода в купата на тоалетната), а белият цвят е на друга."""
        снимки = [photo] if isinstance(photo, (str, Path)) else [p for p in (photo or []) if p]
        if not снимки:
            return spec
        from core.reconstruct.views import lab, load_rgb, mask_with_holes, palette

        цветове = []
        for снимка in снимки:
            a = load_rgb(снимка, 500)
            цветове += [c for c, дял in palette(a, mask_with_holes(a)) if дял >= 0.04]
        if not цветове:
            return spec
        L = lab(np.array(цветове)[None])[0]
        s = spec.model_copy(deep=True)
        s._fit = dict(spec._fit)
        for p in s.parts:
            try:
                rgb = np.array([int(p.colour.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)])
            except ValueError:
                continue
            d = np.linalg.norm(L - lab(rgb[None, None])[0, 0], axis=1)
            if d.min() < 30:
                p.colour = "#" + "".join(f"{int(round(v * 255)):02x}" for v in цветове[int(d.argmin())])
        return s

    # --- изгледи на модела от ъглите на снимките --------------------------------------------
    def renders(self, glb: Path, folder: Path, photos: dict | None = None) -> dict[str, Path]:
        import trimesh

        from tools.render_views import render

        from tools.render_views import load_mesh

        mesh = load_mesh(glb)
        folder.mkdir(parents=True, exist_ok=True)
        photos = photos or {}
        ъгли = {"compare_front": (180.0, 0.0), "compare_34": (148.0, 14.0)}
        if "side" in photos:
            # лицето вдясно на снимката ↔ изглед от 90°; вляво ↔ от 270°
            ъгли["compare_side"] = (270.0 if photos["side"].facing == "left" else 90.0, 0.0)
        if "back" in photos:
            ъгли["compare_back"] = (0.0, 0.0)
        for стар in ("compare_side", "compare_back"):       # от предишен строеж с други снимки
            if стар not in ъгли:
                (folder / f"{стар}.png").unlink(missing_ok=True)
        out = {}
        for name, (az, el) in ъгли.items():
            path = folder / f"{name}.png"
            render(mesh, az, size=700, elevation_deg=el, разсеяна=0.75, контури_mm=8.0).save(path)
            out[name] = path
        return out

    def view_ious(self, photos: dict, renders: dict, glb: Path | None = None) -> dict[str, float]:
        """IoU на формата по изгледите: снимката (с дупките) срещу силуета на
        модела от същия ъгъл — от геометрията му, не от цвета."""
        from core.reconstruct.hull import three_quarter_iou
        from core.reconstruct.views import load_rgb, mask_with_holes, shape_iou
        from tools.render_views import load_mesh, render

        if glb is None:
            return {}
        mesh = load_mesh(glb)
        out = {}
        if "three_quarter" in photos:
            out["three_quarter"] = three_quarter_iou(mesh, mask_with_holes(load_rgb(photos["three_quarter"].path, 420)))
        for kind in ("front", "side", "back"):
            if kind not in photos:
                continue
            снимка = mask_with_holes(load_rgb(photos[kind].path, 700), holes=kind == "side")
            az = {"front": 180.0, "back": 0.0}.get(kind) or (270.0 if photos[kind].facing == "left" else 90.0)
            модел = render(mesh, az, size=600, elevation_deg=0.0, маска=True)
            стойност = shape_iou(снимка, модел)
            if kind == "side" and not photos[kind].facing:
                стойност = max(стойност, shape_iou(снимка[:, ::-1], модел))    # не се знае накъде гледа
            out[kind] = стойност
        return out

    def judge_all(self, photos: dict, renders: dict, spec=None, spare=None):
        двойки = [(k, n) for k, n in (("front", "compare_front"), ("side", "compare_side"),
                                     ("three_quarter", "compare_34"), ("back", "compare_back"))
                  if k in photos and n in renders]
        if двойки:
            parts = [self.judge_prompt, "СНИМКИТЕ на продукта (" + ", ".join(k for k, _ in двойки) + "):",
                     *(Path(photos[k].path).read_bytes() for k, _ in двойки),
                     "ИЗГЛЕДИТЕ на модела от същите ъгли, в същия ред:",
                     *(Path(renders[n]).read_bytes() for _, n in двойки)]
        else:
            # няма студийна снимка (вана в баня, чертеж) — съдията гледа каквото
            # има; числено сравнение тогава няма и оценката е само неговата
            други = [v for v in (spare or []) if v.kind in ("context", "drawing", "top", "detail")][:3]
            if not други:
                return None
            parts = [self.judge_prompt, "СНИМКИТЕ на продукта (в стая, чертеж или отблизо — ъглите не съвпадат):",
                     *(Path(v.path).read_bytes() for v in други),
                     "ИЗГЛЕДИТЕ на модела (отпред и под ъгъл):",
                     *(Path(renders[n]).read_bytes() for n in ("compare_front", "compare_34") if n in renders)]
        parts.append("Текущото описание: " + spec.model_dump_json() if spec is not None
                     else "Моделът е изваден от силуетите на снимките — без описание; не връщай corrected.")
        answer = _ask_judge(parts, self)
        return AssemblyJudgement.model_validate(answer)

    # --- кандидатите ------------------------------------------------------------------------
    def _оценка(self, judgement, ious: dict, built_from: tuple = ()) -> float:
        # силуетите, от които моделът е построен, съвпадат по построение — не се броят
        честни = {k: v for k, v in ious.items() if k not in built_from}
        силует = sum(честни.values()) / len(честни) if честни else None
        if judgement and силует is not None:
            return 0.5 * judgement.score + 0.5 * силует
        if judgement:
            return judgement.score
        return 0.8 * силует if силует is not None else 0.0

    def build_hull(self, record, photos: dict, out_dir: Path, colour: str, material: str,
                   reference: bytes | None = None):
        import io

        from PIL import Image

        from core.reconstruct.hull import choose_facing, silhouette, to_gltf, top_mask, visual_hull, write_for_blender
        from core.reconstruct.views import crop, load_rgb, mask_with_holes
        from tools.render_views import load_mesh, render

        size = record.dimensions.size
        маски = {k: silhouette(photos[k].path, k) for k in ("front", "back") if k in photos}
        отпред_от = "снимката" if маски else ""
        сглобка = None
        if reference is not None:
            import tempfile

            with tempfile.NamedTemporaryFile(suffix=".glb") as f:
                f.write(reference)
                f.flush()
                сглобка = load_mesh(f.name)
        # Липсващият изглед се попълва от сглобката: тя е груба, но знае
        # къде са краката и облегалката; наличният изглед е точен от снимката.
        if not маски and сглобка is not None:
            маски["front"] = crop(render(сглобка, 180.0, size=600, elevation_deg=0.0, маска=True))
            отпред_от = "сглобката"
        # отгоре — от сглобката: без него обвивката е правоъгълна отгоре
        # (овалът на тоалетната, заобленият преден ръб на табуретката)
        отгоре = top_mask(сглобка, size) if сглобка is not None else None
        if "side" not in photos:
            отстрани = crop(render(сглобка, 90.0, size=600, elevation_deg=0.0, маска=True))   # лицето надясно
            като, по_ъгъл = "right", {}
            mesh = visual_hull(size, маски.get("front"), отстрани, маски.get("back"), top=отгоре)
            ply = write_for_blender(mesh, size, out_dir / "hull.ply")
            params = {"mesh": str(ply), "colour": colour, "material": material,
                      "from_views": sorted(маски), "side_from": "сглобката", "front_from": отпред_от,
                      "top_from": "сглобката" if отгоре is not None else ""}
            return self._blender("silhouette", params, size, out_dir), params
        отстрани = silhouette(photos["side"].path, "side")          # както е на снимката
        # Накъде гледа предната част на снимката отстрани, по ред: снимката под
        # ъгъл (двете посоки се строят и сравняват по силует), ако разликата е
        # ясна; иначе двете посоки, показани на Gemini до снимка; накрая —
        # профилът на сглобката. Абстрактното „накъде гледа“ на Gemini греши.
        посоки = {"right": отстрани, "left": отстрани[:, ::-1]}
        като = photos["side"].facing or "right"
        по_ъгъл = {}
        от = "Gemini"
        if "three_quarter" in photos:
            посока, оценки = choose_facing(size, отстрани, mask_with_holes(load_rgb(photos["three_quarter"].path, 420)),
                                           маски.get("front"), маски.get("back"))
            if abs(оценки["right"] - оценки["left"]) >= 0.03:      # иначе снимката под ъгъл не решава
                като, по_ъгъл, от = посока, оценки, "снимката под ъгъл"
        if от == "Gemini":
            # снимката под ъгъл не решава (стол отпред и отзад под ъгъл си
            # приличат): двете посоки се показват до снимка — Gemini избира
            # по картина, не по абстрактното „накъде гледа“
            снимка = next((photos[k].path for k in ("three_quarter", "front", "back") if k in photos), None)
            if снимка is not None and self.provider is not False:
                try:
                    from core.reconstruct.view_labels import ask_facing

                    картини = []
                    for маска in (отстрани, отстрани[:, ::-1]):
                        груба = to_gltf(visual_hull(size, маски.get("front"), маска, маски.get("back"), cells=90), size)
                        ъгли = (148.0, 212.0) if "three_quarter" in photos else ((0.0,) if "back" in photos and "front" not in photos else (180.0,))
                        кадри = [render(груба, az, size=360, elevation_deg=14.0 if len(ъгли) > 1 else 0.0, разсеяна=0.6)
                                 for az in ъгли]
                        платно = Image.new("RGB", (360 * len(кадри), 360), (245, 245, 245))
                        for i, k in enumerate(кадри):
                            платно.paste(k, (360 * i, 0))
                        buf = io.BytesIO()
                        платно.save(buf, "PNG")
                        картини.append(buf.getvalue())
                    избор = ask_facing(Path(снимка), картини[0], картини[1], self.provider, self.cache_dir)
                    като, от = ("right" if избор == "A" else "left"), "Gemini по картина"
                except Exception as error:
                    по_ъгъл["грешка"] = f"{type(error).__name__}"
        if от == "Gemini" and reference is not None:
            # без снимка под ъгъл: сглобката, колкото и груба, знае къде е
            # гърбът и къде лицето — профилът ѝ отстрани се сравнява със
            # снимката и с обърнатата снимка
            from core.reconstruct.views import shape_iou

            профил = render(сглобка, 90.0, size=500, elevation_deg=0.0, маска=True)  # лицето надясно
            по_ъгъл = {"right": shape_iou(отстрани, профил), "left": shape_iou(отстрани[:, ::-1], профил)}
            if abs(по_ъгъл["right"] - по_ъгъл["left"]) >= 0.03:
                като, от = max(по_ъгъл, key=по_ъгъл.get), "профила на сглобката"
        photos["side"].facing = като
        отстрани = посоки[като]
        if сглобка is not None and getattr(self, "_модел_на_описанието", "") and "lite" not in self._модел_на_описанието:
            # само със силния Gemini — резервният описва капака с пролуки и стъпала
            отстрани = _без_перспектива(отстрани, crop(render(сглобка, 90.0, size=600, elevation_deg=0.0, маска=True)), size)
        mesh = visual_hull(size, маски.get("front"), отстрани, маски.get("back"), top=отгоре)
        ply = write_for_blender(mesh, size, out_dir / "hull.ply")
        params = {"mesh": str(ply), "colour": colour, "material": material,
                  "from_views": sorted([*(маски if отпред_от == "снимката" else []), "side"]),
                  "front_from": отпред_от, "top_from": "сглобката" if отгоре is not None else "", "facing": като,
                  "facing_by": ({k: round(v, 3) for k, v in по_ъгъл.items()} if по_ъгъл else "Gemini / по подразбиране"),
                  "facing_from": от}
        return self._blender("silhouette", params, size, out_dir), params

    # --- тялото от всички изгледи -----------------------------------------------------------
    @staticmethod
    def can_carve(photos: dict) -> bool:
        """Стигат ли изгледите: поне два, единият отпред или отзад, другият отстрани или под ъгъл."""
        return bool({"front", "back"} & set(photos)) and bool({"side", "three_quarter"} & set(photos))

    @staticmethod
    def box_like(photos: dict) -> bool:
        """Кутия ли е продуктът: силуетите отпред и отстрани запълват рамката си. При
        кутия силуетът не казва нищо за лицата — врати, чекмеджета, стъкла."""
        from core.reconstruct.views import crop, load_rgb, mask_with_holes

        дялове = []
        for k in ("front", "side"):
            if k in photos:
                m = crop(mask_with_holes(load_rgb(photos[k].path, 400), holes=False))
                if m.size:
                    дялове.append(float(m.mean()))
        return bool(дялове) and min(дялове) >= BOX_FILL

    def build_carved(self, record, photos: dict, out_dir: Path, overrides: dict | None = None):
        """Тялото, изваяно от всички изрязани изгледи (`core.reconstruct.carve`): камерите
        се напасват, докато изгледите си съвпаднат; седалката се дълбае по обявената
        от магазина височина; материалите са от самите снимки. Връща
        ((glb, lod1), параметри, IoU в кадъра по изглед, изгледите с камерите им)."""
        import trimesh

        from core.reconstruct import carve
        from core.reconstruct.hull import write_for_blender
        from core.reconstruct.views import load_rgb
        from tools.render_views import load_mesh

        size = record.dimensions.size
        ov = overrides or {}
        свойства = getattr(record, "features", None) or {}
        текст = " ".join([record.name or "", record.description or "",
                          " ".join(f"{k}: {v}" for k, v in (getattr(record, "specs", None) or {}).items())])
        # дупките в силуета са истински (пролуката под подлакътника), освен при стъкло и
        # огледало — там отражението на фона изглежда като дупка
        дупки = not any(w in текст.lower() for w in ("стъкл", "огледал", "glass", "mirror"))
        views = [carve.View(k, carve.cutout_mask(load_rgb(photos[k].path, 900), holes=дупки or k == "side"), photos[k].path)
                 for k in ("front", "side", "back", "three_quarter") if k in photos]
        if "side" in photos and ov.get("side_facing") in ("left", "right"):
            # посоката е казана от човека — не се пробват и двете
            next(v for v in views if v.kind == "side").camera = carve.Camera(-90.0 if ov["side_facing"] == "right" else 90.0)
        views, доклад = carve.calibrate(size, views)
        occ, steps, _ = carve.carve(size, views, cells=CARVE_CELLS, mirror=доклад["mirror"])
        седалка = {"carved": False, "why": "магазинът не обявява височина на седалката"}
        височина = ov.get("seat_height_mm") or свойства.get("seat_height_mm")
        if височина:
            occ, седалка = carve.seat_cavity(occ, steps, float(височина),
                                             ov.get("seat_depth_mm") or свойства.get("seat_depth_mm"))
        mesh = carve.mesh_of(occ, steps)
        класове = carve.colour_classes(views)
        етикети = carve.paint(mesh, views, size, класове)
        описани = []
        for k, (rgb, дял) in enumerate(класове):
            if not (етикети == k).any():
                continue
            описани.append({"colour": "#" + "".join(f"{int(round(float(c) * 255)):02x}" for c in rgb),
                            "material": carve.material_of(rgb, k == 0, текст), "share": round(float(дял), 3), "code": k})
        # кодът на класа — като цвят на върховете (0 черно, 1 червено, 2 зелено, 3 синьо);
        # Blender дава на всяка стена материала на класа ѝ
        кодове = np.array([[0, 0, 0, 255], [255, 0, 0, 255], [0, 255, 0, 255], [0, 0, 255, 255]], np.uint8)
        нов = {к["code"]: i for i, к in enumerate(описани)}
        на_връх = np.zeros(len(mesh.vertices), np.int64)
        for стар, i in sorted(нов.items(), key=lambda p: p[1]):
            на_връх[np.unique(mesh.faces[етикети == стар])] = i
        mesh.visual = trimesh.visual.ColorVisuals(mesh, vertex_colors=кодове[np.minimum(на_връх, 3)])
        ply = write_for_blender(mesh, size, out_dir / "carved.ply")
        params = {"mesh": str(ply), "classes": [{"colour": к["colour"], "material": к["material"], "share": к["share"]}
                                                for к in описани],
                  "colour": описани[0]["colour"], "material": описани[0]["material"], "faces": CARVE_FACES,
                  "from_views": [v.kind for v in views], "cameras": {v.kind: v.camera.as_dict() for v in views},
                  "calibration": доклад, "seat": седалка, "mirror": доклад["mirror"],
                  "uv": ov.get("texture") is not False}
        glb, lod1 = self._blender("silhouette", params, size, out_dir)
        готов = carve.from_gltf(load_mesh(glb), size)
        ious = carve.measure(готов, views, size)
        if params["uv"]:
            # снимките — обратно върху тялото, през напаснатите камери
            # (core.reconstruct.texture). Не стане ли, моделът остава едноцветен.
            try:
                from core.reconstruct import texture

                params["texture"] = texture.apply(glb, views, size, mirror=доклад["mirror"], lod1=lod1,
                                                  previews=out_dir.parent / "previews")
            except Exception as error:
                params["texture"] = {"error": f"{type(error).__name__}: {str(error)[:160]}"}
        страна = next((v for v in views if v.kind == "side"), None)
        if страна is not None:
            photos["side"].facing = "right" if страна.camera.azimuth < 0 else "left"
        return (glb, lod1), params, ious, views

    def _blender(self, builder: str, params: dict, size, out_dir: Path):
        import json as _json
        import subprocess
        import time

        from tools.make_furniture import BLENDER, СЦЕНАРИЙ

        out_dir.mkdir(parents=True, exist_ok=True)
        glb, lod1 = out_dir / "product.glb", out_dir / "product.lod1.glb"
        lod1.unlink(missing_ok=True)
        файл = out_dir / f"{builder}.params.json"
        файл.write_text(_json.dumps(params, ensure_ascii=False), encoding="utf-8")
        W, D, H = size
        cmd = [str(BLENDER), "--background", "--python", str(СЦЕНАРИЙ), "--", "--kind", builder,
               "--width", f"{W:.1f}", "--depth", f"{D:.1f}", "--height", f"{H:.1f}",
               "--params", str(файл), "--out", str(glb), "--lod1", str(lod1)]
        started = time.time()
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if run.returncode or not glb.exists() or glb.stat().st_mtime < started:
            raise RuntimeError("Blender не построи модела: " + (run.stderr or run.stdout).strip()[-500:])
        return glb, (lod1 if lod1.exists() else None)

    def build(self, spec, size_mm, out_dir: Path):
        """Телата (`body`) се строят тук — от контурите — и Blender ги внася
        готови (PLY, в мм на предмета); другите части строи Blender."""
        данни = spec.model_dump()
        out_dir.mkdir(parents=True, exist_ok=True)
        for i, (част, ред) in enumerate(zip(spec.parts, данни["parts"])):
            if част.shape == "body":
                ply = out_dir / f"body-{i:02d}.ply"
                body_mesh(част).export(ply)
                ред["mesh"] = str(ply)
        return self._blender("assembly", данни, size_mm, out_dir)

    def reconstruct(self, record, out_dir: Path, overrides: dict | None = None) -> ReconstructionResult:
        from core.reconstruct.views import body_colour, load_rgb, mask_with_holes

        size = record.dimensions.size
        notes: list[str] = []
        views = self.views(record, notes)
        photos = self.photos(views)
        ov = overrides or {}
        # поправеното от човека описание се строи такова, каквото е
        only = ov.get("candidate") or self.only or ("assembly" if isinstance(ov.get("spec"), dict) else None)
        previews = out_dir.parent / "previews"
        candidates = []                       # (оценка, име, glb bytes, lod bytes, judgement, ious, spec, params, строежи)
        gemini_ok = True
        spec = None

        # 0) тялото от всички изрязани изгледи — с числа, без Gemini
        cviews = None
        if only in (None, "carved", "hull") and self.can_carve(photos):
            try:
                (glb, lod1), params, ious, cviews = self.build_carved(record, photos, out_dir, ov)
                renders = self.renders(glb, previews, photos)
                judgement = None
                try:
                    judgement = self.judge_all(photos, renders, None, views)
                    judgement.corrected = None
                except Exception as error:
                    notes.append(f"съдията не оцени тялото от изгледите ({type(error).__name__}) — остават числата")
                candidates.append((self._оценка(judgement, ious), "изгледи", glb.read_bytes(),
                                   lod1.read_bytes() if lod1 else None, judgement, ious, None, params, 1))
                к = params["calibration"]
                notes.append(f"изгледи: камерите са напаснати по {len(cviews)} снимки (съгласуваност {к['score']:.0%}"
                             + (", огледален продукт" if к["mirror"] else "") + "); IoU в кадъра "
                             + ", ".join(f"{ИМЕ_НА_ИЗГЛЕД.get(k, k)} {v:.0%}" for k, v in ious.items()))
                if params["seat"].get("carved"):
                    notes.append(f"седалката е издълбана на {params['seat']['seat_height_mm']:.0f} мм от пода "
                                 f"(облегалка {params['seat']['back_thickness_mm']:.0f} мм, "
                                 f"подлакътници {params['seat']['arm_thickness_mm']:.0f} мм)")
            except Exception as error:
                cviews = None
                notes.append(f"тялото от изгледите не стана ({type(error).__name__}: {str(error)[:120]})")
        изгледи = next((c for c in candidates if c[1] == "изгледи"), None)
        # тялото от изгледите стига, когато съвпада със снимките и продуктът не е кутия
        # (при кутия лицата — врати, чекмеджета — не личат в силуета и решава описанието)
        стига = изгледи is not None and (only in ("carved", "hull") or (
            min(изгледи[5].values()) >= CARVED_ENOUGH and not self.box_like(photos)))
        if стига and only is None:
            notes.append("сглобка по описание не е правена — тялото от изгледите съвпада със снимките")

        # 1) сглобка по описание
        if only == "assembly" or (only is None and not стига) or (only == "carved" and изгледи is None):
            if isinstance(ov.get("spec"), dict):
                spec, meta = AssemblySpec.model_validate(ov["spec"]), {"source": "човек"}
                notes.append("описанието е поправено от човек")
            else:
                ред = [photos[k].path for k in ("front", "side", "three_quarter", "back") if k in photos]
                ред += [v.path for v in views if v.path not in ред and v.kind not in ("accessory",)]
                try:
                    spec, meta = self.describe(record, ред or [i["path"] for i in record.images if i.get("path")])
                    self._модел_на_описанието = meta.get("model", "")
                    notes.append(f"описано от Gemini ({meta.get('model', '')}{', кеш' if meta.get('cached') else ''})")
                except Exception as error:
                    gemini_ok = False
                    spec, как = self.fallback(record, size)
                    meta = {"source": как}
                    notes.append(f"Gemini не описа продукта ({type(error).__name__}: {str(error)[:100]}) — {как}")
            цветна = [photos[k].path for k in ("front", "side", "three_quarter", "back") if k in photos]
            if not isinstance(ov.get("spec"), dict):          # цветовете на човека не се пипат
                spec = self.snap_colours(spec, цветна)
            spec = self.fit(spec, size, [])
            for строеж in range(1, MAX_BUILDS + 1):
                glb, lod1 = self.build(spec, size, out_dir)
                renders = self.renders(glb, previews, photos)
                if cviews is not None:
                    # със същите камери като тялото от изгледите — двата кандидата се мерят еднакво
                    from core.reconstruct import carve
                    from tools.render_views import load_mesh

                    ious = carve.measure(carve.from_gltf(load_mesh(glb), size), cviews, size)
                else:
                    ious = self.view_ious(photos, renders, glb)
                judgement = None
                if gemini_ok:
                    try:
                        judgement = self.judge_all(photos, renders, spec, views)
                    except Exception as error:
                        gemini_ok = False
                        notes.append(f"съдията не отговори ({type(error).__name__}) — сравнение само по силуетите")
                оценка = self._оценка(judgement, ious)
                candidates.append((оценка, "сглобка", glb.read_bytes(), lod1.read_bytes() if lod1 else None,
                                   judgement, ious, spec, spec.model_dump(), строеж))
                if not judgement or judgement.score >= GOOD_ENOUGH or not judgement.corrected or строеж == MAX_BUILDS:
                    break
                notes.append(f"сглобка, строеж {строеж}: съдия {judgement.score:.0%} — поправка")
                spec = self.fit(self.snap_colours(judgement.corrected, цветна), size, [])

        # 2) обвивка по силуетите: изгледите отпред и отстрани — от снимките,
        # а липсващият — от сглобката; поне един трябва да е снимка
        снимки = [k for k in ("front", "back", "side") if k in photos]
        сглобки = [c for c in candidates if c[1] == "сглобка"]
        може = bool(снимки) and (("side" in photos and len(снимки) > 1) or bool(сглобки))
        if only != "assembly" and може and изгледи is None:
            # цветът — от най-светлата гледна точка: отпред или под ъгъл (профилът
            # отстрани обикновено е в сянка), не от самия силует
            a = load_rgb(next(photos[k].path for k in ("front", "three_quarter", "back", "side") if k in photos), 500)
            цвят = "#" + "".join(f"{int(round(c * 255)):02x}" for c in body_colour(a, mask_with_holes(a)))
            материал = "fabric"
            if spec is not None and spec.parts:
                # цветът на основната част по описанието (вече изравнен по палитрата на
                # снимката) — снимката под ъгъл може да е предимно вътрешността: синята
                # вода в тоалетната не е цветът на керамиката
                най = max(spec.parts, key=lambda p: p.w_mm * p.d_mm * p.h_mm)
                материал, цвят = най.material, най.colour or цвят
            try:
                (glb, lod1), params = self.build_hull(record, photos, out_dir, цвят, материал,
                                                      max(сглобки, key=lambda c: c[0])[2] if сглобки else None)
                renders = self.renders(glb, previews, photos)
                ious = self.view_ious(photos, renders, glb)
                judgement = None
                if gemini_ok:
                    try:
                        judgement = self.judge_all(photos, renders, None, views)
                    except Exception as error:
                        notes.append(f"съдията не отговори за силуетите ({type(error).__name__})")
                if judgement:
                    judgement.corrected = None
                candidates.append((self._оценка(judgement, ious, tuple(params["from_views"])), "силуети", glb.read_bytes(),
                                   lod1.read_bytes() if lod1 else None, judgement, ious, None, params, 1))
            except Exception as error:
                notes.append(f"обвивката по силуетите не стана ({type(error).__name__}: {str(error)[:120]})")
        elif only == "hull" and изгледи is None:
            raise ValueError("трябват снимки точно отпред и точно отстрани на равен фон (или сглобка за липсващия) — "
                             "обвивка по силуетите не става")

        if not candidates:
            raise RuntimeError("нито един кандидат не се построи")
        if any(c[4] for c in candidates) and not all(c[4] for c in candidates):
            # съдията е отговорил само за някои: оценките не са сравними (½ съдия +
            # ½ силуети срещу само силуети) — всички се сравняват по силуетите
            notes.append("съдията не оцени всички кандидати — изборът е само по силуетите")
            candidates = [(self._оценка(None, c[5], tuple((c[7] or {}).get("from_views", ())) if c[1] == "силуети" else ()),
                           *c[1:]) for c in candidates]
        best = max(candidates, key=lambda c: c[0])
        оценка, име, glb_bytes, lod_bytes, judgement, ious, spec_b, params, строежи = best
        glb = out_dir / "product.glb"
        glb.write_bytes(glb_bytes)
        (out_dir / "product.lod1.glb").unlink(missing_ok=True)
        if lod_bytes:
            (out_dir / "product.lod1.glb").write_bytes(lod_bytes)
        renders = self.renders(glb, previews, photos)
        for други in candidates:
            if други is not best:
                notes.append(f"кандидат „{други[1]}“: {други[0]:.0%}"
                             + (f" (съдия {други[4].score:.0%})" if други[4] else ""))
        notes.insert(0, f"избран: {име} — {оценка:.0%}")
        if spec_b is not None:
            notes += self.extra_notes(spec_b)
            (out_dir / "spec.json").write_text(spec_b.model_dump_json(indent=1), encoding="utf-8")

        checks = self.checks_for(glb, size, ious, judgement, spec_b, име, оценка, candidates)
        conf = self.confidences_for(record, judgement, ious, checks, gemini_ok, spec_b)
        if име == "изгледи" and len((params or {}).get("from_views") or []) < 3:
            # Два изгледа стигат, за да съвпадне силуетът от тях (IoU 96 %), но не и за
            # формата: откъдето никой не е снимал, тялото е предположение (легло само
            # отпред и под ъгъл излиза буца отгоре). Не минава за сигурен модел.
            conf["structure"] = round(min(conf["structure"], 0.6), 3)
            conf["overall"] = round(min(conf["overall"], REVIEW_BELOW - 0.01), 3)
            notes.append("само два изгледа — откъм неснетите страни формата е предположение; нужен е преглед")
        evidence = {"chosen": {"value": име, "confidence": round(оценка, 3),
                               "source": "½ съдия + ½ силуети по изгледите"},
                    "views": {"value": {k: v.path.rsplit("/", 1)[-1] for k, v in photos.items()},
                              "confidence": 0.9 if gemini_ok else 0.5, "source": "Gemini + пропорциите"}}
        if spec_b is not None:
            evidence |= self.extra_evidence(spec_b)
        if judgement:
            evidence["judge"] = {"value": judgement.score, "confidence": judgement.score,
                                 "source": f"{len(judgement.differences)} разлики; {judgement.photo_shape[:200]}"}
        params = _json_ready(params) | {"width": size[0], "depth": size[1], "height": size[2], "candidate": име}
        self.builder = "assembly" if име == "сглобка" else "silhouette"
        return ReconstructionResult(glb, (out_dir / "product.lod1.glb") if lod_bytes else None, params, evidence,
                                    [v.as_dict() for v in views], checks, conf, строежи, notes)

    def checks_for(self, glb, size, ious, judgement, spec, име, оценка, candidates) -> list[Check]:
        import trimesh

        mesh = trimesh.load(glb, process=False).to_geometry()
        lo, hi = mesh.bounds
        ext = (hi - lo) * 1000
        got = [round(float(ext[0]), 1), round(float(ext[2]), 1), round(float(ext[1]), 1)]
        out = [Check("габарит, мм", list(size), got, all(abs(a - b) <= TOLERANCE_MM for a, b in zip(size, got)),
                     f"допуск ±{TOLERANCE_MM:.0f} мм"),
               Check("начало на пода", 0.0, round(float(lo[1]) * 1000, 1), abs(lo[1]) * 1000 <= TOLERANCE_MM)]
        построен_от = (candidates and next((c[7].get("from_views", []) for c in candidates if c[1] == име), [])) or []
        for kind, име_изглед in (("front", "отпред"), ("side", "отстрани"), ("back", "отзад"),
                                 ("three_quarter", "под ъгъл")):
            if kind in ious:
                праг = SILHOUETTE_OK if kind != "three_quarter" else 0.7      # перспектива и неизвестен ъгъл
                out.append(Check(f"силует {име_изглед} (IoU)", "снимката", ious[kind], ious[kind] >= праг,
                                 ("в самия кадър, от напаснатата камера — мястото и мащабът също се броят"
                                  if име == "изгледи" else
                                  "моделът е построен от тази снимка — съвпада по построение") if kind in построен_от
                                 else "формата на снимката срещу модела от същия ъгъл"))
        if име == "изгледи":
            p = next(c[7] for c in candidates if c[1] == име)
            к, с = p["calibration"], p["seat"]
            out.append(Check("камерите са съгласувани", "≥ 0,95", к["score"], к["score"] >= 0.95,
                             "колко от всеки силует обяснява тялото, когато се гледа от всички изгледи наведнъж"))
            if с.get("carved"):
                out.append(Check("седалка", f"{с['seat_height_mm']:.0f} мм от пода"
                                 + (f", дълбочина {с['seat_depth_mm']:.0f} мм" if с.get("seat_depth_mm") else ""),
                                 f"издълбана; облегалка {с['back_thickness_mm']:.0f} мм, "
                                 f"подлакътници {с['arm_thickness_mm']:.0f} мм", True,
                                 "по спецификациите на магазина — от снимките вътрешността не се вижда"))
            out.append(Check("материали от снимките", "цветовете на изрязаните изгледи",
                             ", ".join(f"{m['material']} {m['colour']}" for m in p["classes"]), True,
                             "всяка стена взима цвета на снимката, от която се вижда най-добре"))
        if judgement:
            out.append(Check("съдия: същият продукт", "≥ 0,85", round(judgement.score, 2),
                             judgement.score >= GOOD_ENOUGH, "Gemini по всички снимки и изгледите от същите ъгли"))
            for d in judgement.differences:
                out.append(Check(d.aspect, d.reference, d.generated, d.severity == "minor",
                                 "малка разлика" if d.severity == "minor" else "голяма разлика"))
        if not ious and not judgement:
            out.append(Check("сравнение със снимка", "поне едно", "няма", False,
                             "няма снимка на равен фон и съдията не отговори — моделът не е проверен"))
        out.append(Check("избран кандидат", " / ".join(f"{c[1]} {c[0]:.0%}" for c in candidates), име, True,
                         "по-добрият от сглобката и обвивката по силуетите"))
        if spec is not None:
            out += self.extra_checks(spec)
        return out

    def confidences_for(self, record, judgement, ious, checks, gemini_ok, spec) -> dict:
        d = record.dimensions
        дим = max(0.95, d.confidence) if d.verified else min(d.confidence, 0.7)
        силует = sum(ious.values()) / len(ious) if ious else None
        if judgement:
            структура = judgement.score
        elif силует is not None:
            структура = 0.8 * силует
        else:
            # нищо не е сравнено със снимка — самооценката на Gemini не е доказателство
            структура = min(0.5, (spec.confidence if spec else 0.3)) * (1.0 if gemini_ok else 0.5)
        геом = [c for c in checks if c.what in ("габарит, мм", "начало на пода") or c.what.startswith("силует")]
        геометрия = sum(c.ok for c in геом) / max(1, len(геом))
        материал = 0.9 if gemini_ok else 0.4
        out = {"dimension": round(дим, 3), "structure": round(структура, 3), "geometry": round(геометрия, 3),
               "material": round(материал, 3)}
        out["overall"] = round(0.25 * out["dimension"] + 0.35 * out["structure"] + 0.25 * out["geometry"]
                               + 0.15 * out["material"], 3)
        # точните размери и материалът не правят грешната форма вярна:
        # общото е най-много с 0,15 над структурата (съдия 30 % → под 45 %)
        out["overall"] = min(out["overall"], round(out["structure"] + 0.15, 3))
        if not gemini_ok or not d.verified or (judgement is None and not ious):
            out["overall"] = min(out["overall"], REVIEW_BELOW - 0.01)
        return out

    def extra_evidence(self, spec) -> dict:
        f = spec._fit
        return {"fit": {"value": f, "confidence": 0.9 if f.get("ok") else 0.5,
                        "source": "описанието, вписано в обявения габарит"}} if f else {}

    def extra_notes(self, spec) -> list[str]:
        out = [f"предметът: {spec.summary}"] if spec.summary else []
        if spec.suggested_category:
            out.append(f"Gemini предлага вид „{spec.suggested_category}“ — само справка, видът се избира при одобрението")
        return out

    def extra_checks(self, spec) -> list[Check]:
        f = spec._fit
        if not f:
            return []
        return [Check("описанието пасва на размерите", "мащаб 1 ± 10 %",
                      " × ".join(f"{k:.2f}" for k in f["scale"]), bool(f["ok"]),
                      f"описано {f['described_mm'][0]:.0f}×{f['described_mm'][1]:.0f}×{f['described_mm'][2]:.0f} мм")]


def _ask_judge(parts: list, rec: AssemblyReconstructor) -> dict:
    from core.reconstruct.case import _ask

    answer = _ask(parts, AssemblyJudgement, ["assembly-judge-v3", *parts], rec.provider, rec.cache_dir, леки=False)
    answer.pop("model", None)
    answer.pop("cached", None)
    return answer
