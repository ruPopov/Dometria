#!/usr/bin/env python3
"""АрхиСтудио като уеб приложение.

    python server.py                 # http://127.0.0.1:8000
    python server.py --port 8080 --no-open

Сайтът (`web/`) и огледът (`viewer/`) са статични страници; тук е онова,
което те не могат сами: данните от каталога и модела, качването на
чертеж и опашката, която го превръща в обзаведен 3D апартамент — със
същия код като `read.py` и `build.py`.

Само стандартната библиотека, както и досега: `http.server` е достатъчен
за приложение с един потребител на собствения си компютър. Затова и
слуша само на 127.0.0.1 — навън не се вижда.

Адреси:

    /                   началната страница
    /upload             „Започни с план"
    /catalog            каталогът
    /viewer             огледът на демо апартамента
    /materials, /lighting — огледът, отворен на съответния раздел
    /demo/…             построеното демо (out/demo)
    /plans/<id>/…       построено от качен чертеж (out/web/<id>)
    /api/site           числата и стиловете за началната страница
    /api/catalogue      всички потвърдени продукти
    /api/plans          POST: качване на чертеж
    /api/plans/<id>     състоянието на обработката
"""
from __future__ import annotations

import argparse
import contextlib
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
РАЗШИРЕНИЕ = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
ИД = re.compile(r"^[0-9a-f]{12}$")

mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("model/gltf+json", ".gltf")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/webp", ".webp")

СТРАНИЦИ = {"/": "index.html", "/upload": "upload.html", "/catalog": "catalog.html"}
ПРЕНАСОЧВАНИЯ = {
    "/viewer": "/demo/viewer.html",
    "/styles": "/#stilove",
    "/materials": "/demo/viewer.html?tab=materials",
    "/lighting": "/demo/viewer.html?time=night&tab=light",
}


# --- обработката на чертеж -----------------------------------------------------

ЕТАПИ = {
    "чака": "Чака своя ред",
    "разчитане": "Gemini разчита чертежа",
    "план": "Смята мащаба и помещенията",
    "строеж": "Строи 3D модела и го обзавежда",
    "готово": "Готово",
    "грешка": "Не стана",
}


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
            "done": self.етап in ("готово", "грешка"),
            "error": self.грешка, "error_kind": self.вид_грешка, "advice": self.съвет,
            "result": self.резултат, "created": данни["създадена"], "failed_at": self.спряла,
            "image": f"/plans/{self.id}/{self.вход_име}" if self.вход_име else None,
        }

    вход_име: str | None = None
    спряла: str | None = None           # на кой етап е спряла, ако е с грешка

    @property
    def папка(self) -> Path:
        return PLANS_DIR / self.id

    def запиши(self) -> None:
        self.папка.mkdir(parents=True, exist_ok=True)
        (self.папка / "status.json").write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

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

    вход = работа.папка / работа.вход_име

    def смени(етап: str) -> None:
        работа.етап = етап
        работа.запиши()

    def неуспех(текст: str, вид: str, съвет: str | None) -> None:
        работа.грешка, работа.вид_грешка, работа.съвет = текст, вид, съвет
        работа.спряла = работа.етап
        смени("грешка")

    try:
        смени("разчитане")
        try:
            доставчик = get_provider("google")
            raw = доставчик.read_plan([вход], hint=работа.подсказка)
        except ProviderError as error:
            неуспех(str(error), error.kind, СЪВЕТ.get(error.kind))
            return
        (работа.папка / "raw-plan.json").write_text(raw.model_dump_json(indent=2),
                                                     encoding="utf-8")

        смени("план")
        try:
            прочетено = read_plan(raw, known_area_m2=работа.площ)
            project = прочетено.project.model_copy(update={"name": работа.име})
            стаи = detect_rooms(project)
        except ValueError as error:
            неуспех(f"От прочетеното не става план: {error}", "plan",
                    "Добави известната площ на жилището или подсказка и опитай пак.")
            return
        (работа.папка / "plan.json").write_text(
            project.model_dump_json(indent=2, exclude_none=True), encoding="utf-8")

        смени("строеж")
        дневник = io.StringIO()
        with contextlib.redirect_stdout(дневник):
            build_output(project, работа.папка, furnish=True)
        (работа.папка / "build.log").write_text(дневник.getvalue(), encoding="utf-8")

        модел = json.loads((работа.папка / "model.json").read_text(encoding="utf-8"))
        калибриране = прочетено.calibration
        работа.резултат = {
            "rooms": [{"name": r.name, "area_m2": round(r.area_m2, 2)} for r in стаи],
            "area_m2": round(sum(r.area_m2 for r in стаи), 2),
            "walls": len(project.walls), "openings": len(project.openings),
            "scale": {"method": калибриране.method,
                      "mm_per_px": round(калибриране.mm_per_px, 3),
                      "used": len(калибриране.used), "rejected": len(калибриране.rejected)},
            "warnings": прочетено.warnings,
            "styles": [{"id": име, "total_eur": стил["total"].get("total_eur"),
                        "items": стил["total"].get("total_items")}
                       for име, стил in (модел.get("styles") or {}).items()],
            "viewer": f"/plans/{работа.id}/viewer.html",
        }
        смени("готово")
    except Exception as error:          # последната защита: съобщение, не мълчание
        (работа.папка / "error.log").write_text(repr(error), encoding="utf-8")
        неуспех(f"Неочаквана грешка при обработката: {type(error).__name__}: {error}",
                "other", "Опитай пак; ако се повтаря, прати чертежа за преглед.")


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

    def _работи(self) -> None:
        while True:
            работа = self._опашка.get()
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


