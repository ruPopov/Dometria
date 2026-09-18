"""Изборът на кадър решава каква ще е ориентацията на модела."""
import numpy as np
import pytest

from core.photo_shape import cut_out, largest_blob, measure, symmetry


def frame(width=200, height=200, background=250):
    return np.full((height, width, 3), background, np.uint8)


def test_фонът_се_познава_по_ъглите_дори_да_не_е_бял():
    """Виденов слага светлосиво, JYSK почти бяло — и двете са фон."""
    for background in (255, 250, 232, 208):
        image = frame(background=background)
        image[60:150, 80:120] = 40
        mask = cut_out(image)
        assert mask[100, 100], f"предметът се губи при фон {background}"
        assert not mask[5, 5], f"ъгълът се брои за предмет при фон {background}"


def test_симетричният_силует_дава_единица():
    image = frame()
    image[60:150, 80:120] = 40
    assert measure(image).symmetry == pytest.approx(1.0, abs=0.02)


def test_издатина_от_едната_страна_смъква_симетрията():
    image = frame()
    image[60:150, 80:120] = 40
    image[60:90, 120:160] = 40
    assert measure(image).symmetry < 0.8


def test_оста_минава_през_предмета_а_не_през_средата_на_кадъра():
    """Изместеният в кадъра предмет пак е симетричен."""
    centred, shifted = frame(), frame()
    centred[60:150, 90:110] = 40
    shifted[60:150, 20:40] = 40
    assert measure(shifted).symmetry == pytest.approx(measure(centred).symmetry, abs=0.05)


def test_близкият_план_се_отхвърля():
    """Снимка на плата може да е идеално симетрична и пак негодна.

    Мерено върху галерията на JYSK: целите кадри опират в ръба с 0.02-0.05,
    а близките планове — с 0.74 и 0.83.
    """
    from core.photo_shape import ShapeMetrics

    close_up = ShapeMetrics(coverage=0.79, symmetry=0.99, aspect=1.0,
                            edge_touch=0.74, width_px=450, height_px=450)
    assert close_up.cropped
    assert close_up.frontality == 0.0

    whole = ShapeMetrics(coverage=0.79, symmetry=0.99, aspect=1.0,
                         edge_touch=0.05, width_px=450, height_px=450)
    assert not whole.cropped
    assert whole.frontality > 0.9


def test_предмет_без_никакъв_фон_не_се_разпознава():
    """Фонът се познава по ъглите: запълни ли предметът кадъра, няма фон.

    Изходът пак е отказ, но по покритието, не по ръба — такъв кадър не
    бива да влиза във възстановяването.
    """
    image = frame()
    image[:, :] = 40
    metrics = measure(image)
    assert metrics.coverage == 0.0
    assert metrics.frontality == 0.0


def test_логото_в_ъгъла_не_се_брои_за_предмет():
    image = frame()
    image[60:150, 80:120] = 40            # предметът
    image[5:20, 5:30] = 90                # воден знак
    mask = cut_out(image)
    assert not mask[10, 10], "водният знак остана"
    assert mask[100, 100]


def test_празният_кадър_не_чупи_мерките():
    metrics = measure(frame())
    assert metrics.coverage == 0.0
    assert metrics.frontality == 0.0
    assert metrics.width_px == 0


def test_дребният_предмет_не_минава_за_фронтален():
    image = frame(400, 400)
    image[198:202, 198:202] = 40          # четири пиксела
    assert measure(image).frontality == 0.0


def test_най_голямото_петно_остава():
    mask = np.zeros((50, 50), bool)
    mask[10:40, 10:40] = True
    mask[0:3, 0:3] = True
    kept = largest_blob(mask)
    assert kept[20, 20]
    assert not kept[1, 1]


def test_симетрията_на_празна_маска_е_нула():
    assert symmetry(np.zeros((10, 10), bool)) == 0.0


def test_сивата_снимка_се_чете_като_цветна():
    grey = np.full((120, 120), 250, np.uint8)
    grey[40:100, 50:70] = 30
    assert measure(grey).coverage > 0.0


# --- същият продукт ли е на кадъра ---------------------------------------

def coloured(rgb, box=(60, 150, 80, 120), size=200):
    image = np.full((size, size, 3), 250, np.uint8)
    top, bottom, left, right = box
    image[top:bottom, left:right] = rgb
    return image


def test_един_и_същ_продукт_си_прилича_по_цвят():
    from core.photo_shape import SAME_PRODUCT, same_product

    # същият сив предмет, снет от друг ъгъл: друг силует, същите цветове
    one = coloured((120, 118, 110))
    other = coloured((120, 118, 110), box=(70, 150, 60, 140))
    assert same_product(one, other) > SAME_PRODUCT


def test_чуждият_продукт_се_разпознава():
    """На страницата има и „подобни артикули"; на списък — съвсем други вещи."""
    from core.photo_shape import SAME_PRODUCT, same_product

    vase = coloured((120, 118, 110))
    poster = coloured((70, 110, 190))
    assert same_product(vase, poster) < SAME_PRODUCT


def test_празният_кадър_не_прилича_на_нищо():
    from core.photo_shape import colour_signature, same_product

    empty = np.full((60, 60, 3), 250, np.uint8)
    assert colour_signature(empty) is None
    assert same_product(empty, coloured((120, 118, 110))) == 0.0


def test_отпечатъкът_не_зависи_от_големината_на_предмета():
    """Един и същ цвят, различна площ — отпечатъкът е дял, не брой."""
    from core.photo_shape import same_product

    small = coloured((90, 140, 90), box=(90, 110, 95, 105))
    large = coloured((90, 140, 90), box=(40, 170, 50, 150))
    assert same_product(small, large) > 0.9
