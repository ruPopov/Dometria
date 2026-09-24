"""Прави 3D модел от снимките на истински продукт — с проверки на всяка стъпка.

Какво е различно от първия опит:

1. **Всички** снимки от страницата, не само първата. Първата е на три
   четвърти, защото така продуктът изглежда добре в списъка.
2. Възстановява се **най-фронталният** кадър. Тогава лицето на модела
   съвпада с оста на обектива и не остава произволен ъгъл за гадаене.
3. Мрежата се **изправя по хоризонтала** — наклоненият плот беше това,
   което се виждаше като „крив" предмет.
4. Готовият модел се сравнява със силуета от самата снимка и с обявените
   от магазина размери. Не мине ли проверката, **не влиза в каталога**.
5. Всички мерки се записват до модела, за да се вижда защо е приет.

Пуска се на GPU: `python -m tools.make_model --only armchair-modern`.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
VENDOR = ROOT / "vendor" / "triposr"
MODELS = ROOT / "assets" / "photo"

from core.catalogue import load, patch_item                      # noqa: E402
from core.mesh_fix import (extents_mm, face_outward,  # noqa: E402
                           faces_camera, lay_width_along_x, level, simplify,
                           smooth, solid_parts, square_up, stand_up, tilt_deg,
                           top_pieces, turn_to_front)
from core.photo_shape import (SAME_PRODUCT, cut_out, measure,     # noqa: E402
                              same_product)
from tools.product_photos import photos_of                        # noqa: E402

# Кадърът вече няма нужда да е фронтален: `square_up` изправя предмета по
# осите след възстановяването, вместо да се разчита на обектива. Прагът
# остава само като долна граница за негодни кадри — снимка на плата или на
# дръжката, от която не излиза предмет. Истинската проверка е силуетът:
# той сравнява готовия модел със самата снимка.
MIN_FRONTALITY = 0.30
MIN_SILHOUETTE = 0.80      # съвпадение между модела и силуета от снимката
MAX_TILT_DEG = 3.0         # остатъчен наклон след изправянето
MAX_SHAPE_ERROR = 0.30     # отклонение от обявените от магазина размери

# Колко дълбок има право да е плосък предмет спрямо широчината си.
# От една снимка дебелината не се вижда и възстановяването я надува до
# куб: картина 60×90 см излезе дълбока колкото е широка и застана в
# стаята като сандък. Истинската рамка е около 3 см, тоест 0.03.
FLAT_LIMIT = {
    "wall_art": 0.2,
    "mirror": 0.2,
    "rug": 0.12,
    "tv": 0.3,
    "curtain": 0.2,
}


@dataclass
class Report:
    """Мерките за един модел — записват се до него."""

    item_id: str
    product_url: str
    photos_found: int
    photo_used: str
    frontality: float
    likeness: float
    photos_skipped: int
    tilt_before: float
    tilt_fixed: float
    tilt_after: float
    squared_deg: float            # с колко е изправен по осите след кадъра
    width_swapped: bool           # разменени ли са широчина и дълбочина
    silhouette: float
    category: str
    depth_ratio: float
    top_pieces: int
    turned_around: bool
    faces: int
    extents_mm: list[float]
    stated_mm: list[float] | None
    shape_error: float | None
    verdict: str
    why: str


def silhouette_of(mesh, azimuth: float, size: int = 256) -> np.ndarray:
    """Маска на модела, гледан от даден азимут."""
    from tools.render_views import BACKGROUND, render

    image = np.asarray(render(mesh, azimuth, size=size).convert("L")).astype(int)
    return np.abs(image - BACKGROUND) > 6


def fit_mask(mask: np.ndarray, size: int = 256) -> np.ndarray:
    """Изрязва силуета по габарита му и го свежда до един размер.

    Така се сравнява формата, а не кадрирането.
    """
    from PIL import Image

    rows = np.where(mask.any(axis=1))[0]
    columns = np.where(mask.any(axis=0))[0]
    if not len(rows) or not len(columns):
        return np.zeros((size, size), bool)
    cut = mask[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]
    scaled = Image.fromarray(cut.astype(np.uint8) * 255).resize((size, size))
    return np.asarray(scaled) > 127


def overlap(one: np.ndarray, other: np.ndarray) -> float:
    union = (one | other).sum()
    return round(float((one & other).sum() / union), 4) if union else 0.0


def as_array(photo) -> np.ndarray:
    from PIL import Image

    with Image.open(io.BytesIO(photo.data)) as opened:
        return np.asarray(opened.convert("RGB"))


def ranked_photos(photos) -> list[tuple]:
    """Кадрите на **същия** продукт, най-обещаващият пръв.

    Опорният кадър е първият: `candidates()` слага начело ``og:image``,
    който магазинът сам обявява за продукта на тази страница. Всеки друг
    кадър трябва да му прилича по цвят, иначе е чужда вещ — „подобен
    артикул" или, когато адресът води към списък, съвсем друг продукт.

    Подредбата е по фронталност, но тя вече е само предположение кой
    кадър ще даде добър модел, а не условие. Кое наистина е излязло се
    вижда чак след възстановяването, по силуета.
    """
    anchor = as_array(photos[0])
    rows, skipped = [], 0
    for index, photo in enumerate(photos):
        array = as_array(photo)
        likeness = 1.0 if index == 0 else same_product(anchor, array)
        if likeness < SAME_PRODUCT:
            skipped += 1
            continue
        rows.append((photo, measure(array), array, likeness))
    if not rows:
        rows = [(photos[0], measure(anchor), anchor, 1.0)]
    rows.sort(key=lambda row: row[1].frontality, reverse=True)
    return rows, skipped


def pick_photo(photos):
    """Най-фронталният кадър, но само сред кадрите на **същия** продукт.

    Опорният кадър е първият: `candidates()` слага начело ``og:image``,
    който магазинът сам обявява за продукта на тази страница. Всеки друг
    кадър трябва да му прилича по цвят, иначе е чужда вещ — „подобен
    артикул" или, когато адресът води към списък, съвсем друг продукт.
    """
    anchor = as_array(photos[0])
    best, skipped = None, 0
    for index, photo in enumerate(photos):
        array = as_array(photo)
        likeness = 1.0 if index == 0 else same_product(anchor, array)
        if likeness < SAME_PRODUCT:
            skipped += 1
            continue
        metrics = measure(array)
        if best is None or metrics.frontality > best[1].frontality:
            best = (photo, metrics, array, likeness)
    if best is None:
        metrics = measure(anchor)
        best = (photos[0], metrics, anchor, 1.0)
    return (*best, skipped)


def build(model, device: str, array: np.ndarray, resolution: int):
    """Възстановяване от един кадър."""
    sys.path.insert(0, str(VENDOR))
    import torch
    from PIL import Image as PilImage

    from tsr.utils import remove_background, resize_foreground

    prepared = PilImage.fromarray(array).convert("RGBA")
    alpha = cut_out(array)
    prepared.putalpha(PilImage.fromarray((alpha * 255).astype(np.uint8)))
    prepared = resize_foreground(prepared, 0.85)

    values = np.asarray(prepared).astype("float32") / 255.0
    flat = values[:, :, :3] * values[:, :, 3:4] + 0.5 * (1 - values[:, :, 3:4])
    ready = PilImage.fromarray((flat * 255.0).astype("uint8"))

    with torch.no_grad():
        codes = model([ready], device=device)
        meshes = model.extract_mesh(codes, True, resolution=resolution)
    return meshes[0]


def tripo_version() -> str:
    from tools import tripo_api

    return tripo_api.MODEL_VERSION


def load_triposr(device: str):
    sys.path.insert(0, str(VENDOR))
    from tsr.system import TSR

    model = TSR.from_pretrained("stabilityai/TripoSR", config_name="config.yaml",
                                weight_name="model.ckpt")
    model.renderer.set_chunk_size(8192)
    model.to(device)
    return model


def depth_ratio(mesh) -> float:
    """Дълбочина спрямо широчина — колко „дебел" е предметът."""
    size = mesh.bounds[1] - mesh.bounds[0]
    return round(float(size[2] / size[0]), 3) if size[0] else 0.0


