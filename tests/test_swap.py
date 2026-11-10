"""Смяната на избрания предмет в огледа (viewer/swap.js).

Сметката е без three.js, затова се пуска направо в node: стая 4 × 3 м,
таван 2,6 м, стените — по краищата. Сцената в браузъра подава същото —
разстоянието до стената по лъч и кутиите на мебелите наоколо.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SWAP = (Path(__file__).resolve().parent.parent / "viewer" / "swap.js").as_uri()
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="няма node")

СТАЯ = """
// стените на стая 4 × 3 м: x от 0 до 4, z от 0 до 3
const distance = (x, y, z, dx, dz) => Math.min(
  dx > 1e-9 ? (4 - x) / dx : dx < -1e-9 ? -x / dx : Infinity,
  dz > 1e-9 ? (3 - z) / dz : dz < -1e-9 ? -z / dz : Infinity);
"""


def пусни(код: str):
    скрипт = f"import * as s from {json.dumps(SWAP)};\n{СТАЯ}\nconst out = await (async () => {{ {код} }})();\n" \
             "console.log(JSON.stringify(out));"
    готово = subprocess.run([NODE, "--input-type=module", "-e", скрипт], capture_output=True, text=True, timeout=30)
    assert готово.returncode == 0, готово.stderr
    return json.loads(готово.stdout)


def място(стар: dict, нов: dict, препятствия=(), таван=2.6):
    return пусни(f"return s.placeFor({{old: {json.dumps(стар)}, size: {json.dumps(нов)}, distance, "
                 f"obstacles: {json.dumps(list(препятствия))}, ceiling: {таван}}});")


# гардероб, опрян на задната стена (z = 3); лицето — към стаята
ГАРДЕРОБ = {"x": 2.0, "z": 2.7, "yaw": 0, "w": 1.0, "d": 0.6, "h": 2.0, "bottom": 0}


def test_същият_размер_застава_на_същото_място():
    assert място(ГАРДЕРОБ, {"w": 1.0, "d": 0.6, "h": 2.0}) == {"x": 2.0, "z": 2.7, "bottom": 0}


def test_по_дълбокият_остава_опрян_на_стената():
    """Гърбът е на същото място — по-дълбокият излиза напред, не в стената."""
    p = място(ГАРДЕРОБ, {"w": 1.0, "d": 0.8, "h": 2.0})
    assert p["x"] == pytest.approx(2.0) and p["z"] + 0.4 == pytest.approx(3.0)


def test_свободно_стоящият_остава_в_средата():
    маса = {"x": 2.0, "z": 1.5, "yaw": 0, "w": 1.2, "d": 0.8, "h": 0.75, "bottom": 0}
    p = място(маса, {"w": 1.0, "d": 1.0, "h": 0.75})
    assert (p["x"], p["z"]) == pytest.approx((2.0, 1.5))


def test_по_широкият_в_ъгъла_се_подравнява_до_стената():
    в_ъгъла = {**ГАРДЕРОБ, "x": 0.5}                      # левият край е на стената x = 0
    p = място(в_ъгъла, {"w": 1.4, "d": 0.6, "h": 2.0})
    assert p["x"] - 0.7 == pytest.approx(0.0)


def test_твърде_големият_не_се_побира():
    assert място(ГАРДЕРОБ, {"w": 5.0, "d": 0.6, "h": 2.0}) == {"reason": "wall"}


def test_не_влиза_в_съседната_мебел():
    """Вдясно има шкаф: по-широкият се измества наляво, за да не го застъпи."""
    шкаф = {"min": [2.55, 0, 2.4], "max": [3.0, 0.9, 3.0]}
    p = място(ГАРДЕРОБ, {"w": 1.2, "d": 0.6, "h": 2.0}, [шкаф])
    assert p["x"] == pytest.approx(1.9)
    assert място(ГАРДЕРОБ, {"w": 3.0, "d": 0.6, "h": 2.0}, [шкаф])["reason"] in ("furniture", "wall")


def test_каквото_е_допирал_старият_може_да_допира_и_новият():
    """Столовете са под масата и преди — това не е застъпване."""
    маса = {"x": 2.0, "z": 1.5, "yaw": 0, "w": 1.2, "d": 0.8, "h": 0.75, "bottom": 0}
    стол = {"min": [1.8, 0, 0.95], "max": [2.2, 0.9, 1.35]}
    p = място(маса, {"w": 1.4, "d": 0.9, "h": 0.75}, [стол])
    assert "reason" not in p


def test_по_високият_от_тавана_не_се_побира():
    assert място(ГАРДЕРОБ, {"w": 1.0, "d": 0.6, "h": 2.7}) == {"reason": "ceiling"}


def test_полилеят_остава_окачен_на_тавана():
    лампа = {"x": 2.0, "z": 1.5, "yaw": 0, "w": 0.5, "d": 0.5, "h": 0.6, "bottom": 2.0}
    p = място(лампа, {"w": 0.4, "d": 0.4, "h": 0.8})
    assert p["bottom"] + 0.8 == pytest.approx(2.6)


def test_завъртяният_остава_опрян_на_своята_стена():
    """Завъртян на 90°: гърбът гледа към стената x = 4."""
    стар = {"x": 3.7, "z": 1.5, "yaw": 1.5707963267948966, "w": 1.0, "d": 0.6, "h": 2.0, "bottom": 0}
    p = място(стар, {"w": 1.0, "d": 0.8, "h": 2.0})
    assert p["x"] + 0.4 == pytest.approx(4.0) and p["z"] == pytest.approx(1.5)


def test_възглавницата_остава_на_седалката():
    """Това върху стария предмет отива на същото място в пропорция."""
    стар = {"x": 2.0, "z": 2.55, "yaw": 0, "w": 2.0, "d": 0.9, "h": 0.8, "bottom": 0}
    нов = {"x": 2.0, "z": 2.5, "yaw": 0, "w": 2.4, "d": 1.0, "h": 0.9, "bottom": 0}
    p = пусни(f"return s.carry({json.dumps(стар)}, {json.dumps(нов)}, {{x: 1.5, y: 0.45, z: 2.8}});")
    assert p["x"] == pytest.approx(2.0 - 0.25 * 2.4)
    assert p["z"] == pytest.approx(2.5 + (0.25 / 0.9) * 1.0)
    assert p["y"] == pytest.approx(0.45 / 0.8 * 0.9)


def test_какво_стои_върху_предмета():
    маса = {"x": 2.0, "z": 1.5, "yaw": 0, "w": 1.2, "d": 0.8, "h": 0.75, "bottom": 0}
    ваза = {"min": [1.9, 0.75, 1.4], "max": [2.1, 1.0, 1.6]}
    стол = {"min": [1.8, 0, 0.95], "max": [2.2, 0.9, 1.35]}
    лампа = {"min": [1.8, 2.0, 1.3], "max": [2.2, 2.6, 1.7]}
    assert пусни(f"return [{json.dumps(ваза)}, {json.dumps(стол)}, {json.dumps(лампа)}]"
                 f".map(b => s.restsOn({json.dumps(маса)}, b));") == [True, False, False]


def test_другите_от_същия_вид_по_цена():
    продукти = [{"id": "a", "category": "wardrobe", "price": 300, "name": "A"},
                {"id": "b", "category": "wardrobe", "price": 120, "name": "B"},
                {"id": "c", "category": "chair", "price": 50, "name": "C"},
                {"id": "d", "category": "wardrobe", "price": 189, "name": "D"}]
    out = пусни(f"return s.alternatives({json.dumps(продукти)}, {{category: 'wardrobe', item_id: 'd'}});")
    assert [p["id"] for p in out["list"]] == ["b", "d", "a"] and out["index"] == 1


def test_обхождането_е_в_кръг():
    assert пусни("return [s.around(4, 1, 1), s.around(4, 0, -1), s.around(3, -1, 1), s.around(3, -1, -1)];") == \
        [[2, 3, 0], [3, 2, 1], [0, 1, 2], [2, 1, 0]]
