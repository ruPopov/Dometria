"""Прави 3D модел от снимката на истинския продукт.

Български магазин не публикува 3D модели — има само снимки. Затова
моделът се извлича от снимката с **TripoSR** (Tripo AI и Stability AI,
лиценз MIT). Работи на видеокартата тук, без плащане към външна услуга и
без резултатът да зависи от чужд сървър.

    python -m tools.photo_to_3d --only sofa --dry-run
    python -m tools.photo_to_3d --max-items 5

Какво да се очаква: снимка отпред на плътен предмет (диван, шкаф, легло)
излиза добре. Тънки и прозрачни неща — полилеи, растения, столове с тънки
крака — излизат зле. Затова моделът се приема само ако мине проверките за
годност, а иначе редът си остава с модела от библиотеката.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
CATALOGUE = ROOT / "data" / "catalogue.json"
GENERATED = ROOT / "assets" / "generated"
VENDOR = ROOT / "vendor" / "triposr"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0 Safari/537.36")

WHITE_CUTOFF = 238      # над това по трите канала се смята за фон
MIN_FOREGROUND = 0.04   # ако предметът заема по-малко, снимката не става
MIN_FACES = 500         # под това мешът е каша, не мебел
TARGET_FACES = 24_000   # горе-долу колкото има един модел от библиотека


def safe_url(url: str) -> str:
    """Кодира интервалите в адреса — Videnov държи снимки с имена като
    „Sima CAMERA 1.jpg", а urllib отказва такъв адрес."""
    parts = urllib.parse.urlsplit(url.strip())
    return urllib.parse.urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            urllib.parse.quote(parts.path, safe="/%"),
            urllib.parse.quote(parts.query, safe="=&%?"),
            parts.fragment,
        )
    )


def download(url: str, timeout: int = 25) -> bytes:
    request = urllib.request.Request(safe_url(url), headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def cut_out(data: bytes):
    """Отделя предмета от белия фон на продуктовата снимка.

    Магазините снимат на бяло — това стига, за да се отдели предметът с
    праг, без да се тегли цял модел за премахване на фон. Ако снимката е
    в обстановка, предметът няма да се отдели чисто и проверката по-долу
    ще отхвърли резултата.
    """
    import numpy as np
    from PIL import Image

    image = Image.open(io.BytesIO(data)).convert("RGB")
    pixels = np.asarray(image)
    foreground = (pixels < WHITE_CUTOFF).any(axis=2)

    share = float(foreground.mean())
    if share < MIN_FOREGROUND:
        raise ValueError(f"предметът заема само {share * 100:.1f} % от снимката")
    if share > 0.97:
        raise ValueError("няма отделим фон — снимката е в обстановка")

    rgba = np.dstack([pixels, (foreground * 255).astype("uint8")])
    return Image.fromarray(rgba, "RGBA"), share


def load_model(device: str):
    sys.path.insert(0, str(VENDOR))
    from tsr.system import TSR

    model = TSR.from_pretrained(
        "stabilityai/TripoSR", config_name="config.yaml", weight_name="model.ckpt"
    )
    model.renderer.set_chunk_size(8192)
    model.to(device)
    return model


def make_mesh(model, image, device: str, resolution: int):
    sys.path.insert(0, str(VENDOR))
    from tsr.utils import resize_foreground

    import torch

    prepared = resize_foreground(image, 0.85)
    background = __import__("numpy").array(prepared).astype("float32") / 255.0
    flat = background[:, :, :3] * background[:, :, 3:4] + 0.5 * (1 - background[:, :, 3:4])
    from PIL import Image as _Image

    ready = _Image.fromarray((flat * 255.0).astype("uint8"))

    with torch.no_grad():
        codes = model([ready], device=device)
        meshes = model.extract_mesh(codes, True, resolution=resolution)
    return meshes[0]


BACK_SIGNAL = 0.12     # под това предметът е симетричен и въртенето би било напосоки


def align_front(mesh):
    """Завърта модела така, че лицето му да гледа към -Z.

    Магазините снимат мебелите под ъгъл — креслото на JYSK е на три
    четвърти. TripoSR възстановява предмета така, както го е видял, тоест
    лицето му не съвпада с никоя ос: измерено, креслото беше на 47°, а
    столът на 31°. Затова 0° и 180° са еднакво грешни и поправка „за
    целия източник" няма как да работи.

    Гърбът се познава по масата в горната половина: облегалката е плътна
    и висока, седалката отпред е ниска и отворена. Мери се по центровете
    на стените, претеглени по площ — иначе опростяването на мрежата
    размества върховете и мярката се променя. Предметите без изразен гръб
    — маси, табуретки — се оставят както са, защото при тях е шум.
    """
    import math

    import numpy as np
    import trimesh

    low, high = mesh.bounds
    centres = mesh.triangles_center
    areas = mesh.area_faces
    top = centres[:, 1] > low[1] + 0.55 * (high[1] - low[1])
    if top.sum() < 20 or areas[top].sum() <= 0:
        return mesh, None

    weight = areas[top] / areas[top].sum()
    centre = (low + high) / 2
    size = np.maximum(high - low, 1e-9)
    dx = ((centres[top, 0] * weight).sum() - centre[0]) / size[0]
    dz = ((centres[top, 2] * weight).sum() - centre[2]) / size[2]
    if math.hypot(dx, dz) < BACK_SIGNAL:
        return mesh, None

    back = math.degrees(math.atan2(dz, dx))
    turn = (back - 90 + 180) % 360 - 180        # гърбът да легне на +Z
    mesh.apply_transform(
        trimesh.transformations.rotation_matrix(math.radians(turn), [0, 1, 0])
    )
    return mesh, turn


def cleanup(mesh, smoothing: int = 12):
    """Маха плаващите парчета и заглажда буците.

    Реконструкцията от една снимка ражда дребни откъснати късчета и
    висока грапавина. Нито едното променя силуета — измерено е — но
    видимо загрозяват мебелта отблизо.
    """
    import trimesh

    parts = mesh.split(only_watertight=False)
    if len(parts) > 1:
        mesh = max(parts, key=lambda part: len(part.faces))
    if smoothing:
        trimesh.smoothing.filter_taubin(mesh, iterations=smoothing)
    return mesh


def face_outward(mesh):
    """Обръща стените навън, ако мешът е излязъл наопаки.

    Отрицателен обем значи обратна навивка: браузърът показва вътрешността
    и мебелта изглежда като безформена топка. Мрежата е за всеки случай —
    същинската поправка е в извличането на повърхността.
    """
    if mesh.volume < 0:
        mesh.invert()
    return mesh


def stand_up(mesh):
    """Изправя меша: TripoSR работи със Z нагоре, glTF иска Y.

    Без това мебелите лежат настрани — леглото в кухнята всъщност беше
    холна маса, легнала на една страна.
    """
    import numpy as np
    import trimesh

    mesh.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2, [1, 0, 0]))
    return mesh


