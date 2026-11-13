"""Пакетен внос: много мебели от един магазин наведнъж, през TRELLIS.

    .venv/bin/python -m tools.batch_trellis --shop jysk --target 200 --max-usd 6 [--dry]

Стъпки за всеки продукт — същите като в Dometria Studio, само без човек:
адресът се чете (core.ingest.pipeline.analyze), размерите от страницата се
приемат, за TRELLIS се взима снимка на равен фон (или основната снимка се
изрязва с core.ingest.cutout), заявката към fal.ai е **една**, моделът се
нормализира в Blender и се одобрява видим в каталога.

Изборът: мебелите на магазина (от sitemap), които ги няма в каталога, по стаи
с квоти и във всяка стая — по раздели на ред, без разновидности на един и същ
модел (различаващи се само по цвят). Стилът (модерен, скандинавски,
класически) се избира по материала и цвета от името, изравнено по 1/3.

Ходът се вижда в студиото: всеки продукт е обикновен запис във вноса, а
общото — в var/batch-trellis.json (GET /api/batch). Платените заявки се броят
и над --max-usd нова не тръгва.
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import threading
import time
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "var" / "batch-trellis.json"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Dometria-katalog"}

# раздел на JYSK → (стая, вид у нас, ако разпознаването не реши)
РАЗДЕЛИ = {
    "dnevna/raztegatelni-divani": ("хол", "sofa"), "dnevna/kresla": ("хол", "armchair"),
    "dnevna/masichki-za-kafe": ("хол", "coffee_table"), "dnevna/tv-shkafove": ("хол", "tv_stand"),
    "dnevna/taburetki": ("хол", "ottoman"), "skhranenie/etazherki": ("хол", "cabinet"),
    "trapezariya/kukhnenski-stolove": ("трапезария", "chair"), "trapezariya/kukhnenski-masi": ("трапезария", "dining_table"),
    "trapezariya/byufeti": ("трапезария", "cabinet"), "trapezariya/vitrini": ("трапезария", "cabinet"),
    "trapezariya/bar-stolove-i-bar-masi": ("трапезария", "bar_stool"), "trapezariya/konzolni-masi": ("трапезария", "side_table"),
    "spalnya/legla": ("спалня", "bed"), "spalnya/noshchni-shkafcheta": ("спалня", "nightstand"),
    "skhranenie/garderobi": ("спалня", "wardrobe"), "skhranenie/skrinove": ("спалня", "cabinet"),
    "koridor/mebeli-za-koridor": ("коридор", "shoe_rack"), "skhranenie/skhranenie-na-obuvki": ("коридор", "shoe_rack"),
    "skhranenie/stoyki-za-drekhi": ("коридор", "coat_rack"), "domashni-potrebi/ogledala": ("коридор", "mirror"),
    "ofis/byura": ("кабинет", "desk"), "ofis/reguliruemi-byura": ("кабинет", "desk"), "ofis/ofis-stolove": ("кабинет", "chair"),
    "domashni-potrebi/detski-mebeli": ("детска", "cabinet"),
    "domashni-potrebi/osvetlenie": ("осветление", "floor_lamp"),
}
КВОТИ = {"хол": 52, "спалня": 44, "трапезария": 40, "коридор": 20, "кабинет": 22, "детска": 7, "осветление": 15}

# Home Max: адресите са без раздел — видът е по началото на името
# (начало, вид у нас, стая, квота); уредите стават за всеки стил
УРЕДИ = [
    ("hladilnik", "fridge", "кухня", 18), ("sudomiyalna-mashina", "dishwasher", "кухня", 14),
    ("gotvarska-pechka", "stove", "кухня", 14), ("furna-za-vgrajdane", "oven", "кухня", 7), ("malka-furna", "oven", "кухня", 3),
    ("absorbator", "hood", "кухня", 10), ("mikrovulnova", "microwave", "кухня", 10),
    ("kafemashina", "coffee_machine", "кухня", 6),
    ("peralnya", "washer", "баня", 14), ("sushilnya", "dryer", "баня", 4), ("bojler", "water_heater", "баня", 8),
    ("klimatik", "air_conditioner", "хол", 18), ("televizor", "tv", "хол", 14),
    ("konvektor", "heater", "хол", 5), ("maslen-radiator", "heater", "хол", 3),
    ("prahosmukachka", "vacuum", "хол", 4),
]
НОВИ_ВИДОВЕ = {"air_conditioner": "Климатик", "dishwasher": "Съдомиялна", "microwave": "Микровълнова",
               "dryer": "Сушилня", "water_heater": "Бойлер", "heater": "Отоплителен уред",
               "coffee_machine": "Кафемашина", "vacuum": "Прахосмукачка"}
ВСИЧКИ_СТИЛОВЕ = ["modern", "nordic", "classic"]

# стилът — по думите в името (корените; тежестта е колко силно казва стила)
СТИЛ_ДУМИ = {
    "nordic": {"дъб": 2, "натурал": 2, "бял": 1, "бяла": 1, "бяло": 1, "бук": 2, "светл": 1, "бамбук": 2, "ракит": 2,
               "лен": 1, "бежов": 1, "пясък": 1, "крем": 1, "сламен": 2, "ратан": 1},
    "modern": {"черн": 2, "сив": 1, "метал": 2, "хром": 2, "стъкл": 2, "антрацит": 2, "бетон": 2, "графит": 2,
               "гланц": 2, "мат": 1, "буклe": 1, "букле": 1},
    "classic": {"орех": 2, "кадифе": 2, "тъмн": 1, "махагон": 2, "мрамор": 2, "злат": 2, "месинг": 2, "кафяв": 1,
                "зелен": 1, "капитон": 2, "кожа": 1, "бордо": 2, "синьо": 1, "син ": 1},
}


# --- състоянието (вижда се и в студиото) --------------------------------------
class Състояние:
    def __init__(self, target: int, max_usd: float, price: float):
        self.lock = threading.Lock()
        стар = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
        self.run = стар.get("run", 1) + 1 if стар else 1
        # предишните пакети остават: целта, разходът и записите се трупат
        self.d = {"started": datetime.now().isoformat(timespec="seconds"), "running": True, "run": self.run,
                  "target": стар.get("target", 0) + target, "run_target": target,
                  "max_usd": max_usd, "price_usd": price, "submits": стар.get("submits", 0),
                  "run_submits_from": стар.get("submits", 0),
                  "items": {u: i for u, i in стар.get("items", {}).items() if i.get("status") in ("approved", "failed")}}
        self.save()

    def save(self) -> None:
        STATE.parent.mkdir(exist_ok=True)
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tmp.replace(STATE)

    def item(self, url: str, **kw) -> None:
        with self.lock:
            self.d["items"].setdefault(url, {}).update(kw, at=datetime.now().isoformat(timespec="seconds"))
            self.save()

    def брой(self, status: str, само_този: bool = True) -> int:
        return sum(1 for i in self.d["items"].values()
                   if i.get("status") == status and (not само_този or i.get("run") == self.run))

    def може_заявка(self) -> bool:
        with self.lock:                                     # --max-usd е за този пакет
            if (self.d["submits"] - self.d["run_submits_from"] + 1) * self.d["price_usd"] > self.d["max_usd"] + 1e-9:
                return False
            self.d["submits"] += 1
            self.save()
            return True


# --- изборът ------------------------------------------------------------------
def sitemap(база: str) -> list[str]:
    def get(u):
        return urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60).read().decode("utf-8", "replace")

    корен = get(f"{база}/sitemap.xml")
    страници = re.findall(r"<loc>([^<]+)</loc>", корен)
    out = []
    for s in страници:
        out += re.findall(r"<loc>([^<]+)</loc>", get(s.replace("&amp;", "&")))
    return [u.split("?")[0].rstrip("/") for u in out]


def sitemap_gz(база: str) -> list[str]:
    """Home Max: sitemap → sitemap-N.xml.gz."""
    import gzip

    def get(u):
        return urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=60).read()

    корен = get(f"{база}/sitemap/sitemap.xml").decode("utf-8", "replace")
    out = []
    for s in re.findall(r"<loc>([^<]+)</loc>", корен):
        данни = get(s)
        try:
            данни = gzip.decompress(данни)
        except OSError:
            pass
        out += re.findall(r"<loc>([^<]+)</loc>", данни.decode("utf-8", "replace"))
    return [u.split("?")[0].rstrip("/") for u in out]


def избери_уреди(адреси: list[str], вече: set[str], target: int) -> list[tuple[str, str, str, str]]:
    """[(адрес, вид, стая, вид)] — по квоти на вид, видовете на ред; без разновидности
    (адресът без последната дума — цвят или код: …-355cben и …-355cben-sl)."""
    мащаб = target / sum(к for *_, к in УРЕДИ)
    по_вид: dict[str, list] = {}
    квоти: dict[str, int] = collections.Counter()
    for начало, вид, стая, квота in УРЕДИ:
        видени = set()
        for u in sorted(адреси):
            име = u.rsplit("/", 1)[-1]
            if not име.startswith(начало + "-") or u in вече:
                continue
            ключ = име.rsplit("-", 1)[0]
            if ключ in видени:
                continue
            видени.add(ключ)
            по_вид.setdefault(вид, []).append((u, начало, стая, вид))
        квоти[вид] += max(1, round(квота * мащаб * 1.3))
    for вид in по_вид:
        по_вид[вид] = по_вид[вид][:квоти[вид]]
    избрани, взети = [], collections.Counter()
    while any(по_вид.values()):
        вид = min((в for в in по_вид if по_вид[в]), key=lambda в: взети[в] / квоти[в])
        избрани.append(по_вид[вид].pop(0))
        взети[вид] += 1
    return избрани


def _размери_на_уреда(rec, вид: str) -> None:
    """Климатикът: Home Max пише размерите в разбъркан ред (250×777×197) — ширината е
    най-голямата, височината втората, дълбочината най-малката. Телевизорът без
    размери: от диагонала (16:9) — оценка, и така пише в каталога."""
    d = rec.dimensions
    if вид == "air_conditioner" and d.size:
        ш, в, дъл = sorted(d.size, reverse=True)
        d.width_mm, d.height_mm, d.depth_mm = ш, в, дъл
        rec.warnings.append("размерите на климатика са подредени: ширина, височина, дълбочина")
    if d.size is None and вид in ("dishwasher", "oven"):
        # уредите за вграждане са по стандартна ниша: съдомиялната 45 или 60 см широка,
        # фурната 59,5 × 56,7 × 59,5 — оценка, и така пише в каталога
        if вид == "dishwasher":
            m = re.search(r"\b(45|60)\s*см", rec.name)
            размер = (448.0 if m.group(1) == "45" else 598.0, 550.0, 820.0) if m else None
        else:
            размер = (595.0, 567.0, 595.0) if "вграждане" in rec.name.lower() else None
        if размер:
            d.width_mm, d.depth_mm, d.height_mm = размер
            d.source, d.confidence, d.missing = "estimate_standard", 0.6, []
            rec.warnings.append("размерите са стандартната ниша за вграждане — оценка, не са от магазина")
    if вид == "tv" and d.size is None:
        текст = " ".join([rec.name] + [f"{k}: {v}" for k, v in rec.specs.items() if "екран" in k.lower() or "диагонал" in k.lower()])
        m = re.search(r"(\d{2,3})\s*(?:\"|”|″|инча|inch)", текст)
        if m:
            диаг = int(m.group(1)) * 25.4
            d.width_mm, d.height_mm, d.depth_mm = round(диаг * 0.8716 * 1.03), round(диаг * 0.4903 * 1.05), 90.0
            d.source, d.confidence, d.missing = "estimate_screen", 0.6, []
            rec.warnings.append(f"размерите са оценка по диагонала {m.group(1)}\" (16:9, с рамката) — не са от магазина")


def _име(u: str) -> str:
    """Името на продукта в адреса — най-дългата част след раздела (без „/cvyat-…“)."""
    return max(u.split("/")[5:], key=lambda x: len(x.split("-")))


def избери(адреси: list[str], вече: set[str], target: int, стаи: set[str] | None = None) -> list[tuple[str, str, str, str]]:
    """[(адрес, раздел, стая, вид)] — по квоти и раздели на ред, без разновидности."""
    по_раздел: dict[str, list[str]] = collections.defaultdict(list)
    родители = {u.rsplit("/", 1)[0] for u in адреси}
    for u in адреси:
        if len(u.split("/")) < 6 or u in родители or len(_име(u).split("-")) <= 3:     # раздел, не продукт
            continue
        if "/osvetlenie/" in u and "/osvetlenie/lampi/" not in u:                    # батерии, вериги, проектори
            continue
        части = u.split("/")
        if len(части) < 6:
            continue
        раздел = "/".join(части[3:5])
        if раздел in РАЗДЕЛИ and u not in вече:
            по_раздел[раздел].append(u)
    # общите думи в раздела (вид, цвят) не са име на модел — името е рядка дума
    for раздел, адр in по_раздел.items():
        честота = collections.Counter(t for u in адр for t in set(_име(u).split("-")))
        общи = {t for t, n in честота.items() if n > max(3, 0.12 * len(адр)) or len(t) < 3}
        видени, уникални = set(), []
        for u in sorted(адр):
            думи = [t for t in _име(u).split("-") if t not in общи and not t.isdigit()]
            ключ = думи[0] if думи else u
            if ключ not in видени:
                видени.add(ключ)
                уникални.append(u)
        по_раздел[раздел] = уникални
    квоти = {с: к for с, к in КВОТИ.items() if not стаи or с in стаи}
    мащаб = target / sum(квоти.values())
    по_стая = {}
    for стая, квота in квоти.items():
        раздели = [р for р in РАЗДЕЛИ if РАЗДЕЛИ[р][0] == стая and по_раздел.get(р)]
        опашки = {р: list(по_раздел[р]) for р in раздели}
        нужни = max(1, round(квота * мащаб * 1.35))         # с резерв — част от продуктите отпадат
        ред = []
        while нужни > 0 and any(опашки.values()):
            for р in раздели:
                if опашки[р] and нужни > 0:
                    ред.append((опашки[р].pop(0), р, стая, РАЗДЕЛИ[р][1]))
                    нужни -= 1
        по_стая[стая] = ред
    # стаите на ред според дела си: ако почти нищо не отпада, целта се стига с всички стаи,
    # а не с първите две (така първият пакет изчерпа хола и спалнята)
    избрани, взети = [], collections.Counter()
    while any(по_стая.values()):
        стая = min((с for с in по_стая if по_стая[с]), key=lambda с: взети[с] / квоти[с])
        избрани.append(по_стая[стая].pop(0))
        взети[стая] += 1
    return избрани


def стил(име: str, брой: collections.Counter) -> str:
    """Най-подходящият по думите в името стил, който не е твърде напред (до 4 над
    най-малкия); ако всички подходящи са напред — най-малкият. Така трите остават
    изравнени, а предметът отива в стила, който му приляга най-много."""
    текст = f" {име.lower()} "
    точки = {s: sum(w for корен, w in думи.items() if корен in текст) for s, думи in СТИЛ_ДУМИ.items()}
    ред = sorted(СТИЛ_ДУМИ, key=lambda s: (-точки[s], брой[s]))
    for s in ред:
        if брой[s] <= min(брой.values()) + 4:
            return s
    return min(СТИЛ_ДУМИ, key=lambda s: брой[s])


# --- един продукт -------------------------------------------------------------
def един(адрес: str, раздел: str, стая: str, вид: str, st: Състояние, blender, четене, стилове, стоп) -> None:
    from core.catalogue import all_categories, patch_item
    from core.ingest import candidates, cutout, fal, pipeline
    from core.ingest.record import ProductRecord

    def не(причина: str, rec=None) -> None:
        if rec is not None:
            rec = ProductRecord.load(rec.id)
            rec.error = причина
            rec.mark("FAILED", f"пакетен внос: {причина}")
            rec.save()
        st.item(адрес, status="failed", note=причина)

    if стоп.is_set():
        st.item(адрес, status="skipped", note="целта е стигната")
        return
    st.item(адрес, status="reading", room=стая, section=раздел)
    with четене:
        rec = pipeline.analyze(адрес, use_gemini=False)
    st.item(адрес, record=rec.id, name=rec.name)
    if rec.status == "FAILED":
        return не(rec.error or "страницата не се прочете", None)
    уред = раздел in {н for н, *_ in УРЕДИ}
    if уред:
        _размери_на_уреда(rec, вид)
        rec.category, rec.category_source, rec.category_confidence = вид, "user", 0.9
        rec.save()
    if rec.price is None and rec.dimensions.size is None:     # страница на раздел — не е продукт
        import shutil

        shutil.rmtree(rec.folder, ignore_errors=True)
        st.item(адрес, status="skipped", note="страница на раздел, не на продукт")
        return
    if rec.price is None:
        return не("няма цена", rec)
    if rec.dimensions.size is None:
        return не("няма трите размера на страницата", rec)
    if not уред and rec.category not in all_categories():
        rec.category, rec.category_source, rec.category_confidence = вид, "user", 0.7
        rec.save()
    pipeline.confirm_dimensions(rec.id)
    rec = ProductRecord.load(rec.id)
    if not candidates.trellis_inputs(rec, fal.SINGLE):          # няма снимка на равен фон — изрязва се основната
        снимки = [i for i in rec.images if i.get("path") and Path(i["path"]).exists()]
        снимки.sort(key=lambda i: (i.get("view") != "primary", i.get("type") != "product"))
        if not снимки:
            return не("няма снимки", rec)
        изрязана, грешки = None, []
        for основна in снимки[:5]:
            try:
                изрязана = cutout.cut(Path(основна["path"]), rec.folder / "cut" / (Path(основна["path"]).stem + ".png"))
                break
            except (cutout.CutoutError, OSError) as error:
                грешки.append(str(error))
        if изрязана is None:
            return не(f"няма снимка на равен фон и изрязването не стана ({len(грешки)} опита): {грешки[0]}", rec)
        rec.images.insert(0, {"path": изрязана["path"], "processed": изрязана["path"], "type": "product",
                              "view": "", "view_hint": "three_quarter", "source": "cut",
                              "image_url": основна.get("image_url"), "cut_from": основна["path"]})
        rec.warnings.append("пакетен внос: основната снимка е изрязана автоматично (rembg)")
        rec.save()
    if стоп.is_set():
        st.item(адрес, status="skipped", note="целта е стигната")
        return
    if not st.може_заявка():
        st.item(адрес, status="skipped", note="бюджетът за fal.ai е изчерпан")
        стоп.set()
        return
    st.item(адрес, status="trellis")
    try:
        _, кандидат = candidates.prepare_trellis(rec.id, fal.SINGLE)
    except ValueError as error:
        return не(str(error), rec)
    rec = candidates.run(rec.id, кандидат.id, lock=blender, waiting=None)
    c = next(x for x in rec.candidates if x.id == кандидат.id)
    if c.status != "ready":
        if c.error_kind in ("payment", "auth", "balance") or "balance" in (c.error or "").lower() or "credit" in (c.error or "").lower():
            стоп.set()
        return не(c.error or f"TRELLIS: {c.status}", rec)
    candidates.use(rec.id, c.id)
    with st.lock:
        избран = "всички" if уред else стил(rec.name, стилове)
        стилове[избран] += 1
    try:
        rec = pipeline.approve(rec.id, ВСИЧКИ_СТИЛОВЕ if уред else [избран], accept_low_confidence=True,
                               category=rec.category)
    except (ValueError, KeyError) as error:
        with st.lock:
            стилове[избран] -= 1
        return не(f"одобрението не мина: {error}", rec)
    if стая == "детска":
        patch_item(rec.catalogue_id, {"rooms": ["kids"]})
    st.item(адрес, status="approved", item=rec.catalogue_id, style=избран, confidence=rec.model.model_confidence)
    if st.брой("approved") >= st.d["run_target"]:
        стоп.set()


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--shop", default="jysk")
    a.add_argument("--target", type=int, default=200)
    a.add_argument("--max-usd", type=float, default=6.0)
    a.add_argument("--workers", type=int, default=12)
    a.add_argument("--blender", type=int, default=3)
    a.add_argument("--rooms", default="", help="само тези стаи, със запетая: кабинет,детска")
    a.add_argument("--retry-failed", action="store_true", help="и падналите заради размерите в предишните пакети")
    a.add_argument("--dry", action="store_true")
    args = a.parse_args()

    from core.catalogue import load
    from core.ingest import fal
    from core.ingest.record import history
    # тежките библиотеки — преди нишките: едновременното им зареждане от няколко нишки
    # завършва с _DeadlockError (scipy.linalg)
    import scipy.ndimage, scipy.sparse.csgraph, trimesh, rembg  # noqa: F401
    from core.ingest import candidates, cutout, pipeline, validate  # noqa: F401

    база = {"jysk": "https://jysk.bg", "homemax": "https://www.home-max.bg"}[args.shop]
    вече = {i.product.url.split("?")[0].rstrip("/") for i in load().items if i.product}
    вече |= {h["url"].split("?")[0].rstrip("/") for h in history()}
    стаи = {x.strip() for x in args.rooms.split(",") if x.strip()} or None
    if args.shop == "homemax":
        from core.catalogue import add_category, all_categories

        for вид, име in НОВИ_ВИДОВЕ.items():
            if вид not in all_categories() and not args.dry:
                add_category(вид, име)
        пак = []
        if args.retry_failed and STATE.exists():             # падналите заради размерите — първи
            стар = json.loads(STATE.read_text(encoding="utf-8"))
            for u, i in стар.get("items", {}).items():
                if i.get("status") == "failed" and (i.get("note") or "").startswith("няма трите размера") \
                        and i.get("section") in {н for н, *_ in УРЕДИ}:
                    вид = next(в for н, в, *_ in УРЕДИ if н == i["section"])
                    пак.append((u, i["section"], i.get("room", ""), вид))
                    вече.discard(u)
        избрани = пак + [x for x in избери_уреди(sitemap_gz(база), вече, args.target) if x[0] not in {п[0] for п in пак}]
    else:
        избрани = избери(sitemap(база), вече, args.target, стаи)
    print(f"избрани {len(избрани)}: " + ", ".join(f"{k} {v}" for k, v in collections.Counter(x[2] for x in избрани).items()), flush=True)
    if args.dry:
        for x in избрани:
            print(" ", x[2], x[1], x[0])
        return
    st = Състояние(args.target, args.max_usd, fal.PRICE_USD)
    for адрес, раздел, стая, _ in избрани:
        st.d["items"][адрес] = {"status": "waiting", "room": стая, "section": раздел, "run": st.run}
    st.save()
    blender, четене, стоп = threading.Semaphore(args.blender), threading.Semaphore(4), threading.Event()
    стилове = collections.Counter({s: 0 for s in СТИЛ_ДУМИ})
    try:
        with ThreadPoolExecutor(args.workers) as pool:
            опашка = list(избрани)
            текущи = set()
            while опашка or текущи:
                while опашка and len(текущи) < args.workers and not стоп.is_set():
                    # не пускай повече, отколкото още трябват (с малко резерв за отпадналите)
                    if st.брой("approved") + len(текущи) >= args.target + 6:      # този пакет
                        break
                    x = опашка.pop(0)
                    f = pool.submit(един, *x, st, blender, четене, стилове, стоп)
                    f.адрес = x[0]
                    текущи.add(f)
                if not текущи:
                    break
                готови, текущи = wait(текущи, timeout=30, return_when=FIRST_COMPLETED)
                for f in готови:
                    if f.exception():
                        st.item(f.адрес, status="failed", note=f"грешка: {f.exception()}"[:300])
                        traceback.print_exception(f.exception())
                print(f"{time.strftime('%H:%M')} одобрени {st.брой('approved')}, неуспешни {st.брой('failed')}, "
                      f"заявки {st.d['submits']} ({st.d['submits'] * st.d['price_usd']:.2f} $), стилове {dict(стилове)}", flush=True)
                if стоп.is_set() and not текущи:
                    break
            for x in опашка:
                if st.d["items"][x[0]]["status"] == "waiting":
                    st.d["items"][x[0]]["status"] = "skipped"
    finally:
        st.d["running"] = False
        st.d["finished"] = datetime.now().isoformat(timespec="seconds")
        st.d["styles"] = dict(стилове)
        st.save()
    print("край:", st.брой("approved"), "одобрени,", st.брой("failed"), "неуспешни", flush=True)


if __name__ == "__main__":
    main()
