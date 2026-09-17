"""Проверки на вградения TripoSR.

Кодът е чужд и е пипнат на три места. Ако някой го обнови от оригинала,
поправките трябва да се направят наново — тези тестове го казват веднага,
вместо мебелите да излязат легнали.
"""

from pathlib import Path

VENDOR = Path(__file__).parent.parent / "vendor" / "triposr"


def read(name: str) -> str:
    return (VENDOR / name).read_text(encoding="utf-8")


def test_лицензът_е_на_място():
    """MIT — това е причината кодът изобщо да може да се вгради."""
    text = (VENDOR / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in text


def test_осите_не_се_разменят():
    """Регресия: мебелите лежаха настрани.

    Оригиналът обръща [2, 1, 0], защото torchmcubes връща върховете в ред
    (k, j, i). scikit-image ги връща в реда на решетката и размяната ги
    поваля.
    """
    source = read("tsr/models/isosurface.py")
    code = "\n".join(line for line in source.splitlines() if not line.strip().startswith("#"))
    assert "[2, 1, 0]" not in code


def test_стените_се_обръщат():
    """Регресия: мебелите изглеждаха като безформени топки.

    scikit-image нарежда стените в обратен ред спрямо torchmcubes. Без
    обръщане мешът е наопаки, браузърът показва вътрешността му и вместо
    кресло се вижда сребриста топка. Личи и по отрицателния обем.
    """
    source = read("tsr/models/isosurface.py")
    assert "faces[:, ::-1]" in source


def test_повърхността_минава_през_scikit_image():
    """torchmcubes се компилира на място; PyMCubes няма колело за 3.14."""
    source = read("tsr/models/isosurface.py")
    assert "from skimage import measure" in source
    assert "import torchmcubes" not in source


def test_rembg_е_незадължителен():
    """Влачеше onnxruntime и opencv заради една неползвана функция."""
    source = read("tsr/utils.py")
    assert "except ImportError" in source
    assert "_require_rembg" in source


def test_имената_на_теглата_се_привеждат():
    """Контролната точка е от 2024, а transformers оттогава е преименувал ViT."""
    source = read("tsr/system.py")
    assert "rename_vit_keys" in source
    assert "липсват" in source, "преименуването трябва да се оплаче, ако не покрие всичко"