def от_изхода(папка: Path, път: str) -> Path | None:
    """Файл от построен апартамент. Огледът (html, js, three.js) се чете от
    `viewer/`, не от копието, което `build.py` оставя до модела — иначе
    старо копие показва стар оглед."""
    return в_папката(VIEWER, път) or в_папката(папка, път)


def направи_обработчик(данни: Данни, опашка: Опашка, dev: bool = False):
    class Обработчик(http.server.BaseHTTPRequestHandler):
        server_version = "ArchiStudio"

        def log_message(self, fmt, *args):     # само грешките — тихо като build.py
            if args and str(args[1])[:1] in "45":
                sys.stderr.write(f"  {self.command} {self.path} → {args[1]}\n")

        # --- отговори
        def _json(self, данни_, код: int = 200) -> None:
            тяло = json.dumps(данни_, ensure_ascii=False).encode("utf-8")
            self.send_response(код)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(тяло)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(тяло)

        def _грешка(self, код: int, текст: str) -> None:
            self._json({"error": текст}, код)

        def _пренасочи(self, къде: str) -> None:
            self.send_response(302)
            self.send_header("Location", къде)
            self.end_headers()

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
            if self.headers.get("If-None-Match") == отпечатък:
                self.send_response(304)
                self.send_header("ETag", отпечатък)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return
            тяло = път.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", вид)
            self.send_header("Content-Length", str(len(тяло)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("ETag", отпечатък)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(тяло)

        def _страница_404(self) -> None:
            страница = WEB / "404.html"
            тяло = страница.read_bytes() if страница.exists() else b"404"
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
            адрес = urlparse(self.path)
            път = адрес.path.rstrip("/") or "/"

            if път in СТРАНИЦИ:
                return self._файл(WEB / СТРАНИЦИ[път])
            if път in ПРЕНАСОЧВАНИЯ:
                return self._пренасочи(ПРЕНАСОЧВАНИЯ[път])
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

            if път == "/api/site":
                from core.site import модел, за_сайта

                отговор = за_сайта(данни.каталог(), модел(DEMO_DIR / "model.json"))
                отговор["stats"]["tests"] = данни.тестове
                отговор["renders"] = sorted(p.stem for p in RENDERS.glob("*.webp"))
                return self._json(отговор)
            if път == "/api/catalogue":
                from core.site import ВИДОВЕ, каталог

                return self._json({"products": каталог(данни.каталог()), "categories": ВИДОВЕ})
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
            адрес = urlparse(self.path)
            параметри = {k: v[0] for k, v in parse_qs(адрес.query).items()}
            if адрес.path == "/api/plans":
                return self._качи(параметри)
            if адрес.path == "/api/dev/render" and dev:
                return self._кадър(параметри)
            return self._грешка(404, "няма такъв адрес")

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

        def _качи(self, параметри: dict) -> None:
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
            име = (параметри.get("name") or "Качен чертеж").strip()[:80] or "Качен чертеж"
            работа = Работа(id=uuid.uuid4().hex[:12], име=име, площ=площ,
                            подсказка=(параметри.get("hint") or "").strip()[:300])
            работа.вход_име = f"input.{РАЗШИРЕНИЕ[вид]}"
            работа.папка.mkdir(parents=True, exist_ok=True)
            (работа.папка / работа.вход_име).write_bytes(тяло)
            опашка.добави(работа)
            self._json(работа.като_речник(), 202)

        def _кадър(self, параметри: dict) -> None:
            """Само с --dev: огледът праща кадър от истинския модел за сайта.

            С ``set=before|after`` кадърът е за визуалната проверка и отива в
            docs/visual-qa/<set>/ — същите камери преди и след промяната."""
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
            папка = QA / набор if набор else RENDERS
            папка.mkdir(parents=True, exist_ok=True)
            (папка / f"{име}.webp").write_bytes(тяло)
            self._json({"saved": str((папка / f"{име}.webp").relative_to(ROOT)), "bytes": len(тяло)})

    return Обработчик


def пусни(port: int = 8000, отвори: bool = True, dev: bool = False) -> None:
    print("  Демо апартаментът…", flush=True)
    осигури_демото()
    данни = Данни()
    опашка = Опашка()
    обработчик = направи_обработчик(данни, опашка, dev)
    for кандидат in range(port, port + 20):
        try:
            сървър = http.server.ThreadingHTTPServer(("127.0.0.1", кандидат), обработчик)
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"няма свободен порт между {port} и {port + 19}")
    адрес = f"http://127.0.0.1:{сървър.server_port}/"
    print(f"  АрхиСтудио: {адрес}" + ("   (режим за кадри: --dev)" if dev else ""), flush=True)
    if отвори:
        import webbrowser

        webbrowser.open(адрес)
    try:
        сървър.serve_forever()
    except KeyboardInterrupt:
        print("\n  Спрян.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="АрхиСтудио — уеб приложението")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-open", action="store_true", help="без отваряне на браузъра")
    parser.add_argument("--dev", action="store_true",
                        help="приема кадри от огледа за сайта (/api/dev/render)")
    args = parser.parse_args(argv)
    пусни(args.port, not args.no_open, args.dev)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