def shape_error(mesh, stated: list[float] | None) -> float | None:
    """Отклонение на пропорциите от обявените от магазина размери.

    Мери се по формата, не по мащаба: модела го мащабираме по височината,
    затова се сравняват широчината и дълбочината спрямо нея.
    """
    if not stated or len(stated) < 3 or not stated[2]:
        return None
    got = extents_mm(mesh, stated[2])
    errors = [abs(got[i] - stated[i]) / stated[i] for i in (0, 1) if stated[i]]
    return round(max(errors), 4) if errors else None


def judge(report: Report) -> tuple[str, str]:
    """Годен ли е моделът. Причината се записва дословно."""
    if report.frontality < MIN_FRONTALITY:
        return "отказан", (f"няма годен кадър: най-добрият е "
                           f"{report.frontality:.2f} при нужни {MIN_FRONTALITY:.2f}")
    if report.tilt_after > MAX_TILT_DEG:
        return "отказан", f"остава наклонен с {report.tilt_after:.1f}°"
    if report.silhouette < MIN_SILHOUETTE:
        # с един знак след запетаята: закръглено до цяло излизаше
        # „съвпада само 80% при нужни 80%", което изглежда като грешка
        return "отказан", (f"силуетът съвпада само {report.silhouette:.1%} "
                           f"при нужни {MIN_SILHOUETTE:.0%}")
    if report.shape_error is not None and report.shape_error > MAX_SHAPE_ERROR:
        return "отказан", (f"пропорциите се разминават с "
                           f"{report.shape_error:.0%} от обявените")
    if report.top_pieces > 1:
        return "отказан", (f"горният край се е разпаднал на {report.top_pieces} "
                           f"части — облегалката е разцепена")
    limit = FLAT_LIMIT.get(report.category)
    if limit is not None and report.depth_ratio > limit:
        return "отказан", (f"плосък предмет, излязъл дебел: дълбочината е "
                           f"{report.depth_ratio:.2f} от широчината при "
                           f"допустими {limit:.2f}")
    изправен = f", изправен с {report.squared_deg:.0f}°" if report.squared_deg else ""
    return "годен", (f"фронталност {report.frontality:.2f}, силует "
                     f"{report.silhouette:.0%}, наклон {report.tilt_after:.1f}°"
                     f"{изправен}")


