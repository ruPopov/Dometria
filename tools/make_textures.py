"""Прави текстурите на материалите — детерминирано, без нито един файл отвън.

Огледът не показва цвят, а материал: дъбът има жилка, платът — нишка,
металът е четкан, мраморът — с жилки. Всичко това е текстура, но
текстура от чужд сайт е чужд файл с чужд лиценз и чужд мащаб. Тук тя се
смята: шум с подбран спектър (fbm), изтеглен по жилката, тъкан от косинуси,
дъски с фуги. Същото семе дава същия файл, байт по байт.

Всеки материал е **една** картинка с три канала:

* R — отклонение на цвета (0.5 е „без промяна"; огледът умножава цвета
  на продукта по 0.75..1.25) — така един дъб става всеки дъб, а цветът
  остава този от името на продукта;
* G — отклонение на грапавостта (0.5 — без промяна);
* B — релеф (височина), от който огледът смята нормалата.

Настилките са цветни (RGB) — там няма „цвят на продукта", подът е самата
текстура; релефът (R) и грапавостта (G) им са във втори файл — точно
каналите, които three.js чете за bumpMap и roughnessMap.

    python -m tools.make_textures          # записва viewer/textures/
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "viewer" / "textures"
N = 512           # материалите
NF = 1024         # настилките — гледат се отблизо и заемат половината кадър


# --- шум ---------------------------------------------------------------------

def fbm(n: int, beta: float, seed: int, aniso=(1.0, 1.0), low: float = 0.0) -> np.ndarray:
    """Безшевен шум със спектър 1/f^beta — повтаря се по двете оси.

    ``aniso=(ax, ay)`` разтяга честотите: ax > 1 прави шарките дълги по X
    (жилка по дължината на дъската). ``low`` маха най-ниските честоти —
    без петна през цялата плочка."""
    rng = np.random.default_rng(seed)
    F = np.fft.fft2(rng.standard_normal((n, n)))
    ky = np.fft.fftfreq(n)[:, None] * aniso[1]
    kx = np.fft.fftfreq(n)[None, :] * aniso[0]
    k = np.sqrt(kx ** 2 + ky ** 2)
    k[0, 0] = 1.0
    F = F / k ** beta
    if low:
        F[k < low / n] = 0
    F[0, 0] = 0
    out = np.real(np.fft.ifft2(F))
    return (out - out.mean()) / (out.std() + 1e-9)


def grid(n: int):
    v, u = np.mgrid[0:n, 0:n] / n
    return u, v


def to8(a: np.ndarray) -> np.ndarray:
    return np.clip(np.round(a * 255.0), 0, 255).astype(np.uint8)


def detail(color: np.ndarray, rough: np.ndarray, height: np.ndarray) -> Image.Image:
    """Трите канала: цвят, грапавост, релеф — всеки около 0.5."""
    return Image.fromarray(np.dstack([to8(color), to8(rough), to8(height)]), "RGB")


def norm01(a: np.ndarray) -> np.ndarray:
    return (a - a.min()) / (a.max() - a.min() + 1e-9)


# --- материали: (цвят, грапавост, релеф) около 0.5 ---------------------------

def дърво(n=N, seed=11):
    u, v = grid(n)
    жилка = fbm(n, 1.6, seed, aniso=(14, 1))
    фина = fbm(n, 0.9, seed + 1, aniso=(30, 1))
    изкривяване = fbm(n, 2.2, seed + 2, aniso=(4, 1))
    # годишни пръстени: ивици по дължината, леко вълнообразни
    пръстени = np.sin(2 * np.pi * (v * 9 + 0.35 * изкривяване))
    пръстени = np.sign(пръстени) * np.abs(пръстени) ** 0.35
    пори = (fbm(n, 0.4, seed + 3, aniso=(20, 1)) > 2.2).astype(float)
    цвят = 0.5 + 0.10 * жилка + 0.06 * пръстени + 0.04 * фина - 0.10 * пори
    груб = 0.5 + 0.10 * фина + 0.10 * пори
    релеф = 0.5 + 0.18 * фина + 0.10 * пръстени - 0.25 * пори
    return detail(цвят, груб, релеф)


def лак(n=N, seed=13):
    # боядисано МДФ: почти гладко, лека „портокалова кора" на лака
    кора = fbm(n, 1.2, seed)
    петна = fbm(n, 2.4, seed + 1)
    return detail(0.5 + 0.012 * петна, 0.5 + 0.05 * петна, 0.5 + 0.05 * кора)


def плат(n=N, seed=17, нишки=96):
    u, v = grid(n)
    iu, iv = np.floor(u * нишки), np.floor(v * нишки)
    fu, fv = u * нишки - iu, v * нишки - iv
    основа = np.sin(np.pi * fv) ** 0.6          # нишка по X
    вътък = np.sin(np.pi * fu) ** 0.6           # нишка по Y
    горе = ((iu + iv) % 2) == 0                 # платнена сплитка
    тъкан = np.where(горе, основа, вътък)
    петна = fbm(n, 1.8, seed)
    мъх = fbm(n, 0.6, seed + 1)
    цвят = 0.5 + 0.07 * (тъкан - 0.5) + 0.035 * петна + 0.02 * мъх
    груб = 0.5 + 0.05 * мъх
    релеф = 0.5 + 0.30 * (тъкан - 0.5) + 0.05 * мъх
    return detail(цвят, груб, релеф)


def букле(n=N, seed=71, бримки=70):
    """Букле: плат от ситни бримки — на пипане и на светлина е на зрънца,
    не на нишки. Бримките са кръгчета на неравна решетка."""
    u, v = grid(n)
    rng = np.random.default_rng(seed)
    ou = fbm(n, 1.4, seed + 1) * 0.18
    ov = fbm(n, 1.4, seed + 2) * 0.18
    fu = (u * бримки + ou) % 1.0 - 0.5
    fv = (v * бримки + ov) % 1.0 - 0.5
    r = np.sqrt(fu * fu + fv * fv)
    бримка = np.clip(1.0 - np.abs(r - 0.28) / 0.16, 0, 1)
    мъх = fbm(n, 0.5, seed + 3)
    петна = fbm(n, 2.0, seed + 4)
    цвят = 0.5 + 0.06 * (бримка - 0.5) + 0.03 * петна + 0.02 * мъх
    return detail(цвят, 0.5 + 0.05 * мъх, 0.5 + 0.40 * (бримка - 0.5) + 0.08 * мъх)


def лен(n=N, seed=73, нишки=60):
    """Лен: едра неравна нишка с удебеления (възли) по дължината ѝ."""
    u, v = grid(n)
    удебеляване = fbm(n, 1.2, seed, aniso=(1, 18))
    iu, iv = np.floor(u * нишки), np.floor(v * нишки)
    fu, fv = u * нишки - iu, v * нишки - iv
    основа = np.sin(np.pi * fv) ** (0.5 + 0.3 * np.clip(удебеляване, -1, 1))
    вътък = np.sin(np.pi * fu) ** 0.7
    тъкан = np.where(((iu + iv) % 2) == 0, основа, вътък)
    петна = fbm(n, 1.9, seed + 1)
    цвят = 0.5 + 0.08 * (тъкан - 0.5) + 0.05 * удебеляване * 0.5 + 0.03 * петна
    return detail(цвят, 0.5 + 0.06 * петна, 0.5 + 0.32 * (тъкан - 0.5) + 0.06 * удебеляване)


def плетиво(n=N, seed=79, бримки=40):
    """Плетиво: редове от V-бримки (лицев бод) — шарка в колони."""
    u, v = grid(n)
    колона = u * бримки
    fu = колона % 1.0
    ребро = np.sin(2 * np.pi * (v * бримки * 0.8 + np.abs(fu - 0.5) * 0.9))
    между = np.abs(np.sin(np.pi * колона)) ** 0.3
    бод = (0.5 + 0.5 * ребро) * между
    мъх = fbm(n, 0.6, seed)
    цвят = 0.5 + 0.10 * (бод - 0.5) + 0.02 * мъх
    return detail(цвят, 0.5 + 0.04 * мъх, 0.5 + 0.45 * (бод - 0.5) + 0.05 * мъх)


def кадифе(n=N, seed=19):
    # къс влас: ситен шум и „смачкани" ивици, където властта е легнала
    влас = fbm(n, 0.5, seed)
    смачкано = fbm(n, 2.0, seed + 1, aniso=(3, 1))
    цвят = 0.5 + 0.03 * влас + 0.06 * смачкано
    return detail(цвят, 0.5 + 0.04 * влас, 0.5 + 0.10 * влас + 0.04 * смачкано)


def плюш(n=N, seed=23):
    мекo = fbm(n, 1.0, seed)
    груб = fbm(n, 2.2, seed + 1)
    return detail(0.5 + 0.05 * мекo + 0.03 * груб, 0.5 + 0.04 * мекo, 0.5 + 0.22 * мекo)


def килим(n=N, seed=29):
    влакно = fbm(n, 0.3, seed)
    бримки = fbm(n, 0.9, seed + 1)
    шарка = fbm(n, 2.3, seed + 2)
    цвят = 0.5 + 0.04 * бримки + 0.025 * шарка + 0.03 * влакно
    return detail(цвят, 0.5 + 0.05 * влакно, 0.5 + 0.28 * бримки + 0.12 * влакно)


def метал(n=N, seed=31):
    четка = fbm(n, 1.0, seed, aniso=(60, 1))
    драскотини = (fbm(n, 0.3, seed + 1, aniso=(80, 1)) > 2.6).astype(float)
    петна = fbm(n, 2.4, seed + 2)
    # четката се вижда в отблясъка, не като райета: малки отклонения
    цвят = 0.5 + 0.012 * четка + 0.01 * петна
    груб = 0.5 + 0.05 * четка + 0.04 * петна + 0.06 * драскотини
    return detail(цвят, груб, 0.5 + 0.05 * четка)


def мрамор(n=N, seed=37):
    u, v = grid(n)
    турб = fbm(n, 2.0, seed)
    жили = np.abs(np.sin(2 * np.pi * (u * 1.5 + v * 0.8 + 0.45 * турб)))
    жили = 1.0 - жили ** 0.18
    фини = np.abs(np.sin(2 * np.pi * (u * 3.5 - v * 1.2 + 0.8 * fbm(n, 1.7, seed + 1))))
    фини = 1.0 - фини ** 0.08
    облак = fbm(n, 2.3, seed + 2)
    цвят = 0.55 + 0.02 * облак - 0.22 * жили - 0.08 * фини
    return detail(цвят, 0.5 + 0.08 * жили, 0.5 - 0.02 * жили)


def травертин(n=N, seed=41):
    u, v = grid(n)
    пластове = np.sin(2 * np.pi * (v * 11 + 0.3 * fbm(n, 2.0, seed, aniso=(6, 1))))
    пори = norm01(fbm(n, 0.8, seed + 1, aniso=(4, 1)))
    дупки = (пори > 0.86).astype(float)
    цвят = 0.5 + 0.05 * пластове + 0.03 * fbm(n, 2.2, seed + 2) - 0.14 * дупки
    return detail(цвят, 0.5 + 0.12 * дупки, 0.5 - 0.30 * дупки + 0.03 * пластове)


def бамбук(n=N, seed=43, клетки=24):
    u, v = grid(n)
    iu, iv = np.floor(u * клетки), np.floor(v * клетки)
    fu, fv = u * клетки - iu, v * клетки - iv
    горе = ((iu + iv) % 2) == 0
    лента = np.where(горе, np.sin(np.pi * fv), np.sin(np.pi * fu)) ** 0.5
    влакна = fbm(n, 1.0, seed, aniso=(20, 1))
    цвят = 0.5 + 0.10 * (лента - 0.5) + 0.04 * влакна
    return detail(цвят, 0.5 + 0.04 * влакна, 0.5 + 0.35 * (лента - 0.5))


def мазилка(n=N, seed=47):
    # боядисана стена: почти равна, с много ниска вълна и зърно на валяка
    вълна = fbm(n, 2.4, seed)
    зърно = fbm(n, 0.7, seed + 1)
    return detail(0.5 + 0.012 * вълна, 0.5 + 0.06 * зърно + 0.03 * вълна, 0.5 + 0.08 * зърно)


def керамика(n=N, seed=53):
    глазура = fbm(n, 2.2, seed)
    return detail(0.5 + 0.01 * глазура, 0.5 + 0.03 * глазура, 0.5 + 0.02 * глазура)


def пръст(n=N, seed=59):
    зърна = fbm(n, 0.2, seed)
    бучки = fbm(n, 1.4, seed + 1)
    return detail(0.5 + 0.12 * зърна + 0.08 * бучки, 0.5 + 0.05 * зърна,
                  0.5 + 0.25 * бучки + 0.15 * зърна)


def листо(n=N, seed=61):
    u, v = grid(n)
    жилки = np.abs(np.sin(2 * np.pi * v * 18)) ** 12
    петна = fbm(n, 1.9, seed)
    return detail(0.5 + 0.06 * петна + 0.05 * жилки, 0.5 + 0.05 * петна, 0.5 + 0.10 * жилки)


МАТЕРИАЛИ = {
    # вид: (строител, колко метра покрива една плочка)
    "дърво": (дърво, 0.6), "лак": (лак, 0.5), "плат": (плат, 0.24),
    "кадифе": (кадифе, 0.25), "плюш": (плюш, 0.3), "полар": (плюш, 0.3),
    "килим": (килим, 0.35), "метал": (метал, 0.3), "мрамор": (мрамор, 0.8),
    "травертин": (травертин, 0.6), "бамбук": (бамбук, 0.3), "мазилка": (мазилка, 1.2),
    "керамика": (керамика, 0.5), "пръст": (пръст, 0.15), "листо": (листо, 0.2),
    "букле": (букле, 0.14), "лен": (лен, 0.2), "плетиво": (плетиво, 0.16),
}


# --- настилки: цветни, с отделна грапавост/релеф -----------------------------

ДЪБ = np.array([0.74, 0.60, 0.43])


def дъска(n, x0, y0, w, h, семе, основа, img, rh):
    """Една дъска: своя жилка, свой тон, тъмна фуга по ръба."""
    rng = np.random.default_rng(семе)
    тон = 1.0 + rng.uniform(-0.04, 0.04)
    топлина = rng.uniform(-0.02, 0.02)
    ys, xs = slice(y0, y0 + h), slice(x0, x0 + w)
    жилка = основа["жилка"][ys, xs]
    пръстени = основа["пръстени"][ys, xs]
    цвят = (1.0 + 0.10 * жилка + 0.06 * пръстени) * тон
    for k in range(3):
        img[ys, xs, k] = np.clip(ДЪБ[k] * цвят * (1 + топлина * (1 if k == 0 else -0.5)), 0, 1)
    rh[ys, xs, 0] = 0.55 + 0.15 * основа["фина"][ys, xs] + 0.06 * пръстени
    rh[ys, xs, 1] = 0.62 + 0.08 * основа["фина"][ys, xs]


def паркет(n=NF, seed=101):
    """Дъбов паркет: дъски по 1/11 от плочката (≈18 см), дълги 3–6 дъски
    на ред, разминати; фугите са тъмна линия с мека фаска."""
    основа = {"жилка": fbm(n, 1.6, seed, aniso=(16, 1)),
              "пръстени": np.sign(np.sin(2 * np.pi * (np.mgrid[0:n, 0:n][0] / n * 60
                                                      + 0.4 * fbm(n, 2.2, seed + 1, aniso=(5, 1)))))
                          * 0.6,
              "фина": fbm(n, 0.9, seed + 2, aniso=(30, 1))}
    img = np.zeros((n, n, 3))
    rh = np.zeros((n, n, 2))
    редове = 11
    rng = np.random.default_rng(seed)
    граници_y = [round(n * r / редове) for r in range(редове + 1)]
    фуги = np.zeros((n, n))
    for r in range(редове):
        y0, y1 = граници_y[r], граници_y[r + 1]
        # дължини: 0,6..1 от плочката (1,2–2 м), разминати от ред на ред
        x = int(rng.integers(0, n // 2))
        точки = []
        while x < n + n:
            точки.append(x)
            x += int(rng.integers(int(n * 0.6), n))
        отрези = sorted({p % n for p in точки})
        отрези = отрези + [отрези[0] + n]
        for a, b in zip(отрези, отрези[1:]):
            w = b - a
            семе = seed * 1000 + r * 50 + a
            parts = [(a, min(b, n))] if b <= n else [(a, n), (0, b - n)]
            for pa, pb in parts:
                if pb > pa:
                    дъска(n, pa, y0, pb - pa, y1 - y0, семе, основа, img, rh)
            фуги[y0:y1, a % n] = 1.0
        фуги[y0, :] = 1.0
    # фугата: една линия пиксели, размита на две — фаска
    from PIL import ImageFilter
    мек = np.asarray(Image.fromarray(to8(фуги)).filter(ImageFilter.GaussianBlur(1.1)),
                     dtype=float) / 255.0
    мек = np.clip(мек * 2.2, 0, 1)
    img *= (1 - 0.45 * мек[..., None])
    rh[..., 0] -= 0.45 * мек          # фугата е вдлъбната
    rh[..., 1] += 0.15 * мек          # и по-матова
    return img, rh


def плочки(n=NF, seed=103, брой=3):
    """Гранитогрес 60×60 (плочката е 1,8 м = три плочи): лек облак в
    камъка и фуга в тон."""
    img = np.zeros((n, n, 3))
    rh = np.zeros((n, n, 2))
    облак = fbm(n, 2.2, seed)
    зърно = fbm(n, 0.5, seed + 1)
    rng = np.random.default_rng(seed)
    клетка = n // брой
    for i in range(брой):
        for j in range(брой):
            тон = 0.86 + rng.uniform(-0.015, 0.015)
            ys, xs = slice(i * клетка, (i + 1) * клетка), slice(j * клетка, (j + 1) * клетка)
            base = тон + 0.025 * облак[ys, xs] + 0.01 * зърно[ys, xs]
            img[ys, xs] = np.dstack([base, base * 0.985, base * 0.955])
            rh[ys, xs, 0] = 0.5
            rh[ys, xs, 1] = 0.30 + 0.05 * облак[ys, xs]
    for k in range(брой + 1):
        p = min(n - 1, k * клетка)
        for d in (-1, 0, 1):
            q = min(n - 1, max(0, p + d))
            img[q, :] = img[q, :] * 0.0 + np.array([0.70, 0.69, 0.67])
            img[:, q] = img[:, q] * 0.0 + np.array([0.70, 0.69, 0.67])
            rh[q, :, 0] = rh[:, q, 0] = 0.25
            rh[q, :, 1] = rh[:, q, 1] = 0.85
    return img, rh


НАСТИЛКИ = {
    # вид: (строител, метри на плочка)
    "parquet": (паркет, 2.0),
    "tiles": (плочки, 1.8),
}


def запиши(img: Image.Image, path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "WEBP", quality=88, method=6)
    return path.stat().st_size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Прави текстурите на материалите")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    опис = {"materials": {}, "floors": {}}
    общо = 0
    for вид, (строител, метри) in МАТЕРИАЛИ.items():
        име = f"{строител.__name__}.webp"
        if име not in {v["file"] for v in опис["materials"].values()}:
            общо += запиши(строител(), args.out / име)
        опис["materials"][вид] = {"file": име, "meters": метри}
    for вид, (строител, метри) in НАСТИЛКИ.items():
        img, rh = строител()
        общо += запиши(Image.fromarray(to8(img), "RGB"), args.out / f"под-{вид}.webp")
        rhb = np.dstack([to8(rh[..., 0]), to8(rh[..., 1]), np.zeros(rh.shape[:2], np.uint8)])
        общо += запиши(Image.fromarray(rhb, "RGB"), args.out / f"под-{вид}-рх.webp")
        опис["floors"][вид] = {"file": f"под-{вид}.webp", "rh": f"под-{вид}-рх.webp",
                               "meters": метри}
    (args.out / "textures.json").write_text(
        json.dumps(опис, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    къде = args.out.resolve()
    if къде.is_relative_to(ROOT):
        къде = къде.relative_to(ROOT)
    print(f"{len(опис['materials'])} материала, {len(опис['floors'])} настилки, "
          f"{общо / 1024:.0f} KB в {къде}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
