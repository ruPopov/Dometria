"""Плоските модели се строят по обявените размери, не се възстановяват."""
import numpy as np
import pytest
import trimesh

from core.panel import THICKNESS_MM, build, panel_for, texture_with_edge


def photo(width=60, height=90, colour=(40, 90, 160)):
    image = np.zeros((height, width, 3), np.uint8)
    image[:, :] = colour
    return image, np.ones((height, width), bool)


def test_размерите_са_точни_до_милиметър():
    """Щом магазинът пише 200×140 см, моделът е точно толкова."""
    image, mask = photo()
    mesh = build(panel_for("wall_art", 600, 900), image, mask)
    width, height, depth = mesh.bounds[1] - mesh.bounds[0]
    assert width == pytest.approx(0.6, abs=1e-6)
    assert height == pytest.approx(0.9, abs=1e-6)
    assert depth == pytest.approx(THICKNESS_MM["wall_art"] / 1000, abs=1e-6)


def test_килимът_ляга_на_пода():
    image, mask = photo()
    mesh = build(panel_for("rug", 2000, 1400), image, mask)
    width, height, depth = mesh.bounds[1] - mesh.bounds[0]
    assert height == pytest.approx(THICKNESS_MM["rug"] / 1000, abs=1e-6)
    assert (width, depth) == pytest.approx((2.0, 1.4), abs=1e-6)


def test_предметът_стъпва_на_пода():
    image, mask = photo()
    mesh = build(panel_for("tv", 1240, 720), image, mask)
    assert mesh.bounds[0][1] == pytest.approx(0.0, abs=1e-9)


def test_габаритът_пасва_точно():
    """Върховете са по осите — затова такъв модел не застава накриво."""
    image, mask = photo()
    mesh = build(panel_for("mirror", 600, 800), image, mask)
    assert len(mesh.vertices) == 8
    assert mesh.volume == pytest.approx(0.6 * 0.8 * THICKNESS_MM["mirror"] / 1000, rel=1e-6)


def test_снимката_влиза_като_текстура():
    image, mask = photo()
    mesh = build(panel_for("wall_art", 600, 900), image, mask)
    assert mesh.visual.kind == "texture"
    assert mesh.visual.uv is not None and len(mesh.visual.uv) == 8


def test_кантът_взима_средния_цвят_на_предмета():
    """Кантът не се вижда на снимката — вместо да се опъва лицето."""
    image, mask = photo(colour=(200, 40, 40))
    texture, share = texture_with_edge(image, mask)
    assert 0.9 < share < 1.0
    bottom = np.asarray(texture)[-1]
    assert bottom[:, 0].mean() > 150 and bottom[:, 1].mean() < 90


def test_дебелината_зависи_от_вида():
    assert THICKNESS_MM["rug"] < THICKNESS_MM["wall_art"] < THICKNESS_MM["tv"]
    assert panel_for("непознат вид", 100, 100).thickness_mm > 0


# --- изборът на кадър при кутиите --------------------------------------

def test_кутията_получава_обявената_дълбочина():
    """Шкаф 138×32×41 трябва да е дълбок 32 см, а не три сантиметра."""
    from core.panel import panel_for

    кутия = panel_for("tv_stand", 1380.0, 410.0, 320.0)
    assert кутия.thickness_mm == 320.0


def test_плоските_си_остават_с_дебелина_по_вид():
    from core.panel import THICKNESS_MM, panel_for

    assert panel_for("wall_art", 600.0, 450.0).thickness_mm == THICKNESS_MM["wall_art"]


def test_кутия_без_дълбочина_не_се_строи():
    """По-добре библиотечен модел, отколкото шкаф с измислена дълбочина."""
    import pytest

    from core.panel import panel_for

    with pytest.raises(ValueError, match="дълбочина"):
        panel_for("wardrobe", 800.0, 1900.0)


def test_кадърът_се_избира_по_обявеното_съотношение():
    """Хладилникът беше избран с отворени врати: те са симетрични и кадърът
    е пълен. Но 550 широк и 1613 висок може да е само затвореният."""
    import numpy as np

    from tools.make_panel import pick_by_aspect

    class Кадър:
        """Тъмен предмет на светъл фон, както го снимат магазините."""

        def __init__(self, предмет_ш, предмет_в):
            import io

            from PIL import Image

            платно = np.full((1000, 1000, 3), 245, np.uint8)
            x0 = (1000 - предмет_ш) // 2
            y0 = (1000 - предмет_в) // 2
            платно[y0:y0 + предмет_в, x0:x0 + предмет_ш] = 70
            buf = io.BytesIO()
            Image.fromarray(платно).save(buf, format="PNG")
            self.data = buf.getvalue()
            self.url = f"https://x/{предмет_ш}x{предмет_в}.png"
            self.width = self.height = 1000

    тесен, широк = Кадър(300, 900), Кадър(880, 900)
    избран = pick_by_aspect([тесен, широк], target=550 / 1613)
    assert избран is not None and избран[0] is тесен
