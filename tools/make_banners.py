"""Банерите за мрежите в „Мъх и камък“: 1200×630, 1080×1080 и 1500×500, на
български и английски. Страницата е tools/banners/banner.html (шрифтовете,
логото, нощният рендер hero-modern и чертежът на примерния апартамент — от
web/assets); браузърът я снима в точния размер.

    python -m tools.make_banners          # → out/banners/dometria-banner-<размер>-<език>.png
"""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
СТРАНИЦА = ROOT / "tools" / "banners" / "banner.html"
ИЗХОД = ROOT / "out" / "banners"
РАЗМЕРИ = ((1200, 630), (1080, 1080), (1500, 500))


def main() -> list[Path]:
    from playwright.sync_api import sync_playwright

    ИЗХОД.mkdir(parents=True, exist_ok=True)
    готови = []
    with tempfile.TemporaryDirectory() as папка:
        # страницата чете web/assets през „A/“ — до нея, без сървър
        shutil.copy(СТРАНИЦА, Path(папка) / "banner.html")
        (Path(папка) / "A").symlink_to(ROOT / "web" / "assets")
        адрес = (Path(папка) / "banner.html").as_uri()
        with sync_playwright() as p:
            браузър = p.chromium.launch()
            for ширина, височина in РАЗМЕРИ:
                for език in ("bg", "en"):
                    ctx = браузър.new_context(viewport={"width": ширина, "height": височина}, device_scale_factor=1)
                    страница = ctx.new_page()
                    страница.goto(f"{адрес}?w={ширина}&h={височина}&lang={език}")
                    страница.wait_for_selector("body[data-ready='1']", timeout=30000)
                    път = ИЗХОД / f"dometria-banner-{ширина}x{височина}-{език}.png"
                    страница.screenshot(path=str(път))
                    готови.append(път)
                    ctx.close()
            браузър.close()
    return готови


if __name__ == "__main__":
    for път in main():
        print(път.relative_to(ROOT))
