"""Проверката, която решава дали модел от снимки влиза в каталога."""
import io

import numpy as np
import pytest
import trimesh

from tools.make_model import (FLAT_LIMIT, MAX_SHAPE_ERROR, MAX_TILT_DEG,
                              MIN_FRONTALITY, MIN_SILHOUETTE, Report,
                              depth_ratio, fit_mask, judge, overlap, pick_photo,
                              shape_error, silhouette_of)
from tools.product_photos import Photo, safe_url


def report(**changes) -> Report:
    """Мерките на креслото от JYSK, минало проверката — и нарочни отклонения."""
    values = dict(
        item_id="armchair-modern", product_url="https://jysk.bg/x", photos_found=11,
        photo_used="https://cdn3.jysk.com/getimage/wd3.medium/284053",
        frontality=0.97, likeness=0.95, photos_skipped=0,
        tilt_before=1.96, tilt_fixed=1.96, tilt_after=0.41,
        squared_deg=0.0, width_swapped=False,
        silhouette=0.96, category="armchair", depth_ratio=0.88, top_pieces=1,
        turned_around=False, faces=24_000,
        extents_mm=[737.5, 841.8, 1000.0], stated_mm=None, shape_error=None,
        verdict="", why="",
    )
    values.update(changes)
    return Report(**values)


# --- присъдата ------------------------------------------------------------

def test_добрият_модел_минава():
    verdict, why = judge(report())
    assert verdict == "годен"
    assert "силует" in why


def test_негодният_кадър_се_отказва():
    """Прагът вече не иска фронтален кадър — `square_up` изправя предмета
    след възстановяването. Остава само долна граница за кадри, от които
    предмет не излиза: снимка на плата, на дръжката, на етикета."""
    verdict, why = judge(report(frontality=MIN_FRONTALITY - 0.01))
    assert verdict == "отказан"
    assert "кадър" in why


def test_кадърът_под_ъгъл_вече_минава():
    """Магазините снимат мебелите на три четвърти; симетрията там е към
    0.45. Дотук точно това отсичаше шестнайсет реда."""
    assert judge(report(frontality=0.45, squared_deg=31.0))[0] == "годен"


def test_наклоненият_се_отказва():
    """Точно това счупи първия опит и не се лекува с въртене."""
    verdict, why = judge(report(tilt_after=MAX_TILT_DEG + 0.5))
    assert verdict == "отказан"
    assert "наклон" in why


def test_несъвпадащият_силует_се_отказва():
    verdict, why = judge(report(silhouette=MIN_SILHOUETTE - 0.05))
    assert verdict == "отказан"
    assert "силует" in why


def test_разминаването_с_обявените_размери_се_отказва():
    """„Равен 80/80/42 см" излизаше като кръгла гъба — размерите го хващат."""
    verdict, why = judge(report(stated_mm=[800, 800, 420],
                                shape_error=MAX_SHAPE_ERROR + 0.2))
    assert verdict == "отказан"
    assert "пропорциите" in why


def test_причината_за_отказ_е_записана_дословно():
    for changes in ({"frontality": 0.2}, {"tilt_after": 9.0}, {"silhouette": 0.3}):
        _, why = judge(report(**changes))
        assert why and len(why) > 10, changes


# --- мерките --------------------------------------------------------------

def test_отклонението_от_обявените_размери():
    mesh = trimesh.creation.box(extents=[0.8, 0.42, 0.8])   # X, Y (височина), Z
    assert shape_error(mesh, [800, 800, 420]) == pytest.approx(0.0, abs=0.01)
    # обявена е плитка маса, а моделът е дълбок два пъти
    assert shape_error(mesh, [800, 400, 420]) > 0.9


def test_без_обявени_размери_няма_мярка():
    mesh = trimesh.creation.box()
    assert shape_error(mesh, None) is None
    assert shape_error(mesh, [800, 800, 0]) is None


def test_съвпадението_на_маски():
    one = np.zeros((10, 10), bool); one[2:8, 2:8] = True
    assert overlap(one, one.copy()) == 1.0
    other = np.zeros((10, 10), bool); other[0:2, 0:2] = True
    assert overlap(one, other) == 0.0
    assert overlap(np.zeros((4, 4), bool), np.zeros((4, 4), bool)) == 0.0


def test_сравнява_се_формата_а_не_кадрирането():
    """Един и същ силует в различен мащаб трябва да съвпадне напълно."""
    small = np.zeros((40, 40), bool); small[10:30, 15:25] = True
    large = np.zeros((400, 400), bool); large[100:300, 150:250] = True
    assert overlap(fit_mask(small), fit_mask(large)) > 0.97


def test_празната_маска_не_чупи_изрязването():
    assert not fit_mask(np.zeros((20, 20), bool)).any()


def test_силуетът_на_модел_се_вади_от_рендера():
    mesh = trimesh.creation.box(extents=[1, 1, 1])
    mask = silhouette_of(mesh, 180.0, size=64)
    assert mask.any(), "кубът трябва да се вижда"
    assert not mask[0, 0], "ъгълът е фон"
    assert 0.2 < mask.mean() < 0.95


# --- изборът на кадър -----------------------------------------------------

def make_photo(url: str, object_box, size=(200, 200)) -> Photo:
    from PIL import Image

    array = np.full((size[1], size[0], 3), 250, np.uint8)
    top, bottom, left, right = object_box
    array[top:bottom, left:right] = 50
    buffer = io.BytesIO()
    Image.fromarray(array).save(buffer, format="PNG")
    return Photo(url, buffer.getvalue(), size[0], size[1])


