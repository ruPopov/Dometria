"""Четецът на размери: всеки формат от задачата, мм вътре, източник и
увереност — и никакво измисляне на липсващото."""
import pytest

from core.ingest.dimensions import extract_dimensions


def _html(body: str, ld: str = "") -> str:
    script = f'<script type="application/ld+json">{ld}</script>' if ld else ""
    return f"<html><head>{script}</head><body>{body}</body></html>"


@pytest.mark.parametrize("text", [
    "<p>Размери: 220 × 95 × 82 cm</p>",
    "<p>Dimensions 220x95x82 cm</p>",
    "<p>W 220 × D 95 × H 82 cm</p>",
    "<ul><li>W: 220 cm</li><li>D: 95 cm</li><li>H: 82 cm</li></ul>",
    "<p>220 cm width, 95 cm depth, 82 cm height</p>",
    "<table><tr><td>Ширина</td><td>220 см</td></tr><tr><td>Дълбочина</td><td>95 см</td></tr>"
    "<tr><td>Височина</td><td>82 см</td></tr></table>",
    "<p>Ш220 x Д95 x В82 см</p>",
    "<p>Width: 2200 mm, Depth: 950 mm, Height: 820 mm</p>",
])
def test_всички_формати_дават_едно_и_също(text):
    r = extract_dimensions(_html(text), category="sofa")
    assert r.size == (2200.0, 950.0, 820.0), (text, r)
    assert r.unit == "mm"


def test_json_ld_е_най_надежден():
    ld = ('{"@type":"Product","name":"Диван","width":{"@type":"QuantitativeValue","value":220,'
          '"unitCode":"CMT"},"depth":{"value":95,"unitCode":"CMT"},"height":{"value":82,"unitCode":"CMT"}}')
    r = extract_dimensions(_html("<p>Ширина 220 см</p>", ld), category="sofa")
    assert r.size == (2200.0, 950.0, 820.0)
    assert r.source == "json_ld" and r.confidence >= 0.97 and r.verified


def test_опаковката_не_е_продуктът():
    body = ("<p>Размер на опаковката: 230 x 100 x 90 cm</p>"
            "<p>W 220 × D 95 × H 82 cm</p>")
    assert extract_dimensions(_html(body), category="sofa").size == (2200.0, 950.0, 820.0)


def test_липсваща_ос_не_се_измисля():
    r = extract_dimensions(_html("<p>Ширина: 220 см</p><p>Височина: 82 см</p>"), category="sofa")
    assert r.depth is None and r.missing == ["depth"]
    assert not r.verified and r.confidence <= 0.6
    assert r.size is None


def test_противоречие_иска_човек():
    body = ("<table><tr><td>Ширина</td><td>220 см</td></tr><tr><td>Дълбочина</td><td>95 см</td></tr>"
            "<tr><td>Височина</td><td>82 см</td></tr></table><p>W 180 × D 90 × H 80 cm</p>")
    r = extract_dimensions(_html(body), category="sofa")
    assert not r.verified and r.confidence <= 0.5 and r.notes


def test_без_букви_е_догадка():
    r = extract_dimensions(_html("<p>220 × 95 × 82 cm</p>"), category="sofa")
    assert r.size == (2200.0, 950.0, 820.0) and not r.verified


def test_двата_източника_се_потвърждават():
    body = ("<table><tr><td>Ширина</td><td>220 см</td></tr><tr><td>Дълбочина</td><td>95 см</td></tr>"
            "<tr><td>Височина</td><td>82 см</td></tr></table><p>220 × 95 × 82 cm</p>")
    r = extract_dimensions(_html(body), category="sofa")
    assert r.verified and r.confidence > 0.95


def test_ваната_е_дълга_по_стената():
    body = "<p>Дължина: 170 см</p><p>Ширина: 80 см</p><p>Височина: 58 см</p>"
    assert extract_dimensions(_html(body), category="bathtub").size == (1700.0, 800.0, 580.0)


def test_леглото_дължина_е_дълбочина():
    body = "<p>Ширина: 160 см</p><p>Дължина: 200 см</p><p>Височина: 90 см</p>"
    assert extract_dimensions(_html(body), category="bed").size == (1600.0, 2000.0, 900.0)


def test_диаметър_е_ширина_и_дълбочина():
    body = "<p>Диаметър: 35 см</p><p>Височина: 18 см</p>"
    assert extract_dimensions(_html(body), category="ceiling_lamp").size == (350.0, 350.0, 180.0)


def test_комплект_една_част_върху_друга():
    """Таблицата дава само надстройката; описанието — и двете части."""
    body = ("<table><tr><td>Ширина</td><td>132 см</td></tr><tr><td>Дълбочина</td><td>36 см</td></tr>"
            "<tr><td>Височина</td><td>111 см</td></tr></table>"
            "<p>Бюфет Ш132 x В88 x Дълб.43 см Надстройка Ш132 x В111 x Дълб.36 см</p>")
    r = extract_dimensions(_html(body), category="cabinet")
    assert r.size == (1320.0, 430.0, 1990.0)
    assert r.source.startswith("composite_parts") and not r.verified      # сбор — потвърждава човекът
    assert [p["label"] for p in r.parts] == ["Бюфет", "Надстройка"]
    assert not any("казва друго" in n for n in r.notes)
