"""Кандидатите за сравнение — модели от външен генератор (засега Tripo от
няколко изгледа) до основния модел на продукта.

Кандидатът **не** сменя основния модел и не влиза в каталога сам: пази се в
`products/<id>/candidates/<cid>/`, минава същото нормализиране в Blender и
същата независима проверка (`validate.py`) и чака човек. Човекът може да го
избере за основен модел — тогава продуктът минава обичайното одобрение.

Снимките към Tripo (`select`):

* само оригиналните снимки от галерията на продукта (`source/`);
* само цял продукт на равен фон, с ясно разпознат изглед — отпред
  (задължителен) и отзад; „друг предмет“, „в стая“, „чертеж“, „отблизо“ и
  „под ъгъл“ не се изпращат никога;
* отстрани — само ако човекът посочи лява или дясна: накъде гледа снимката не
  се отгатва (и документацията на Tripo не казва коя е „left“);
* пропорциите трябва да са на този изглед (по истинските размери), а цветът —
  на изгледа отпред (иначе е друг вариант);
* поне 2 снимки, едната отпред — иначе Tripo не се ползва и се казва защо.

Редът при генериране: качване на снимките (безплатно) → **една** платена
заявка → проверка на статуса → сваляне на GLB веднага → нормализиране и
проверка (под ключа на Blender, по един модел наведнъж). Номерът на задачата
се записва веднага след създаването — „Провери задачата пак“ продължава от
него, без нова заявка.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

from core.ingest import fal, tripo
from core.ingest.record import Candidate, ModelInfo, ProductRecord, now

GENERATOR = "tripo_multiview"
LABEL = "Tripo от няколко изгледа"
BASE_CONFIDENCE = 0.6          # наша начална оценка за модел от снимки (като досегашния договор за снимка→3D),
#                                 не процент на Tripo; умножава се по независимите проверки
ACTIVE = ("uploading", "creating", "queued", "running", "downloading", "waiting_blender", "normalizing")
TURNS = (0, 90, 180, 270)
DEFAULT_TURN = 90              # Tripo изнася с лице към +X (export_orientation по подразбиране „+x“);
#                                 у нас лицето гледа към −Z → завъртане на 90° около вертикалата
FRONT_TOL, SIDE_TOL, COLOUR_DE = 0.18, 0.25, 30.0
ЗАБРАНЕНИ = {"accessory": "друг предмет", "context": "не е на равен фон (в стая)", "drawing": "чертеж",
             "detail": "отблизо или отрязан", "three_quarter": "под ъгъл — не е отпред, отзад или отстрани",
             "front_open": "с отворени врати", "top": "отгоре"}
ИМЕНА = {"front": "отпред", "back": "отзад", "left": "лява страна", "right": "дясна страна"}


# --- изгледите ------------------------------------------------------------------------

def _key(rec: ProductRecord) -> str:
    paths = [i.get("path", "") for i in rec.images if i.get("path")]
    return hashlib.sha1(json.dumps([paths, list(rec.dimensions.size or [])]).encode()).hexdigest()[:16]


def analyse_views(rec: ProductRecord, provider=None, cache_dir=None) -> list[dict]:
    """Какво показва всяка снимка — същото разпознаване като при сглобката
    (пропорции + Gemini, кеширано). Пази се в записа, за да се изпрати точно
    това, което човекът е видял."""
    from core.reconstruct.view_labels import label_views
    from core.reconstruct.views import classify_all

    if rec.view_analysis.get("key") == _key(rec):
        return rec.view_analysis["views"]
    paths = [i["path"] for i in rec.images if i.get("path") and Path(i["path"]).exists()]
    notes: list[str] = []
    views = classify_all(paths, rec.dimensions.size) if paths and rec.dimensions.size else []
    if views:
        try:
            views = label_views(rec.name, views, provider, cache_dir)
        except Exception as error:               # без Gemini — само пропорциите
            notes.append(f"изгледите — само по пропорциите (Gemini: {type(error).__name__})")
    rec.view_analysis = {"key": _key(rec), "views": [v.as_dict() for v in views], "notes": notes, "at": now()}
    return rec.view_analysis["views"]


def _gemini(view: dict) -> str | None:
    for r in view.get("reasons", []):
        for prefix in ("Gemini потвърждава: ", "Gemini: "):
            if r.startswith(prefix):
                return r[len(prefix):].split(",")[0].split(" ")[0]
    return None


def _rel(rec: ProductRecord, path: str) -> str:
    try:
        return Path(path).resolve().relative_to(rec.folder.resolve()).as_posix()
    except ValueError:
        return ""


def _body_lab(path: str):
    from core.reconstruct.views import body_colour, lab, load_rgb, product_mask

    a = load_rgb(path, 500)
    return lab(body_colour(a, product_mask(a))[None, None])[0, 0]


@dataclass
class Selection:
    ok: bool = False
    inputs: dict = field(default_factory=dict)          # изглед → пътят на снимката
    used: list = field(default_factory=list)            # [{path, key, kind, recognized_by}]
    skipped: list = field(default_factory=list)         # [{path, why}]
    why: str = ""
    suggestion: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def select(rec: ProductRecord, views: list[dict], assignments: dict | None = None) -> Selection:
    """Кои снимки отиват към Tripo и като какъв изглед. `assignments` — изборът
    на човека: {"source/2.jpg": "left" | "front" | "back" | "right" | ""}."""
    import numpy as np

    избор = {str(k): str(v) for k, v in (assignments or {}).items()}
    s = Selection()
    source = (rec.folder / "source").resolve()
    свои = {}
    for img in rec.images:
        p = img.get("path")
        if p and Path(p).exists() and Path(p).resolve().is_relative_to(source):
            свои[Path(p).resolve().as_posix()] = img
    основна = next((Path(i["path"]).resolve().as_posix() for i in rec.images
                    if i.get("view") == "primary" and i.get("path")), None)
    w, d, h = rec.dimensions.size or (0, 0, 0)
    отпред, отстрани = (w / h, d / h) if h else (0, 0)

    def пропорции(view: dict, key: str) -> bool:
        a = view.get("aspect") or 0
        if key in ("front", "back"):
            return bool(отпред) and abs(a - отпред) <= FRONT_TOL * отпред
        return bool(отстрани) and abs(a - отстрани) <= SIDE_TOL * отстрани

    кандидати = []
    for v in views:
        път = Path(v["path"]).resolve().as_posix()
        rel = _rel(rec, v["path"])
        if път not in свои:
            s.skipped.append({"path": rel or Path(v["path"]).name, "why": "не е от галерията на продукта"})
            continue
        вид, gem = v.get("kind", ""), _gemini(v)
        ключ, от = None, ""
        if rel in избор:                                         # човекът е решил
            ключ = избор[rel] or None
            if ключ is None:
                s.skipped.append({"path": rel, "why": "изключена от теб"})
                continue
            if ключ not in tripo.VIEW_KEYS:
                s.skipped.append({"path": rel, "why": f"непознат изглед „{ключ}“"})
                continue
            if вид in ЗАБРАНЕНИ:
                s.skipped.append({"path": rel, "why": f"не се изпраща: {ЗАБРАНЕНИ[вид]}"})
                continue
            от = "посочено от теб"
        elif вид == "front" and (gem == "front" or (gem is None and път == основна)):
            ключ, от = "front", ("Gemini и пропорциите" if gem else "пропорциите (основната снимка, без Gemini)")
        elif вид == "back" and gem == "back":
            ключ, от = "back", "Gemini и пропорциите"
        elif вид == "side":
            s.skipped.append({"path": rel, "why": "отстрани — лява или дясна не се отгатва; посочи я, ако си сигурен"})
            continue
        elif вид == "front":
            s.skipped.append({"path": rel, "why": "отпред по пропорциите, но не е потвърдено, че не е гърбът"})
            continue
        else:
            s.skipped.append({"path": rel, "why": ЗАБРАНЕНИ.get(вид, f"изглед „{вид}“ — не е ясно разпознат")})
            continue
        if not пропорции(v, ключ):
            s.skipped.append({"path": rel, "why": f"пропорциите ({v.get('aspect')}) не са на изглед {ИМЕНА[ключ]}"})
            continue
        кандидати.append((ключ, път, rel, вид, от))

    # изгледът отпред — първият (основната снимка е първа); другите се сверяват по цвета с него
    кандидати.sort(key=lambda c: (c[0] != "front", c[4] != "посочено от теб"))
    front_lab = None
    for ключ, път, rel, вид, от in кандидати:
        if ключ in s.inputs:
            s.skipped.append({"path": rel, "why": f"вече има снимка за изглед {ИМЕНА[ключ]}"})
            continue
        if ключ != "front" and front_lab is not None:
            try:
                de = float(np.linalg.norm(_body_lab(път) - front_lab))
            except Exception:                    # снимката не се анализира — по-добре без нея
                de = COLOUR_DE + 1
            if de > COLOUR_DE:
                s.skipped.append({"path": rel, "why": f"цветът се различава от изгледа отпред (ΔE {de:.0f}) — "
                                                      "вероятно друг вариант"})
                continue
        if ключ == "front":
            try:
                front_lab = _body_lab(път)
            except Exception:
                front_lab = None
        s.inputs[ключ] = път
        s.used.append({"path": rel, "key": ключ, "view": ИМЕНА[ключ], "kind": вид, "recognized_by": от})

    s.ok = "front" in s.inputs and len(s.inputs) >= 2
    if "front" not in s.inputs:
        s.why = "Няма ясно разпознат изглед отпред — Tripo изисква изглед отпред."
    elif len(s.inputs) < 2:
        s.why = ("Има само една подходяща снимка (отпред). Tripo иска поне две снимки на същия вариант: "
                 "отпред и още поне една отзад, отляво или отдясно.")
        if any("отстрани" in x["why"] for x in s.skipped):
            s.why += " Има снимки отстрани — посочи дали са лява или дясна, ако си сигурен."
    if not s.ok:
        s.suggestion = ("Използвай „Автоматично — най-доброто“ (сглобка или силуети по снимките) — "
                        "не харчи кредити." if свои else "Използвай „По вида, без снимки“.")
    return s


# --- генерирането ---------------------------------------------------------------------

def _cand(rec: ProductRecord, cid: str) -> Candidate:
    c = next((c for c in rec.candidates if c.id == cid), None)
    if c is None:
        raise ValueError("няма такъв кандидат")
    return c


def _folder(rec: ProductRecord, c: Candidate) -> Path:
    return rec.folder / "candidates" / c.id


def _blender_ok() -> tuple[bool, str]:
    from core.ingest.normalize import BLENDER

    return BLENDER.exists(), f"няма Blender в {BLENDER} — моделът от Tripo не може да се нормализира"


def prepare(rec_id: str, assignments: dict | None = None, provider=None, cache_dir=None) -> tuple[ProductRecord, Candidate]:
    """Всичко, което се проверява **преди** да се похарчат кредити. Връща нов
    кандидат („качва снимките“) или ValueError с обяснение."""
    rec = ProductRecord.load(rec_id)
    if not tripo.config()["configured"]:
        raise ValueError("Tripo не е настроен — липсва TRIPO_API_KEY на сървъра. Използвай сегашните генератори.")
    if rec.dimensions.size is None:
        raise ValueError("без трите размера моделът от Tripo не може да се мащабира — въведи ги")
    ok, why = _blender_ok()
    if not ok:
        raise ValueError(why + "; не пускам, за да не се харчат кредити")
    if any(c.status in ACTIVE + ("unknown",) for c in rec.candidates):
        raise ValueError("за този продукт вече има задача в Tripo (или не е ясно дали е създадена) — "
                         "изчакай я или я провери, преди да пуснеш нова")
    views = analyse_views(rec, provider, cache_dir)
    s = select(rec, views, assignments)
    if not s.ok:
        rec.save()
        raise ValueError(f"{s.why} {s.suggestion}".strip())
    for key, path in s.inputs.items():                 # формат и размер — преди качването
        try:
            tripo.prepare_image(Path(path))
        except tripo.TripoError as error:
            raise ValueError(error.message) from None
    cid = f"tripo-{now().replace(':', '').replace('-', '').replace('+0000', '')[:15].lower()}"
    while any(c.id == cid for c in rec.candidates):
        cid += "x"
    c = Candidate(id=cid, generator=GENERATOR, label=LABEL, model_version=tripo.model_version(),
                  status="uploading", images=[u | {"sha1": hashlib.sha1(Path(s.inputs[u["key"]]).read_bytes()).hexdigest()[:12]}
                                               for u in s.used],
                  turn=DEFAULT_TURN, skipped=s.skipped)
    c.event("uploading", f"{len(s.inputs)} снимки: " + ", ".join(f"{u['view']} ({u['path']})" for u in s.used))
    rec.candidates.append(c)
    rec.save()
    return rec, c


TRELLIS_TURN = 180              # премерено на 11.11.2026: TRELLIS изнася с лице към +Z, у нас лицето гледа към −Z
TRELLIS_VIEWS = {"three_quarter": "под ъгъл", "front": "отпред", "side": "отстрани", "back": "отзад"}


def _име(c: Candidate) -> str:
    """Услугата на кандидата — за съобщенията."""
    return "fal.ai" if c.generator in fal.GENERATORS else "Tripo"


def _клиент(c: Candidate):
    return fal.Client.from_env() if c.generator in fal.GENERATORS else tripo.Client.from_env()


def trellis_inputs(rec: ProductRecord, generator: str) -> list[dict]:
    """Снимките за TRELLIS: само цял продукт на равен фон, с изгледа, който магазинът
    обявява. От една снимка — под ъгъл (от нея моделът вижда най-много), иначе отпред;
    от няколко — всички различни изгледи (до четири)."""
    по_изглед = {}
    for img in rec.images:
        вид, път = img.get("view_hint"), img.get("path")
        if вид in TRELLIS_VIEWS and път and Path(път).exists() and _rel(rec, път) and вид not in по_изглед:
            по_изглед[вид] = път
    if not по_изглед:                       # магазин без обявени изгледи: основната изрязана снимка
        първа = next((i for i in rec.images if i.get("processed") and i.get("path") and Path(i["path"]).exists()
                      and _rel(rec, i["path"])), None)
        if първа:
            по_изглед["front"] = първа["path"]
    ред = [k for k in ("three_quarter", "front", "side", "back") if k in по_изглед]
    if generator == fal.SINGLE:
        ред = ред[:1]
    return [{"key": k, "view": TRELLIS_VIEWS[k], "kind": k, "path": _rel(rec, по_изглед[k]),
             "recognized_by": "магазина"} for k in ред]


def prepare_trellis(rec_id: str, generator: str) -> tuple[ProductRecord, Candidate]:
    """Проверките **преди** платената заявка към fal.ai. Връща новия кандидат."""
    if generator not in fal.GENERATORS:
        raise ValueError("непознат генератор")
    rec = ProductRecord.load(rec_id)
    if not fal.config()["configured"]:
        raise ValueError("fal.ai не е настроен — липсва FAL_KEY на сървъра. Използвай сегашните генератори.")
    if rec.dimensions.size is None:
        raise ValueError("без трите размера моделът не може да се мащабира — въведи ги")
    ok, why = _blender_ok()
    if not ok:
        raise ValueError(why.replace("от Tripo ", "") + "; не пускам, за да не се харчат пари")
    if any(c.status in ACTIVE + ("unknown",) for c in rec.candidates):
        raise ValueError("за този продукт вече има задача при външен генератор (или не е ясно дали е създадена) — "
                         "изчакай я или я провери, преди да пуснеш нова")
    снимки = trellis_inputs(rec, generator)
    if not снимки:
        raise ValueError("няма снимка на целия продукт на равен фон — TRELLIS няма от какво да направи модел")
    if generator == fal.MULTI and len(снимки) < 2:
        raise ValueError("за „от няколко изгледа“ трябват поне два различни изгледа — избери „TRELLIS от една снимка“")
    for s in снимки:
        try:
            fal.image_data_uri(rec.folder / s["path"])
        except fal.GeneratorError as error:
            raise ValueError(error.message) from None
    cid = f"trellis-{now().replace(':', '').replace('-', '').replace('+0000', '')[:15].lower()}"
    while any(c.id == cid for c in rec.candidates):
        cid += "x"
    c = Candidate(id=cid, generator=generator, label=fal.GENERATORS[generator], model_version="fal-ai/trellis",
                  status="creating", turn=TRELLIS_TURN,
                  images=[s | {"sha1": hashlib.sha1((rec.folder / s["path"]).read_bytes()).hexdigest()[:12]} for s in снимки])
    c.event("creating", f"{len(снимки)} снимки: " + ", ".join(f"{s['view']} ({s['path']})" for s in снимки))
    rec.candidates.append(c)
    rec.save()
    return rec, c


def _run_trellis(rec_id: str, cid: str, client, lock, waiting) -> ProductRecord:
    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    try:
        client = client or fal.Client.from_env()
        c.task_id = client.submit([rec.folder / i["path"] for i in c.images], multi=c.generator == fal.MULTI)   # платената заявка — веднъж
        _set(rec, c, "queued", f"заявка {c.task_id} ({c.model_version})")
        return _follow(rec_id, cid, client, lock, waiting)
    except tripo.TripoError as error:
        return _fail(rec_id, cid, error)
    except Exception as error:                               # последната защита — съобщение, не срив
        return _fail(rec_id, cid, tripo.TripoError("unknown", fal.redact(tripo.redact(f"{type(error).__name__}: {error}"))))


def run(rec_id: str, cid: str, client: tripo.Client | None = None, lock=None, waiting: list | None = None) -> ProductRecord:
    """Качване → задача (един път) → статус → сваляне → нормализиране → проверка."""
    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    if c.generator in fal.GENERATORS:
        return _run_trellis(rec_id, cid, client, lock, waiting)
    try:
        client = client or tripo.Client.from_env()
        tokens = {}
        for img in c.images:
            token, prepared = client.upload(rec.folder / img["path"])
            tokens[img["key"]] = token
            if prepared.converted:
                img["sent_as"] = "PNG без загуба (Tripo приема при качване само JPEG и PNG)"
        _set(rec, c, "creating", "снимките са качени")
        c.task_id = client.create_multiview(tokens)          # платената заявка — веднъж
        _set(rec, c, "queued", f"задача {c.task_id} (модел {c.model_version})")
        return _follow(rec_id, cid, client, lock, waiting)
    except tripo.TripoError as error:
        return _fail(rec_id, cid, error)
    except Exception as error:                               # последната защита — съобщение, не срив
        return _fail(rec_id, cid, tripo.TripoError("unknown", tripo.redact(f"{type(error).__name__}: {error}")))


def resume_check(rec_id: str, cid: str) -> None:
    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    if not c.task_id:
        raise ValueError("за този кандидат няма записан номер на задача — провери в конзолата на Tripo; "
                         "нова генерация пускай само ако там няма задача")
    if c.status in ACTIVE:
        raise ValueError("задачата вече се следи")
    if c.status == "ready":
        raise ValueError("кандидатът вече е готов")
    if c.generator in fal.GENERATORS:
        if not fal.config()["configured"]:
            raise ValueError("fal.ai не е настроен — липсва FAL_KEY на сървъра")
    elif not tripo.config()["configured"]:
        raise ValueError("Tripo не е настроен — липсва TRIPO_API_KEY на сървъра")


def resume(rec_id: str, cid: str, client: tripo.Client | None = None, lock=None, waiting: list | None = None) -> ProductRecord:
    """Същата задача отново — статус и сваляне, **без** нова заявка за генериране."""
    resume_check(rec_id, cid)
    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    _set(rec, c, "queued", "проверка на същата задача пак")
    try:
        return _follow(rec_id, cid, client or _клиент(c), lock, waiting)
    except tripo.TripoError as error:
        return _fail(rec_id, cid, error)


def _set(rec: ProductRecord, c: Candidate, status: str, note: str = "", progress: int | None = None) -> None:
    c.status = status
    if progress is not None:
        c.progress = progress
    c.event(status, note)
    rec.save()


def _follow(rec_id, cid, client, lock, waiting) -> ProductRecord:
    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    последно = [c.status, c.progress]

    def update(t: dict) -> None:
        status = t.get("status") if t.get("status") in ("queued", "running") else c.status
        progress = t.get("progress") if isinstance(t.get("progress"), int) else c.progress
        if [status, progress] != последно:
            последно[:] = [status, progress]
            c.status, c.progress = status, progress
            c.updated_at = now()
            rec.save()

    task = client.wait(c.task_id, on_update=update)
    c.credits_consumed = task.get("credits_consumed")
    c.tripo_created_at, c.tripo_completed_at = task.get("created_at") or "", task.get("completed_at") or ""
    folder = _folder(rec, c)
    folder.mkdir(parents=True, exist_ok=True)
    от_fal = c.generator in fal.GENERATORS
    (folder / ("fal.json" if от_fal else "tripo.json")).write_text(
        json.dumps((fal.public_task if от_fal else tripo.public_task)(task), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    _set(rec, c, "downloading", f"задачата е готова в {_име(c)}" + (f" ({c.credits_consumed} кредита)"
                                                                    if c.credits_consumed is not None else ""), 100)
    url = (task.get("output") or {}).get("model_url")
    client.download(url, folder / "raw.glb")
    if от_fal:                                   # входът беше потъмнен (fal.GAIN) — текстурата обратно
        shutil.copy2(folder / "raw.glb", folder / "raw.fal.glb")
        if fal.brighten_glb(folder / "raw.glb"):
            c.event(c.status, f"текстурата е изсветлена ×{1 / fal.GAIN:.2f} (входът е потъмнен за TRELLIS)")
    c.raw_path = str(folder / "raw.glb")
    rec.save()
    return _local(rec_id, cid, lock, waiting)


def _local(rec_id: str, cid: str, lock=None, waiting: list | None = None) -> ProductRecord:
    """Нормализиране и проверка — под ключа на Blender (по един модел наведнъж)."""
    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    _set(rec, c, "waiting_blender", "чака Blender")
    if waiting is not None:
        waiting.append(rec_id)
    взет = False
    try:
        if lock is not None:
            lock.acquire()
            взет = True
        if waiting is not None and rec_id in waiting:
            waiting.remove(rec_id)
        rec = ProductRecord.load(rec_id)
        c = _cand(rec, cid)
        _set(rec, c, "normalizing", f"Blender: мащаб до истинските размери, лицето завъртяно на {c.turn}°")
        _normalize_validate(rec, c)
        _set(rec, c, "ready", f"готов: увереност {c.model.model_confidence}"
                              + (" — нужен е преглед" if c.validation.review_required else ""))
    except Exception as error:
        rec = ProductRecord.load(rec_id)
        c = _cand(rec, cid)
        c.error, c.error_kind = tripo.redact(f"нормализирането или проверката не минаха: {error}")[:400], "local"
        _set(rec, c, "failed", c.error)
    finally:
        if waiting is not None and rec_id in waiting:
            waiting.remove(rec_id)
        if взет:
            lock.release()
    return ProductRecord.load(rec_id)


def _normalize_validate(rec: ProductRecord, c: Candidate) -> None:
    from core.ingest.normalize import accuracy, measure_glb, normalize_external
    from core.ingest.validate import final_confidence, validate

    folder = _folder(rec, c)
    raw = Path(c.raw_path)
    if not raw.exists():
        raise FileNotFoundError("няма свален модел от генератора")
    real = rec.dimensions.size
    for stale in ("model.glb", "model.lod1.glb", "model.lod2.glb"):
        (folder / stale).unlink(missing_ok=True)
    shutil.rmtree(folder / "previews", ignore_errors=True)
    report = normalize_external(raw, folder / "model.glb", real, rec.category or "", turn=c.turn)
    m = measure_glb(folder / "model.glb")
    v = validate(folder / "model.glb", real, rec.images, folder / "previews")
    точност = v.dimension_accuracy or 0.0
    v.checks = [
        {"what": "габарит, мм", "reference": list(real), "generated": m["size_mm"], "ok": точност >= 0.98,
         "note": f"точност {точност:.3f}"},
        {"what": "силует (IoU, най-близкият ъгъл)", "reference": "снимка на равен фон",
         "generated": v.silhouette_score if v.silhouette_score is not None else "няма снимка за сравнение",
         "ok": v.silhouette_score is not None and v.silhouette_score >= 0.6, "note": v.best_view},
        {"what": "цвят (1 − ΔE/100)", "reference": "снимка на равен фон",
         "generated": v.colour_match if v.colour_match is not None else "няма снимка за сравнение",
         "ok": v.colour_match is not None and v.colour_match >= 0.7, "note": ""},
    ]
    # без независимо сравнение — винаги „нужен е преглед“; оценка на Tripo или на ИИ не се ползва
    v.review_required = v.silhouette_score is None or not all(ch["ok"] for ch in v.checks)
    v.confidences = {"overall": final_confidence(BASE_CONFIDENCE, v)}
    c.model = ModelInfo(path=str(folder / "model.glb"), lod1=report.get("lod1", ""), lod2=report.get("lod2", ""),
                        provider="fal" if c.generator in fal.GENERATORS else "tripo", method=c.generator or GENERATOR,
                        kind="reconstruction", builder="trellis" if c.generator in fal.GENERATORS else "tripo",
                        model_confidence=v.confidences["overall"], generated_mm=report.get("generated_mm", []),
                        final_mm=m["size_mm"], scale_correction=report.get("scale", []), faces=m["faces"],
                        notes=[f"{c.label or _име(c)} ({c.model_version}), задача {c.task_id}",
                               (f"лицето завъртяно на {c.turn}° (посоката на лицето от TRELLIS не е обявена); "
                                if c.generator in fal.GENERATORS else
                                f"лицето завъртяно на {c.turn}° (Tripo изнася с лице към +X по документацията); ")
                               + "ако е обърнато — избери друга посока и нормализирай пак, без нова заявка",
                               *report.get("notes", [])],
                        views=[{"path": i["path"], "kind": i["key"]} for i in c.images])
    c.validation = v
    c.error, c.error_kind = "", ""
    if accuracy(real, m["size_mm"]) < 0.98:
        c.model.notes.append("габаритът след нормализирането се разминава с истинския")


def renormalize_check(rec_id: str, cid: str, turn: int) -> None:
    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    if turn not in TURNS:
        raise ValueError("посоката е 0, 90, 180 или 270°")
    if not c.raw_path or not Path(c.raw_path).exists():
        raise ValueError("няма свален модел от Tripo за този кандидат")
    if c.status in ACTIVE:
        raise ValueError("кандидатът още се обработва")
    if rec.dimensions.size is None:
        raise ValueError("без трите размера моделът не може да се мащабира")


def renormalize(rec_id: str, cid: str, turn: int, lock=None, waiting: list | None = None) -> ProductRecord:
    """Нова посока на лицето — от вече сваления модел, без заявка към Tripo."""
    renormalize_check(rec_id, cid, turn)
    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    c.turn = turn
    rec.save()
    return _local(rec_id, cid, lock, waiting)


def use(rec_id: str, cid: str) -> ProductRecord:
    """Човекът избира кандидата за основен модел → обичайното одобрение."""
    from core.ingest.normalize import accuracy

    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    if c.status != "ready" or c.model is None or c.validation is None:
        raise ValueError("само готов и проверен кандидат може да стане основен модел")
    if rec.dimensions.size is None or accuracy(rec.dimensions.size, c.model.final_mm) < 0.98:
        raise ValueError("размерите са променени след нормализирането — нормализирай кандидата пак")
    if rec.status == "APPROVED":
        raise ValueError("продуктът вече е в каталога")
    rec.model = c.model.model_copy(deep=True)
    rec.validation = c.validation.model_copy(deep=True)
    rec.mark("VALIDATED", f"основен модел: кандидат {c.id} ({c.label or LABEL}, задача {c.task_id}) — избран от човек")
    c.event("chosen", "избран за основен модел")
    rec.save()
    return rec


def _fail(rec_id: str, cid: str, error: tripo.TripoError) -> ProductRecord:
    rec = ProductRecord.load(rec_id)
    c = _cand(rec, cid)
    c.error, c.error_kind = fal.redact(tripo.redact(error.message)), error.kind
    статус = {"timeout": "timeout", "uncertain": "unknown"}.get(error.kind, "failed")
    _set(rec, c, статус, c.error)
    return rec
