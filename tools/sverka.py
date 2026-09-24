"""Слага магазинната снимка до рендера на модела, за да се сверят с око.

Дотук проверките бяха числа: построи ли се, какъв е габаритът, колко стени
има. Всяка счупена версия минаваше през тях с „приет“ — краката на
креслото висяха на пет сантиметра от седалката, а инструментът мереше
габарит и казваше, че е наред.

Затова тук не се смята нищо. Прави се един лист на предмет: отляво това,
което продава магазинът, отдясно това, което сме построили, от същите
ъгли. Листът се гледа.
"""
from __future__ import annotations

import argparse
import io
from pathlib import Path

КОРЕН = Path(__file__).resolve().parent.parent
ИЗХОД = КОРЕН / "out" / "sverka"
СТРАНА = 460
ЪГЛИ = ((155, "три четвърти"), (180, "отпред"), (90, "отстрани"), (0, "отзад"))


def _шрифт(размер: int = 17):
    """Шрифт с кирилица — вграденият в PIL е само латиница и дава квадратчета."""
    from PIL import ImageFont

    for път in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"):
        if Path(път).exists():
            return ImageFont.truetype(път, размер)
    return ImageFont.load_default()


ШРИФТ = _шрифт()


def магазинна_снимка(item):
    """Кадърът, който магазинът показва за този продукт.

    Не най-едрият от галерията: на страницата на гардероба BILLUND
    най-големият кадър е пакет закачалки — кръстосана реклама. Верният е
    обявеният ``og:image``, който вече е записан в реда на каталога;
    галерията остава само за резерва.
    """
    from PIL import Image

    from tools.product_photos import fetch, photos_of

    продукт = item.product
    if not продукт or not продукт.url:
        return None, "редът няма продукт"
    if продукт.image:
        данни = fetch(продукт.image)
        if данни:
            return Image.open(io.BytesIO(данни)).convert("RGB"), "обявен кадър"
    кадри, как = photos_of(продукт.url, want=8, name=продукт.name or "")
    if not кадри:
        return None, как
    най = max(кадри, key=lambda к: к.side)
    return Image.open(io.BytesIO(най.data)).convert("RGB"), как


def рендери(path: Path):
    import trimesh

    from tools.render_views import render, с_цветовете_на_материалите

    заредено = trimesh.load(path)
    мрежа = (с_цветовете_на_материалите(заредено)
             if hasattr(заредено, "geometry") else заредено)
    return [render(мрежа, ъгъл, size=СТРАНА, elevation_deg=12)
            for ъгъл, _ in ЪГЛИ]


def вмести(кадър, страна: int):
    """Свива кадъра в квадрат със страна `страна`, без да го разтяга."""
    from PIL import Image

    лист = Image.new("RGB", (страна, страна), (245, 245, 245))
    копие = кадър.copy()
    копие.thumbnail((страна, страна), Image.LANCZOS)
    лист.paste(копие, ((страна - копие.width) // 2,
                       (страна - копие.height) // 2))
    return лист


def лист(item, модел: Path):
    from PIL import Image, ImageDraw

    снимка, как = магазинна_снимка(item)
    изгледи = рендери(модел)
    колони = 1 + len(изгледи)
    платно = Image.new("RGB", (СТРАНА * колони, СТРАНА + 34), (255, 255, 255))
    платно.paste(вмести(снимка, СТРАНА) if снимка
                 else Image.new("RGB", (СТРАНА, СТРАНА), (235, 235, 235)), (0, 34))
    for номер, изглед in enumerate(изгледи):
        платно.paste(изглед, (СТРАНА * (номер + 1), 34))

    перо = ImageDraw.Draw(платно)
    надписи = [f"МАГАЗИН · {как}"] + [име for _, име in ЪГЛИ]
    for номер, надпис in enumerate(надписи):
        перо.text((СТРАНА * номер + 10, 10), надпис, fill=(20, 20, 20), font=ШРИФТ)
    перо.line([(СТРАНА, 0), (СТРАНА, платно.height)], fill=(200, 200, 200), width=3)
    return платно


def main(argv=None) -> int:
    from core.catalogue import load

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", action="append", default=[],
                        help="id на предмет; може няколко пъти")
    parser.add_argument("-o", "--out", type=Path, default=ИЗХОД)
    args = parser.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    редове = [i for i in load().items if not args.only or i.id in args.only]
    направени = 0
    for item in редове:
        модел = КОРЕН / "assets" / "photo" / f"{item.id}.glb"
        if not модел.exists():
            print(f"  {item.id}: няма построен модел")
            continue
        try:
            лист(item, модел).save(args.out / f"{item.id}.png")
        except Exception as грешка:                       # noqa: BLE001
            print(f"  {item.id}: {грешка}")
            continue
        направени += 1
        print(f"  {item.id}: {args.out / f'{item.id}.png'}")
    print(f"\n{направени} листа в {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