def built_by_panel(item) -> bool:
    """Стои ли на реда модел, построен от `tools.make_panel`.

    Плоските предмети — картина, огледало, килим, телевизор — не се
    възстановяват, а се **строят**: плоча с обявените размери, върху
    която ляга снимката. Такъв модел е точен по построение и всяко
    възстановяване е по-лошо от него.

    Познава се по мерките до него: `make_panel` пише „откъде са
    размерите", а не „фронталност". Проверката я има, защото веднъж вече
    презаписах точния телевизор с негодно възстановяване.
    """
    measures = MODELS / f"{item.id}.json"
    if item.source != "photo" or not measures.exists():
        return False
    try:
        return "frontality" not in json.loads(measures.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return False


def orient_by_photo(mesh, array) -> tuple:
    """Завърта модела така, че лицето му да съвпадне със снимката.

    При TripoSR оста е известна: `stand_up` слага видяната от обектива
    страна към -Z. Tripo няма такава уговорка — лицето може да е на която и
    да е от четирите страни. Затова се пита **самата снимка**: пробват се
    четирите четвърт оборота и се гледа кой дава най-добро съвпадение на
    силуета, гледан от 180°.

    Профилът и фасът на мебел се различават силно, затова изборът на ос е
    уверен. Остава двусмислието лице-гръб, където силуетите почти съвпадат
    — него решава `back_side`, по това накъде тежи горната половина.
    """
    import math

    import trimesh

    искан = fit_mask(cut_out(array))
    оценки = []
    for четвърт in (0, 90, 180, 270):
        проба = mesh.copy()
        if четвърт:
            проба.apply_transform(trimesh.transformations.rotation_matrix(
                math.radians(четвърт), [0, 1, 0], проба.centroid))
        оценки.append((overlap(fit_mask(silhouette_of(проба, 180.0)), искан), четвърт))

    оценки.sort(reverse=True)
    най_добър, четвърт = оценки[0]

    # лице и гръб дават почти еднакъв силует: ако двете най-добри са на
    # 180° една от друга и са близки, посоката се решава по тежестта
    втори, друга = оценки[1]
    if abs((четвърт - друга) % 360) == 180 and най_добър - втори < 0.04:
        проба = mesh.copy()
        if друга:
            проба.apply_transform(trimesh.transformations.rotation_matrix(
                math.radians(друга), [0, 1, 0], проба.centroid))
        if faces_camera(проба):
            четвърт, най_добър = друга, втори

    if четвърт:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(
            math.radians(четвърт), [0, 1, 0], mesh.centroid))
    return mesh, най_добър, четвърт


