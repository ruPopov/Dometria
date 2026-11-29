#!/usr/bin/env python3
"""Dometria като уеб приложение.

    python server.py                 # http://127.0.0.1:8000
    python server.py --port 8080 --no-open
    python server.py --host 0.0.0.0 --port 8090 --no-open --dev   # домашният сървър

Сайтът (`web/`) и огледът (`viewer/`) са статични страници; тук е онова,
което те не могат сами: данните от каталога и модела, качването на
чертеж и опашката, която го превръща в обзаведен 3D апартамент — със
същия код като `read.py` и `build.py`.

Само стандартната библиотека, както и досега: `http.server` е достатъчен
за приложение с един потребител на собствения си компютър. Затова по
подразбиране слуша само на 127.0.0.1 — навън не се вижда; на домашния
сървър се пуска с `--host 0.0.0.0` и се вижда в домашната мрежа.

Адреси:

    /                   началната страница
    /upload             „Започни с план" (иска профил — иначе към /login)
    /login              вход и регистрация: имейл или Google
    /privacy            политиката за поверителност (нужна за входа с Google)
    /catalog            каталогът
    /viewer             огледът на демо апартамента
    /materials, /lighting — огледът, отворен на съответния раздел
    /demo/…             построеното демо (out/demo)
    /plans/<id>/…       построено от качен чертеж (out/web/<id>)
    /api/site           числата и стиловете за началната страница
    /api/catalogue      всички потвърдени продукти
    /api/pricing        плановете (data/pricing.json) — за цените на началната страница
    /api/billing/…      плащането през Creem: checkout, confirm, portal (POST), webhook (от Creem), status
    /api/plans          POST: качване на чертеж (с профил)
    /api/auth/…         профилът: me, providers, check, register, login, logout;
                        забравена парола — forgot (писмо), reset (GET ?t= проверка, POST нова парола)
    /auth/google        входът през Google и връщането оттам
    /auth/discord       входът през Discord и връщането оттам
    /api/plans/<id>     състоянието на обработката
    /api/my/plans/<id>/reports  докладите за клиента (core/report.py): GET — списък; POST — нов
                        (от огледа); POST …/reports/<знак>/delete — изтрива го и линкът спира
    /r/<знак>           споделеният доклад (web/report.html); /api/reports/<знак> — данните му
    /api/my/plans       таблото: плановете на влезлия профил; POST …/<id>/delete, retry, cancel
    /api/my/plans/<id>/review   проверката на разчетения план (core/review.py): GET — чертежът и
                        разпознатото; POST review (запиши), review-check (само провери),
                        review-reset (върни разчетеното), confirm (потвърди → 3D модел)
    /discord            верификацията в Discord (линкът от бота); GET /api/discord/preview — кой Discord профил;
                        POST /api/discord/verify — ролята по плана
    admin.<домейна>     админ панелът (core/admin_web.py, web/admin)
    mail.<домейна>      пощата support@ (core/mail_web.py, core/webmail.py, web/mail)
    studio.<домейна>    Dometria Studio — вносът на продукти по адрес (core/studio_web.py, web/studio)
    links.<домейна>     всички връзки — сайтът, Discord, мрежите (web/links.html; същото е и на /links)
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.server
import io
import json
import mimetypes
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
OUT = ROOT / "out"
DEMO_PLAN = ROOT / "samples" / "demo_apartment" / "plan.json"
DEMO_DIR = OUT / "demo_apartment"
PLANS_DIR = OUT / "web"
RENDERS = WEB / "assets" / "renders"
QA = ROOT / "docs" / "visual-qa"          # кадрите „преди/след" от едни и същи камери
VIEWER = ROOT / "viewer"

МАКС_ЧЕРТЕЖ = 15 * 1024 * 1024          # 15 MB — снимка от телефон е 3–6 MB
МАКС_AI_ЗАЯВКА = 40 * 1024 * 1024       # фотореалистичният изглед: кадър до 4K + маска, в base64
РАЗШИРЕНИЕ = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
ИД = re.compile(r"^[0-9a-f]{12}$")

mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("model/gltf+json", ".gltf")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/webp", ".webp")

СТРАНИЦИ = {"/": "index.html", "/upload": "upload.html", "/catalog": "catalog.html", "/login": "login.html",
            "/privacy": "privacy.html", "/terms": "terms.html", "/checkout": "checkout.html", "/discord": "discord.html",
            "/reset": "reset.html", "/tochnost": "tochnost.html", "/cookies": "cookies.html",
            # страниците за търсенията (core/seo.py)
            "/3d-ot-chertezh": "3d-ot-chertezh.html", "/obzavezhdane": "obzavezhdane.html",
            "/za-brokeri": "za-brokeri.html",
            # скенерът за дома през камерата на телефона (core/scan.py)
            "/scan": "scan.html",
            # всички връзки (сайтът, Discord, мрежите) — и на links.<домейна>
            "/links": "links.html"}
САМО_С_ПРОФИЛ = {"/upload", "/checkout", "/discord", "/scan"}
ПРЕНАСОЧВАНИЯ = {
    "/viewer": "/demo/viewer.html",
    "/styles": "/#stilove",
    "/materials": "/demo/viewer.html?tab=materials",
    "/lighting": "/demo/viewer.html?time=night&tab=light",
    "/pricing": "/#ceni",
}
# Таблото може да е на свой поддомейн (ARCHISTUDIO_APP_URL, например
# app.dometria.app): страниците му са там, а тези на сайта — на
# ARCHISTUDIO_PUBLIC_URL. По друг адрес (домашната мрежа) всичко е на едно място.
ТАБЛОТО = ("/upload", "/login", "/reset", "/checkout", "/plans", "/auth", "/discord", "/scan")
САЙТЪТ = {"/catalog", "/privacy", "/terms", "/tochnost", "/cookies", "/3d-ot-chertezh", "/obzavezhdane",
          "/za-brokeri", "/links", *ПРЕНАСОЧВАНИЯ}
# Страницата с връзките на свой поддомейн (за профилите в мрежите): links.<домейна>/ е /links,
# а другите страници оттам водят към сайта. Записът в DNS и Apache е като за studio.
ВРЪЗКИ_ПОДДОМЕЙН = "links"


# --- обработката на чертеж -----------------------------------------------------

# Разчитането при претоварен Gemini (503, лимит в минута): (модел, пауза преди
# опита в секунди). None — основният модел (ARCHISTUDIO_MODEL, иначе
# gemini-3.5-flash); после резервните — други Flash версии, които този ключ
# вижда. Модел, който Google вече не дава (404), се прескача до края.
# Проверено на 07.10.2026: 2.5-flash е спрян за нови ключове (404), а 3.5 и
# 3.8 бяха претоварени, докато 3.6 и 3.7 отговаряха.
СТИЛОВЕ = ("modern", "nordic", "classic")
ПЛАТЕН_КЛЮЧ = "GEMINI_API_KEY_PAID"     # в .env; докато го няма — и платените ползват безплатния


def auth_plan(номер: int | None) -> str | None:
    from core import auth

    return auth.usage(номер)["plan"] if номер is not None else None


def discord_linked(номер: int | None) -> bool:
    """Вързан ли е профилът с Discord сървъра — за поканата в таблото."""
    from core import discord

    return discord.is_linked(номер)


def ключ_за(платен: bool) -> str | None:
    """Платените планове — с платения ключ на Gemini; безплатният — с този от .env."""
    import os

    from providers.base import load_dotenv

    load_dotenv()
    return (os.environ.get(ПЛАТЕН_КЛЮЧ) or None) if платен else None


РЕЗЕРВНИ_МОДЕЛИ = ["gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.8-flash"]
ОПИТИ_GEMINI = [(None, 0), (None, 10), *((м, 0) for м in РЕЗЕРВНИ_МОДЕЛИ), (None, 30), (РЕЗЕРВНИ_МОДЕЛИ[0], 30)]

# Платените планове (платения ключ): Gemini 3.8 Flash с мислене „medium“ —
# по-внимателно разчитане на стените и размерите; при претоварване — 3.7 и 3.6.
ПЛАТЕН_МОДЕЛ, ПЛАТЕНО_МИСЛЕНЕ = "gemini-3.8-flash", "medium"
ОПИТИ_ПЛАТЕН = [(ПЛАТЕН_МОДЕЛ, 0), (ПЛАТЕН_МОДЕЛ, 10), ("gemini-3.7-flash", 0), ("gemini-3.6-flash", 0),
                (ПЛАТЕН_МОДЕЛ, 30), ("gemini-3.7-flash", 30)]

ЕТАПИ = {
    "чака": "Чака своя ред",
    "разчитане": "Gemini разчита чертежа",
    "план": "Смята мащаба и помещенията",
    "преглед": "Чака вашата проверка на плана",
    "строеж": "Строи 3D модела и го обзавежда",
    "готово": "Готово",
    "грешка": "Не стана",
    "спряно": "Спряно",
}
КРАЙНИ = ("готово", "грешка", "спряно")
# планът чака човека: нищо не работи по него — може да се трие като готовите
БЕЗ_РАБОТА = (*КРАЙНИ, "преглед")


class _Спряно(Exception):
    """Потребителят спря обработката — работникът я изоставя на следващата проверка."""


@dataclass
class Работа:
    id: str
    име: str
    площ: float | None = None
    подсказка: str = ""
    етап: str = "чака"
    създадена: float = field(default_factory=time.time)
    грешка: str | None = None
    вид_грешка: str | None = None
    съвет: str | None = None
    резултат: dict | None = None

    def като_речник(self) -> dict:
        данни = asdict(self)
        return {
            "id": self.id, "name": self.име, "stage": self.етап,
            "stage_text": ЕТАПИ.get(self.етап, self.етап),
            "done": self.етап in КРАЙНИ,
            "error": self.грешка, "error_kind": self.вид_грешка, "advice": self.съвет,
            "result": self.резултат, "created": данни["създадена"], "failed_at": self.спряла,
            "image": f"/plans/{self.id}/{self.вход_име}" if self.вход_име else None,
            "note": self.бележка,
            "input": {"area_m2": self.площ, "ceiling_mm": self.таван_mm, "hint": self.подсказка,
                      "styles": self.стилове, "budget_eur": self.бюджет},
        }

    вход_име: str | None = None
    спряла: str | None = None           # на кой етап е спряла, ако е с грешка
    собственик: int | None = None       # номерът на профила, който го е качил (не излиза навън)
    бележка: str | None = None          # „Gemini е претоварен — нов опит след 30 с"
    таван_mm: float | None = None       # височината на тавана, ако е въведена при качването
    стилове: list | None = None         # кои стилове се строят; None — и трите (платените планове)
    бюджет: float | None = None         # бюджетът за обзавеждане в евро; None — без ограничение
    платен: bool = False                # платен план — платеният ключ за Gemini (GEMINI_API_KEY_PAID)
    спряна: bool = False                # потребителят я спря
    потвърден: bool = False             # човекът провери плана — следва строежът от plan.json

    @property
    def папка(self) -> Path:
        return PLANS_DIR / self.id

    def запиши(self) -> None:
        # през временен файл: таблото чете състоянието, докато работникът пише
        self.папка.mkdir(parents=True, exist_ok=True)
        временен = self.папка / f"status.{threading.get_ident()}.tmp"
        временен.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        временен.replace(self.папка / "status.json")

    @classmethod
    def прочети(cls, ид: str) -> "Работа | None":
        try:
            данни = json.loads((PLANS_DIR / ид / "status.json").read_text(encoding="utf-8"))
            return cls(**данни)
        except (OSError, ValueError, TypeError):
            return None


def обработи(работа: Работа) -> None:
    """Чертеж → план → 3D модел. Всяка грешка става съобщение, не срив."""
    from build import build_output
    from core.geometry import detect_rooms
    from core.plan_reader import read_plan
    from providers.base import СЪВЕТ, ProviderError, get_provider

    вход = работа.папка / работа.вход_име if работа.вход_име else None    # сканирането няма чертеж

    def провери() -> None:
        if работа.спряна:
            raise _Спряно

    def смени(етап: str) -> None:
        провери()                       # спряна — нищо повече не се записва
        работа.етап = етап
        работа.запиши()

    def изчакай(секунди: float) -> None:
        край = time.monotonic() + секунди
        while time.monotonic() < край:
            провери()
            time.sleep(0.25)

    def докато_върви(задача):
        """Заявката към Gemini — в отделна нишка, за да може да се спре веднага;
        отговорът ѝ след спирането просто не се ползва."""
        резултат: dict = {}

        def върви():
            try:
                резултат["стойност"] = задача()
            except BaseException as error:
                резултат["грешка"] = error

        нишка = threading.Thread(target=върви, daemon=True)
        нишка.start()
        while нишка.is_alive():
            провери()
            нишка.join(0.25)
        провери()
        if "грешка" in резултат:
            raise резултат["грешка"]
        return резултат["стойност"]

    def неуспех(текст: str, вид: str, съвет: str | None) -> None:
        if работа.спряна:
            return
        работа.грешка, работа.вид_грешка, работа.съвет = текст, вид, съвет
        работа.спряла = работа.етап
        смени("грешка")

    def строеж() -> None:
        """След проверката от човека: 3D моделът от plan.json, както го е потвърдил."""
        from core import review
        from core.schema import Project

        try:
            project = Project.model_validate_json((работа.папка / "plan.json").read_text(encoding="utf-8"))
            project = project.model_copy(update={"name": работа.име})
            стаи = detect_rooms(project)
        except (OSError, ValueError) as error:
            неуспех(f"Планът не става за 3D: {error}", "plan",
                    "Отворете „Провери плана“, поправете помещенията и потвърдете отново.")
            return
        бележки, мащаб = review.warnings_and_calibration(работа.папка)
        смени("строеж")
        дневник = io.StringIO()
        with contextlib.redirect_stdout(дневник):
            build_output(project, работа.папка, furnish=True, wanted_styles=работа.стилове,
                         budget=работа.бюджет, scanned=сканирани_мебели(работа.папка))
        (работа.папка / "build.log").write_text(дневник.getvalue(), encoding="utf-8")
        провери()

        модел = json.loads((работа.папка / "model.json").read_text(encoding="utf-8"))
        работа.резултат = {
            "rooms": [{"name": r.name, "area_m2": round(r.area_m2, 2)} for r in стаи],
            "area_m2": round(sum(r.area_m2 for r in стаи), 2),
            "walls": len(project.walls), "openings": len(project.openings),
            "scale": мащаб,
            "warnings": бележки,
            "reviewed": json.loads((работа.папка / "review.json").read_text(encoding="utf-8")).get("edited", False),
            "styles": [{"id": име, "total_eur": стил["total"].get("total_eur"),
                        "items": стил["total"].get("total_items")}
                       for име, стил in (модел.get("styles") or {}).items()],
            "viewer": f"/plans/{работа.id}/viewer.html",
        }
        смени("готово")

    try:
        if работа.потвърден:
            строеж()
            return
        смени("разчитане")
        raw = None
        спрени: set = set()                             # модели, които Google вече не дава (404)
        опити = ОПИТИ_ПЛАТЕН if работа.платен else ОПИТИ_GEMINI
        for номер, (модел, пауза) in enumerate(опити):
            if модел in спрени:
                continue
            if пауза:
                работа.бележка = f"Gemini е претоварен — нов опит след {пауза} с"
                провери()
                работа.запиши()
                изчакай(пауза)
            try:
                ключ = ключ_за(работа.платен)
                доставчик = get_provider("google", **({"model": модел} if модел else {}),
                                         **({"api_key": ключ} if ключ else {}),
                                         **({"thinking": ПЛАТЕНО_МИСЛЕНЕ} if работа.платен else {}))
                доставчик.retry_delays = ()             # паузите са тук, с бележка за таблото
                raw = докато_върви(lambda: доставчик.read_plan([вход], hint=работа.подсказка))
                break
            except ProviderError as error:
                if error.kind == "model":
                    спрени.add(модел)
                следващ = next((о for о in опити[номер + 1:] if о[0] not in спрени), None)
                if (error.temporary or error.kind == "model") and следващ:
                    if следващ[0] != модел and not следващ[1]:
                        работа.бележка = "Gemini е претоварен — пробваме с друг модел"
                        провери()
                        работа.запиши()
                    continue
                работа.бележка = None
                неуспех(str(error), error.kind, СЪВЕТ.get(error.kind))
                return
        работа.бележка = None
        (работа.папка / "raw-plan.json").write_text(raw.model_dump_json(indent=2),
                                                     encoding="utf-8")

        смени("план")
        бележки_стени: list[str] = []
        try:
            from core.wall_trace import trace_walls

            raw, бележки_стени = trace_walls(raw, вход)
            (работа.папка / "traced-plan.json").write_text(raw.model_dump_json(indent=2), encoding="utf-8")
        except Exception as error:          # уточняването е помощ, не условие
            бележки_стени = [f"стените не са уточнени по картинката ({type(error).__name__})"]
        if работа.таван_mm and raw.ceiling_mm is None:
            raw = raw.model_copy(update={"ceiling_mm": работа.таван_mm})
        try:
            прочетено = read_plan(raw, known_area_m2=работа.площ)
            прочетено.warnings[:0] = бележки_стени
            from core.geometry import shared_faces
            for група in shared_faces(прочетено.project):
                прочетено.warnings.append("стените между " + ", ".join(група) +
                                          " не се затварят — площта им е разделена приблизително")
            project = прочетено.project.model_copy(update={"name": работа.име})
            стаи = detect_rooms(project)
        except ValueError as error:
            неуспех(f"От прочетеното не става план: {error}", "plan",
                    "Добави известната площ на жилището или подсказка и опитай пак.")
            return
        # разчетеното чака човека: plan-read.json остава непокътнат, plan.json е
        # неговото копие, което таблото поправя (core/review.py); строежът — след „Потвърди“
        from core import review

        калибриране = прочетено.calibration
        review.save_reading(работа.папка, project, калибриране.mm_per_px, прочетено.origin_px, прочетено.warnings,
                            {"method": калибриране.method, "mm_per_px": round(калибриране.mm_per_px, 3),
                             "used": len(калибриране.used), "rejected": len(калибриране.rejected)},
                            работа.вход_име)
        работа.резултат = {"rooms": [{"name": r.name, "area_m2": round(r.area_m2, 2)} for r in стаи],
                           "area_m2": round(sum(r.area_m2 for r in стаи), 2),
                           "walls": len(project.walls), "openings": len(project.openings)}
        смени("преглед")
    except _Спряно:
        return                          # състоянието „спряно" вече е записано
    except Exception as error:          # последната защита: съобщение, не мълчание
        (работа.папка / "error.log").write_text(repr(error), encoding="utf-8")
        неуспех(f"Неочаквана грешка при обработката: {type(error).__name__}: {error}",
                "other", "Опитай пак; ако се повтаря, прати чертежа за преглед.")


def сканирани_мебели(папка: Path):
    """Мебелите от сканирането (core/scan.py) — както са в дома; None, ако планът е от чертеж."""
    from core.furnish import Placement

    try:
        редове = json.loads((папка / "scan-furniture.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return [(Placement(item_id=р["item_id"], room_id=р["room_id"], style="scan", centre_mm=tuple(р["centre_mm"]),
                       rotation_deg=р["rotation_deg"], scale_x=р["scale_x"], scale_z=р["scale_z"]), р["info"])
            for р in редове]


class Опашка:
    """Един работник: безплатният Gemini не обича едновременни заявки."""

    def __init__(self):
        self.работи: dict[str, Работа] = {}
        self._опашка: queue.Queue[Работа] = queue.Queue()
        threading.Thread(target=self._работи, daemon=True).start()

    def добави(self, работа: Работа) -> None:
        self.работи[работа.id] = работа
        работа.запиши()
        self._опашка.put(работа)

    def вземи(self, ид: str) -> Работа | None:
        return self.работи.get(ид) or Работа.прочети(ид)

    def забрави(self, ид: str) -> None:
        self.работи.pop(ид, None)

    def _работи(self) -> None:
        while True:
            работа = self._опашка.get()
            if not работа.спряна:
                обработи(работа)


# --- данните --------------------------------------------------------------------

class Данни:
    """Каталогът и броят тестове — прочетени веднъж, освежени при промяна."""

    def __init__(self, брой_тестове: bool = True):
        self._каталог = None
        self._време = None
        self.тестове: int | None = None
        if брой_тестове:
            threading.Thread(target=self._преброй_тестовете, daemon=True).start()

    def каталог(self):
        from core.catalogue import CATALOGUE_PATH, load

        време = CATALOGUE_PATH.stat().st_mtime
        if self._каталог is None or време != self._време:
            self._каталог, self._време = load(), време
        return self._каталог

    def _преброй_тестовете(self) -> None:
        """Броят тестове се брои, не се пише: pytest ги събира и казва колко са."""
        try:
            изход = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q"],
                                   cwd=ROOT, capture_output=True, text=True, timeout=120)
            намерено = re.search(r"(\d+) tests? collected", изход.stdout)
            self.тестове = int(намерено.group(1)) if намерено else None
        except (OSError, subprocess.TimeoutExpired):
            self.тестове = None


def осигури_демото() -> None:
    """Демо апартаментът трябва да е построен — сайтът показва неговите данни."""
    if (DEMO_DIR / "model.json").exists():
        return
    from build import build_output
    from core.schema import Project

    project = Project.model_validate(json.loads(DEMO_PLAN.read_text(encoding="utf-8")))
    with contextlib.redirect_stdout(io.StringIO()):
        build_output(project, DEMO_DIR, furnish=True)


# --- HTTP -----------------------------------------------------------------------

def в_папката(основа: Path, път: str) -> Path | None:
    """Файлът под `основа`, или None — `..` и абсолютни пътища не минават."""
    цел = (основа / unquote(път).lstrip("/")).resolve()
    try:
        цел.relative_to(основа.resolve())
    except ValueError:
        return None
    if цел.is_dir():
        цел = цел / "index.html"
    return цел if цел.is_file() else None


# --- бързо пращане: компресия веднъж, кеш завинаги за версионирани адреси ---
#
# Огледът сваля модела на апартамента и мебелите си всеки път, когато се
# отвори. Без компресия и без кеш това бяха 10–15 MB при всяко отваряне.
# Тук сървърът свива (gzip) текста и моделите веднъж и пази свитото в
# паметта (или чете готовия `.gz` от строежа), а адрес с `?v=` (печатът на
# строежа) браузърът пази и не пита повече — новият строеж има нов печат.
import gzip as _gzip

СВИВАЕМИ = ("text/", "application/json", "application/javascript", "model/gltf",
            "application/octet-stream", "image/svg")
_свити: dict[tuple, bytes] = {}
_свити_байта = 0
СВИТИ_ДО = 400 * 1024 * 1024


def свито(път: Path, тяло: bytes, сведения) -> bytes:
    """Свитото тяло на файла: готовият `.gz` от строежа, или свито сега и
    запомнено (по време на промяна и размер)."""
    global _свити_байта
    готов = път.with_name(път.name + ".gz")
    if готов.exists() and готов.stat().st_mtime_ns >= сведения.st_mtime_ns:
        return готов.read_bytes()
    ключ = (str(път), сведения.st_mtime_ns, сведения.st_size)
    if ключ not in _свити:
        if _свити_байта > СВИТИ_ДО:
            _свити.clear()
            _свити_байта = 0
        _свити[ключ] = _gzip.compress(тяло, compresslevel=6, mtime=0)
        _свити_байта += len(_свити[ключ])
    return _свити[ключ]


# Стиловете и картинките на страниците се теглят с печат (?v=…) и браузърът ги
# пази завинаги — при следващо отваряне не пита за тях; сменен файл — нов печат.
# Печатът на всички е и в отпечатъка на страницата. Скриптовете (модули) — не:
# home.js внася './site.js' без печат и с печат на страницата site.js щеше да
# тръгне два пъти, като два различни модула.
РЕСУРС = re.compile(rb'(\s(?:href|src)=")(/assets/[^"?#{}]+(?<!\.js))((?:#[^"]*)?")')
ПАПКИ_С_РЕСУРСИ = ("", "brand", "fonts", "home", "og", "renders")


def печат_на_ресурсите() -> str:
    h = hashlib.sha1()
    for папка in ПАПКИ_С_РЕСУРСИ:
        for файл in sorted((WEB / "assets" / папка).glob("*.*")):
            с = файл.stat()
            h.update(f"{папка}/{файл.name}:{с.st_mtime_ns}:{с.st_size};".encode())
    return h.hexdigest()[:10]


def с_печат_на_ресурсите(тяло: bytes) -> bytes:
    def един(m):
        файл = в_папката(WEB / "assets", m.group(2).decode()[len("/assets/"):])
        if файл is None:
            return m.group(0)
        с = файл.stat()
        печат = hashlib.sha1(f"{с.st_mtime_ns}:{с.st_size}".encode()).hexdigest()[:10]
        return m.group(1) + m.group(2) + b"?v=" + печат.encode() + m.group(3)
    return РЕСУРС.sub(един, тяло)


def от_изхода(папка: Path, път: str) -> Path | None:
    """Файл от построен апартамент. Огледът (html, js, three.js) се чете от
    `viewer/`, не от копието, което `build.py` оставя до модела — иначе
    старо копие показва стар оглед. `_v/<печат>/…` е файл на огледа с печата
    му в адреса (виж `печат_на_огледа`)."""
    if м := С_ПЕЧАТ.match(път):
        return в_папката(VIEWER, път[м.end():])
    return в_папката(VIEWER, път) or в_папката(папка, път)


# Скриптовете на огледа, three.js и текстурите му се теглят с печат в пътя
# (`_v/<печат>/materials.js`) и браузърът ги пази завинаги — второто отваряне
# не пита сървъра за нито един от тях. Печатът се сменя с всеки сменен файл в
# `viewer/`, а страницата (която носи печата) винаги се проверява.
С_ПЕЧАТ = re.compile(r"^/?_v/[0-9a-f]{8,40}/")


def печат_на_огледа() -> str:
    """Отпечатък на файловете на огледа без страницата — по време и размер."""
    h = hashlib.sha1()
    for файл in sorted(VIEWER.rglob("*")):
        if файл.is_file() and файл.suffix != ".html":
            с = файл.stat()
            h.update(f"{файл.relative_to(VIEWER)}:{с.st_mtime_ns}:{с.st_size};".encode())
    return h.hexdigest()[:12]


def с_печат(тяло: bytes, печат: str) -> bytes:
    """Картата на модулите в страницата сочи към адресите с печат: всеки
    модул под папката на страницата (и вложените му) — `./_v/<печат>/…`;
    стиловете (viewer.css) и главният модул (app.js) — също."""
    v = f"./_v/{печат}/".encode()
    тяло = тяло.replace(b'href="./viewer.css"', b'href="' + v + b'viewer.css"', 1)
    тяло = тяло.replace(b'src="./app.js"', b'src="' + v + b'app.js"', 1)
    return тяло.replace(b'{"imports":{"three":"./lib/three.module.js","three/addons/":"./lib/jsm/"}}',
                        b'{"imports":{"three":"' + v + b'lib/three.module.js","three/addons/":"' + v
                        + b'lib/jsm/","./":"' + v + b'","' + v + b'":"' + v + b'"}}', 1)


def направи_обработчик(данни: Данни, опашка: Опашка, dev: bool = False):
    class Обработчик(http.server.BaseHTTPRequestHandler):
        server_version = "Dometria"

        def log_message(self, fmt, *args):     # само грешките — тихо като build.py
            if args and str(args[1])[:1] in "45":
                sys.stderr.write(f"  {self.command} {self.path} → {args[1]}\n")

        # --- отговори
        def _език(self) -> str:
            """en (по подразбиране) или bg — от ?lang=…, после от бисквитката.
            Страницата с връзките (/links, links.<домейна>) е на български, ако няма избор."""
            from core import i18n

            адрес = urlparse(self.path)
            заявен = parse_qs(адрес.query).get("lang", [None])[0]
            подразбиране = "bg" if адрес.path.rstrip("/") == "/links" else i18n.DEFAULT
            return i18n.pick(self.headers.get("Cookie"), заявен, подразбиране)

        def _json(self, данни_, код: int = 200, сурово: tuple[str, ...] = ()) -> None:
            """„сурово“ — ключовете, които се пращат както са записани (планът в
            проверката: преведени имена на стаи биха се записали обратно)."""
            from core import i18n

            запазени = {к: данни_[к] for к in сурово if isinstance(данни_, dict) and к in данни_}
            данни_ = i18n.translate_json(данни_, self._език())   # текстът — на езика на гледащия
            if запазени:
                данни_ = {**данни_, **запазени}
            тяло = json.dumps(данни_, ensure_ascii=False).encode("utf-8")
            self.send_response(код)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(тяло)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Robots-Tag", "noindex")
            self.end_headers()
            self.wfile.write(тяло)

        def _основа(self) -> str:
            """Адресът на сайта за каноничните връзки: публичният (ARCHISTUDIO_PUBLIC_URL),
            иначе този, на който сме (домашната мрежа, тестовете)."""
            from core import auth

            return auth.site_url() or f"http://{self.headers.get('Host', '127.0.0.1')}"

        def _за_търсачките(self, път: str) -> None:
            """robots.txt за хоста и sitemap.xml (само на сайта) — core/seo.py."""
            from core import admin_web, auth, mail_web, seo, studio_web

            таблото, сайтът = urlparse(auth.app_url()).hostname, urlparse(auth.site_url()).hostname
            if admin_web.is_admin_host(self) or mail_web.is_mail_host(self) or studio_web.is_studio_host(self):
                вид = "closed"
            elif таблото and таблото != сайтът and self._хост() == таблото:
                вид = "app"
            else:
                вид = "site"
            if път == "/sitemap.xml":
                if вид != "site":
                    return self._страница_404()
                тяло, тип = seo.карта(self._основа()), "application/xml; charset=utf-8"
            else:
                тяло, тип = seo.robots(вид, self._основа()).encode("utf-8"), "text/plain; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", тип)
            self.send_header("Content-Length", str(len(тяло)))
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(тяло)

        def _с_числата(self, тяло: bytes, език: str) -> bytes:
            """Броят продукти и магазините — още в страницата, не чак след JS
            (home.js ги попълва по същия начин): за търсачките и без мигане."""
            import html

            from core import i18n
            from core.site import статистика

            брой = статистика(данни.каталог())
            # един магазин може да е записан с две имена („Bauhaus“ и „bauhaus.bg“) — веднъж
            видени: dict[str, str] = {}
            for име in брой["shops"]:
                ключ = re.sub(r"\.(bg|com|eu)$", "", име.lower())
                if ключ not in видени or "." in видени[ключ]:
                    видени[ключ] = име
            магазини = list(видени.values())
            if not магазини:
                return тяло
            списък = (f"{', '.join(магазини[:-1])} {i18n.tr('и', език)} {магазини[-1]}"
                      if len(магазини) > 1 else магазини[0])
            тяло = re.sub(rb'(<span data-bind="products">)[^<]*(</span>)',
                          lambda m: m.group(1) + str(брой["products"]).encode() + m.group(2), тяло)
            return re.sub(rb'(<span data-bind="shops">)[^<]*(</span>)',
                          lambda m: m.group(1) + html.escape(списък).encode("utf-8") + m.group(2), тяло)

        def _към_таблото(self, тяло: bytes) -> bytes:
            """На сайта „Качи чертеж“ и другите връзки към таблото водят направо на
            поддомейна му — без пренасочване през сайта (и за търсачките)."""
            from core import auth

            таблото = auth.app_url()
            хост_т, хост_с = urlparse(таблото).hostname, urlparse(auth.site_url()).hostname
            if not хост_т or not хост_с or хост_т == хост_с or self._хост() != хост_с:
                return тяло
            пътища = "|".join(re.escape(p.lstrip("/")) for p in ТАБЛОТО).encode()
            return re.sub(rb'href="/(' + пътища + rb')((?:[/?#][^"]*)?)"',
                          lambda m: b'href="' + таблото.encode() + b"/" + m.group(1) + m.group(2) + b'"', тяло)

        def _грешка(self, код: int, текст: str) -> None:
            self._json({"error": текст}, код)

        def _пренасочи(self, къде: str, бисквитка: str | None = None, код: int = 302) -> None:
            self.send_response(код)
            self.send_header("Location", къде)
            if бисквитка:
                self.send_header("Set-Cookie", бисквитка)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _клиент(self) -> str:
            """Адресът на човека: зад Apache връзката е от 127.0.0.1, а истинският
            адрес е последният в X-Forwarded-For (него го слага самият Apache).
            Без това ограничението на опитите за вход важеше за всички наведнъж."""
            import ipaddress

            адрес_ = self.client_address[0]
            напред = self.headers.get("X-Forwarded-For", "")
            try:
                отвътре = ipaddress.ip_address(адрес_).is_loopback
            except ValueError:
                отвътре = False
            return напред.split(",")[-1].strip() if отвътре and напред else адрес_

        def _вътрешен(self) -> bool:
            """Инструментите за --dev (кадрите за сайта) — само отвътре:
            заявка направо от домашната мрежа, не през публичния HTTPS адрес
            (Apache отпред добавя X-Forwarded-For)."""
            import ipaddress

            if not dev or self.headers.get("X-Forwarded-For") or self.headers.get("X-Forwarded-Proto"):
                return False
            try:
                адрес_ = ipaddress.ip_address(self.client_address[0])
            except ValueError:
                return False
            return адрес_.is_private or адрес_.is_loopback

        # --- профилът
        def _профил(self) -> dict | None:
            from core import auth

            return auth.user_for(auth.token_from_cookie(self.headers.get("Cookie")))

        def _номер(self) -> int | None:
            from core import auth

            return auth.user_id_for(auth.token_from_cookie(self.headers.get("Cookie")))

        def _плащане(self, път: str) -> None:
            """Creem: страница за плащане, потвърждение след нея, страницата за абонамента и известията."""
            from core import auth, billing

            if път == "/api/billing/webhook":            # от Creem — без сесия, с подпис
                тяло = self._тяло(256 * 1024)
                if тяло is None:
                    return None
                try:
                    какво = billing.handle_webhook(тяло, self.headers.get("creem-signature"))
                except billing.BillingError as error:
                    return self._грешка(error.code, str(error))
                except ValueError:
                    return self._грешка(400, "лошо известие")
                sys.stderr.write(f"  Creem: {какво}\n")
                return self._json({"ok": True})
            if not self._същият_сайт():
                return self._грешка(403, "заявката не е от този сайт")
            номер, профил = self._номер(), self._профил()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            тяло = self._тяло(4 * 1024) if int(self.headers.get("Content-Length") or 0) else b"{}"
            if тяло is None:
                return None
            try:
                данни_ = json.loads(тяло or b"{}")
                if път == "/api/billing/promo":          # промо код: проверка или вземане на плана без плащане
                    from core import promo

                    try:
                        if данни_.get("apply"):
                            return self._json(promo.redeem(номер, str(данни_.get("code", "")), str(данни_.get("plan", "")),
                                                           str(данни_.get("cycle", "month"))))
                        return self._json(promo.check(str(данни_.get("code", "")), str(данни_.get("plan", "")),
                                                      str(данни_.get("cycle", "month")), номер))
                    except promo.PromoError as error:
                        return self._грешка(error.code, str(error))
                if път == "/api/billing/checkout":       # „Плати“ → страницата за плащане на Creem
                    план, период = str(данни_.get("plan", "")), str(данни_.get("cycle", "month"))
                    код = str(данни_.get("code") or "").strip() or None
                    if код:                              # отстъпка: кодът трябва да го има и в Creem → Discounts
                        from core import promo

                        try:
                            if promo.check(код, план, период, номер).get("free"):
                                return self._грешка(400, "С този код планът е безплатен — не е нужно плащане.")
                        except promo.PromoError as error:
                            return self._грешка(error.code, str(error))
                    return self._json({"url": billing.checkout_url(номер, профил["email"], план, период, код)})
                if път == "/api/billing/confirm":        # след връщането — проверка в самия Creem
                    return self._json({"plan": billing.confirm(номер, str(данни_.get("checkout_id", "")))})
                if път == "/api/billing/portal":
                    return self._json({"url": billing.portal_url(номер)})
            except billing.BillingError as error:
                return self._грешка(error.code, str(error))
            except ValueError:
                return self._грешка(400, "лоша заявка")
            return self._грешка(404, "няма такъв адрес")

        def _discord(self) -> None:
            """„Верифицирай“ от /discord — ролята в Discord по плана (core/discord.py)."""
            from core import discord

            if not self._същият_сайт():
                return self._грешка(403, "заявката не е от този сайт")
            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            тяло = self._тяло(4 * 1024)
            if тяло is None:
                return None
            try:
                данни_ = json.loads(тяло)
                if not isinstance(данни_, dict):
                    raise ValueError
                return self._json(discord.verify(номер, данни_.get("t")))
            except discord.DiscordError as error:
                return self._грешка(error.code, str(error))
            except ValueError:
                return self._грешка(400, "лоша заявка")

        def _моите(self) -> None:
            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            планове = []
            for папка in PLANS_DIR.glob("*/status.json") if PLANS_DIR.exists() else []:
                работа = опашка.вземи(папка.parent.name)
                if работа is not None and работа.собственик == номер:
                    планове.append(работа.като_речник())
            планове.sort(key=lambda p: p["created"], reverse=True)
            return self._json({"plans": планове})

        def _спри(self, ид: str) -> None:
            """Спира обработка — веднага за таблото; работникът я изоставя."""
            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            работа = опашка.вземи(ид) if ИД.match(ид) else None
            if работа is None or работа.собственик != номер:
                return self._грешка(404, "няма такъв план")
            if работа.етап in КРАЙНИ:
                return self._грешка(409, "обработката вече е приключила")
            работа.спряна = True
            работа.спряла, работа.етап, работа.бележка = работа.етап, "спряно", None
            работа.запиши()
            return self._json(работа.като_речник())

        def _наново(self, ид: str) -> None:
            """Същият чертеж — наново в опашката (след грешка, напр. претоварен Gemini)."""
            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            работа = опашка.вземи(ид) if ИД.match(ид) else None
            if работа is None or работа.собственик != номер:
                return self._грешка(404, "няма такъв план")
            if работа.етап not in ("грешка", "спряно"):
                return self._грешка(409, "наново може само план, който не е станал или е спрян")
            строеж = работа.потвърден and работа.спряла == "строеж" and (работа.папка / "review.json").exists()
            работа = Работа(**{**asdict(работа), "етап": "чака", "грешка": None, "вид_грешка": None, "съвет": None,
                               "спряла": None, "бележка": None, "резултат": None, "спряна": False,
                               "потвърден": строеж})
            опашка.добави(работа)
            return self._json(работа.като_речник(), 202)

        def _изтрий(self, ид: str) -> None:
            import shutil

            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            работа = опашка.вземи(ид) if ИД.match(ид) else None
            if работа is None or работа.собственик != номер:
                return self._грешка(404, "няма такъв план")
            if работа.етап not in БЕЗ_РАБОТА:
                return self._грешка(409, "планът още се обработва — спрете го или изчакайте")
            shutil.rmtree(работа.папка, ignore_errors=True)
            опашка.забрави(ид)
            return self._json({"deleted": ид})

        # --- фотореалистичният изглед (core/ai_render.py) ---------------------------
        def _ai_работа(self, ид: str) -> tuple[int | None, Работа | None, str | None]:
            """(номер, работа, грешка) — само собственикът, само готов план."""
            номер = self._номер()
            if номер is None:
                return None, None, "влезте в профила си"
            работа = опашка.вземи(ид) if ИД.match(ид or "") else None
            if работа is None or работа.собственик != номер:
                return номер, None, "фотореалистичният изглед е за вашите планове"
            if not (работа.папка / "model.json").exists():
                return номер, None, "планът още не е построен"
            return номер, работа, None

        def _ai_състояние(self, ид: str) -> None:
            from core import ai_render, auth

            номер, работа, грешка = self._ai_работа(ид)
            if работа is None:
                return self._json({"allowed": False, "reason": "login" if номер is None else "owner", "message": грешка})
            брой = auth.ai_render_usage(номер)
            причина = None
            if брой["limit"] <= 0:
                причина = "plan"
            elif брой["used"] >= брой["limit"]:
                причина = "limit"
            elif not ключ_за(True):
                причина = "unavailable"
            return self._json({"allowed": причина is None, "reason": причина, "plan": брой["plan"],
                               "plan_name": брой["plan_name"], "used": брой["used"], "limit": брой["limit"],
                               "resets": брой["resets"], "aspects": list(ai_render.ASPECTS), "size": ai_render.IMAGE_SIZE})

        def _ai_старт(self) -> None:
            from core import ai_render, auth

            тяло = self._тяло(МАКС_AI_ЗАЯВКА)
            if тяло is None:
                return None
            try:
                данни_ = json.loads(тяло)
            except ValueError:
                return self._грешка(400, "заявката не е JSON")
            if not isinstance(данни_, dict):
                return self._грешка(400, "заявката не е JSON")
            номер, работа, грешка = self._ai_работа(str(данни_.get("plan") or ""))
            if работа is None:
                return self._грешка(401 if номер is None else 404, грешка)
            брой = auth.ai_render_usage(номер)
            if брой["limit"] <= 0:
                return self._грешка(402, "Фотореалистичният изглед е за плановете Про и Макс.")
            if брой["used"] + ai_render.JOBS.running_for(номер) >= брой["limit"]:
                return self._грешка(402, f"Използвахте {брой['used']} от {брой['limit']} фотореалистични изгледа "
                                         "за този месец.")
            if ai_render.JOBS.running_for(номер) >= 2:
                return self._грешка(429, "Вече се правят два изгледа — изчакайте единия.")
            ключ = ключ_за(True)
            if not ключ:
                return self._грешка(503, "Услугата за фотореалистичен изглед не е настроена.")
            try:
                кадър, маска, омекотяване, контекст = ai_render.check_request(данни_)
            except ai_render.RenderError as error:
                return self._грешка(error.status, str(error))
            модел = json.loads((работа.папка / "model.json").read_text(encoding="utf-8"))
            ид_задача = ai_render.new_job_id()
            задача = ai_render.Job(id=ид_задача, owner=номер, plan=работа.id, folder=работа.папка / "ai-renders" / ид_задача)
            ai_render.JOBS.start(задача, lambda j: ai_render.run_job(
                j, key=ключ, capture=кадър, mask=маска, feather=омекотяване, context=контекст, model=модел,
                record=lambda: auth.record_ai_render(номер, j.id, работа.id)))
            return self._json({"job": задача.id, "stage": задача.stage}, код=202)

        def _ai_задача(self, ид: str, част: str | None) -> None:
            from core import ai_render

            номер = self._номер()
            задача = ai_render.JOBS.get(ид) if re.fullmatch(r"[0-9a-f]{16}", ид or "") else None
            if номер is None or задача is None or задача.owner != номер:
                return self._грешка(404, "няма такъв изглед")
            if част is None:
                return self._json({"job": задача.id, "stage": задача.stage, "status": задача.status,
                                   "error": задача.error, "model": задача.model,
                                   "result": f"/api/render/realistic/{задача.id}/result.jpg" if задача.status == "done" else None,
                                   "elapsed": round((задача.finished or time.time()) - задача.created, 1)})
            if част != "result.jpg" or задача.status != "done":
                return self._грешка(404, "няма такъв изглед")
            тяло = (задача.folder / "result.jpg").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(тяло)))
            self.send_header("Cache-Control", "private, max-age=86400")
            self.send_header("Content-Disposition", f'inline; filename="dometria-realistic-{задача.id}.jpg"')
            self.end_headers()
            self.wfile.write(тяло)

        def _проверка(self, ид: str, действие: str) -> None:
            """Проверката на разчетения план (core/review.py) — само собственикът.

            GET — чертежът и разпознатото; review — запиши; review-check — само
            провери, без запис; review-reset — върни разчетеното; confirm — запиши
            (ако е подаден план) и пусни строежа. Записва се само при тези действия."""
            from core import review

            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            работа = опашка.вземи(ид) if ИД.match(ид) else None
            if работа is None or работа.собственик != номер:
                return self._грешка(404, "няма такъв план")
            if not (работа.папка / "review.json").exists():
                return self._грешка(404, "този план няма разчитане за проверка")
            try:
                if действие == "get":
                    отговор = review.load(работа.папка)
                    отговор["stage"], отговор["editable"] = работа.етап, работа.етап == "преглед"
                    отговор["image"] = f"/plans/{работа.id}/{работа.вход_име}"
                    return self._json(отговор, сурово=("plan", "image"))
                if работа.етап != "преглед":
                    return self._грешка(409, "планът вече е потвърден — проверката е само за гледане")
                if действие == "review-reset":
                    return self._json(review.reset(работа.папка), сурово=("plan",))
                тяло = self._тяло(512 * 1024) if int(self.headers.get("Content-Length") or 0) else b"{}"
                if тяло is None:
                    return None
                try:
                    данни_ = json.loads(тяло)
                    if not isinstance(данни_, dict):
                        raise ValueError
                except ValueError:
                    return self._грешка(400, "лоша заявка")
                мащаб = данни_.get("mm_per_px")
                if мащаб is not None:
                    try:
                        мащаб = float(мащаб)
                        if not 0.01 <= мащаб <= 1000:
                            raise ValueError
                    except (TypeError, ValueError):
                        return self._грешка(400, "лош мащаб")
                план = review.parse(данни_["plan"], работа.име) if "plan" in данни_ else None
                if действие == "review-check":
                    if план is None:
                        return self._грешка(400, "няма план за проверка")
                    план = review.normalize(план)
                    return self._json({"check": review.check(план)})
                if действие == "review":
                    if план is None:
                        return self._грешка(400, "няма план за запис")
                    return self._json(review.save(работа.папка, план, мащаб), сурово=("plan",))
                # confirm
                if план is not None:
                    review.save(работа.папка, план, мащаб)
                from core.schema import Project

                текущ = Project.model_validate_json((работа.папка / "plan.json").read_text(encoding="utf-8"))
                проверка = review.check(текущ)
                if not проверка["ok"]:
                    return self._json({"error": "Планът още има нещо за поправяне — вижте списъка.",
                                       "check": проверка}, 422)
                работа.потвърден = True
                работа.етап = "чака"
                опашка.добави(работа)
                return self._json(работа.като_речник(), 202)
            except review.ReviewError as error:
                return self._грешка(400, str(error))

        def _доклади(self, ид: str, действие: str, знак: str | None = None) -> None:
            """Докладите на един план — само собственикът създава, вижда списъка и трие."""
            import base64

            from core import report

            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си, за да създадете доклад")
            работа = опашка.вземи(ид) if ИД.match(ид) else None
            if работа is None or работа.собственик != номер:
                return self._грешка(404, "няма такъв план")
            if действие == "list":
                return self._json({"reports": report.listing(работа.папка)})
            if действие == "delete":
                if not report.delete(работа.папка, знак or ""):
                    return self._грешка(404, "няма такъв доклад")
                return self._json({"deleted": знак})
            if работа.етап != "готово":
                return self._грешка(409, "докладът е за готов план с 3D модел")
            тяло = self._тяло(16 * 1024 * 1024)
            if тяло is None:
                return None
            try:
                данни_ = json.loads(тяло)
                if not isinstance(данни_, dict):
                    raise ValueError
                кадри = []
                for кадър in (данни_.get("shots") or [])[:report.МАКС_КАДРИ + 1]:
                    if not isinstance(кадър, str) or not кадър.startswith("data:image/jpeg;base64,"):
                        raise ValueError
                    кадри.append(base64.b64decode(кадър.split(",", 1)[1], validate=True))
                данни_["shots"] = кадри
            except ValueError:
                return self._грешка(400, "лоша заявка")
            from core.catalogue import custom_categories
            from core.site import ВИДОВЕ

            видове = ВИДОВЕ | {k: v.get("name", k) for k, v in custom_categories().items()}
            try:
                създаден = report.create(работа.папка, данни_, данни.каталог(), видове, self._език())
            except report.ReportError as error:
                return self._грешка(error.code, str(error))
            return self._json({**създаден, "url": f"/r/{създаден['token']}"}, 201)

        def _споделен_доклад(self, път: str) -> None:
            """/r/<знак> — страницата; /r/<знак>/shot-N.jpg, plan.svg — файловете; /api/reports/<знак> — данните."""
            from core import report

            if път.startswith("/api/reports/"):
                папка = report.find(PLANS_DIR, път.rsplit("/", 1)[-1])
                if папка is None:
                    return self._грешка(404, "няма такъв доклад — може да е изтрит")
                return self._json(report.load(папка))
            части = път.split("/")
            папка = report.find(PLANS_DIR, части[2]) if len(части) >= 3 else None
            if папка is None:
                return self._страница_404()
            if len(части) == 3:
                return self._файл(WEB / "report.html")
            if len(части) == 4 and re.fullmatch(r"shot-[1-4]\.jpg|plan\.svg", части[3]):
                return self._файл(папка / части[3])
            return self._страница_404()

        def _защитена(self) -> bool:
            """Дошла ли е заявката по HTTPS (през Apache отпред). Бисквитката е
            Secure само тогава — иначе по http://192.168.100.74:8090 браузърът
            я изхвърля и входът не държи."""
            return self.headers.get("X-Forwarded-Proto") == "https"

        def _хост(self) -> str:
            return self.headers.get("Host", "").split(":")[0].lower()

        def _на_връзките(self) -> bool:
            """Заявката е за links.<домейна> (ВРЪЗКИ_ПОДДОМЕЙН)."""
            from core import auth

            сайт = urlparse(auth.site_url()).hostname
            return bool(сайт) and self._хост() == f"{ВРЪЗКИ_ПОДДОМЕЙН}.{сайт}"

        def _домейн(self) -> str | None:
            """Домейнът на бисквитката, ако таблото е на поддомейн на сайта."""
            from core import auth

            return auth.cookie_domain(self._хост())

        def _изчисти(self) -> list[str]:
            """Изходът трие бисквитката за целия домейн и тази само за адреса
            (от вход, преди таблото да е на поддомейн)."""
            from core import auth

            домейн = self._домейн()
            return [auth.clear_cookie(self._защитена(), домейн)] + ([auth.clear_cookie(self._защитена())] if домейн else [])

        def _езикът(self, език: str) -> list[str]:
            """Бисквитката за езика — за целия домейн, ако таблото е на поддомейн
            (изборът на сайта важи и в таблото); старата само за адреса се трие,
            иначе браузърът праща нея първа."""
            from core import i18n

            домейн = self._домейн()
            бисквитка = f"{i18n.COOKIE}={език}; Path=/; Max-Age=31536000; SameSite=Lax"
            if not домейн:
                return [бисквитка]
            return [f"{i18n.COOKIE}=; Path=/; Max-Age=0; SameSite=Lax", f"{бисквитка}; Domain={домейн}"]

        def _стаите_на_плана(self, ид: str) -> None:
            """Стаите на готов план — за „Добави в апартамента“ от каталога. Каталогът
            е на сайта, а /plans/… е на таблото (друг поддомейн) — затова през API."""
            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            работа = опашка.вземи(ид)
            if работа is None or работа.собственик != номер:
                return self._грешка(404, "няма такъв план")
            try:
                модел = json.loads((PLANS_DIR / ид / "model.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return self._грешка(409, "планът още няма 3D модел")
            return self._json({"rooms": [{"id": r.get("id"), "name": r.get("name"), "area_m2": r.get("area_m2")}
                                         for r in модел.get("rooms", []) if r.get("id")]})

        def _любими(self) -> None:
            """Добавя или маха любими продукти на вписания човек."""
            from core import favourites

            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            тяло = self._тяло(16384)
            if тяло is None:
                return
            try:
                заявка_ = json.loads(тяло)
                известни = {i.id for i in данни.каталог().items if i.confirmed and i.built}
                списък = favourites.промени(номер, заявка_.get("items"), bool(заявка_.get("on", True)), известни)
            except (favourites.FavouriteError, ValueError, AttributeError) as грешка:
                return self._грешка(400, str(грешка) or "лоша заявка")
            return self._json({"items": списък})

        def _съгласие(self) -> None:
            """Изборът за бисквитките: записва се (core/consent.py) и се връща
            като подписана бисквитка за целия домейн."""
            from core import consent

            тяло = self._тяло(4096)
            if тяло is None:
                return
            try:
                стойност, състояние = consent.record(json.loads(тяло or b"{}"))
            except (consent.ConsentError, json.JSONDecodeError, UnicodeDecodeError) as грешка:
                return self._грешка(400, str(грешка))
            домейн, защитена = self._домейн(), self._защитена()
            отговор = json.dumps({"ok": True, "consent": състояние}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(отговор)))
            self.send_header("Cache-Control", "no-store")
            if домейн:                                   # старата само за адреса — да не засенчва новата
                self.send_header("Set-Cookie", consent.clear(защитена))
            self.send_header("Set-Cookie", consent.cookie(стойност, защитена, домейн))
            self.end_headers()
            self.wfile.write(отговор)

        def _подменено_съгласие(self) -> list[str]:
            """Бисквитката за съгласието е с чужд подпис — трие се и банерът пита отново."""
            from core import consent

            if not consent.tampered(self.headers.get("Cookie")):
                return []
            домейн, защитена = self._домейн(), self._защитена()
            return [consent.clear(защитена)] + ([consent.clear(защитена, домейн)] if домейн else [])

        def _csp(self, страница: Path | None = None) -> str:
            """Страниците на сайта зареждат само наши скриптове, снимки и шрифтове —
            чужд скрипт не може да тръгне, дори някой код да го добави по-късно.
            Стиловете в атрибутите (style="…") остават позволени. Картата на
            модулите (importmap) в страницата е позволена по отпечатъка си."""
            import base64

            from core import auth

            свои = " ".join(dict.fromkeys(["'self'", *(f"{urlparse(u).scheme}://{urlparse(u).netloc}"
                                                      for u in (auth.site_url(), auth.app_url()) if u)]))
            отпечатъци = ""
            if страница is not None:
                for карта in re.findall(r'<script type="importmap">(.*?)</script>', страница.read_text(encoding="utf-8"), re.S):
                    отпечатъци += " 'sha256-" + base64.b64encode(hashlib.sha256(карта.encode()).digest()).decode() + "'"
            return (f"default-src 'self'; script-src 'self'{отпечатъци}; style-src 'self' 'unsafe-inline'; "
                    f"img-src 'self' data: blob:; font-src 'self'; connect-src {свои}; media-src 'self' blob:; "
                    f"frame-src {свои}; object-src 'none'; base-uri 'self'; frame-ancestors {свои}")

        def _снимка_на_продукт(self, url: str, ширина: str = "") -> None:
            from core import photos

            размер = int(ширина) if ширина.isdigit() else photos.MAX_EDGE
            данни_ = photos.get(url, edge=размер) if url else None
            if данни_ is None:
                return self._грешка(404, "няма такава снимка")
            self.send_response(200)
            self.send_header("Content-Type", "image/webp")
            self.send_header("Content-Length", str(len(данни_)))
            self.send_header("Cache-Control", "public, max-age=2592000")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(данни_)

        def _другаде(self, път: str, адрес) -> str | None:
            """Таблото на свой поддомейн: страниците му се пренасочват там, тези на
            сайта — към сайта, а app.…/ отваря таблото."""
            from core import auth

            таблото, сайтът = auth.app_url(), auth.site_url()
            хост_т, хост_с = urlparse(таблото).hostname, urlparse(сайтът).hostname
            if not хост_т or not хост_с or хост_т == хост_с:
                return None
            заявка = "?" + адрес.query if адрес.query else ""
            if self._хост() == хост_с and any(път == p or път.startswith(p + "/") for p in ТАБЛОТО):
                return таблото + адрес.path + заявка
            if self._хост() == хост_т:
                if път == "/":
                    return "/upload" + заявка
                if път in САЙТЪТ:
                    return сайтът + адрес.path + заявка
            return None

        def _към_сайта(self, тяло: bytes) -> bytes:
            """На поддомейна на таблото логото и „/#…“ водят към началната страница на сайта."""
            from core import auth

            таблото = auth.app_url()
            if not таблото or self._хост() != urlparse(таблото).hostname:
                return тяло
            сайтът = auth.site_url().encode()
            return re.sub(rb'href="(/(?:#[^"]*)?)"', lambda m: b'href="' + сайтът + m.group(1) + b'"', тяло)

        def _същият_сайт(self) -> bool:
            """POST към /api/auth/* само от нашите страници: Origin (ако го има)
            трябва да е същият хост, а тялото — JSON (обикновена форма от чужд
            сайт не може да прати такова без разрешение)."""
            произход = self.headers.get("Origin")
            if произход and urlparse(произход).netloc != self.headers.get("Host", ""):
                return False
            return self.headers.get("Content-Type", "").split(";")[0].strip() == "application/json"

        def _вход_json(self, профил: dict, знак: str, код: int = 200) -> None:
            from core import auth

            тяло = json.dumps({"user": профил}, ensure_ascii=False).encode("utf-8")
            self.send_response(код)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(тяло)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Set-Cookie", auth.cookie(знак, self._защитена(), self._домейн()))
            self.end_headers()
            self.wfile.write(тяло)

        def _към_входа(self, текст: str) -> None:
            from urllib.parse import quote

            from core import i18n

            self._пренасочи("/login?error=" + quote(i18n.tr(текст, self._език())))

        def _auth_get(self, път: str, параметри: dict) -> None:
            from core import auth

            if път == "/api/auth/me":
                профил = self._профил()
                if профил:
                    сега = auth.usage(self._номер())
                    профил = {**профил, "plan": сега["plan"], "plan_name": сега["plan_name"],
                              "limit": сега["limit"], "used": сега["used"], "plan_until": сега["until"],
                              "resets": сега["resets"], "discord": discord_linked(self._номер())}
                return self._json({"user": профил})
            if път == "/api/auth/providers":
                return self._json(auth.providers())
            if път == "/api/auth/challenge":                 # заявката с код — за кой (скрит) имейл е
                from core import email_codes

                try:
                    return self._json(email_codes.peek(параметри.get("t", "")))
                except auth.AuthError as error:
                    return self._грешка(error.code, str(error))
            if път == "/api/auth/reset":                     # важи ли връзката от писмото
                from core import password_reset

                try:
                    return self._json(password_reset.check(параметри.get("t", "")))
                except auth.AuthError as error:
                    return self._грешка(error.code, str(error))
            if път == "/api/auth/avatar":                  # само своята снимка
                номер = self._номер()
                if номер is None or not auth.avatar_path(номер).exists():
                    return self._грешка(404, "няма снимка")
                тяло = auth.avatar_path(номер).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/webp")
                self.send_header("Content-Length", str(len(тяло)))
                self.send_header("Cache-Control", "private, max-age=31536000")   # адресът се сменя с ?v=
                self.end_headers()
                self.wfile.write(тяло)
                return None
            if път == "/api/auth/usage":                   # настройките → „План и използване“
                from core import billing

                номер = self._номер()
                if номер is None:
                    return self._грешка(401, "влезте в профила си")
                абонамент = billing.subscription(номер)
                return self._json({**auth.usage(номер), "history": auth.usage_history(номер),
                                   "ai_renders": {**auth.ai_render_usage(номер), "history": auth.ai_render_history(номер)},
                                   "subscription": {k: абонамент[k] for k in ("plan", "status", "period_end")}
                                   if абонамент else None})
            if път not in ("/auth/google", "/auth/google/callback", "/auth/discord", "/auth/discord/callback"):
                return self._страница_404()
            доставчик = път.split("/")[2]
            try:
                if път.endswith("/callback"):
                    from urllib.parse import quote

                    from core import email_codes

                    ред, напред = auth.oauth_user(доставчик, параметри)
                    if ред["two_factor"]:                  # двуфакторна защита — първо кодът от имейла
                        заявка = email_codes.start("login", ред["email"], user_id=ред["id"], name=ред["name"] or "",
                                                   ip=self._клиент(), lang=self._език())
                        return self._пренасочи(f"/login?next={quote(напред, safe='/')}#verify={заявка['ticket']}")
                    знак = auth.new_session(ред["id"])
                    return self._пренасочи(напред, auth.cookie(знак, self._защитена(), self._домейн()))
                return self._пренасочи(auth.start_url(параметри.get("next"), доставчик))
            except auth.AuthError as error:
                return self._към_входа(str(error))
            except Exception as error:                      # мрежа, отговор от Google/Discord
                sys.stderr.write(f"  вход през {доставчик}: {error!r}\n")
                return self._към_входа("Входът не успя — опитайте отново.")

        def _auth_post(self, път: str) -> None:
            from core import auth

            if not self._същият_сайт():
                return self._грешка(403, "заявката не е от този сайт")
            if път == "/api/auth/logout":
                auth.logout(auth.token_from_cookie(self.headers.get("Cookie")))
                тяло = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "2")
                for бисквитка in self._изчисти():
                    self.send_header("Set-Cookie", бисквитка)
                self.end_headers()
                self.wfile.write(тяло)
                return None
            if път in ("/api/auth/profile", "/api/auth/avatar", "/api/auth/logout-all", "/api/auth/delete",
                       "/api/auth/password", "/api/auth/2fa"):
                return self._настройки(път)
            тяло = self._тяло(16 * 1024)
            if тяло is None:
                return None
            try:
                данни_ = json.loads(тяло)
                if not isinstance(данни_, dict):
                    raise ValueError
            except ValueError:
                return self._грешка(400, "лоша заявка")
            ip = self._клиент()
            try:
                if път == "/api/auth/forgot":                # забравена парола — писмо с връзка
                    from core import password_reset

                    password_reset.request(str(данни_.get("email", "")), ip, self._език())
                    return self._json({"ok": True})
                if път == "/api/auth/reset":                 # новата парола — и влизане
                    from core import password_reset

                    профил, знак = password_reset.reset(str(данни_.get("t", "")), str(данни_.get("password", "")))
                    return self._вход_json(профил, знак)
                if път == "/api/auth/check":
                    auth._throttle(ip)
                    return self._json(auth.email_status(str(данни_.get("email", ""))))
                if път == "/api/auth/register":           # код на имейла — профилът идва с него
                    заявка = auth.start_registration(str(данни_.get("email", "")), str(данни_.get("password", "")),
                                                     str(данни_.get("name", "")), ip, self._език())
                    return self._json({"verify": заявка}, 202)
                if път == "/api/auth/login":
                    вход = auth.password_login(str(данни_.get("email", "")), str(данни_.get("password", "")),
                                               ip, self._език())
                    if "verify" in вход:                  # двуфакторна защита — код на имейла
                        return self._json(вход, 202)
                    return self._вход_json(вход["user"], вход["token"])
                if път == "/api/auth/verify":             # кодът от писмото
                    готово = auth.complete(str(данни_.get("ticket", "")), str(данни_.get("code", "")),
                                           self._номер(), ip)
                    if "token" in готово:
                        return self._вход_json(готово["user"], готово["token"], 201 if готово.get("created") else 200)
                    return self._json({"user": готово["user"]})
                if път == "/api/auth/resend":             # нов код за същата заявка
                    from core import email_codes

                    return self._json({"verify": email_codes.resend(str(данни_.get("ticket", "")), ip, self._език())})
            except auth.AuthError as error:
                return self._грешка(error.code, str(error))
            return self._грешка(404, "няма такъв адрес")

        def _настройки(self, път: str) -> None:
            """Настройките на профила: име и предпочитания, снимка, изход от
            всички устройства, изтриване на профила."""
            import base64

            from core import auth, billing

            номер = self._номер()
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            предел = 6 * 1024 * 1024 if път == "/api/auth/avatar" else 16 * 1024
            тяло = self._тяло(предел) if int(self.headers.get("Content-Length") or 0) else b"{}"
            if тяло is None:
                return None
            try:
                данни_ = json.loads(тяло)
                if not isinstance(данни_, dict):
                    raise ValueError
            except ValueError:
                return self._грешка(400, "лоша заявка")
            try:
                if път == "/api/auth/profile":
                    return self._json({"user": auth.update_profile(
                        номер, name=данни_.get("name"), prefs=данни_.get("prefs"))})
                if път == "/api/auth/avatar":
                    if данни_.get("remove"):
                        return self._json({"user": auth.remove_avatar(номер)})
                    снимка = str(данни_.get("image", ""))
                    try:
                        байтове = base64.b64decode(снимка.split(",", 1)[-1], validate=True)
                    except ValueError:
                        return self._грешка(400, "снимката не се прочете")
                    return self._json({"user": auth.set_avatar(номер, байтове)})
                if път == "/api/auth/logout-all":
                    auth.logout_all(номер)
                    return self._изход_json()
                if път == "/api/auth/password":            # нова парола; профил само с Google — първа
                    return self._json({"user": auth.set_password(
                        номер, str(данни_.get("password", "")), данни_.get("current"),
                        auth.token_from_cookie(self.headers.get("Cookie")), self._език())})
                if път == "/api/auth/2fa":                 # включване/изключване — с код на имейла
                    return self._json({"verify": auth.start_two_factor(
                        номер, bool(данни_.get("enable")), self._клиент(), self._език())})
                # изтриване: с имейла за потвърждение; не и при платен абонамент или работещ план
                профил = self._профил()
                if str(данни_.get("confirm", "")).strip().lower() != профил["email"].lower():
                    return self._грешка(400, "Напишете имейла си, за да потвърдите.")
                абонамент = billing.subscription(номер)
                if billing.is_active(абонамент):
                    return self._грешка(409, "Първо прекратете абонамента от „Абонамент и плащания“.")
                self.изтрий_профил(номер)
                return self._изход_json()
            except auth.AuthError as error:
                return self._грешка(error.code, str(error))

        def изтрий_профил(self, номер: int) -> int:
            """Профилът и плановете му — от настройките в таблото и от админ панела
            (core/admin_web.py). Връща колко плана са изтрити; AuthError 409, ако
            някой още се генерира. Абонаментът се проверява преди това."""
            import shutil

            from core import auth

            мои = [р for р in (опашка.вземи(п.parent.name) for п in PLANS_DIR.glob("*/status.json"))
                   if р is not None and р.собственик == номер] if PLANS_DIR.exists() else []
            if any(р.етап not in БЕЗ_РАБОТА for р in мои):
                raise auth.AuthError("Един от плановете още се генерира — спрете го и опитайте пак.", 409)
            for р in мои:
                shutil.rmtree(р.папка, ignore_errors=True)
                опашка.забрави(р.id)
            auth.delete_account(номер)
            sys.stderr.write(f"  изтрит профил {номер} ({len(мои)} плана)\n")
            return len(мои)

        def _изход_json(self) -> None:
            from core import auth

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "2")
            for бисквитка in self._изчисти():
                self.send_header("Set-Cookie", бисквитка)
            self.end_headers()
            self.wfile.write(b"{}")

        def _файл(self, път: Path | None) -> None:
            if път is None:
                return self._страница_404()
            вид = mimetypes.guess_type(път.name)[0] or "application/octet-stream"
            if вид.startswith("text/") or вид == "application/json":
                вид += "; charset=utf-8"
            # Данните се менят при проектиране — браузърът пита всеки път, а
            # отпечатъкът (време и размер) му казва дали файлът е същият.
            # Без него `no-cache` не стигаше: браузърът взимаше стария CSS.
            сведения = път.stat()
            отпечатък = f'"{сведения.st_mtime_ns:x}-{сведения.st_size:x}"'
            # страниците — на езика на гледащия (core/i18n.py); отпечатъкът е и по езика
            страница = път.suffix == ".html" or (път.suffix == ".svg" and път.parent == WEB / "assets"
                                                 and път.name.startswith("demo-plan"))
            # страницата на огледа носи печата на скриптовете си — и в отпечатъка
            печат = печат_на_огледа() if път.name == "viewer.html" and път.parent == VIEWER.resolve() else ""
            маршрут = urlparse(self.path).path
            if страница:
                from core import i18n, seo

                език = self._език()
                отпечатък = i18n.page_stamp(път, език)
                if печат:
                    отпечатък = отпечатък[:-1] + f'-{печат}"'
                if маршрут in seo.СТРАНИЦИ:             # главата за търсачките — и по цените
                    отпечатък = отпечатък[:-1] + f'-{seo.печат()}"'
                if маршрут == "/tochnost":                  # измерванията и броят тестове
                    from core import accuracy

                    отпечатък = отпечатък[:-1] + f'-{accuracy.stamp()}-{данни.тестове or 0}"'
                if път.parent == WEB.resolve():             # адресите на ресурсите носят печат
                    отпечатък = отпечатък[:-1] + f'-{печат_на_ресурсите()}"'
                заявен = parse_qs(urlparse(self.path).query).get("lang", [None])[0]
            # свитото и несвитото са различни тела — и отпечатъкът им е различен
            if вид.startswith(СВИВАЕМИ) and "gzip" in (self.headers.get("Accept-Encoding") or ""):
                отпечатък = отпечатък[:-1] + '-gz"'
            if self.headers.get("If-None-Match") == отпечатък and not (страница and заявен):
                self.send_response(304)
                self.send_header("ETag", отпечатък)
                self.send_header("Cache-Control", "no-cache")
                if страница:
                    self.send_header("Vary", "Cookie")
                    for бисквитка in self._подменено_съгласие():
                        self.send_header("Set-Cookie", бисквитка)
                self.end_headers()
                return
            тяло = i18n.page(път, език) if страница else път.read_bytes()
            if печат:
                тяло = с_печат(тяло, печат)
            if страница and път.suffix == ".html":
                тяло = self._към_сайта(тяло)
                тяло = self._към_таблото(тяло)
                if маршрут == "/":
                    тяло = self._с_числата(тяло, език)
                if маршрут == "/tochnost":
                    from core import accuracy

                    тяло = accuracy.render(тяло, език, данни.тестове)
                if маршрут in seo.СТРАНИЦИ:
                    тяло = seo.с_глава(тяло, маршрут, език, self._основа())
                if път.name == "report.html" and re.fullmatch(r"/r/[^/]+", маршрут):
                    from core import report

                    if папка := report.find(PLANS_DIR, маршрут[3:]):   # прегледът на линка
                        доклад = report.load(папка)
                        # роботът на Viber/WhatsApp идва без език — на езика на създателя
                        избран = заявен in i18n.LANGS or any(
                            ч.strip() in {f"{i18n.COOKIE}={е}" for е in i18n.LANGS}
                            for ч in (self.headers.get("Cookie") or "").split(";"))
                        тяло = seo.с_глава_на_доклад(тяло, доклад, маршрут,
                                                     език if избран else доклад.get("lang") or език, self._основа())
                if път.parent == WEB.resolve():
                    тяло = с_печат_на_ресурсите(тяло)
                if домейн := self._домейн():         # за езика от JS (assets/i18n.js → setLang)
                    тяло = тяло.replace(b"<html", f'<html data-cookie-domain="{домейн}"'.encode(), 1)
            # свито, ако браузърът го приема и си струва (моделите, JSON, JS)
            свит = (len(тяло) > 1024 and вид.startswith(СВИВАЕМИ)
                    and "gzip" in (self.headers.get("Accept-Encoding") or ""))
            if свит:
                # страницата е на езика на гледащия — свива се при всяка заявка (милисекунди)
                тяло = _gzip.compress(тяло, compresslevel=6, mtime=0) if страница else свито(път, тяло, сведения)
            # с печата на строежа (?v=…) или на огледа (_v/…) адресът е неизменен — браузърът го пази
            адрес = urlparse(self.path)
            версия = not страница and ("v=" in (адрес.query or "") or "/_v/" in адрес.path)
            # видеото — и на части (Range): Safari на iPhone иначе изобщо не го пуска
            размер, част = len(тяло), None
            if вид.startswith("video/") and not свит:
                обхват = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
                if обхват and any(обхват.groups()):
                    от, до = обхват.groups()
                    начало = int(от) if от else max(0, размер - int(до))
                    край = min(int(до), размер - 1) if от and до else размер - 1
                    if начало > край:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{размер}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    част, тяло = (начало, край), тяло[начало:край + 1]
            self.send_response(206 if част else 200)
            self.send_header("Content-Type", вид)
            self.send_header("Content-Length", str(len(тяло)))
            if вид.startswith("video/"):
                self.send_header("Accept-Ranges", "bytes")
            if част:
                self.send_header("Content-Range", f"bytes {част[0]}-{част[1]}/{размер}")
            self.send_header("Cache-Control", "public, max-age=31536000, immutable" if версия else "no-cache")
            self.send_header("ETag", отпечатък)
            if свит:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding, Cookie" if страница else "Accept-Encoding")
            self.send_header("X-Content-Type-Options", "nosniff")
            if маршрут.startswith(("/plans/", "/r/")):    # плановете и докладите на хората — не за търсачките
                self.send_header("X-Robots-Tag", "noindex, nofollow")
            if страница:
                if заявен in i18n.LANGS:          # ?lang=bg — и за следващите страници
                    for бисквитка in self._езикът(заявен):
                        self.send_header("Set-Cookie", бисквитка)
                for бисквитка in self._подменено_съгласие():
                    self.send_header("Set-Cookie", бисквитка)
                if път.suffix == ".html" and път.parent == WEB.resolve():
                    self.send_header("Content-Security-Policy", self._csp(път))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(тяло)

        def _страница_404(self) -> None:
            from core import i18n

            страница = WEB / "404.html"
            тяло = i18n.page(страница, self._език()) if страница.exists() else b"404"
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(тяло)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(тяло)

        # --- GET
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            from core import admin_web, mail_web, studio_web

            if urlparse(self.path).path in ("/robots.txt", "/sitemap.xml"):
                return self._за_търсачките(urlparse(self.path).path)
            if admin_web.is_admin_host(self):              # admin.<домейна> — админ панелът
                return admin_web.handle(self)
            if mail_web.is_mail_host(self):                # mail.<домейна> — пощата
                return mail_web.handle(self)
            if studio_web.is_studio_host(self):            # studio.<домейна> — вносът на продукти
                return studio_web.handle(self)
            if self._на_връзките():                        # links.<домейна> — само страницата с връзките
                адрес = urlparse(self.path)
                if адрес.path in ("", "/"):
                    self.path = "/links" + ("?" + адрес.query if адрес.query else "")
                elif (адрес.path.rstrip("/") or "/") in СТРАНИЦИ:
                    from core import auth

                    return self._пренасочи(auth.site_url() + адрес.path + ("?" + адрес.query if адрес.query else ""))
            адрес = urlparse(self.path)
            път = адрес.path.rstrip("/") or "/"

            другаде = self._другаде(път, адрес)
            if другаде:
                return self._пренасочи(другаде)
            # един адрес на страница: /catalog/ → /catalog, /demo → огледа (оттам
            # тръгват относителните му адреси) — завинаги, за търсачките
            заявка = "?" + адрес.query if адрес.query else ""
            if път == "/demo":
                return self._пренасочи("/demo/viewer.html" + заявка, код=301)
            if адрес.path != път and (път in СТРАНИЦИ or път in ПРЕНАСОЧВАНИЯ):
                return self._пренасочи(път + заявка, код=301)
            if път == "/scan" and not self._профил():
                # телефон, сканирал QR кода от компютъра: работи с ключа, без вход (core/scan.py pair)
                from core import scan as скенер

                if скенер.paired(parse_qs(адрес.query).get("k", [""])[0]) is not None:
                    return self._файл(WEB / СТРАНИЦИ[път])
            if път in САМО_С_ПРОФИЛ and not self._профил():
                from urllib.parse import quote

                return self._пренасочи("/login?next=" + quote(път + ("?" + адрес.query if адрес.query else ""), safe="/"))
            if път == "/login" and self._профил():
                from core.auth import safe_next

                return self._пренасочи(safe_next(parse_qs(адрес.query).get("next", [""])[0]))
            if път in СТРАНИЦИ:
                return self._файл(WEB / СТРАНИЦИ[път])
            if път == "/i18n/en.json":                        # речникът на JS (assets/i18n.js)
                from core import i18n

                отпечатък = f'"{i18n.client_stamp()}"'
                if self.headers.get("If-None-Match") == отпечатък:
                    self.send_response(304)
                    self.send_header("ETag", отпечатък)
                    self.end_headers()
                    return
                тяло = json.dumps(i18n.client_dict(), ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(тяло)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("ETag", отпечатък)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(тяло)
                return
            if път.startswith("/api/auth/") or път.startswith("/auth/"):
                return self._auth_get(път, {k: v[0] for k, v in parse_qs(адрес.query).items()})
            if път in ПРЕНАСОЧВАНИЯ:
                return self._пренасочи(ПРЕНАСОЧВАНИЯ[път], код=301)
            if път.startswith("/assets/"):
                return self._файл(в_папката(WEB / "assets", път[len("/assets/"):]))
            if път.startswith("/demo/") or път == "/demo":
                return self._файл(от_изхода(DEMO_DIR, път[len("/demo"):] or "viewer.html"))
            if път.startswith("/plans/"):
                части = път.split("/", 3)
                if len(части) < 3 or not ИД.match(части[2]):
                    return self._страница_404()
                return self._файл(от_изхода(PLANS_DIR / части[2],
                                            части[3] if len(части) > 3 else "viewer.html"))

            if път == "/api/cookies":                       # за панела „Настройки на бисквитките“
                from core import consent

                return self._json(consent.public())
            if път == "/img":                               # снимките на продуктите — през нас (core/photos.py)
                заявка_ = parse_qs(адрес.query)
                return self._снимка_на_продукт(заявка_.get("u", [""])[0], заявка_.get("w", [""])[0])
            if път == "/api/my/favourites":                 # любимите — на вписания (core/favourites.py)
                from core import favourites

                номер = self._номер()
                if номер is None:
                    return self._грешка(401, "влезте в профила си")
                return self._json({"items": favourites.списък(номер)})
            if път == "/api/site":
                from core.site import модел, за_сайта

                отговор = за_сайта(данни.каталог(), модел(DEMO_DIR / "model.json"))
                отговор["stats"]["tests"] = данни.тестове
                отговор["renders"] = sorted(p.stem for p in RENDERS.glob("*.webp"))
                return self._json(отговор)
            if път == "/api/billing/status":
                from core import billing

                номер = self._номер()
                абонамент = billing.subscription(номер) if номер else None
                return self._json({"configured": billing.configured(), "mode": "test" if billing.test_mode() else "live",
                                   "plan": auth_plan(номер),
                                   "subscription": {k: абонамент[k] for k in ("plan", "status", "period_end")} if абонамент else None})
            if път == "/api/pricing":
                from core.auth import pricing

                цени = pricing()
                цени.pop("_за_какво", None)
                return self._json(цени)
            if път.startswith("/api/catalogue/entry/"):        # за каталога в огледа — да се добави предмет
                from core.build3d import added_entry

                ид = път.rsplit("/", 1)[-1]
                item = next((i for i in данни.каталог().items if i.id == ид and i.confirmed and i.built), None)
                if item is None:
                    return self._грешка(404, "няма такъв продукт")
                return self._json(added_entry(item))
            if път.startswith("/models/") and път.endswith(".glb"):  # моделите на целия каталог
                return self._файл(в_папката(ROOT / "assets", път[len("/models/"):]))
            if път == "/api/catalogue":
                from core.catalogue import custom_categories
                from core.catalogue_view import за_каталога
                from core.site import ВИДОВЕ

                видове = ВИДОВЕ | {k: v.get("name", k) for k, v in custom_categories().items()}
                # продуктите с всичко за разглеждането (core/catalogue_view.py) — и старите полета
                return self._json({**за_каталога(данни.каталог(), DEMO_DIR), "categories": видове})
            if път == "/api/my/plans":
                return self._моите()
            if път.startswith("/api/scan/"):
                return self._скан(път, {k: v[0] for k, v in parse_qs(адрес.query).items()})
            if re.fullmatch(r"/api/my/plans/[0-9a-f]{12}/rooms", път):   # каталогът: в коя стая да се добави
                return self._стаите_на_плана(път.split("/")[4])
            if re.fullmatch(r"/api/my/plans/[0-9a-f]{12}/review", път):
                return self._проверка(път.split("/")[4], "get")
            if re.fullmatch(r"/api/my/plans/[0-9a-f]{12}/reports", път):
                return self._доклади(път.split("/")[4], "list")
            if път.startswith("/r/") or път.startswith("/api/reports/"):
                return self._споделен_доклад(път)
            if път == "/api/discord/preview":                  # кой Discord профил свързва линкът
                from core import discord

                if self._номер() is None:
                    return self._грешка(401, "влезте в профила си")
                try:
                    return self._json(discord.preview(parse_qs(адрес.query).get("t", [None])[0]))
                except discord.DiscordError as error:
                    return self._грешка(error.code, str(error))
            if път == "/api/render/realistic/status":         # огледът: може ли и колко остават
                return self._ai_състояние(parse_qs(адрес.query).get("plan", [""])[0])
            if път.startswith("/api/render/realistic/"):
                части = път.split("/")                      # /api/render/realistic/<задача>[/result.jpg]
                return self._ai_задача(части[4], части[5] if len(части) > 5 else None)
            if път.startswith("/api/plans/"):
                ид = път.rsplit("/", 1)[-1]
                работа = опашка.вземи(ид) if ИД.match(ид) else None
                if работа is None:
                    return self._грешка(404, "няма такава обработка")
                return self._json(работа.като_речник())
            if път == "/favicon.ico":
                return self._файл(в_папката(WEB / "assets", "favicon.svg"))
            return self._страница_404()

        # --- POST
        def do_POST(self):
            from core import admin_web, mail_web, studio_web

            if admin_web.is_admin_host(self):
                return admin_web.handle(self)
            if mail_web.is_mail_host(self):
                return mail_web.handle(self)
            if studio_web.is_studio_host(self):
                return studio_web.handle(self)
            адрес = urlparse(self.path)
            параметри = {k: v[0] for k, v in parse_qs(адрес.query).items()}
            if адрес.path == "/api/plans":
                номер = self._номер()
                if номер is None:
                    return self._грешка(401, "влезте в профила си, за да качите чертеж")
                return self._качи(параметри, номер)
            части = адрес.path.split("/")
            if len(части) == 6 and части[1:4] == ["api", "my", "plans"] and части[5] in ("delete", "retry", "cancel"):
                if not self._същият_сайт():
                    return self._грешка(403, "заявката не е от този сайт")
                return {"delete": self._изтрий, "retry": self._наново, "cancel": self._спри}[части[5]](части[4])
            if len(части) == 6 and части[1:4] == ["api", "my", "plans"] and части[5] in (
                    "review", "review-check", "review-reset", "confirm"):
                if not self._същият_сайт():
                    return self._грешка(403, "заявката не е от този сайт")
                return self._проверка(части[4], части[5])
            if части[1:4] == ["api", "my", "plans"] and len(части) in (6, 8) and части[5] == "reports" and (
                    len(части) == 6 or части[7] == "delete"):
                if not self._същият_сайт():
                    return self._грешка(403, "заявката не е от този сайт")
                return self._доклади(части[4], "create" if len(части) == 6 else "delete",
                                     части[6] if len(части) == 8 else None)
            if адрес.path.startswith("/api/scan/"):
                if not self._същият_сайт():
                    return self._грешка(403, "заявката не е от този сайт")
                return self._скан(адрес.path.rstrip("/"), параметри)
            if адрес.path == "/api/render/realistic":
                if not self._същият_сайт():
                    return self._грешка(403, "заявката не е от този сайт")
                return self._ai_старт()
            if адрес.path == "/api/my/favourites":
                if not self._същият_сайт():
                    return self._грешка(403, "заявката не е от този сайт")
                return self._любими()
            if адрес.path == "/api/consent":
                if not self._същият_сайт():
                    return self._грешка(403, "заявката не е от този сайт")
                return self._съгласие()
            if адрес.path.startswith("/api/auth/"):
                return self._auth_post(адрес.path)
            if адрес.path.startswith("/api/billing/"):
                return self._плащане(адрес.path)
            if адрес.path == "/api/discord/verify":
                return self._discord()
            if адрес.path == "/api/dev/render" and self._вътрешен():
                return self._кадър(параметри)
            return self._грешка(404, "няма такъв адрес")

        def _скан(self, път: str, параметри: dict) -> None:
            """Скенерът за дома (core/scan.py): телефонът отбелязва, компютърът гледа.

                GET  /api/scan/latest            последното сканиране на профила
                GET  /api/scan/<id>?wait=<n>     състоянието; с wait — чака промяна (преглед на живо)
                POST /api/scan/start             {name, room, height_cm}
                POST /api/scan/<id>/mark         {step, alpha, beta, gamma, …} — едно отбелязване
                POST /api/scan/<id>/finish       сканът става план и тръгва строежът

            Автоматичното сканиране (core/scan3d.py) — телефонът сам снима, моделът расте на живо:
                POST /api/scan/start             {…, auto: true}
                POST /api/scan/<id>/frame        {jpeg, alpha, beta, gamma, screen} — един кадър
                GET  /api/scan/<id>/cloud?since=<n>&wait=<s>   новото от 3D модела (двоично)
                POST /api/scan/<id>/outline      от модела — контурът, таванът и мебелите
            """
            from core import scan, scan3d

            номер = self._номер()
            ключ = self.headers.get("X-Scan-Key")
            if ключ:                                           # телефонът работи за профила, показал QR кода
                номер = scan.paired(ключ)
                if номер is None:
                    return self._грешка(401, "кодът от компютъра е изтекъл — сканирайте го отново")
            elif път.rstrip("/") == "/api/scan/pair" and self.command == "POST" and номер is not None:
                from core import auth, qr

                if self._тяло(2000) is None:
                    return None
                адрес_ = (auth.app_url() or f"http://{self.headers.get('Host', '')}") + "/scan?k=" + scan.pair(номер)
                return self._json({"url": адрес_, "qr": qr.svg(адрес_)}, 201, сурово=("url", "qr"))
            if номер is None:
                return self._грешка(401, "влезте в профила си")
            части = път.strip("/").split("/")                 # api, scan, …
            try:
                if self.command in ("GET", "HEAD"):
                    if части[2:] == ["latest"]:
                        s = scan.latest(номер)
                        return self._json({"scan": scan.state(s) if s else None})
                    if len(части) == 5 and части[3] == "image" and части[4].isdigit():   # кадър — за картината върху модела
                        from core import scan_video

                        тяло = scan_video.image(части[2], номер, int(части[4]))
                        self.send_response(200)
                        self.send_header("Content-Type", "image/jpeg")
                        self.send_header("Content-Length", str(len(тяло)))
                        self.send_header("Cache-Control", "private, max-age=3600")
                        self.end_headers()
                        if self.command != "HEAD":
                            self.wfile.write(тяло)
                        return None
                    if len(части) == 4 and части[3] == "mesh":       # моделът от сканирането „като видео“
                        from core import scan_video

                        try:
                            от, чакане = int(параметри.get("since", "0")), min(25.0, float(параметри.get("wait", "0")))
                        except ValueError:
                            return self._грешка(400, "лоша заявка")
                        тяло = scan_video.mesh(части[2], номер, max(0, от), max(0.0, чакане))
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(тяло)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        if self.command != "HEAD":
                            self.wfile.write(тяло)
                        return None
                    if len(части) == 4 and части[3] == "cloud":
                        try:
                            от, чакане = int(параметри.get("since", "0")), min(25.0, float(параметри.get("wait", "0")))
                        except ValueError:
                            return self._грешка(400, "лоша заявка")
                        обем = параметри.get("vsince", "0")
                        тяло = scan3d.cloud(части[2], номер, max(0, от), max(0.0, чакане), int(обем) if обем.isdigit() else 0)
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(тяло)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        if self.command != "HEAD":
                            self.wfile.write(тяло)
                        return None
                    if len(части) != 3:
                        return self._грешка(404, "няма такъв адрес")
                    s = scan.load(части[2])
                    if s["owner"] != номер:
                        raise KeyError(части[2])
                    if параметри.get("wait", "").isdigit():
                        s = scan.wait(части[2], int(параметри["wait"]))
                    return self._json(scan.state(s))
                тяло = self._тяло(900_000)
                if тяло is None:
                    return None
                данни_ = json.loads(тяло)
                if not isinstance(данни_, dict):
                    raise ValueError
                if части[2:] == ["start"]:
                    if данни_.get("video"):               # „като видео“: много кадри заедно (core/scan_video.py)
                        from core import scan_video

                        return self._json(scan_video.start(номер, str(данни_.get("name", "")), str(данни_.get("room", "")),
                                                           float(данни_.get("height_cm", 0)) * 10), 201)
                    if данни_.get("auto"):
                        return self._json(scan3d.start(номер, str(данни_.get("name", "")), str(данни_.get("room", "")),
                                                       float(данни_.get("height_cm", 0)) * 10), 201)
                    s = scan.start(номер, str(данни_.get("name", "")), str(данни_.get("room", "")),
                                   float(данни_.get("height_cm", 0)) * 10)
                    return self._json(scan.state(s), 201)
                if len(части) == 4 and части[3] == "frame":
                    return self._json(scan3d.add_frame(части[2], номер, данни_))
                if len(части) == 4 and части[3] == "outline":
                    return self._json(scan3d.outline(части[2], номер))
                if len(части) == 4 and части[3] == "mark":
                    if данни_.get("photo_jpeg"):              # кадър от камерата при мебелта — за модела ѝ
                        данни_["photo"] = scan.save_photo(части[2], номер, str(данни_.pop("photo_jpeg")))
                    return self._json(scan.mark(части[2], номер, данни_))
                if len(части) == 4 and части[3] == "finish":
                    return self._скан_край(номер, части[2])
            except KeyError:
                return self._грешка(404, "няма такова сканиране")
            except scan.ScanError as error:
                return self._грешка(400, str(error))
            except (ValueError, TypeError):
                return self._грешка(400, "лоша заявка")
            return self._грешка(404, "няма такъв адрес")

        def _скан_край(self, номер: int, ид: str) -> None:
            """Сканираната стая → план на Dometria: plan.json, мебелите ѝ и строежът в опашката."""
            from core import auth, review, scan

            s = scan.load(ид)
            if s["owner"] != номер:
                raise KeyError(ид)
            if s.get("plan"):
                return self._json({"plan": s["plan"]})
            project, поставени, бележки = scan.to_project(s, данни.каталог())
            платен = auth.usage(номер)["plan"] != "free"
            работа = Работа(id=uuid.uuid4().hex[:12], име=s["name"], собственик=номер, платен=платен,
                            стилове=None if платен else ["modern"], потвърден=True,
                            таван_mm=float(project.ceiling_mm))
            try:
                auth.record_generation(номер, работа.id)
            except auth.AuthError as error:
                return self._грешка(error.code, str(error))
            състояние = scan.state(s)
            работа.папка.mkdir(parents=True, exist_ok=True)
            review.save_reading(работа.папка, project, 1.0, (0.0, 0.0),
                                [f"Сканирано с телефона — точност {състояние['accuracy']}", *бележки],
                                {"method": "scan", "mm_per_px": 1.0, "used": len(s["marks"]), "rejected": 0}, "")
            (работа.папка / "scan.json").write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")   # оригиналът
            (работа.папка / "scan-furniture.json").write_text(json.dumps([
                {"item_id": p.item_id, "room_id": p.room_id, "centre_mm": list(p.centre_mm),
                 "rotation_deg": p.rotation_deg, "scale_x": p.scale_x, "scale_z": p.scale_z, "info": сведения}
                for p, сведения in поставени], ensure_ascii=False, indent=1), encoding="utf-8")
            scan.finish(ид, работа.id)
            опашка.добави(работа)
            self._json({"plan": работа.id, "furniture": len(поставени), "notes": бележки}, 202)

        def _тяло(self, предел: int) -> bytes | None:
            try:
                дължина = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                дължина = 0
            if дължина <= 0:
                self._грешка(400, "няма подаден файл")
                return None
            if дължина > предел:
                self._грешка(413, f"файлът е над {предел // 1024 // 1024} MB")
                return None
            return self.rfile.read(дължина)

        def _качи(self, параметри: dict, собственик: int | None = None) -> None:
            from providers.base import ProviderError, mime_of

            тяло = self._тяло(МАКС_ЧЕРТЕЖ)
            if тяло is None:
                return
            try:
                вид = mime_of(тяло)
            except ProviderError as error:
                return self._грешка(415, str(error))
            площ = None
            if параметри.get("area"):
                try:
                    площ = float(параметри["area"].replace(",", "."))
                    if not 5 <= площ <= 2000:
                        raise ValueError
                except ValueError:
                    return self._грешка(400, "площта трябва да е число между 5 и 2000 m²")
            таван = None
            if параметри.get("ceiling"):
                try:
                    таван = float(параметри["ceiling"].replace(",", "."))
                    if not 2000 <= таван <= 6000:
                        raise ValueError
                except ValueError:
                    return self._грешка(400, "височината на тавана трябва да е между 2000 и 6000 mm")
            бюджет = None
            if параметри.get("budget"):
                try:
                    бюджет = float(параметри["budget"].replace(",", "."))
                    if not 100 <= бюджет <= 1_000_000:
                        raise ValueError
                except ValueError:
                    return self._грешка(400, "бюджетът трябва да е между 100 и 1 000 000 €")
            име = (параметри.get("name") or "Качен чертеж").strip()[:80] or "Качен чертеж"
            платен, стилове = False, None
            if собственик is not None:
                from core import auth

                платен = auth.usage(собственик)["plan"] != "free"
            if not платен:                      # безплатният план — един стил, по избор
                стил = параметри.get("style") or "modern"
                if стил not in СТИЛОВЕ:
                    return self._грешка(400, "непознат стил")
                стилове = [стил]
            работа = Работа(id=uuid.uuid4().hex[:12], име=име, площ=площ, таван_mm=таван, стилове=стилове, бюджет=бюджет,
                            платен=платен, подсказка=(параметри.get("hint") or "").strip()[:300],
                            собственик=собственик)
            if собственик is not None:          # месечният лимит на плана; „Пусни наново" не се брои
                from core import auth

                try:
                    auth.record_generation(собственик, работа.id)
                except auth.AuthError as error:
                    return self._грешка(error.code, str(error))
            работа.вход_име = f"input.{РАЗШИРЕНИЕ[вид]}"
            работа.папка.mkdir(parents=True, exist_ok=True)
            (работа.папка / работа.вход_име).write_bytes(тяло)
            опашка.добави(работа)
            self._json(работа.като_речник(), 202)

        def _кадър(self, параметри: dict) -> None:
            """Само с --dev: огледът праща кадър от истинския модел за сайта.

            С ``set=before|after`` кадърът е за визуалната проверка и отива в
            docs/visual-qa/<set>/ — същите камери преди и след промяната;
            ``set=scrub`` / ``set=tour`` — поредиците за началния екран (renders/<set>/)."""
            име = параметри.get("name", "")
            if not re.fullmatch(r"[a-z0-9-]{1,40}", име):
                return self._грешка(400, "лошо име на кадъра")
            набор = параметри.get("set", "")
            if набор and not re.fullmatch(r"[a-z0-9-]{1,20}", набор):
                return self._грешка(400, "лошо име на набора")
            тяло = self._тяло(8 * 1024 * 1024)
            if тяло is None:
                return
            if not (тяло[:4] == b"RIFF" and тяло[8:12] == b"WEBP"):
                return self._грешка(415, "кадърът трябва да е WebP")
            # set=scrub — поредицата за началния екран, при другите кадри на сайта
            папка = RENDERS / набор if набор in ("scrub", "tour", "tour-en") else (QA / набор if набор else RENDERS)
            папка.mkdir(parents=True, exist_ok=True)
            (папка / f"{име}.webp").write_bytes(тяло)
            self._json({"saved": str((папка / f"{име}.webp").relative_to(ROOT)), "bytes": len(тяло)})

    return Обработчик


def пусни(port: int = 8000, отвори: bool = True, dev: bool = False, host: str = "127.0.0.1") -> None:
    print("  Демо апартаментът…", flush=True)
    осигури_демото()
    данни = Данни()
    опашка = Опашка()
    обработчик = направи_обработчик(данни, опашка, dev)
    for кандидат in range(port, port + 20):
        try:
            сървър = http.server.ThreadingHTTPServer((host, кандидат), обработчик)
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"няма свободен порт между {port} и {port + 19}")
    from core import photos

    threading.Thread(target=photos.warm, name="снимките на каталога", daemon=True).start()
    адрес = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{сървър.server_port}/"
    print(f"  Dometria: {адрес}" + ("   (режим за кадри: --dev)" if dev else ""), flush=True)
    if отвори:
        import webbrowser

        webbrowser.open(адрес)
    try:
        сървър.serve_forever()
    except KeyboardInterrupt:
        print("\n  Спрян.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Dometria — уеб приложението")
    parser.add_argument("--host", default="127.0.0.1",
                        help="на кой адрес да слуша; 0.0.0.0 — и от домашната мрежа")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-open", action="store_true", help="без отваряне на браузъра")
    parser.add_argument("--dev", action="store_true",
                        help="приема кадри от огледа за сайта (/api/dev/render)")
    args = parser.parse_args(argv)
    пусни(args.port, not args.no_open, args.dev, args.host)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
