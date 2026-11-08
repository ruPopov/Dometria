"""Скриптовете на сайта се разчитат — синтактична грешка в един модул спира
цялата страница (08.11.2026: двойно обявена променлива спря таблото)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="няма node")
@pytest.mark.parametrize("файл", sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "web" / "assets").glob("*.js")))
def test_скриптът_се_разчита(файл):
    резултат = subprocess.run([NODE, "--check", str(ROOT / файл)], capture_output=True, text=True, timeout=60)
    assert резултат.returncode == 0, резултат.stderr