def build_with_tripo(photo, item, stated):
    """Модел от Tripo: сваля го и го привежда към конвенцията на стаята.

    Не минава през `stand_up`: той върти -90° по X и -90° по Y, защото
    TripoSR връща Z нагоре и оста на обектива по X. Tripo връща **Y вече
    нагоре** — мерено на дивана: габарит [0.55, 0.467, 1.0] при истински
    181×83×81 см, тоест височината пада точно на Y.

    Липсва другото: широчината излиза по Z. Това го оправя
    `lay_width_along_x` по обявените от магазина размери.
    """
    import trimesh

    from tools import tripo_api

    target = MODELS / f"{item.id}.glb"
    suffix = ".jpg" if photo.url.lower().rstrip("/").endswith((".jpg", ".jpeg")) else ".png"
    result = tripo_api.build(photo.data, target, filename=f"product{suffix}")

    loaded = trimesh.load(target, process=False)
    mesh = (trimesh.util.concatenate(list(loaded.geometry.values()))
            if hasattr(loaded, "geometry") else loaded)
    return mesh, result


def shape_up_tripo(mesh, array):
    """Привежда модела от Tripo към конвенцията на стаята и го премерва.

    Редът е важен и различен от този при TripoSR: **първо** ориентиране,
    после мярка. Дотук беше обратното и деветте модела паднаха с 49-80 %
    силует, макар да изглеждаха отлично — сравняваше се профилът на
    модела с фаса на снимката.
    """
    mesh, fixed = level(mesh)
    mesh, squared = square_up(mesh)
    mesh, score, четвърт = orient_by_photo(mesh, array)
    return mesh, fixed, score, squared, bool(четвърт)


def attempt_tripo(item, product, photo, metrics, array, likeness,
                  stated, photos_found: int, skipped: int):
    """Един модел от Tripo, с мерките и присъдата за него.

    Обработката е по-къса от тази за TripoSR и нарочно:

    * **без** `stand_up` — Tripo връща Y вече нагоре;
    * **без** `solid_parts`, `smooth` и `simplify` — мрежата идва чиста и
      вече орязана до 30 000 стени от самия Tripo, а нашето опростяване
      изхвърля текстурните координати и моделът остава без текстура;
    * **с** `lay_width_along_x` — Tripo слага широчината по Z.
    """
    mesh, result = build_with_tripo(photo, item, stated)
    mesh, fixed, score, squared, turned = shape_up_tripo(mesh, array)
    before = fixed
    swapped = False

    report = Report(
        item_id=item.id, product_url=product.url, photos_found=photos_found,
        photo_used=photo.url, frontality=metrics.frontality,
        likeness=likeness, photos_skipped=skipped,
        tilt_before=before, tilt_fixed=fixed, tilt_after=tilt_deg(mesh),
        squared_deg=squared, width_swapped=swapped,
        silhouette=score, category=item.category, depth_ratio=depth_ratio(mesh),
        top_pieces=top_pieces(mesh), turned_around=turned, faces=len(mesh.faces),
        extents_mm=list(extents_mm(mesh, stated[2] if stated else 1000.0)),
        stated_mm=stated, shape_error=shape_error(mesh, stated),
        verdict="", why="",
    )
    report.verdict, report.why = judge(report)
    report.why += f" · Tripo за {result.seconds:.0f} сек"
    mesh.export(MODELS / f"{item.id}.glb")
    return report, mesh


