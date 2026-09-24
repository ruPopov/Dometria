"""Цветът на истинския продукт, сложен върху библиотечния модел."""
import numpy as np
import pytest

from tools.tint_from_photo import (as_hex, linear_to_srgb, photo_colour,
                                   srgb_to_linear, tint_for)  # noqa: F401


class Модел:
    """Ред от каталога, на който цветът на модела е известен."""

    def __init__(self, colour=None):
        self._colour = colour
        self.id, self.source = "test", "polyhaven"


@pytest.fixture(autouse=True)
def без_файлове(monkeypatch):
    """Цветът на модела се подава, вместо да се чете от файл."""
    monkeypatch.setattr("tools.tint_from_photo.model_colour",
                        lambda item: item._colour)


def test_превръщането_се_връща_обратно():
    стойности = np.array([0.0, 0.05, 0.2, 0.5, 1.0])
    assert np.allclose(linear_to_srgb(srgb_to_linear(стойности)), стойности, atol=1e-6)


@pytest.mark.parametrize("linear,hexed", [
    (np.zeros(3), "#000000"),
    (np.ones(3), "#ffffff"),
])
def test_крайните_цветове_се_изписват_точно(linear, hexed):
    assert as_hex(linear) == hexed


def test_схематичният_модел_получава_самия_цвят():
    """Няма текстура, с която да се умножава — цветът се слага направо."""
    сиво = srgb_to_linear(np.array([0.44, 0.43, 0.42]))
    tint, clipped, _ = tint_for(Модел(None), сиво)
    assert tint == as_hex(сиво) and not clipped


def test_текстурираният_получава_частното():
    """three.js умножава цвета по текстурата: за да излезе половината от
    цвета на модела, се записва половина."""
    модел = np.array([0.4, 0.4, 0.4])
    цел = модел / 2
    tint, clipped, _ = tint_for(Модел(модел), цел)
    assert not clipped
    # умножението връща целта
    assert np.allclose(srgb_to_linear(np.array([int(tint[i:i+2], 16) / 255
                                                for i in (1, 3, 5)])) * модел,
                       цел, atol=0.01)


def test_по_светлият_продукт_не_получава_цвят():
    """Умножението само потъмнява. Светъл продукт върху тъмен модел би дал
    бяло, което не променя нищо — по-добре нищо, отколкото празна стойност."""
    tint, clipped, why = tint_for(Модел(np.array([0.1, 0.1, 0.1])),
                                  np.array([0.8, 0.8, 0.8]))
    assert tint is None and clipped and "не изсветлява" in why


def test_лекото_рязане_минава():
    """Едно закръгляне нагоре не е смяна на тон."""
    tint, _, _ = tint_for(Модел(np.array([0.4, 0.4, 0.4])),
                          np.array([0.41, 0.30, 0.22]))
    assert tint is not None


def от_hex(value: str) -> np.ndarray:
    return srgb_to_linear(np.array([int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]))


def test_неравното_рязане_сменя_тона_и_отпада():
    """Истински случай: телевизорът излизаше розов (#ffcdff), защото
    червеното се опря в тавана, а зеленото не."""
    tint, _, why = tint_for(Модел(от_hex("#423e3b")), от_hex("#56305b"))
    assert tint is None and "тона" in why


def test_блясъкът_не_минава_за_цвят():
    """Бяло петно върху сив диван не бива да го изсветлява — затова
    медиана, а не средно."""
    image = np.full((200, 200, 3), 110, np.uint8)
    image[:40, :] = 255                      # отблясък
    image[0, :] = image[-1, :] = 255         # фон по ръба, за отрязването
    colour, seen = photo_colour(image)
    assert seen > 0
    assert as_hex(colour) == "#6e6e6e"


def test_празната_снимка_не_дава_цвят():
    assert photo_colour(np.zeros((10, 10, 3), np.uint8))[1] < 2000
