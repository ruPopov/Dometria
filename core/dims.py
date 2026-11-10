"""Разчита размерите, които магазинът е написал в името на продукта.

Българските магазини ги пишат в самото име: „Килим MOGOP 140x200 см",
„Декоративна картина 60x90 см", „Ваза TOMMY Ø26xВ44 см". Това са числа
от магазина, не измислени — затова могат да се ползват и за построяване
на модел, и за проверка дали възстановяването е сбъркало пропорциите.
"""
from __future__ import annotations

import re

# 200x140, 120х40х50 (кирилско х), 80/80/42, 60*90, 26X44
SEPARATOR = r"[xX×хХ*/]"
NUMBER = r"\d{1,4}(?:[.,]\d{1,2})?"
PREFIX = r"(?:[ØøΦф]|[ВвШшДдГг])?"      # Ø26, В44, Ш120
CHAIN = re.compile(
    rf"{PREFIX}({NUMBER})\s*{SEPARATOR}\s*{PREFIX}({NUMBER})"
    rf"(?:\s*{SEPARATOR}\s*{PREFIX}({NUMBER}))?"
)
UNIT = re.compile(r"\b(мм|mm|см|cm|м|m)\b", re.I)

TO_MM = {"мм": 1.0, "mm": 1.0, "см": 10.0, "cm": 10.0, "м": 1000.0, "m": 1000.0}


def dims_from_name(name: str) -> tuple[float, ...] | None:
    """Числата от името, в милиметри. None, ако ги няма.

    Мерната единица се взима от самото име; по подразбиране са
    сантиметри, защото така пишат магазините.
    """
    found = CHAIN.search(name or "")
    if not found:
        return None

    unit = UNIT.search(name[found.end():found.end() + 12]) or UNIT.search(name)
    factor = TO_MM.get(unit.group(1).lower(), 10.0) if unit else 10.0

    numbers = [float(value.replace(",", ".")) * factor
               for value in found.groups() if value]
    if any(value <= 0 for value in numbers):
        return None
    return tuple(round(value, 1) for value in numbers)


ДИАМЕТЪР = "ØøΦф"


def обем_от_името(name: str) -> tuple[float, float, float] | None:
    """Трите размера на заграждащата кутия, в милиметри.

    Различава се от `dims_from_name` по кръглите предмети: „Лампион KENT
    Ø30xВ140 см" има два записани размера, а кутията му е 300×300×1400.
    Диаметърът е обявен от магазина — тук не се гадае нищо, само се
    използва два пъти, защото кръгът заема квадрат.

    Две числа без знак за диаметър остават ``None``: „140x200" може да е
    килим, може и да е плот, а третият размер не е казан от никого.
    """
    числа = dims_from_name(name)
    if not числа:
        return None
    if len(числа) >= 3:
        return числа[0], числа[1], числа[2]
    намерено = CHAIN.search(name or "")
    кръгло = bool(намерено) and намерено.group(0)[:1] in ДИАМЕТЪР
    if len(числа) == 2 and кръгло:
        return числа[0], числа[0], числа[1]
    return None
