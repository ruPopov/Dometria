"""Измерванията на точността на страницата /tochnost — такива, каквито са записани.

Записват се само с tools/accuracy.py (data/accuracy.json); тук се показват:
таблицата, площите по стаи и бележката, ако още няма измерване върху
истински чертеж. Текстът е преведен тук (i18n.tr) — страницата вече е
преведена, когато таблицата се слага в нея.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date
from pathlib import Path

from core import i18n

DATA = Path(__file__).resolve().parent.parent / "data" / "accuracy.json"
ВИД = {"synthetic": "Синтетичен чертеж", "real": "Истински чертеж", "geometry": "Геометрия (без разчитане)"}
КЛАС = ' class="num"'
МЕСЕЦИ_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def load(path: Path = DATA) -> list[dict]:
    try:
        данни = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [м for м in данни.get("measurements", []) if isinstance(м, dict) and м.get("kind") in ВИД]


def stamp(path: Path = DATA) -> str:
    """Част от отпечатъка на страницата — тя се мени с измерванията."""
    try:
        return f"{path.stat().st_mtime_ns:x}"
    except OSError:
        return "0"


def _дата(текст: str, език: str) -> str:
    try:
        д = date.fromisoformat(текст)
    except (TypeError, ValueError):
        return html.escape(str(текст))
    return f"{МЕСЕЦИ_EN[д.month - 1]} {д.day}, {д.year}" if език == "en" else f"{д.day:02d}.{д.month:02d}.{д.year}"


def _процент(стойност, език: str) -> str:
    if стойност is None:
        return "—"
    текст = f"{стойност:.2f}".rstrip("0").rstrip(".")
    return f"{текст}%" if език == "en" else f"{текст.replace('.', ',')} %"


def _площ(стойност, език: str) -> str:
    if стойност is None:
        return "—"
    текст = f"{стойност:.2f}"
    return f"{текст} m²" if език == "en" else f"{текст.replace('.', ',')} m²"


def _от(намерени: int, общо: int, език: str) -> str:
    return i18n.tr("{намерени} от {общо}", език).replace("{намерени}", str(намерени)).replace("{общо}", str(общо))


def render(тяло: bytes, език: str, тестове: int | None, мерки: list[dict] | None = None) -> bytes:
    """Слага измерванията на местата им в страницата (data-acc="…")."""
    t = lambda текст: html.escape(i18n.tr(текст, език))           # noqa: E731
    мерки = sorted(load() if мерки is None else мерки, key=lambda м: str(м.get("date", "")), reverse=True)

    if мерки:
        стаи = sum(int(м.get("rooms_total", 0)) for м in мерки)
        планове = sum(int(м.get("plans", 1)) for м in мерки)
        сводка = (f'<ul class="acc-sum"><li>{t("Измервания")}: <b>{len(мерки)}</b></li>'
                  f'<li>{t("Планове")}: <b>{планове}</b></li><li>{t("Стаи")}: <b>{стаи}</b></li></ul>')
        глава = "".join(f'<th{КЛАС if к else ""}>{t(з)}</th>' for з, к in (
            ("Дата", False), ("Вид", False), ("Планове", True), ("Разпознати стаи", True),
            ("Средна грешка", True), ("Най-голяма", True)))
        редове = []
        for м in мерки:
            бележка = (f"<small>{t('Модел')}: {html.escape(str(м['model']))}</small>" if м.get("model") else "") + (
                f"<small>{t(м['note'])}</small>" if м.get("note") else "")
            клетки = [("Дата", _дата(м.get("date"), език), ""),
                      ("Вид", f'<span class="acc-kind">{t(ВИД[м["kind"]])}</span>{бележка}', ""),
                      ("Планове", str(int(м.get("plans", 1))), "num"),
                      ("Разпознати стаи", _от(int(м.get("rooms_found", 0)), int(м.get("rooms_total", 0)), език), "num"),
                      ("Средна грешка", _процент(м.get("mean_error_pct"), език), "num"),
                      ("Най-голяма", _процент(м.get("max_error_pct"), език), "num")]
            редове.append("<tr>" + "".join(
                f'<td data-label="{t(етикет)}"{КЛАС if клас else ""}>{стойност}</td>'
                for етикет, стойност, клас in клетки) + "</tr>")
        методи = "".join(f"<li><strong>{t(ВИД[вид])}</strong> — {t(метод)}</li>" for вид, метод in
                         {м["kind"]: м.get("method", "") for м in мерки}.items() if метод)
        по_стаи = []
        for м in мерки:
            if not м.get("per_room"):
                continue
            редове_стаи = "".join(
                f'<tr><td data-label="{t("Стая")}">{t(str(с.get("name", "")))}</td>'
                f'<td data-label="{t("Истинска площ")}" class="num">{_площ(с.get("truth_m2"), език)}</td>'
                f'<td data-label="{t("Изчислена площ")}" class="num">{_площ(с.get("area_m2"), език)}</td>'
                f'<td data-label="{t("Грешка")}" class="num">'
                f'{t("не е разпозната") if с.get("error_pct") is None else _процент(с["error_pct"], език)}</td></tr>'
                for с in м["per_room"])
            източник = f" · <code>{html.escape(str(м['truth']))}</code>" if м.get("truth") else ""
            по_стаи.append(
                f'<h3>{_дата(м.get("date"), език)} · {t(ВИД[м["kind"]])}{източник}</h3>'
                f'<table class="table"><thead><tr><th>{t("Стая")}</th><th class="num">{t("Истинска площ")}</th>'
                f'<th class="num">{t("Изчислена площ")}</th><th class="num">{t("Грешка")}</th></tr></thead>'
                f"<tbody>{редове_стаи}</tbody></table>")
        таблица = (сводка + f'<table class="table acc"><thead><tr>{глава}</tr></thead><tbody>{"".join(редове)}</tbody></table>'
                   + (f'<ul class="acc-methods">{методи}</ul>' if методи else "")
                   + (f'<details class="acc-rooms"><summary>{t("Площите по стаи")}</summary>{"".join(по_стаи)}</details>'
                      if по_стаи else ""))
        последно = f'{t("Последно измерване")}: <time datetime="{html.escape(str(мерки[0].get("date")))}">' \
                   f'{_дата(мерки[0].get("date"), език)}</time>'
    else:
        таблица = f"<p>{t('Още няма записани измервания.')}</p>"
        последно = t("Още няма записани измервания.")

    истински = "" if any(м["kind"] == "real" for м in мерки) else (
        f'<p class="note">{t("Още няма записано измерване върху истински чертеж. Затова тук няма число за снимки и сканове на реални планове — то ще се появи в таблицата, когато бъде измерено.")}</p>')
    тест = "" if not тестове else " " + t("В тази версия са {брой}.").replace("{брой}", f"<b>{int(тестове)}</b>")

    части = {"table": таблица, "last": последно, "real": истински, "tests": тест}

    def сложи(m: re.Match) -> bytes:
        return m.group(1) + части[m.group(3).decode()].encode("utf-8") + m.group(4)

    return re.sub(rb'(<(div|p|span)\b[^>]*\bdata-acc="(table|last|real|tests)"[^>]*>).*?(</\2>)',
                  сложи, тяло, flags=re.S)