def simplify(mesh, target: int = TARGET_FACES):
    """Смъква броя на стените до разумен за браузър.

    TripoSR връща по сто и повече хиляди стени — един такъв предмет тежи
    колкото целия останал апартамент. За мебел, гледана от метри разстояние,
    двайсетина хиляди стигат.
    """
    if len(mesh.faces) <= target:
        return mesh, len(mesh.faces)
    before = len(mesh.faces)
    try:
        smaller = mesh.simplify_quadric_decimation(face_count=target)
    except Exception:
        return mesh, before        # без опростяване е по-добре от нищо

    # Опростяването изхвърля цветовете на върховете и мебелта излиза бяла.
    # Затова всеки нов връх взима цвета на най-близкия стар.
    try:
        from scipy.spatial import cKDTree

        colours = mesh.visual.vertex_colors
        if colours is not None and len(colours) == len(mesh.vertices):
            _, nearest = cKDTree(mesh.vertices).query(smaller.vertices)
            smaller.visual.vertex_colors = colours[nearest]
    except Exception:
        pass                       # по-добре опростен и бял, отколкото огромен

    return smaller, before


def usable(mesh) -> tuple[bool, str]:
    """Годен ли е мешът да замени модела от библиотеката."""
    faces = len(mesh.faces)
    if faces < MIN_FACES:
        return False, f"само {faces} стени — мешът е каша"
    extents = mesh.extents
    if min(extents) <= 0:
        return False, "плосък по някоя ос"
    if max(extents) / max(min(extents), 1e-6) > 60:
        return False, "изроден: едната страна е десетки пъти по-дълга"
    return True, f"{faces} стени"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="3D модел от снимката на продукта")
    parser.add_argument("--only", nargs="*", default=None, help="само тези категории")
    parser.add_argument("--max-items", type=int, default=6)
    parser.add_argument("--resolution", type=int, default=256, help="решетка за повърхността")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true", help="прави наново вече направените")
    args = parser.parse_args(argv)

    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    data = json.loads(CATALOGUE.read_text(encoding="utf-8"))

    todo = []
    for item in data["items"]:
        if args.only and item["category"] not in args.only:
            continue
        if item["model"].startswith("generated:") and not args.force:
            continue
        picture = (item.get("product") or {}).get("image") or next(
            (o.get("image") for o in item.get("options", []) if o.get("image")), None)
        if picture:
            todo.append((item, picture))
    todo = todo[:args.max_items]

    if not todo:
        print("Няма предмет със снимка, за който да се прави модел.")
        return 0

    print(f"Устройство: {device}. Ще се опитам за {len(todo)} предмета.\n", flush=True)
    GENERATED.mkdir(parents=True, exist_ok=True)
    model = None
    made = 0

    for index, (item, picture) in enumerate(todo, 1):
        print(f"  [{index}/{len(todo)}] {item['name'][:50]}", flush=True)
        try:
            image, share = cut_out(download(picture))
        except Exception as error:
            print(f"      снимката не става: {str(error)[:70]}\n", flush=True)
            continue
        print(f"      предметът заема {share * 100:.0f} % от снимката", flush=True)

        if model is None:
            print("      зареждам TripoSR…", flush=True)
            model = load_model(device)

        try:
            mesh = make_mesh(model, image, device, args.resolution)
        except Exception as error:
            print(f"      не се получи: {str(error)[:70]}\n", flush=True)
            continue

        mesh, turned = align_front(cleanup(face_outward(stand_up(mesh))))
        if turned is not None:
            print(f"      завъртян с {turned:.0f}°, за да гледа напред", flush=True)
        mesh, before = simplify(mesh)
        if before != len(mesh.faces):
            print(f"      опростен: {before} → {len(mesh.faces)} стени", flush=True)
        good, why = usable(mesh)
        print(f"      {'годен' if good else 'негоден'}: {why}", flush=True)
        if not good:
            print(flush=True)
            continue

        target = GENERATED / f"{item['id']}.glb"
        if not args.dry_run:
            from core.catalogue import patch_item

            mesh.export(target)
            item["model"] = f"generated:{item['id']}"
            item["fit"] = "stretch"
            # само този ред: търсенето на продукти може да пише в същия файл
            patch_item(item["id"], {"model": item["model"], "fit": item["fit"]})
        print(f"      → {target.name}\n", flush=True)
        made += 1

    print(f"Готови {made} модела." + ("" if args.dry_run else f" Пусни tools.measure_models --write."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
