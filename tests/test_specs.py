"""Размерите, които магазинът обявява на самата страница."""
import pytest

from core.specs import dims_from_page, from_json_ld, from_table, labelled

# Както ги пише eMAG: таблица с етикет и стойност, примесена с редове,
# които не са размер
EMAG = """
<table class="specs">
  <tr><td>Материал</td><td>Текстил</td></tr>
  <tr><td>Ширина</td><td>200 см</td></tr>
  <tr><td>Дълбочина</td><td>90 см</td></tr>
  <tr><td>Височина</td><td>85 см</td></tr>
  <tr><td>Гаранция</td><td>24 месеца</td></tr>
</table>
"""

# Както го обявява JYSK за Google
JYSK = """
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"Диван FALSLEV",
 "width":{"@type":"QuantitativeValue","value":216,"unitCode":"CMT"},
 "depth":{"@type":"QuantitativeValue","value":84,"unitCode":"CMT"},
 "height":{"@type":"QuantitativeValue","value":78,"unitCode":"CMT"}}
</script>
"""

# Както ги пише Praktiker: списък, с двоеточие
PRAKTIKER = """
<ul class="attributes">
  <li><span>Ширина:</span><span>160 cm</span></li>
  <li><span>Дължина:</span><span>200 cm</span></li>
  <li><span>Височина:</span><span>100 cm</span></li>
</ul>
"""


def test_таблицата_със_спецификации_се_чете():
    assert from_table(EMAG) == {"width": 2000.0, "depth": 900.0, "height": 850.0}


def test_обявеното_за_машините_се_чете():
    assert from_json_ld(JYSK) == {"width": 2160.0, "depth": 840.0, "height": 780.0}


def test_дължината_минава_за_дълбочина():
    """Легло „Ширина 160, Дължина 200" мери точно дълбочината."""
    assert dims_from_page(PRAKTIKER) == (1600.0, 2000.0, 1000.0)


@pytest.mark.parametrize("html", [EMAG, JYSK, PRAKTIKER])
def test_трите_оси_излизат_подредени(html):
    size = dims_from_page(html)
    assert size is not None and len(size) == 3


def test_обявеното_бие_таблицата():
    """JSON-LD е сложен от магазина нарочно за машина; таблицата се
    разчита по етикети и може да сбърка."""
    assert labelled(JYSK + EMAG)["width"] == 2160.0


def test_редовете_които_не_са_размер_не_минават():
    """24 месеца гаранция не е височина, 0.2 не е ширина."""
    assert from_table("<td>Гаранция</td><td>24</td>") == {}
    assert from_table("<td>Ширина</td><td>0.2</td>") == {}


@pytest.mark.parametrize("html,expected", [
    ("<td>Ширина</td><td>200 см</td>", 2000.0),
    ("<td>Ширина</td><td>2000 мм</td>", 2000.0),
    ("<td>Ширина</td><td>2 м</td>", 2000.0),
    ("<td>Ширина</td><td>200</td>", 2000.0),       # без единица: сантиметри
    ("<td>Ширина</td><td>2000</td>", 2000.0),      # освен ако са твърде много
])
def test_мерната_единица_се_чете_от_страницата(html, expected):
    assert from_table(html)["width"] == expected


def test_етикетите_допълват_името():
    """Страницата казва коя ос коя е; името дава останалите числа."""
    page = "<div>Височина: 85 см</div>"
    assert dims_from_page(page, "Диван РАВЕН 200x90x85 см") == (2000.0, 900.0, 850.0)


@pytest.mark.parametrize("html,name", [
    ("<p>Много хубав диван</p>", "Диван РАВЕН"),
    ("<div>Височина: 85 см</div>", ""),          # само една ос не стига
    ("", ""),
])
def test_без_трите_числа_не_се_гади(html, name):
    assert dims_from_page(html, name) is None


def test_пълното_описание_бие_непълното():
    """JYSK обявява за машините размера на матрака: „ширина 1400, височина
    2000" за легло 140×200. Минат ли тези пред таблицата, леглото излиза
    високо два метра. Таблицата на същата страница дава истинското."""
    страница = """
    <script type="application/ld+json">
    {"@type":"Product","width":{"value":140,"unitCode":"CMT"},
     "height":{"value":200,"unitCode":"CMT"}}
    </script>
    <table><tr><td>Ширина</td><td>144 см</td></tr>
    <tr><td>Дълбочина</td><td>216 см</td></tr>
    <tr><td>Височина</td><td>80 см</td></tr></table>
    """
    assert dims_from_page(страница) == (1440.0, 2160.0, 800.0)


def test_пълният_json_ld_си_остава_водещ():
    """Когато сам обявява и трите оси, той е сложен нарочно за машина."""
    само_код = """
    <script type="application/ld+json">
    {"@type":"Product",
     "width":{"value":216,"unitCode":"CMT"},
     "depth":{"value":84,"unitCode":"CMT"},
     "height":{"value":78,"unitCode":"CMT"}}
    </script>
    <table><tr><td>Ширина</td><td>999 см</td></tr></table>
    """
    assert dims_from_page(само_код) == (2160.0, 840.0, 780.0)
