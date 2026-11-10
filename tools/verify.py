"""Проверява, че редът от каталога наистина сочи към този продукт.

Досега ``match`` беше поле, което всеки инструмент си пишеше сам:
`tools/fill_products.py` слагаше ``"similar"`` на сляпо, защото продуктът
е намерен по дума, а не избран. Така „exact" нямаше кой да го заслужи и
в каталога нямаше нито един.

Тук ``match`` става **резултат от проверка** на самата страница:

``exact``
    Страницата е на един продукт, заглавието ѝ е на този продукт, има
    обявена цена и **обявени размери**, които пасват на предмета. Тогава
    предметът в апартамента е този продукт — и по вид, и по големина.

``similar``
    Страницата е жива и е на продукт с цена, но размери не обявява.
    Връзката води където трябва; големината си остава на модела.

``None``
    Връзката води към раздел, към друг продукт или страницата я няма.
    Такъв ред не влиза в апартамента.

Отделно стои **непрочетеното**. eMAG отговаря с 511 на автоматично
четене, Технополис — с 403. Това не казва нищо за продукта: той може да
си стои на рафта. Затова такъв ред не се обявява за мъртъв и не се пипа —
`Check.reachable` е ``False`` и проверката минава нататък.

Живее в `tools/`, а не в `core/`, защото чете страници от интернет и
ползва `tools.find_pages` и `tools.product_photos`. Досега `core/` не
зависи от `tools/` и това не се нарушава.
"""
from __future__ import annotations

import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.specs import dims_from_page, size_source, противоречие  # noqa: E402
from tools.find_pages import declared_price, looks_specific, single_product  # noqa: E402
from tools.find_products import is_product_page, page_image     # noqa: E402
from tools.product_photos import UA, page_is_for, page_title  # noqa: E402

# Колко може да се разминат пропорциите на обявеното с тези на модела,
# преди числата да спрат да важат за този предмет. Мерено: страниците
# понякога обявяват размерите на кашона, не на мебелта — там разликата е
# в пъти, а не в проценти.
SHAPE_TOLERANCE = 2.5

# Колко обявени продукта търпи страницата, преди да мине за раздел. При
# търсене прагът е два, защото адресът е непознат. Тук адресът вече е
# известен и заглавието се сверява с реда, затова е по-хлабав: магазините
# слагат и „подобни продукти" на страницата — при JYSK са шест.
MAX_DECLARED_ON_PAGE = 12

# Отговори, с които магазинът казва „не давам да четеш", а не „няма го".
# Мерено: eMAG връща 511, Технополис 403, някои — 429 при бързо четене.
BLOCKED = {401, 403, 407, 429, 451, 511}

# Отказът често е заради скоростта, не заради адреса: eMAG пуска същата
# страница, ако се почака малко. Един опит повече струва секунди и спасява
# редове, които иначе минават за мъртви.
RETRY_AFTER = 6.0

# Колко може да се разминат самите числа. Важи само за фотореалистичните
# модели: те са в истински мащаб, тоест диванът там наистина е към два
# метра. Схематичните носят условна големина и с тях сравнение няма.
WIDTH_TOLERANCE = 3.0


@dataclass(frozen=True)
class Check:
    """Какво показа страницата."""

    grade: str | None                  # "exact", "similar" или нищо
    reason: str
    reachable: bool = True             # видяхме ли изобщо страницата
    title: str = ""
    price: float | None = None
    currency: str = ""
    size_mm: tuple[float, float, float] | None = None
    image: str | None = None
    size_from: str | None = None       # откъде са размерите в каталога

    @property
    def alive(self) -> bool:
        return self.grade is not None


def shape_agrees(size: tuple[float, float, float],
                 natural: tuple[float, float, float]) -> bool:
    """Обявените размери на този предмет ли са, или на друго нещо.

    Сравняват се пропорциите, не самите числа: моделът на диван е широк
    колкото си иска, но е по-широк, отколкото висок. Обявените размери на
    кашона или на друг вариант чупят точно това.
    """
    if min(size) <= 0 or min(natural) <= 0:
        return False
    stated = [value / size[0] for value in size]
    model = [value / natural[0] for value in natural]
    return all(max(a, b) / min(a, b) <= SHAPE_TOLERANCE
               for a, b in zip(stated[1:], model[1:]))