def test_избира_се_най_фронталният_кадър():
    """Магазинът слага първо кадър на три четвърти — той не бива да печели."""
    lopsided = make_photo("три-четвърти.png", (60, 150, 70, 150))
    # силует с издатина отдясно е по-несиметричен
    from PIL import Image
    array = np.full((200, 200, 3), 250, np.uint8)
    array[60:150, 70:110] = 50
    array[60:90, 110:160] = 50
    buffer = io.BytesIO(); Image.fromarray(array).save(buffer, format="PNG")
    lopsided = Photo("три-четвърти.png", buffer.getvalue(), 200, 200)

    frontal = make_photo("отпред.png", (60, 150, 80, 120))
    photo, metrics, image, likeness, skipped = pick_photo([lopsided, frontal])

    assert photo.url == "отпред.png"
    assert metrics.frontality > 0.8
    assert image.shape[2] == 3
    assert skipped == 0 and likeness > 0.35


def test_адресът_със_интервали_се_кодира():
    assert safe_url("https://videnov.bg/a/Sima CAMERA 1.jpg?v=2") == (
        "https://videnov.bg/a/Sima%20CAMERA%201.jpg?v=2")
    assert safe_url("https://cdn3.jysk.com/getimage/wd3.large/284055") == (
        "https://cdn3.jysk.com/getimage/wd3.large/284055")


# --- кадърът трябва да е на същия продукт --------------------------------

def test_чуждият_кадър_не_се_избира():
    """Реда за ваза беше взел рамкирана картина от страница-списък.

    Опорният кадър е ``og:image`` — магазинът сам го обявява за продукта.
    Кадър, който не му прилича по цвят, е чужда вещ и отпада, дори да е
    по-фронтален.
    """
    from PIL import Image

    def photo(url, rgb, box):
        array = np.full((200, 200, 3), 250, np.uint8)
        top, bottom, left, right = box
        array[top:bottom, left:right] = rgb
        buffer = io.BytesIO()
        Image.fromarray(array).save(buffer, format="PNG")
        return Photo(url, buffer.getvalue(), 200, 200)

    anchor = photo("og-vaza.png", (120, 118, 110), (60, 150, 85, 125))
    same = photo("vaza-otpred.png", (120, 118, 110), (55, 155, 80, 120))
    poster = photo("kartina.png", (70, 110, 190), (40, 160, 70, 130))

    chosen, metrics, array, likeness, skipped = pick_photo([anchor, poster, same])
    assert chosen.url != "kartina.png", "чуждият продукт влезе"
    assert skipped == 1
    assert likeness > 0.35


def test_ако_всичко_е_чуждо_остава_опорният_кадър():
    """По-добре кадърът на магазина, отколкото чужда вещ."""
    from PIL import Image

    def photo(url, rgb):
        array = np.full((200, 200, 3), 250, np.uint8)
        array[60:150, 80:120] = rgb
        buffer = io.BytesIO()
        Image.fromarray(array).save(buffer, format="PNG")
        return Photo(url, buffer.getvalue(), 200, 200)

    anchor = photo("og.png", (120, 118, 110))
    chosen, _, _, likeness, skipped = pick_photo([anchor, photo("друго.png", (40, 200, 90))])
    assert chosen.url == "og.png"
    assert likeness == 1.0
    assert skipped == 1


# --- плоските предмети ----------------------------------------------------

def test_плоският_предмет_излязъл_дебел_се_отказва():
    """Картина 60×90 см излезе дълбока колкото е широка и застана в
    стаята като сандък. От една снимка дебелината не се вижда."""
    verdict, why = judge(report(category="wall_art", depth_ratio=1.09))
    assert verdict == "отказан"
    assert "дебел" in why and "1.09" in why


def test_тънката_картина_минава():
    verdict, _ = judge(report(category="wall_art", depth_ratio=0.05))
    assert verdict == "годен"


def test_за_обемните_предмети_няма_такова_изискване():
    """Креслото е дълбоко колкото е широко и това е нормално."""
    assert "armchair" not in FLAT_LIMIT
    assert judge(report(category="armchair", depth_ratio=0.95))[0] == "годен"


def test_мярката_за_дебелина():
    mesh = trimesh.creation.box(extents=[1.0, 2.0, 0.1])
    assert depth_ratio(mesh) == pytest.approx(0.1, abs=0.001)


def test_разцепената_облегалка_се_отказва():
    """Отпред силуетът е верен, разпадът се вижда само отстрани.

    Реклайнерът vidaXL излезе с две тънки перки вместо една облегалка и
    мина проверката по снимката с 92 %.
    """
    verdict, why = judge(report(top_pieces=2))
    assert verdict == "отказан"
    assert "разцепена" in why


def test_цялата_облегалка_минава():
    assert judge(report(top_pieces=1))[0] == "годен"


def test_връщането_премерва_наново(tmp_path, monkeypatch):
    """`natural_mm` описва файла, не продукта. След приемането там влязоха
    размерите на модела от снимка; останат ли след връщането, мащабът се
    смята спрямо чужд файл — тв шкафът излезе 5.3 пъти по-голям."""
    from tools import make_model

    записано = {}
    monkeypatch.setattr(make_model, "patch_item",
                        lambda ident, changes: записано.update(changes))
    monkeypatch.setattr("tools.measure_models.measure",
                        lambda model, category="": (2440.0, 520.0, 680.0))

    class Ред:
        id, source = "tvstand-modern", "photo"
        library_model, category = "polyhaven:modern_wooden_cabinet", "tv_stand"

    make_model.restore(Ред())
    assert записано["model"] == "polyhaven:modern_wooden_cabinet"
    assert записано["natural_mm"] == [2440.0, 520.0, 680.0]