def attempt(item, product, photo, metrics, array, likeness, model, device: str,
            resolution: int, stated, photos_found: int, skipped: int):
    """Едно възстановяване от един кадър, с мерките и присъдата за него."""
    mesh = build(model, device, array, resolution)
    mesh = face_outward(stand_up(mesh))
    before = tilt_deg(mesh)
    mesh, fixed = level(mesh)
    mesh = smooth(solid_parts(mesh))
    mesh, was = simplify(mesh)

    # Силуетът се мери пръв, докато мрежата още стои както я е видял
    # обективът. Азимут **180°**: при 0 `forward` е (0,0,-1), а
    # `fill_triangle` дава предимство на по-малката дълбочина — тоест на
    # по-голямото z. Значи 0 показва страната +Z, а камерата е гледала -Z.
    #
    # Всяко завъртане преди мярката би сравнявало снимката с друг ъгъл:
    # когато поправката дойде преди нея, съвпадението падна от 64 % на 30 %.
    score = overlap(fit_mask(silhouette_of(mesh, 180.0)), fit_mask(cut_out(array)))

    # изравнява се пак, и то до сходимост: заглаждането и опростяването
    # местят върховете, а с тях и нормалата на плота. Една поправка не
    # стига, защото самото завъртане мени кои стени попадат в горната
    # трета, тоест и следващата мярка.
    for _ in range(3):
        mesh, again = level(mesh)
        fixed = round(fixed + again, 2)
        if again < 0.5:
            break

    # Чак сега предметът се обръща както ще стои в апартамента — и посоката
    # не се гадае, а се **знае**: обективът е гледал лицето на продукта
    # (магазините снимат отпред), а `stand_up` слага оста на обектива по -Z.
    # `square_up` върти с най-много 45°, тоест лицето си остава в същата
    # четвърт — пак към -Z.
    #
    # Посоката се решава с `back_side` — накъде тежи горната половина, там
    # е облегалката. Прагът за „симетричен предмет" беше 0.12, нагласен по
    # едно кресло, и отсичаше дивана: при него седалката тежи почти колкото
    # облегалката и сигналът излиза 0.095, тоест диванът оставаше с гръб
    # към стаята. Сега е 0.04.
    #
    # Пробвах и сравняване на двете страни със самата снимка. Не става:
    # рисунъкът на светлината бърка при две от три мебели — очертанието и
    # сянката на лицето и гърба на диван са твърде близки.
    mesh, squared = square_up(mesh)
    mesh, turned = turn_to_front(mesh)

    report = Report(
        item_id=item.id, product_url=product.url, photos_found=photos_found,
        photo_used=photo.url, frontality=metrics.frontality,
        likeness=likeness, photos_skipped=skipped,
        tilt_before=before, tilt_fixed=fixed, tilt_after=tilt_deg(mesh),
        squared_deg=squared, width_swapped=False,
        silhouette=score, category=item.category, depth_ratio=depth_ratio(mesh),
        top_pieces=top_pieces(mesh), turned_around=turned, faces=len(mesh.faces),
        extents_mm=list(extents_mm(mesh, stated[2] if stated else 1000.0)),
        stated_mm=stated, shape_error=shape_error(mesh, stated),
        verdict="", why="",
    )
    report.verdict, report.why = judge(report)
    return report, mesh


