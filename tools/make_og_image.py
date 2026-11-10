"""Картинката за споделяне (Open Graph / Twitter): 1200×630 JPEG.

Мрежите искат 1,91 : 1 и JPEG или PNG — WebP не навсякъде. Основата е
изгледът отгоре от началната страница (renders/hero-modern.webp), със
знака на Dometria в ъгъла. core/seo.py я слага в главата на страниците.

    python -m tools.make_og_image          # → web/assets/og/dometria.jpg
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ИЗТОЧНИК = ROOT / "web" / "assets" / "renders" / "hero-modern.webp"
ЛОГО = ROOT / "web" / "assets" / "brand" / "dometria-logo-dark.png"
ИЗХОД = ROOT / "web" / "assets" / "og" / "dometria.jpg"
РАЗМЕР = (1200, 630)


def main() -> int:
    кадър = Image.open(ИЗТОЧНИК).convert("RGB")
    w, h = кадър.size
    височина = round(w * РАЗМЕР[1] / РАЗМЕР[0])          # 1,91 : 1 от средата
    горе = max(0, (h - височина) // 2)
    картинка = кадър.crop((0, горе, w, горе + височина)).resize(РАЗМЕР, Image.LANCZOS)
    if ЛОГО.exists():
        лого = Image.open(ЛОГО).convert("RGBA")
        лого.thumbnail((300, 80), Image.LANCZOS)
        картинка.paste(лого, (48, 44), лого)
    ИЗХОД.parent.mkdir(parents=True, exist_ok=True)
    картинка.save(ИЗХОД, "JPEG", quality=86, optimize=True, progressive=True)
    print(f"{ИЗХОД.relative_to(ROOT)}: {ИЗХОД.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