def width_agrees(size: tuple[float, float, float], item) -> bool:
    """Обявената ширина от големината на този предмет ли е.

    Пропорциите не стигат: „диван" от 60 сантиметра е с правилните
    пропорции, но не е диван. Сравнява се с модела, но само когато той е
    в истински мащаб — при ``uniform``. Схематичните нямат с какво.
    """
    if item.fit != "uniform":
        return True
    ratio = size[0] / item.natural_mm[0]
    return 1 / WIDTH_TOLERANCE <= ratio <= WIDTH_TOLERANCE


def inspect_page(html: str, url: str, item) -> Check:
    """Оценява една вече свалена страница спрямо един ред от каталога."""
    if not html:
        return Check(None, "страницата не се отваря", reachable=False)
    if not is_product_page(html) or not single_product(html, MAX_DECLARED_ON_PAGE):
        return Check(None, "не е страница на един продукт")

    title = page_title(html)
    if not looks_specific(title):
        return Check(None, "заглавието е на раздел, не на вещ")

    # името от страницата, ако го има записано, иначе името на реда
    known = (item.product.name if item.product and item.product.name else item.name)
    if not page_is_for(html, known):
        return Check(None, f"страницата е на друг продукт: {title[:50]}")

    price, currency = declared_price(html)
    if price is None:
        return Check(None, "страницата не обявява цена")

    image = page_image(html, url)
    size = dims_from_page(html, title)
    # произходът на размерите, които каталогът вече има
    произход = size_source(html, item.name, item.size_mm)

    if защо := противоречие(html, title):
        return Check("similar", защо, title=title, price=price, currency=currency,
                     image=image, size_from=произход)

    # Размерите на реда са обявени от магазина, макар и не в таблица: в
    # описанието („Размери: 79.5х65х36 см") или в името („130x170").
    # Това е същото обещание — предметът е голям колкото стоката; огледът
    # казва откъде е числото.
    if (size is None or not shape_agrees(size, item.natural_mm)
            or not width_agrees(size, item)) and произход in ("описание", "име"):
        return Check("exact", f"размерите са от {'описанието' if произход == 'описание' else 'името'}"
                     " на страницата", title=title, price=price, currency=currency,
                     image=image, size_from=произход)

    if size is None:
        return Check("similar", "жива страница с цена, но без обявени размери",
                     title=title, price=price, currency=currency, image=image,
                     size_from=произход)

    if not shape_agrees(size, item.natural_mm) or not width_agrees(size, item):
        return Check("similar", f"обявените размери не пасват на предмета: {size}",
                     title=title, price=price, currency=currency, image=image,
                     size_from=произход)

    return Check("exact", "продукт с обявени цена и размери",
                 title=title, price=price, currency=currency,
                 size_mm=size, image=image, size_from="страница")


def load_page(url: str, timeout: int = 20, retries: int = 1) -> tuple[str, str]:
    """Страницата и какво отговори магазинът: ``ok``, ``gone`` или ``blocked``.

    Разликата е съществена. „Няма такава страница" значи, че продуктът
    вече го няма и редът трябва да отпадне. „Не давам да четеш" не значи
    нищо за продукта — и да го обявим за мъртъв, би било по наша грешка.
    """
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read(900_000).decode("utf-8", "ignore"), "ok"
        except urllib.error.HTTPError as error:
            if 400 <= error.code < 500 and error.code not in BLOCKED:
                return "", f"gone:{error.code}"
            state = f"blocked:{error.code}"
        except (urllib.error.URLError, OSError, ValueError):
            # прекъсната връзка, изтекло време — не сме видели страницата
            state = "blocked:мрежа"
        if attempt < retries:
            time.sleep(RETRY_AFTER)
    return "", state


def check(item) -> Check:
    """Сваля страницата на реда и я оценява."""
    if item.product is None:
        return Check(None, "редът няма продукт")

    url = item.product.url
    html, state = load_page(url)
    if state.startswith("gone"):
        return Check(None, f"страницата я няма ({state.split(':')[1]})")
    if state.startswith("blocked"):
        return Check(None, f"магазинът не дава да се прочете ({state.split(':')[1]})",
                     reachable=False)
    return inspect_page(html, url, item)
