"""Скенерът за дома през браузъра (телефон с камера, без LiDAR и без приложение).

Браузърът не дава дълбочина — нито на iPhone, нито на Android. Дава камера и
наклона на телефона (DeviceOrientation: жироскоп + гравитация). От тях стаята се
мери както с теодолит: човекът стои на едно място и насочва кръстчето към
ъглите ѝ. Единствената известна дължина е **височината на телефона над пода**:

    разстояние до точка на пода = височина / tg(наклона надолу)

Посоката идва от завъртането около вертикалата. Така всяка точка е измерена от
едно и също място — грешката не се трупа от ъгъл към ъгъл (няма одометрия).
Точността е на мерене с ъгломер, не на LiDAR: около 2–4 % от разстоянието
(половин градус наклон на 4 м е ~10 см). Една премерена с ролетка стена
(`calibrate`) сваля мащабната грешка — всички дължини са пропорционални на
височината на телефона.

Измереното е вътрешният контур на стаята. Тук той се изправя (стените на дома
са под прав ъгъл, освен когато явно не са), отворите и мебелите се слагат по
лъча към стената, и всичко става `Project` + `Placement` — оттам нататък е
обикновен план на Dometria (build3d, огледът, редакцията).

Сесията пази **суровите ъгли** на всяко отбелязване; геометрията се смята
наново от тях (`compute`) — „назад“ и калибрирането са просто смяна на входа.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCANS = ROOT / "var" / "scans"
ID = re.compile(r"^[0-9a-f]{12}$")

РЪКА_MM = 300.0            # телефонът е пред тялото; човекът се върти на място
ПРАВ_ЪГЪЛ_ДО = 15.0        # ° — стена, която се отклонява по-малко, се изправя
СТЕНА_MM = 200.0           # дебелина на стената — не се вижда отвътре; приета
МЕБЕЛ_ДО_СТЕНА_MM = 2500.0 # най-много толкова до стената зад мебелта (леглото е 2 м)
СТЪПКИ = ("corner", "height", "close", "opening", "furniture", "furniture-back")
СТАИ = ("Дневна", "Спалня", "Кухня", "Баня", "Коридор", "Детска стая", "Кабинет", "Трапезария")
# какво се мери като мебел → вид в каталога и дълбочина, ако не се вижда гърбът
МЕБЕЛИ = {"sofa": 900, "armchair": 800, "bed": 2000, "wardrobe": 600, "cabinet": 450, "tv_stand": 400,
          "coffee_table": 600, "dining_table": 800, "desk": 600, "chair": 500, "nightstand": 400,
          "fridge": 620, "stove": 600, "washer": 550, "dishwasher": 550, "shoe_rack": 350}

_ключ = threading.Lock()
_промяна = threading.Condition()


class ScanError(ValueError):
    pass


# --- от ъглите на телефона до точки --------------------------------------------
def ray(alpha: float, beta: float, gamma: float) -> tuple[float, float, float]:
    """Накъде гледа задната камера, в света (X изток, Y север, Z нагоре).

    Ъглите са тези на DeviceOrientationEvent (градуси; W3C: R = Rz(α)·Rx(β)·Ry(γ)).
    Камерата гледа по −Z на телефона. Завъртането около оста на гледане (ролът)
    не променя посоката — телефонът може да е леко наклонен настрани."""
    a, b, g = (math.radians(v) for v in (alpha, beta, gamma))
    ca, sa, cb, sb, cg, sg = math.cos(a), math.sin(a), math.cos(b), math.sin(b), math.cos(g), math.sin(g)
    return (-(cg * sa * sb + ca * sg), -(sa * sg - ca * cg * sb), -(cb * cg))


def _хоризонт(d) -> tuple[float, float, float]:
    """(ex, ey, дължина на хоризонталната част)."""
    r = math.hypot(d[0], d[1])
    if r < 1e-6:
        raise ScanError("телефонът гледа право надолу или нагоре — насочи го към точката")
    return d[0] / r, d[1] / r, r


def _око(d, h: float, arm: float) -> tuple[float, float]:
    """Къде е телефонът в плана: на една ръка пред оста, около която човекът се върти."""
    ex, ey, _ = _хоризонт(d)
    return arm * ex, arm * ey


def floor_point(angles, h: float, arm: float = РЪКА_MM) -> tuple[float, float]:
    """Точката на пода под кръстчето."""
    d = ray(*angles)
    ex, ey, r = _хоризонт(d)
    if d[2] > -0.07:                                   # под ~4° надолу: разстоянието не е надеждно
        raise ScanError("насочи кръстчето към пода — точката е твърде далеч или над хоризонта")
    t = h / -d[2]
    return arm * ex + t * d[0], arm * ey + t * d[1]


def ceiling_point(angles, h: float, ceiling: float, arm: float = РЪКА_MM) -> tuple[float, float]:
    """Ъгъл, скрит зад мебел: същият ъгъл горе, при тавана (височината му е известна)."""
    d = ray(*angles)
    ex, ey, r = _хоризонт(d)
    if d[2] < 0.07:
        raise ScanError("насочи кръстчето към ъгъла при тавана")
    t = (ceiling - h) / d[2]
    return arm * ex + t * d[0], arm * ey + t * d[1]


def height_over(point, angles, h: float, arm: float = РЪКА_MM) -> float:
    """Височината на точка право над известна точка на пода (таванът над ъгъла)."""
    d = ray(*angles)
    ex, ey, r = _хоризонт(d)
    ox, oy = arm * ex, arm * ey
    разстояние = math.hypot(point[0] - ox, point[1] - oy)
    return h + разстояние * d[2] / r


# --- контурът на стаята ---------------------------------------------------------
def _площ(p) -> float:
    return sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p))) / 2


def regularize(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Измерените ъгли → контур с прави ъгли, където стените явно са такива.

    Главната посока е тази, по която са най-много (по дължина) стени. Стена,
    отклонена от нея (или от перпендикуляра ѝ) до 15°, се изправя и минава през
    средата на двата си измерени края; ъгълът е пресечната точка на съседните
    стени. Така грешката на отделния ъгъл се усреднява, а стаята се затваря
    сама. Скосена стена (над 15°) остава както е измерена. Накрая контурът се
    завърта по главната посока и се мести в началото."""
    n = len(points)
    if n < 3:
        raise ScanError("трябват поне три ъгъла")
    if _площ(points) < 0:
        points = points[::-1]
    ръбове = [(points[i], points[(i + 1) % n]) for i in range(n)]
    s = c = 0.0
    for a, b in ръбове:
        дължина = math.hypot(b[0] - a[0], b[1] - a[1])
        ъгъл = math.atan2(b[1] - a[1], b[0] - a[0])
        s += дължина * math.sin(4 * ъгъл)
        c += дължина * math.cos(4 * ъгъл)
    основа = math.atan2(s, c) / 4
    линии = []                                        # (точка, посока)
    for a, b in ръбове:
        ъгъл = math.atan2(b[1] - a[1], b[0] - a[0])
        k = round((ъгъл - основа) / (math.pi / 2))
        прав = основа + k * math.pi / 2
        отклонение = math.degrees(abs((ъгъл - прав + math.pi) % (2 * math.pi) - math.pi))
        посока = прав if отклонение <= ПРАВ_ЪГЪЛ_ДО else ъгъл
        линии.append((((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), (math.cos(посока), math.sin(посока))))
    out = []
    for i in range(n):
        (p1, u1), (p2, u2) = линии[i - 1], линии[i]
        det = u1[0] * u2[1] - u1[1] * u2[0]
        if abs(det) < 0.05:                           # почти успоредни съседи (точка по средата на стена)
            q = points[i]
            t = (q[0] - p2[0]) * u2[0] + (q[1] - p2[1]) * u2[1]
            out.append((p2[0] + t * u2[0], p2[1] + t * u2[1]))
            continue
        t = ((p2[0] - p1[0]) * u2[1] - (p2[1] - p1[1]) * u2[0]) / det
        out.append((p1[0] + t * u1[0], p1[1] + t * u1[1]))
    ca, sa = math.cos(-основа), math.sin(-основа)
    out = [(x * ca - y * sa, x * sa + y * ca) for x, y in out]
    return out


def _в_рамката(polygon, origin=(0.0, 0.0)):
    """Преместване, с което контурът започва от (0, 0); връща (контур, отместване)."""
    mx, my = min(p[0] for p in polygon), min(p[1] for p in polygon)
    return [(x - mx, y - my) for x, y in polygon], (mx, my)


def wall_hit(polygon, angles, h: float, arm: float, transform=None):
    """Къде лъчът среща стена: (номер на стената, мм по нея от началото ѝ, височина)."""
    d = ray(*angles)
    ex, ey, r = _хоризонт(d)
    o = (arm * ex, arm * ey)
    if transform:
        o = transform(o)
        dx, dy = transform((d[0], d[1]), вектор=True)
    else:
        dx, dy = d[0], d[1]
    най = None
    for i in range(len(polygon)):
        a, b = polygon[i], polygon[(i + 1) % len(polygon)]
        vx, vy = b[0] - a[0], b[1] - a[1]
        det = dx * -vy - dy * -vx
        if abs(det) < 1e-9:
            continue
        t = ((a[0] - o[0]) * -vy - (a[1] - o[1]) * -vx) / det
        s = (dx * (a[1] - o[1]) - dy * (a[0] - o[0])) / det
        if t > 0 and -0.02 <= s <= 1.02 and (най is None or t < най[0]):
            най = (t, i, min(1.0, max(0.0, s)) * math.hypot(vx, vy))
    if най is None:
        raise ScanError("кръстчето не сочи към стена на стаята")
    t, i, по_стената = най
    return i, по_стената, h + t * d[2]


# --- сесията ---------------------------------------------------------------------
# --- свързване на телефона с компютъра (QR код) ---------------------------------------
КЛЮЧ = re.compile(r"^[0-9a-f]{32}$")
КЛЮЧЪТ_ТРАЕ = 2 * 3600.0     # s — колкото едно сканиране на жилище с почивките


def _двойки() -> dict:
    try:
        return json.loads((SCANS / "pairs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pair(owner: int) -> str:
    """Ключ за телефона: с него заявките към /api/scan/… са от името на този профил —
    само към скенера и само докато ключът е жив. Показва се като QR код на компютъра."""
    import secrets

    with _ключ:
        сега = time.time()
        двойки = {k: v for k, v in _двойки().items() if v["until"] > сега}
        ключ = secrets.token_hex(16)
        двойки[ключ] = {"owner": owner, "until": сега + КЛЮЧЪТ_ТРАЕ}
        SCANS.mkdir(parents=True, exist_ok=True)
        tmp = SCANS / "pairs.tmp"
        tmp.write_text(json.dumps(двойки), encoding="utf-8")
        tmp.replace(SCANS / "pairs.json")
    return ключ


def paired(key: str | None) -> int | None:
    """Профилът, за който работи телефон с този ключ; None — няма такъв или е изтекъл."""
    if not key or not КЛЮЧ.match(key):
        return None
    запис = _двойки().get(key)
    return int(запис["owner"]) if запис and запис["until"] > time.time() else None


def _път(scan_id: str) -> Path:
    if not ID.match(scan_id or ""):
        raise KeyError(scan_id)
    return SCANS / f"{scan_id}.json"


def load(scan_id: str) -> dict:
    try:
        return json.loads(_път(scan_id).read_text(encoding="utf-8"))
    except OSError:
        raise KeyError(scan_id) from None


def _save(s: dict) -> None:
    SCANS.mkdir(parents=True, exist_ok=True)
    s["version"] = s.get("version", 0) + 1
    s["updated"] = time.time()
    tmp = _път(s["id"]).with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_път(s["id"]))
    with _промяна:
        _промяна.notify_all()


def start(owner: int, name: str, room: str, height_mm: float, auto: bool = False, video: bool = False) -> dict:
    if not 800 <= height_mm <= 2000:
        raise ScanError("височината на телефона е между 80 и 200 см")
    s = {"id": uuid.uuid4().hex[:12], "owner": owner, "name": (name or "Сканирано жилище").strip()[:80],
         "room": room if room in СТАИ else СТАИ[0], "created": time.time(), "h": float(height_mm),
         "arm": РЪКА_MM, "ceiling_manual": None, "scale": 1.0, "marks": [], "plan": None, "version": 0}
    if auto:                                           # автоматичното сканиране (core/scan3d.py): кадри вместо отбелязвания
        s |= {"auto": True, "frames": []}
    if video:                                          # „като видео“ (core/scan_video.py): много кадри заедно
        s["video"] = True
    with _ключ:
        _save(s)
    return state(s) if auto else s


def latest(owner: int) -> dict | None:
    """Последното сканиране на профила — компютърът го следи, без да му се казва кое."""
    най = None
    for f in SCANS.glob("*.json") if SCANS.exists() else []:
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if s.get("owner") == owner and (най is None or s.get("updated", 0) > най.get("updated", 0)):
            най = s
    return най


def wait(scan_id: str, version: int, seconds: float = 25.0) -> dict:
    """Чака, докато сесията се промени (дълга заявка — прегледът на живо)."""
    край = time.monotonic() + seconds
    while True:
        s = load(scan_id)
        if s.get("version", 0) != version:
            return s
        остава = край - time.monotonic()
        if остава <= 0:
            return s
        with _промяна:
            _промяна.wait(min(остава, 5.0))


def mark(scan_id: str, owner: int, data: dict) -> dict:
    """Едно отбелязване от телефона. Връща състоянието след него."""
    with _ключ:
        s = load(scan_id)
        if s["owner"] != owner:
            raise KeyError(scan_id)
        if s.get("plan"):
            raise ScanError("сканирането е завършено")
        стъпка = data.get("step")
        if стъпка == "undo":
            if not s["marks"]:
                raise ScanError("няма какво да се върне")
            s["marks"].pop()
        elif стъпка == "calibrate":
            _калибрирай(s, data)
        elif стъпка == "ceiling":
            try:
                стойност = float(data.get("ceiling_mm"))
            except (TypeError, ValueError):
                raise ScanError("височината на тавана е число в сантиметри") from None
            if not 2000 <= стойност <= 6000:
                raise ScanError("височината на тавана е между 200 и 600 см")
            s["ceiling_manual"] = стойност
        elif стъпка == "category":
            # поправка на вида на намерена мебел (автоматичното сканиране го познава по размерите);
            # празен вид — „това не е мебел“, отбелязванията ѝ се махат
            начала = [i for i, m in enumerate(s["marks"]) if m["step"] == "furniture" and m.get("category")]
            try:
                i = начала[int(data.get("index"))]
            except (TypeError, ValueError, IndexError):
                raise ScanError("няма такава мебел") from None
            вид = data.get("category") or ""
            if вид and вид not in МЕБЕЛИ:
                raise ScanError("непознат вид мебел")
            if вид:
                s["marks"][i]["category"] = вид
            else:
                край = next((j for j in начала if j > i), len(s["marks"]))
                del s["marks"][i:край]
        elif стъпка in СТЪПКИ:
            нов = {"step": стъпка}
            if стъпка != "close":
                try:
                    нов["angles"] = [float(data[k]) for k in ("alpha", "beta", "gamma")]
                except (KeyError, TypeError, ValueError):
                    raise ScanError("няма данни от сензора за наклон — позволи достъпа до движението") from None
                if not all(math.isfinite(v) for v in нов["angles"]):
                    raise ScanError("сензорът върна невалиден наклон")
            if стъпка == "furniture":
                if data.get("category"):
                    if data["category"] not in МЕБЕЛИ:
                        raise ScanError("непознат вид мебел")
                    нов["category"] = data["category"]
                if data.get("photo"):
                    нов["photo"] = str(data["photo"])[:80]
            s["marks"].append(нов)
            try:
                g = compute(s, strict=True)            # лошото отбелязване не влиза в сесията
                # ъгъл, посочен пак върху първия → стаята се затваря (хората обикалят и се връщат на него)
                if стъпка == "corner" and len(g["corners"]) >= 4 and not g["polygon"]:
                    първи, последен = g["corners"][0], g["corners"][-1]
                    if math.dist(първи, последен) < max(400.0, 0.15 * math.hypot(*първи)):
                        s["marks"][-1] = {"step": "close"}
                        compute(s, strict=True)
            except ScanError:
                s["marks"].pop()
                raise
        else:
            raise ScanError("непозната стъпка")
        _save(s)
        return state(s)


def _калибрирай(s: dict, data: dict) -> None:
    """Една стена, премерена с ролетка → мащаб за всичко (дължините са ∝ на височината на телефона)."""
    g = compute(s)
    if not g["polygon"]:
        raise ScanError("първо затвори стаята")
    try:
        i, истинска = int(data.get("wall")), float(data.get("length_mm"))
    except (TypeError, ValueError):
        raise ScanError("избери стена и въведи дължината ѝ") from None
    if not 0 <= i < len(g["polygon"]) or not 300 <= истинска <= 30000:
        raise ScanError("дължината е между 30 см и 30 м")
    измерена = g["walls"][i]["length_mm"] / s["scale"]
    k = истинска / измерена
    if not 0.7 <= k <= 1.4:
        raise ScanError("разликата с измереното е над 30 % — провери стената или височината на телефона")
    s["scale"] = k


# --- геометрията от отбелязванията ------------------------------------------------
def compute(s: dict, strict: bool = False) -> dict:
    """Всичко от суровите ъгли: ъглите на стаята, контурът, таванът, отворите, мебелите.

    Вътрешните единици са мм при мащаб 1; накрая всичко се умножава по мащаба от
    калибрирането. `strict` — грешка при последното отбелязване се хвърля."""
    h, arm, k = s["h"], s["arm"], s["scale"]
    таван = s["ceiling_manual"] / k if s.get("ceiling_manual") else None
    ъгли: list[tuple[float, float]] = []
    как: list[str] = []
    контур = None
    отместване = (0.0, 0.0)
    основа = 0.0
    отвори, мебели, бележки = [], [], []
    чака_отвор = None
    чака_мебел: dict | None = None

    def към_стаята(p, вектор=False):
        """От мястото на човека към завъртения и преместен контур."""
        ca, sa = math.cos(-основа), math.sin(-основа)
        x, y = p[0] * ca - p[1] * sa, p[0] * sa + p[1] * ca
        return (x, y) if вектор else (x - отместване[0], y - отместване[1])

    for номер, m in enumerate(s["marks"]):
        последно = номер == len(s["marks"]) - 1
        try:
            стъпка, a = m["step"], m.get("angles")
            if стъпка == "corner":
                if контур is not None:
                    raise ScanError("стаята е затворена — върни назад, за да добавиш ъгъл")
                d = ray(*a)
                if d[2] < 0:
                    ъгли.append(floor_point(a, h, arm))
                    как.append("под")
                else:
                    if таван is None:
                        raise ScanError("за ъгъл при тавана първо измери височината на тавана")
                    ъгли.append(ceiling_point(a, h, таван, arm))
                    как.append("таван")
            elif стъпка == "height":
                if not ъгли or как[-1] != "под":
                    raise ScanError("първо отбележи ъгъл на пода, после същия ъгъл при тавана")
                стойност = height_over(ъгли[-1], a, h, arm)
                if not 1900 <= стойност * k <= 6000:
                    raise ScanError("излезе нереална височина на тавана — насочи към ъгъла при тавана над последния ъгъл")
                if not s.get("ceiling_manual"):
                    таван = стойност
            elif стъпка == "close":
                if контур is not None:
                    raise ScanError("стаята вече е затворена")
                if len(ъгли) < 3:
                    raise ScanError("трябват поне три ъгъла")
                if abs(_площ(ъгли)) < 1.5e6:
                    raise ScanError("контурът е под 1,5 м² — ъглите не са отбелязани по ред")
                обърнат = _площ(ъгли) < 0
                прав = regularize(ъгли)
                # ъгълът на завъртане — за да се пренасят следващите лъчи в същата рамка
                точки = ъгли[::-1] if обърнат else ъгли
                sn = cs = 0.0
                for i in range(len(точки)):
                    p, q = точки[i], точки[(i + 1) % len(точки)]
                    дълж, ъг = math.hypot(q[0] - p[0], q[1] - p[1]), math.atan2(q[1] - p[1], q[0] - p[0])
                    sn += дълж * math.sin(4 * ъг)
                    cs += дълж * math.cos(4 * ъг)
                основа = math.atan2(sn, cs) / 4
                контур, отместване = _в_рамката(прав)
            elif стъпка == "opening":
                if контур is None:
                    raise ScanError("първо затвори стаята")
                попадение = wall_hit(контур, a, h, arm, към_стаята)
                if чака_отвор is None:
                    чака_отвор = попадение
                else:
                    (i1, x1, z1), (i2, x2, z2) = чака_отвор, попадение
                    чака_отвор = None
                    if i1 != i2:
                        raise ScanError("двата ъгъла на отвора са на различни стени — отбележи ги пак")
                    ширина, долу, горе = abs(x2 - x1), min(z1, z2), max(z1, z2)
                    if ширина * k < 400 or (горе - долу) * k < 300:
                        raise ScanError("отворът излезе твърде малък — отбележи два срещуположни ъгъла")
                    врата = долу * k < 250
                    отвори.append({"wall": i1, "offset": (x1 + x2) / 2, "width": ширина,
                                   "sill": 0.0 if врата else долу, "height": горе if врата else горе - долу,
                                   "kind": "door" if врата else "window"})
            elif стъпка == "furniture":
                if контур is None:
                    raise ScanError("първо затвори стаята")
                if чака_мебел is None or "top" in чака_мебел:
                    if not m.get("category"):
                        raise ScanError("избери вида на мебелта")
                    чака_мебел = {"category": m["category"], "A": към_стаята(floor_point(a, h, arm))}
                elif "B" not in чака_мебел:
                    чака_мебел["B"] = към_стаята(floor_point(a, h, arm))
                    if math.dist(чака_мебел["A"], чака_мебел["B"]) * k < 200:
                        del чака_мебел["B"]
                        raise ScanError("двата предни ъгъла са твърде близо")
                else:
                    чака_мебел["top"] = _височина_над(чака_мебел, a, h, arm, към_стаята)
                    чака_мебел["photo"] = m.get("photo")
                    мебели.append(_кутия(чака_мебел, контур, към_стаята((0.0, 0.0))))
            elif стъпка == "furniture-back":
                if not мебели:
                    raise ScanError("първо отбележи мебелта отпред и отгоре")
                мебели[-1] = _кутия(чака_мебел | {"C": към_стаята(floor_point(a, h, arm))}, контур,
                                    към_стаята((0.0, 0.0)))
        except ScanError as error:
            if strict and последно:
                raise
            бележки.append(str(error))

    def мащаб(v):
        return round(v * k, 1)

    g = {"corners": [[мащаб(x), мащаб(y)] for x, y in ъгли], "via": как,
         "polygon": [[мащаб(x), мащаб(y)] for x, y in контур] if контур else None,
         "ceiling_mm": мащаб(таван) if таван else None,
         "openings": [{**o, **{f: мащаб(o[f]) for f in ("offset", "width", "sill", "height")}} for o in отвори],
         "furniture": [{**f, "centre": [мащаб(f["centre"][0]), мащаб(f["centre"][1])],
                        **{q: мащаб(f[q]) for q in ("w", "d", "h")}} for f in мебели],
         "pending": ("opening" if чака_отвор else
                     "furniture-B" if чака_мебел and "B" not in чака_мебел else
                     "furniture-top" if чака_мебел and "top" not in чака_мебел else None),
         "notes": бележки, "walls": [],
         # как контурът лежи спрямо човека (завъртане, изместване; без мащаба) — за core/scan3d.py
         "frame": [основа, [отместване[0], отместване[1]]]}
    if g["polygon"]:
        p = g["polygon"]
        g["walls"] = [{"length_mm": round(math.dist(p[i], p[(i + 1) % len(p)]))} for i in range(len(p))]
        g["area_m2"] = round(abs(_площ(p)) / 1e6, 2)
    return g


def _височина_над(мебел: dict, angles, h: float, arm: float, към_стаята) -> float:
    """Горният ръб на мебелта: лъчът срещу отвесната равнина през предния ѝ ръб."""
    d = ray(*angles)
    ex, ey, r = _хоризонт(d)
    o = към_стаята((arm * ex, arm * ey))
    dx, dy = към_стаята((d[0], d[1]), вектор=True)
    A, B = мебел["A"], мебел["B"]
    vx, vy = B[0] - A[0], B[1] - A[1]
    det = dx * -vy - dy * -vx
    if abs(det) < 1e-9:
        raise ScanError("гледаш успоредно на мебелта — застани срещу нея")
    t = ((A[0] - o[0]) * -vy - (A[1] - o[1]) * -vx) / det
    z = h + t * d[2]
    if t <= 0 or not 150 <= z <= 3200:
        raise ScanError("насочи кръстчето към горния преден ръб на мебелта")
    return z


def _кутия(мебел: dict, контур, човекът) -> dict:
    """Мебелта като кутия: предният ръб A–B, височината, и дълбочината — до стената зад нея,
    до отбелязан заден ъгъл, или обичайната за вида."""
    A, B = мебел["A"], мебел["B"]
    ширина = math.dist(A, B)
    ux, uy = (B[0] - A[0]) / ширина, (B[1] - A[1]) / ширина
    среда = ((A[0] + B[0]) / 2, (A[1] + B[1]) / 2)
    nx, ny = -uy, ux                                  # навътре в мебелта — обратно на човека
    if (среда[0] - човекът[0]) * nx + (среда[1] - човекът[1]) * ny < 0:
        nx, ny = -nx, -ny
    откъде = "обичайната за вида"
    дълбочина = float(МЕБЕЛИ[мебел["category"]])
    if "C" in мебел:
        C = мебел["C"]
        дълбочина = abs((C[0] - A[0]) * nx + (C[1] - A[1]) * ny)
        откъде = "измерена"
    else:
        for i in range(len(контур)):                  # успоредна стена зад мебелта
            p, q = контур[i], контур[(i + 1) % len(контур)]
            дълж = math.dist(p, q)
            wx, wy = (q[0] - p[0]) / дълж, (q[1] - p[1]) / дълж
            if abs(wx * ux + wy * uy) < 0.96:
                continue
            разст = (p[0] - среда[0]) * nx + (p[1] - среда[1]) * ny
            по = (среда[0] - p[0]) * wx + (среда[1] - p[1]) * wy
            # опряна е, ако стената е до обичайната дълбочина на вида + 45 см (маса на
            # 1,4 м от стената не е опряна до нея)
            if 150 <= разст <= min(МЕБЕЛ_ДО_СТЕНА_MM, МЕБЕЛИ[мебел["category"]] + 450) and -200 <= по <= дълж + 200:
                дълбочина, откъде = разст, "до стената зад нея"
                break
    return {"category": мебел["category"], "w": ширина, "d": дълбочина, "h": мебел["top"],
            "centre": (среда[0] + nx * дълбочина / 2, среда[1] + ny * дълбочина / 2),
            # лицето гледа към човека (−n); у нас 0° е лице към +Y
            "rotation_deg": round(math.degrees(math.atan2(nx, -ny)), 1),
            "depth_from": откъде, "photo": мебел.get("photo")}


def finish(scan_id: str, plan_id: str) -> None:
    with _ключ:
        s = load(scan_id)
        s["plan"] = plan_id
        _save(s)


def save_photo(scan_id: str, owner: int, data_url: str) -> str:
    """Кадърът от камерата при мебелта (JPEG, data: адрес) — за модела ѝ после. Връща името на файла."""
    import base64

    s = load(scan_id)
    if s["owner"] != owner:
        raise KeyError(scan_id)
    if not data_url.startswith("data:image/jpeg;base64,"):
        raise ScanError("кадърът не е JPEG")
    байтове = base64.b64decode(data_url.split(",", 1)[1], validate=True)
    if not байтове.startswith(b"\xff\xd8") or len(байтове) > 600_000:
        raise ScanError("кадърът е твърде голям или не е снимка")
    папка = SCANS / scan_id
    папка.mkdir(parents=True, exist_ok=True)
    име = f"f{len(list(папка.glob('f*.jpg'))) + 1:02d}.jpg"
    (папка / име).write_bytes(байтове)
    return име


def state(s: dict) -> dict:
    """Състоянието за телефона и за компютъра."""
    g = compute(s)
    if s.get("auto"):
        from core import scan3d

        g["auto"] = scan3d.summary(s)
        g["notes"] = [*s.get("auto_notes", []), *g["notes"]]
    return {"id": s["id"], "name": s["name"], "room": s["room"], "version": s.get("version", 0),
            "height_mm": s["h"], "scale": round(s["scale"], 4), "calibrated": abs(s["scale"] - 1) > 1e-6,
            "marks": len(s["marks"]), "plan": s.get("plan"), **g,
            "accuracy": ("±1–2 % (калибрирано с премерена стена)" if abs(s["scale"] - 1) > 1e-6
                         else "±3–6 % (от много кадри заедно; една премерена стена го поправя)" if s.get("video")
                         else "±5–10 % (стените са намерени по тавана; една премерена стена го поправя)" if s.get("room_auto")
                         else "±3–8 % (оценка от снимките, без калибриране)" if s.get("auto")
                         else "±2–4 % (без калибриране)")}


# --- към проект на Dometria -------------------------------------------------------
def match(catalogue, category: str, size: tuple[float, float, float]) -> tuple[str, float] | None:
    """Най-близкият по размери предмет от същия вид: (id, близост 0–1).
    Близостта е за етикета — „подобен от каталога“, не копие на мебелта."""
    най = None
    for item in catalogue.items:
        if item.category != category or not item.confirmed or not item.built:
            continue
        разлика = sum(abs(math.log(max(a, 1.0) / max(b, 1.0))) for a, b in zip(item.footprint_mm, size))
        if най is None or разлика < най[1]:
            най = (item.id, разлика)
    return (най[0], round(math.exp(-най[1]), 2)) if най else None


def to_project(s: dict, catalogue=None):
    """(Project, [Placement], бележки) — стаята от сканирането като план на Dometria."""
    from shapely.geometry import Polygon

    from core.furnish import Placement
    from core.schema import Opening, Project, Room, Wall

    g = compute(s)
    if not g["polygon"]:
        raise ScanError("стаята не е затворена")
    вътре = Polygon(g["polygon"])
    if not вътре.is_valid or вътре.area < 1.5e6:
        raise ScanError("контурът на стаята се самопресича — върни назад и отбележи ъглите по ред")
    ос = вътре.buffer(СТЕНА_MM / 2, join_style=2)     # осевата линия — на половин стена навън
    оси = list(ос.exterior.coords)[:-1]
    if len(оси) != len(g["polygon"]):
        raise ScanError("контурът на стаята е твърде начупен за стени")
    # buffer пази реда и посоката на върховете; намираме отместването в номерацията
    старт = min(range(len(оси)), key=lambda j: math.dist(оси[j], g["polygon"][0]))
    if math.dist(оси[(старт + 1) % len(оси)], g["polygon"][1]) > math.dist(оси[старт - 1], g["polygon"][1]):
        оси = оси[::-1]
        старт = min(range(len(оси)), key=lambda j: math.dist(оси[j], g["polygon"][0]))
    оси = оси[старт:] + оси[:старт]
    mx, my = min(x for x, _ in оси), min(y for _, y in оси)
    оси = [(round(x - mx), round(y - my)) for x, y in оси]

    def навън(p):
        return p[0] - mx, p[1] - my

    стени = [Wall(id=f"W{i + 1}", start=оси[i], end=оси[(i + 1) % len(оси)], thickness_mm=СТЕНА_MM, exterior=True)
             for i in range(len(оси))]
    таван = g["ceiling_mm"] or 2600.0
    отвори = []
    for номер, o in enumerate(g["openings"], 1):
        a, b = g["polygon"][o["wall"]], g["polygon"][(o["wall"] + 1) % len(g["polygon"])]
        дълж = math.dist(a, b)
        център = навън((a[0] + (b[0] - a[0]) * o["offset"] / дълж, a[1] + (b[1] - a[1]) * o["offset"] / дълж))
        стена = стени[o["wall"]]
        vx, vy = стена.end[0] - стена.start[0], стена.end[1] - стена.start[1]
        по_оста = ((център[0] - стена.start[0]) * vx + (център[1] - стена.start[1]) * vy) / стена.length_mm
        ширина = min(o["width"], стена.length_mm - 200)
        по_оста = min(max(по_оста, ширина / 2 + 50), стена.length_mm - ширина / 2 - 50)
        височина = min(o["height"], таван - o["sill"] - 50)
        отвори.append(Opening(id=f"P{номер}", kind=o["kind"], wall_id=стена.id, offset_mm=round(по_оста),
                              width_mm=round(ширина), height_mm=round(височина), sill_mm=round(o["sill"])))
    точка = вътре.representative_point()
    project = Project(name=s["name"], ceiling_mm=round(таван), walls=стени, openings=отвори,
                      rooms=[Room(id="R1", name=s["room"], marker=навън((точка.x, точка.y)))])
    поставени, бележки = [], list(g["notes"])
    if catalogue is not None:
        for f in g["furniture"]:
            намерен = match(catalogue, f["category"], (f["w"], f["d"], f["h"]))
            if намерен is None:
                бележки.append(f"в каталога няма {f['category']} — мебелта не е сложена")
                continue
            item = catalogue.get(намерен[0])
            поставени.append((Placement(
                item_id=item.id, room_id="R1", style="scan", centre_mm=навън(tuple(f["centre"])),
                rotation_deg=f["rotation_deg"],
                # до измереното, но не повече от ±25 % — за да си остане мебелта на себе си
                scale_x=min(1.25, max(0.8, f["w"] / item.width_mm)),
                scale_z=min(1.25, max(0.8, f["h"] / item.height_mm))),
                {"category": f["category"], "measured_mm": [round(f["w"]), round(f["d"]), round(f["h"])],
                 "depth_from": f["depth_from"], "match": намерен[1], "item": item.id, "photo": f.get("photo")}))
    return project, поставени, бележки