def one_item(item, model, device: str, resolution: int, views: Path | None,
             write: bool = False, tries: int = 1, engine: str = "triposr") -> Report | None:
    product = item.product
    if built_by_panel(item):
        print(f"  {item.id}: строен е с make_panel — възстановяване не се пробва")
        return None

    if product is None or not product.url:
        print(f"  {item.id}: няма продукт с адрес")
        return None

    photos, why = photos_of(product.url, name=item.name)
    if not photos:
        # Недостъпната страница не е присъда над модела. eMAG отговаря с
        # 511 на автоматично четене, а моделът е на диска и вече е минал
        # проверките — да се върне библиотечният заради чужда блокировка
        # значи да се развали работещ ред по наша грешка. Затова редът се
        # пипа само когато страницата е прочетена и възстановяването е
        # отказано.
        print(f"  {item.id}: {why} — редът остава както е")
        return None
    ranked, skipped = ranked_photos(photos)

    # Прагът отсява **кадрите**, не съди резултата: кадър под него е близък
    # план на плата или на дръжката и от него предмет не излиза. Такъв
    # кадър дори не бива да стига до възстановяване — иначе размитият му
    # силует случайно съвпада и печели избора.
    usable = [row for row in ranked if row[1].frontality >= MIN_FRONTALITY]
    print(f"  {item.id}: {len(photos)} кадъра ({why})"
          f"{f', {skipped} на чужд продукт' if skipped else ''}"
          f", годни {len(usable)}, пробват се {min(tries, len(usable))}")

    if not usable:
        best_seen = ranked[0][1].frontality if ranked else 0.0
        report = Report(
            item_id=item.id, product_url=product.url, photos_found=len(photos),
            photo_used="", frontality=best_seen, likeness=0.0,
            photos_skipped=skipped, tilt_before=0.0, tilt_fixed=0.0,
            tilt_after=0.0, squared_deg=0.0, width_swapped=False,
            silhouette=0.0, category=item.category, depth_ratio=0.0,
            top_pieces=0, turned_around=False, faces=0, extents_mm=[0.0] * 3,
            stated_mm=None, shape_error=None, verdict="", why="")
        report.verdict, report.why = judge(report)
        print(f"      {report.verdict}: {report.why}")
        if write:
            restore(item)
        return report

    # Пробват се няколко кадъра, в реда на фронталността, и се спира на
    # **първия, който мине присъдата**. Дотук се гледаше само най-добрият
    # кадър и редът отпадаше, щом той не стигне; галериите дават по 4-12
    # кадъра и няма причина да се спира на един.
    #
    # Не се избира по силует. Пробвах го и креслото се смени с безформена
    # буца, която дава 96 % съвпадение: силуетът мери очертанието, не
    # формата. Фронталността си остава най-добрата догадка кой кадър ще
    # даде истински предмет, затова тя нарежда, а присъдата отсича.
    stated = list(item.size_mm) if item.size_mm else None
    # при Tripo всеки опит струва кредити — гледа се само най-добрият кадър
    опити = 1 if engine == "tripo" else max(1, tries)
    tried = []
    for photo, metrics, array, likeness in usable[:опити]:
        if engine == "tripo":
            report, mesh = attempt_tripo(item, product, photo, metrics, array,
                                         likeness, stated, len(photos), skipped)
        else:
            report, mesh = attempt(item, product, photo, metrics, array, likeness,
                                   model, device, resolution, stated,
                                   len(photos), skipped)
        print(f"      кадър с фронталност {metrics.frontality:.2f} → силует "
              f"{report.silhouette:.0%}, {report.verdict}: {report.why[:40]}")
        tried.append((report, mesh))
        if report.verdict == "годен":
            break

    report, mesh = next(((r, m) for r, m in tried if r.verdict == "годен"),
                        max(tried, key=lambda row: row[0].silhouette))
    print(f"      → {report.verdict}: {report.why}  ({len(mesh.faces)} стени)")

    MODELS.mkdir(parents=True, exist_ok=True)
    target = MODELS / f"{item.id}.glb"
    mesh.export(target)
    (MODELS / f"{item.id}.json").write_text(
        json.dumps(asdict(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if views:
        from tools.render_views import contact_sheet

        views.mkdir(parents=True, exist_ok=True)
        contact_sheet(mesh, size=260).save(views / f"{item.id}.png")
        (views / f"{item.id}-снимка.jpg").write_bytes(photo.data)
    return report


def accept(item) -> None:
    """Записва модела от снимки, помнейки какво е стояло на реда.

    Габаритът се премерва наново по същата причина, по която и при
    `restore`: `natural_mm` описва файла. Остане ли старият, мащабът се
    смята спрямо друг модел и предметът излиза с грешен размер.
    """
    changes = {"model": f"photo:{item.id}"}
    if item.source != "photo":
        changes["library_model"] = item.model

    from tools.measure_models import measure as measure_model

    try:
        changes["natural_mm"] = list(measure_model(f"photo:{item.id}", item.category))
    except Exception as грешка:
        print(f"      {item.id}: не се премери ({type(грешка).__name__}) — "
              f"пусни `python -m tools.measure_models --write`")
    patch_item(item.id, changes)


def restore(item) -> None:
    """Връща библиотечния модел, ако редът сочи към отказано възстановяване.

    Иначе един ред би останал да сочи файл, който вече не е минал
    проверката — точно както стана с „вазата", която се оказа картина.

    Габаритът се премерва наново, и то задължително. `natural_mm` описва
    **файла**, а не продукта: при приемането там влязоха размерите на
    модела от снимка. Останат ли те след връщането, мащабът се смята
    спрямо чужд файл — тв шкафът излезе 5.3 пъти по-голям и закри целия
    апартамент.
    """
    if item.source != "photo":
        return
    if not item.library_model:
        print(f"      {item.id}: няма запомнен библиотечен модел — редът остава")
        return
    patch_item(item.id, {"model": item.library_model})

    from tools.measure_models import measure as measure_model

    try:
        размери = measure_model(item.library_model, item.category)
        patch_item(item.id, {"natural_mm": list(размери)})
        print(f"      върнат е {item.library_model} "
              f"({размери[0]:.0f}×{размери[1]:.0f}×{размери[2]:.0f} мм)")
    except Exception as грешка:
        print(f"      върнат е {item.library_model}, но не се премери "
              f"({type(грешка).__name__}) — пусни `python -m tools.measure_models --write`")


def main(argv: list[str] | None = None) -> int:
    import torch
    import trimesh  # noqa: F401  — проверка, че средата е цяла

    parser = argparse.ArgumentParser(description="3D модел от снимките на продукт")
    parser.add_argument("--only", nargs="*", default=None, help="кои редове (id)")
    parser.add_argument("--resolution", type=int, default=256)
    parser.add_argument("--tries", type=int, default=1,
                        help="колко кадъра да се пробват; задържа се най-добрият")
    parser.add_argument("--engine", choices=("triposr", "tripo"), default="triposr",
                        help="triposr върви локално и е безплатен; "
                             "tripo дава текстура, но струва 30 кредита на предмет")
    parser.add_argument("--views", type=Path, default=None,
                        help="папка за изгледите на готовия модел")
    parser.add_argument("--write", action="store_true",
                        help="записва в каталога само годните модели")
    args = parser.parse_args(argv)

    catalogue = load()
    items = [item for item in catalogue.items
             if item.product is not None and (not args.only or item.id in args.only)]
    if not items:
        print("Няма подходящи редове.")
        return 1

    if args.engine == "tripo":
        # ключът живее в .env, до този за Gemini
        from providers.base import load_dotenv

        load_dotenv()
        device, model = "—", None
        цена = 30 * len(items)
        print(f"Двигател: Tripo {tripo_version()} · {len(items)} предмета "
              f"× 30 кредита = {цена}\n")
    else:
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model = load_triposr(device)
        print(f"Двигател: TripoSR на {device}, разделителност {args.resolution}\n")

    good = 0
    for item in items:
        report = one_item(item, model, device, args.resolution, args.views,
                          args.write, args.tries, args.engine)
        if report is None:
            continue
        if report.verdict == "годен":
            good += 1
            if args.write:
                accept(item)
        elif args.write:
            restore(item)

    print(f"\nГодни: {good} от {len(items)}. Моделите и мерките са в {MODELS}.")
    if not args.write:
        print("В каталога не е записано нищо — добави --write.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
