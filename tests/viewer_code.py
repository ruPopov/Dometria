"""Кодът на 3D огледа като текст — за тестовете, които проверяват, че нещо го има.

До 16.11.2026 огледът беше един файл (viewer.html); сега страницата, стиловете и
главният модул са отделно. Тестовете четат всичките заедно, затова не зависят
от това в кой файл е дадено парче. Нов модул на страницата → добави го тук."""
from pathlib import Path

VIEWER = Path(__file__).resolve().parent.parent / "viewer"
ФАЙЛОВЕ = ("viewer.html", "viewer.css", "app.js", "capture.js", "report.js", "help.js",
           "ceiling.js", "decor.js", "styles.js", "swap-panel.js", "catalogue-list.js", "selection.js")
МОДУЛИ = tuple(VIEWER / f for f in ФАЙЛОВЕ if f.endswith(".js"))


def viewer_code() -> str:
    return "\n".join((VIEWER / f).read_text(encoding="utf-8") for f in ФАЙЛОВЕ)
