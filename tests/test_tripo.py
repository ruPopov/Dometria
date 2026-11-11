"""Tripo от няколко изгледа: подборът на снимките, заявката и задачата, свалянето,
нормализирането и проверката, грешките и ключът. Нито една истинска заявка —
мрежата към Tripo е забранена във всеки тест, отговорите са подменени."""
import email.message
import io
import json
import shutil
import threading
import urllib.error
from pathlib import Path

import numpy as np
import pytest
import trimesh
from PIL import Image

from core.ingest import candidates, record, tripo, web
from core.ingest.normalize import BLENDER, measure_glb, rescale_glb
from core.ingest.record import Dimensions, ProductRecord

КЛЮЧ = "tsk_ФАЛШИВ-тестов-ключ-0000"          # не е истински — само за да се види, че не излиза никъде
РАЗМЕРИ = (1200.0, 450.0, 800.0)             # шкаф: отпред 1.5, отстрани 0.56
КАФЯВО, СИНЬО = (120, 80, 50), (40, 60, 170)


@pytest.fixture
def среда(monkeypatch, tmp_path):
    """Продуктите във временна папка, ключът — подменен, мрежата — забранена."""
    стойности = {"TRIPO_API_KEY": КЛЮЧ, "TRIPO_MODEL": "v3.0-20250812"}
    monkeypatch.setattr(tripo, "_env", lambda name: стойности.get(name, ""))
    monkeypatch.setattr(record, "PRODUCTS", tmp_path / "products")
    monkeypatch.setattr(web, "PRODUCTS", tmp_path / "products")
    monkeypatch.setattr(candidates, "_blender_ok", lambda: (True, ""))

    def забранено(*a, **k):
        raise AssertionError("истинска мрежова заявка в тест")

    monkeypatch.setattr(tripo.urllib.request, "urlopen", забранено)
    monkeypatch.setattr("core.netguard.open_public", забранено)
    return стойности


def _снимка(path: Path, size, цвят, фон=(246, 246, 246), шум=False) -> str:
    """Продукт на равен фон: правоъгълник с пропорциите на изгледа."""
    w, h = size
    img = Image.new("RGB", (900, 900), фон)
    if шум:                                   # „в стая“ — пъстър фон
        for x in range(0, 900, 30):
            img.paste((x % 255, 90, 160), (x, 0, x + 15, 900))
    x0, y0 = (900 - w) // 2, (900 - h) // 2
    img.paste(цвят, (x0, y0, x0 + w, y0 + h))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return str(path)


def _изрязана(path: Path, size) -> str:
    w, h = size
    img = Image.new("RGBA", (900, 900), (0, 0, 0, 0))
    x0, y0 = (900 - w) // 2, (900 - h) // 2
    img.paste((*КАФЯВО, 255), (x0, y0, x0 + w, y0 + h))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return str(path)


@pytest.fixture
def продукт(среда):
    rec = ProductRecord(id="jysk_shkaf_abc123", source_url="https://jysk.bg/shkaf", name="Шкаф", store="JYSK",
                        category="cabinet", price=199.0, currency="EUR",
                        dimensions=Dimensions(width_mm=РАЗМЕРИ[0], depth_mm=РАЗМЕРИ[1], height_mm=РАЗМЕРИ[2],
                                              verified=True, source="json_ld"))
    src = rec.folder / "source"
    снимки = {
        "1.png": _снимка(src / "1.png", (600, 400), КАФЯВО),        # отпред
        "2.png": _снимка(src / "2.png", (600, 400), КАФЯВО),        # отзад
        "3.png": _снимка(src / "3.png", (225, 400), КАФЯВО),        # отстрани
        "4.png": _снимка(src / "4.png", (500, 300), КАФЯВО),        # под ъгъл
        "5.png": _снимка(src / "5.png", (120, 300), СИНЬО),         # закачалки — друг предмет
        "6.png": _снимка(src / "6.png", (600, 400), КАФЯВО, шум=True),   # в стая
        "7.png": _снимка(src / "7.png", (600, 400), СИНЬО),         # отзад, но друг цвят
    }
    rec.images = [{"path": снимки["1.png"], "view": "primary", "type": "product",
                   "processed": _изрязана(rec.folder / "processed" / "1.png", (600, 400))}]
    rec.images += [{"path": p, "view": "additional", "type": "product"} for k, p in снимки.items() if k != "1.png"]
    rec.mark("EXTRACTED", "тест")
    rec.save()
    return rec


def _изгледи(rec, *описание):
    """(файл, вид, аспект, Gemini) → като от `views.classify_all` + `label_views`."""
    out = []
    for име, вид, аспект, gem in описание:
        причини = ["по пропорциите"] + ([f"Gemini потвърждава: {gem}"] if gem == вид else
                                        [f"Gemini: {gem} (по пропорциите беше front)"] if gem else [])
        out.append({"path": str(rec.folder / "source" / име), "kind": вид, "aspect": аспект, "reasons": причини})
    return out


ПЪЛНИ = (("1.png", "front", 1.5, "front"), ("2.png", "back", 1.5, "back"), ("3.png", "side", 0.56, "side"),
         ("4.png", "three_quarter", 1.6, "three_quarter"), ("5.png", "accessory", 0.4, "other_product"),
         ("6.png", "context", 1.5, "room"), ("7.png", "back", 1.5, "back"))


# --- подборът --------------------------------------------------------------------------

def test_снимките_се_избират_само_по_ясните_изгледи(продукт):
    изгледи = _изгледи(продукт, *ПЪЛНИ)
    s = candidates.select(продукт, изгледи)
    assert s.ok and set(s.inputs) == {"front", "back"}
    assert Path(s.inputs["front"]).name == "1.png" and Path(s.inputs["back"]).name == "2.png"
    защо = {Path(x["path"]).name: x["why"] for x in s.skipped}
    assert "лява или дясна не се отгатва" in защо["3.png"]            # отстрани — не се гадае
    assert "под ъгъл" in защо["4.png"] and "друг предмет" in защо["5.png"] and "в стая" in защо["6.png"]
    assert "вече има снимка" in защо["7.png"] or "друг вариант" in защо["7.png"]
    assert {u["recognized_by"] for u in s.used} == {"Gemini и пропорциите"}


def test_страната_се_посочва_от_човека(продукт):
    изгледи = _изгледи(продукт, *ПЪЛНИ)
    s = candidates.select(продукт, изгледи, {"source/3.png": "left", "source/2.png": "",
                                               "source/5.png": "right", "source/4.png": "right"})
    assert set(s.inputs) == {"front", "left"}
    ляво = next(u for u in s.used if u["key"] == "left")
    assert ляво["recognized_by"] == "посочено от теб" and ляво["path"] == "source/3.png"
    защо = {Path(x["path"]).name: x["why"] for x in s.skipped}
    assert защо["2.png"] == "изключена от теб"
    assert "не се изпраща: друг предмет" in защо["5.png"] and "не се изпраща: под ъгъл" in защо["4.png"]
    # „отзад“ с пропорции отстрани не минава; друг цвят — също
    s2 = candidates.select(продукт, изгледи, {"source/3.png": "back", "source/2.png": "", "source/7.png": "right"})
    защо2 = {Path(x["path"]).name: x["why"] for x in s2.skipped}
    assert "пропорциите" in защо2["3.png"] and "пропорциите" in защо2["7.png"]
    s3 = candidates.select(продукт, изгледи, {"source/2.png": "", "source/7.png": "back"})
    assert "друг вариант" in {Path(x["path"]).name: x["why"] for x in s3.skipped}["7.png"] and not s3.ok


def test_само_снимки_от_галерията(продукт, tmp_path):
    чужда = _снимка(tmp_path / "другаде.png", (600, 400), КАФЯВО)
    изгледи = _изгледи(продукт, ("1.png", "front", 1.5, "front"))
    изгледи.append({"path": чужда, "kind": "back", "aspect": 1.5, "reasons": ["Gemini потвърждава: back"]})
    изрязана = продукт.images[0]["processed"]                         # и изрязаният силует не е оригиналът
    изгледи.append({"path": изрязана, "kind": "back", "aspect": 1.5, "reasons": ["Gemini потвърждава: back"]})
    s = candidates.select(продукт, изгледи)
    assert not s.ok and set(s.inputs) == {"front"}
    assert [x["why"] for x in s.skipped] == ["не е от галерията на продукта"] * 2


def test_без_отпред_или_с_една_снимка_tripo_не_се_ползва(продукт, monkeypatch):
    s = candidates.select(продукт, _изгледи(продукт, ("2.png", "back", 1.5, "back"), ("3.png", "side", 0.56, "side")))
    assert not s.ok and "отпред" in s.why and "Автоматично" in s.suggestion
    s = candidates.select(продукт, _изгледи(продукт, ("1.png", "front", 1.5, "front"), ("3.png", "side", 0.56, "side")))
    assert not s.ok and "поне две" in s.why and "лява или дясна" in s.why
    # отпред по пропорциите, но без Gemini и не основната снимка — може да е гърбът
    s = candidates.select(продукт, _изгледи(продукт, ("2.png", "front", 1.5, None), ("1.png", "back", 1.5, "back")))
    assert "front" not in s.inputs

    monkeypatch.setattr(candidates, "analyse_views", lambda rec, *a, **k: _изгледи(
        rec, ("1.png", "front", 1.5, "front"), ("3.png", "side", 0.56, "side")))
    with pytest.raises(ValueError, match="поне две"):
        candidates.prepare(продукт.id)
    assert ProductRecord.load(продукт.id).candidates == []             # нищо не е пуснато


def test_преди_заявката_се_проверява_всичко(продукт, среда, monkeypatch):
    monkeypatch.setattr(candidates, "analyse_views", lambda rec, *a, **k: _изгледи(rec, *ПЪЛНИ))
    среда.pop("TRIPO_API_KEY")
    with pytest.raises(ValueError, match="TRIPO_API_KEY"):
        candidates.prepare(продукт.id)
    среда["TRIPO_API_KEY"] = КЛЮЧ
    monkeypatch.setattr(candidates, "_blender_ok", lambda: (False, "няма Blender"))
    with pytest.raises(ValueError, match="кредити"):
        candidates.prepare(продукт.id)
    monkeypatch.setattr(candidates, "_blender_ok", lambda: (True, ""))
    _, c = candidates.prepare(продукт.id)
    assert c.status == "uploading" and c.model_version == "v3.0-20250812" and len(c.images) == 2
    with pytest.raises(ValueError, match="вече има задача"):          # второ натискане — не
        candidates.prepare(продукт.id)


# --- Tripo: подменен сървър -------------------------------------------------------------

class Отговор(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _грешка(url, код, тяло: dict, заглавки=None):
    h = email.message.Message()
    for k, v in (заглавки or {}).items():
        h[k] = v
    return urllib.error.HTTPError(url, код, "грешка", h, io.BytesIO(json.dumps(тяло).encode()))


def _glb(extents=(1.0, 0.8, 0.5)) -> bytes:
    return trimesh.creation.box(extents=extents).export(file_type="glb")


class Tripo:
    """Подмененият Tripo: записва заявките и отговаря по сценарий."""

    def __init__(self, задачи=None, създаване=None, качване=None, сваляне=None):
        self.заявки, self.свалени = [], []
        self.задачи = list(задачи or [{"status": "queued", "progress": 0},
                                      {"status": "running", "progress": 40},
                                      {"status": "success", "progress": 100, "credits_consumed": 30.0,
                                       "created_at": "2026-10-18T12:00:00Z", "completed_at": "2026-10-18T12:01:30Z",
                                       "output": {"model_url": "https://cdn.tripo3d.ai/output/model.glb",
                                                  "rendered_image_url": "https://cdn.tripo3d.ai/output/p.png"}}])
        self.създаване, self.качване, self.сваляне = създаване, качване, сваляне

    def opener(self, req, timeout):
        self.заявки.append(req)
        assert req.get_header("Authorization") == f"Bearer {КЛЮЧ}"
        url = req.full_url
        if url.endswith("/files"):
            if self.качване:
                raise self.качване(url)
            return Отговор(json.dumps({"code": 0, "data": {"file_token": f"file_{len(self.заявки)}"}}).encode())
        if url.endswith("/generation/multiview-to-model"):
            if self.създаване:
                raise self.създаване(url)
            return Отговор(json.dumps({"code": 0, "data": {"task_id": "task_abc123"}}).encode())
        if "/tasks/" in url:
            t = self.задачи.pop(0) if len(self.задачи) > 1 else self.задачи[0]
            return Отговор(json.dumps({"code": 0, "data": {"task_id": "task_abc123", **t}}).encode())
        if url.endswith("/account/balance"):
            return Отговор(json.dumps({"code": 0, "data": {"balance": 900.0, "frozen": 30.0}}).encode())
        raise AssertionError(url)

    def downloader(self, url, timeout):
        self.свалени.append(url)
        if self.сваляне:
            raise self.сваляне(url)
        return Отговор(_glb())

    def client(self, **kw):
        return tripo.Client(КЛЮЧ, "v3.0-20250812", opener=self.opener, downloader=self.downloader,
                            sleep=lambda s: None, **kw)

    def по_път(self, край):
        return [r for r in self.заявки if r.full_url.endswith(край)]


def _нормализирай(src, out, real, category="", up="", turn=0):
    """Нормализирането без Blender: същият мащаб до истинските размери (rescale_glb)."""
    shutil.copy(src, out)
    fix = rescale_glb(Path(out), real)
    return {"generated_mm": measure_glb(Path(src))["size_mm"], "scale": fix["scale"], "lod1": "", "lod2": "",
            "notes": [f"тест: завъртане {turn}°"], "turn": turn}


@pytest.fixture
def готов(продукт, monkeypatch):
    monkeypatch.setattr(candidates, "analyse_views", lambda rec, *a, **k: _изгледи(rec, *ПЪЛНИ))
    monkeypatch.setattr("core.ingest.normalize.normalize_external", _нормализирай)
    return продукт


def test_заявката_задачата_свалянето_и_проверката(готов):
    t = Tripo()
    _, c = candidates.prepare(готов.id)
    rec = candidates.run(готов.id, c.id, client=t.client())
    c = rec.candidates[0]
    assert c.status == "ready", c.error

    # качване: две снимки, multipart, оригиналните PNG
    качени = t.по_път("/files")
    assert len(качени) == 2 and all(r.get_header("Content-type").startswith("multipart/form-data") for r in качени)
    assert b'name="file"; filename="1.png"' in качени[0].data
    # задачата — веднъж, по документацията: view-key, моделът от TRIPO_MODEL
    [създаване] = t.по_път("/generation/multiview-to-model")
    тяло = json.loads(създаване.data)
    assert тяло["inputs"] == [{"front": "file_1"}, {"back": "file_2"}]
    assert тяло["model"] == "v3.0-20250812" and тяло["face_limit"] == tripo.FACE_LIMIT
    assert set(тяло) == {"inputs", "model", "face_limit"}
    assert len([r for r in t.заявки if "/tasks/" in r.full_url]) == 3          # queued → running → success
    assert t.свалени == ["https://cdn.tripo3d.ai/output/model.glb"]

    # записът на кандидата
    assert c.task_id == "task_abc123" and c.credits_consumed == 30.0 and c.model_version == "v3.0-20250812"
    assert c.tripo_completed_at == "2026-10-18T12:01:30Z" and c.created_at and c.history
    assert [(i["key"], i["path"], i["recognized_by"]) for i in c.images] == [
        ("front", "source/1.png", "Gemini и пропорциите"), ("back", "source/2.png", "Gemini и пропорциите")]
    папка = rec.folder / "candidates" / c.id
    assert (папка / "raw.glb").read_bytes()[:4] == b"glTF" and (папка / "model.glb").exists()
    assert measure_glb(папка / "model.glb")["size_mm"] == pytest.approx(list(РАЗМЕРИ), abs=1.0)
    assert c.model.generated_mm == pytest.approx([1000.0, 500.0, 800.0], abs=1.0)    # преди мащаба (glTF: X, Z, Y)
    assert c.model.final_mm == pytest.approx(list(РАЗМЕРИ), abs=1.0) and c.model.provider == "tripo"
    публична = json.loads((папка / "tripo.json").read_text())
    assert публична["task_id"] == "task_abc123" and "cdn.tripo3d.ai" not in json.dumps(публична)   # без временните адреси

    # независимата проверка — силуетът срещу снимката на магазина; без доказателство от Tripo
    v = c.validation
    assert v.dimension_accuracy == pytest.approx(1.0, abs=0.002) and v.silhouette_score is not None
    assert {ch["what"] for ch in v.checks} == {"габарит, мм", "силует (IoU, най-близкият ъгъл)", "цвят (1 − ΔE/100)"}
    assert set(v.previews) == {"front", "side", "three_quarter"}
    assert v.confidences["overall"] == c.model.model_confidence <= candidates.BASE_CONFIDENCE

    # основният модел и каталогът не са пипнати — кандидатът чака човек
    assert rec.model is None and rec.status == "EXTRACTED" and rec.catalogue_id is None


def test_без_снимка_за_сравнение_е_нужен_преглед(готов):
    готов.images[0].pop("processed")
    готов.save()
    _, c = candidates.prepare(готов.id)
    c = candidates.run(готов.id, c.id, client=Tripo().client()).candidates[0]
    assert c.status == "ready" and c.validation.silhouette_score is None and c.validation.review_required


def test_кандидатът_става_основен_само_по_избор(готов):
    _, c = candidates.prepare(готов.id)
    candidates.run(готов.id, c.id, client=Tripo().client())
    rec = candidates.use(готов.id, c.id)
    assert rec.status == "VALIDATED" and rec.model.provider == "tripo" and rec.model.path.endswith("model.glb")
    assert "избран от човек" in rec.history[-1].note
    # размерите са сменени след нормализирането — първо нормализиране пак
    from core.ingest import pipeline

    pipeline.edit(готов.id, {"width_mm": 1500})
    with pytest.raises(ValueError, match="нормализирай"):
        candidates.use(готов.id, c.id)


def test_нова_посока_без_заявка_към_tripo(готов):
    t = Tripo()
    _, c = candidates.prepare(готов.id)
    candidates.run(готов.id, c.id, client=t.client())
    преди = len(t.заявки)
    rec = candidates.renormalize(готов.id, c.id, 180)
    c = rec.candidates[0]
    assert c.status == "ready" and c.turn == 180 and "завъртане 180°" in " ".join(c.model.notes)
    assert len(t.заявки) == преди                                                  # Tripo не е питан
    with pytest.raises(ValueError, match="0, 90, 180 или 270"):
        candidates.renormalize(готов.id, c.id, 45)


def test_ключът_на_blender_е_общ(готов):
    """Нормализирането чака ключа на Blender като всеки друг модел."""
    _, c = candidates.prepare(готов.id)
    ключ, чакащи = threading.Lock(), []
    ключ.acquire()
    нишка = threading.Thread(target=candidates.run, args=(готов.id, c.id),
                             kwargs={"client": Tripo().client(), "lock": ключ, "waiting": чакащи})
    нишка.start()
    for _ in range(200):
        if чакащи:
            break
        threading.Event().wait(0.02)
    assert чакащи == [готов.id] and ProductRecord.load(готов.id).candidates[0].status == "waiting_blender"
    ключ.release()
    нишка.join(20)
    assert ProductRecord.load(готов.id).candidates[0].status == "ready" and чакащи == []


# --- грешките ---------------------------------------------------------------------------

@pytest.mark.parametrize("код, тяло, заглавки, вид, текст", [
    (401, {"code": 1000, "message": "Invalid API Key"}, {}, "auth", "TRIPO_API_KEY"),
    (403, {"code": 2010, "message": "Insufficient credits"}, {}, "credits", "кредити"),
    (429, {"code": 1007, "message": "Rate limit exceeded"}, {"Retry-After": "12"}, "rate_limit", "12 s"),
    (429, {"code": 2000, "message": "limit of generation"}, {}, "rate_limit", "едновременните"),
    (400, {"code": 2004, "message": "Unsupported file type"}, {}, "invalid_image", "форматът"),
    (400, {"code": 2008, "message": "policy"}, {}, "content", "съдържание"),
    (400, {"code": 2015, "message": "deprecated"}, {}, "deprecated", "TRIPO_MODEL"),
    (500, {"code": 5000, "message": "x"}, {}, "server", "временен"),
])
def test_грешките_са_разбираеми(код, тяло, заглавки, вид, текст):
    h = email.message.Message()
    for k, v in заглавки.items():
        h[k] = v
    e = tripo.error_from(код, тяло, h, "v3.0-20250812")
    assert e.kind == вид and текст in e.message


@pytest.mark.parametrize("задача, вид", [
    ({"status": "failed", "error_code": 1, "error_message": "server busy"}, "task_failed"),
    ({"status": "banned"}, "content"),
    ({"status": "expired"}, "expired"),
    ({"status": "cancelled"}, "cancelled"),
])
def test_неуспешна_задача(готов, задача, вид):
    _, c = candidates.prepare(готов.id)
    t = Tripo(задачи=[задача])
    c = candidates.run(готов.id, c.id, client=t.client()).candidates[0]
    assert c.status == "failed" and c.error_kind == вид and c.error
    assert len(t.по_път("/generation/multiview-to-model")) == 1 and not t.свалени


def test_изтекъл_адрес_и_пак_без_нова_генерация(готов):
    t = Tripo(сваляне=lambda url: _грешка(url, 403, {}))
    _, c = candidates.prepare(готов.id)
    c = candidates.run(готов.id, c.id, client=t.client()).candidates[0]
    assert c.status == "failed" and c.error_kind == "expired" and "без нова генерация" in c.error
    t.сваляне = None                                       # нов адрес от същата задача
    c = candidates.resume(готов.id, c.id, client=t.client()).candidates[0]
    assert c.status == "ready" and len(t.по_път("/generation/multiview-to-model")) == 1


def test_изтекло_време_и_проверка_пак(готов):
    часовник = iter(range(0, 10_000, 100))
    t = Tripo(задачи=[{"status": "running", "progress": 10}])
    _, c = candidates.prepare(готов.id)
    c = candidates.run(готов.id, c.id, client=t.client(clock=lambda: next(часовник))).candidates[0]
    assert c.status == "timeout" and "без нова заявка" in c.error and c.task_id == "task_abc123"
    t.задачи = [{"status": "success", "progress": 100, "output": {"model_url": "https://cdn.tripo3d.ai/m.glb"}}]
    c = candidates.resume(готов.id, c.id, client=t.client()).candidates[0]
    assert c.status == "ready" and len(t.по_път("/generation/multiview-to-model")) == 1


def test_платената_заявка_не_се_повтаря(готов):
    t = Tripo(създаване=lambda url: _грешка(url, 500, {"code": 5000, "message": "x"}))
    _, c = candidates.prepare(готов.id)
    c = candidates.run(готов.id, c.id, client=t.client()).candidates[0]
    assert c.status == "unknown" and "конзолата на Tripo" in c.error
    assert len(t.по_път("/generation/multiview-to-model")) == 1                     # един опит, без повторение
    with pytest.raises(ValueError, match="не е ясно"):                              # и нова не се пуска отгоре
        candidates.prepare(готов.id)
    with pytest.raises(ValueError, match="номер на задача"):
        candidates.resume(готов.id, c.id, client=t.client())


def test_кредити_и_качване(готов):
    t = Tripo(създаване=lambda url: _грешка(url, 403, {"code": 2010, "message": "Insufficient credits"}))
    _, c = candidates.prepare(готов.id)
    c = candidates.run(готов.id, c.id, client=t.client()).candidates[0]
    assert c.status == "failed" and c.error_kind == "credits"
    # качването е безплатно — при лимит се повтаря, а невалидна снимка спира веднага
    опити = []

    def лимит(url):
        опити.append(url)
        return _грешка(url, 429, {"code": 1007, "message": "Rate limit"}, {"Retry-After": "1"}) if len(опити) < 2 else None

    t2 = Tripo()
    t2.качване = lambda url: лимит(url) or _грешка(url, 400, {"code": 2004, "message": "Unsupported file type"})
    with pytest.raises(tripo.TripoError) as e:
        t2.client().upload(Path(готов.images[0]["path"]))
    assert e.value.kind == "invalid_image" and len(опити) == 2


def test_неподходящ_файл_не_се_качва(tmp_path):
    малка = tmp_path / "m.png"
    Image.new("RGB", (120, 120), (200, 0, 0)).save(малка)
    with pytest.raises(tripo.TripoError, match="256"):
        tripo.prepare_image(малка)
    webp = tmp_path / "w.webp"
    Image.new("RGB", (400, 400), (10, 120, 30)).save(webp, "WEBP", lossless=True)
    p = tripo.prepare_image(webp)
    assert p.converted and p.mime == "image/png"
    with Image.open(io.BytesIO(p.data)) as a, Image.open(webp) as b:
        assert a.convert("RGB").tobytes() == b.convert("RGB").tobytes()             # същите пиксели


def test_липсващ_ключ(среда):
    среда.pop("TRIPO_API_KEY")
    with pytest.raises(tripo.TripoError) as e:
        tripo.Client.from_env()
    assert e.value.kind == "missing_key" and tripo.config()["configured"] is False


# --- ключът -----------------------------------------------------------------------------

def test_ключът_не_излиза_никъде(готов, capsys):
    t = Tripo(създаване=lambda url: _грешка(url, 400, {"code": 2002, "message": f"bad header Bearer {КЛЮЧ} for {КЛЮЧ}"}))
    _, c = candidates.prepare(готов.id)
    rec = candidates.run(готов.id, c.id, client=t.client())
    c = rec.candidates[0]
    assert c.error_kind == "bad_request" and КЛЮЧ not in c.error and "***" in c.error
    for текст in ((rec.folder / "product.json").read_text(encoding="utf-8"),
                  json.dumps(web.за_страницата(rec), ensure_ascii=False),
                  json.dumps(web.overview(), ensure_ascii=False),
                  json.dumps(tripo.config()), repr(t.client()), str(t.client()),
                  capsys.readouterr().out + capsys.readouterr().err):
        assert КЛЮЧ not in текст
    for статичен in ("web/studio/assets/studio.js", "web/studio/index.html", "web/admin/assets/admin.js"):
        assert КЛЮЧ not in (Path(__file__).parent.parent / статичен).read_text(encoding="utf-8")


def test_страницата_на_студиото(готов):
    код, отговор = web.post(f"/api/products/{готов.id}/tripo-check", json.dumps({"assignments": {"source/3.png": "right"}}).encode())
    assert код == 200 and set(отговор["selection"]["inputs"]) == {"front", "back", "right"}
    assert отговор["selection"]["inputs"]["front"] == "source/1.png" and отговор["tripo"]["configured"] is True
    assert {v["path"] for v in отговор["views"]} >= {"source/1.png", "source/3.png"}
    assert КЛЮЧ not in json.dumps(отговор, ensure_ascii=False)
    код, данни = web.get("/api/ingest")
    assert код == 200 and данни["generators"] == {"tripo_multiview": "Tripo от няколко изгледа",
                                                  "trellis_single": "TRELLIS от една снимка",
                                                  "trellis_multi": "TRELLIS от няколко изгледа"}
    # „Автоматично“ и сегашните начини не ползват платените генератори
    assert not set(данни["generators"]) & set(данни["methods"])


# --- истинският Blender (на сървъра) ------------------------------------------------------

@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_blender_завърта_лицето_към_минус_z(tmp_path):
    """Кутия с издатина отпред по +X (както изнася Tripo) → след --turn 90 издатината
    е към −Z в glTF, накъдето гледат всички модели."""
    from core.ingest.normalize import normalize_external

    тяло = trimesh.creation.box(extents=(0.6, 0.8, 1.2))              # X — дълбочина 0.6, Z — ширина 1.2
    издатина = trimesh.creation.box(extents=(0.1, 0.2, 0.2))
    издатина.apply_translation((0.35, 0.0, 0.0))                      # отпред, по +X
    raw = tmp_path / "raw.glb"
    raw.write_bytes(trimesh.util.concatenate([тяло, издатина]).export(file_type="glb"))
    out = tmp_path / "model.glb"
    отчет = normalize_external(raw, out, (1200, 700, 800), "cabinet", turn=90)
    assert отчет["turn"] == 90
    m = trimesh.load(out, force="mesh")
    assert measure_glb(out)["size_mm"] == pytest.approx([1200, 700, 800], abs=2)
    # издатината (най-тясната част) е при най-малкото Z
    върхове = m.vertices
    отпред = върхове[върхове[:, 2] < върхове[:, 2].min() + 0.02]
    отзад = върхове[върхове[:, 2] > върхове[:, 2].max() - 0.02]
    assert np.ptp(отпред[:, 0]) < np.ptp(отзад[:, 0])                  # отпред — само издатината


# --- админ панелът ------------------------------------------------------------------------

def test_админ_панелът_показва_статуса_без_ключа(среда, tmp_path, monkeypatch):
    import http.client

    import server
    from core import admin, auth

    стари = auth.DB_PATH
    auth.DB_PATH = tmp_path / "accounts.sqlite"
    admin._fails.clear()
    monkeypatch.setattr(auth, "_env", lambda name: {"ARCHISTUDIO_PUBLIC_URL": "https://dometria.test"}.get(name, ""))
    admin.set_admin("shef@primer.bg", "dulga-admin-parola")
    httpd = server.http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), server.направи_обработчик(server.Данни(брой_тестове=False), server.Опашка()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def заявка(method, path, data=None, cookie=""):
        conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
        conn.request(method, path, body=json.dumps(data).encode() if data is not None else None,
                     headers={"Host": "admin.dometria.test", "Content-Type": "application/json",
                              **({"Cookie": cookie} if cookie else {})})
        r = conn.getresponse()
        out = r.status, dict(r.getheaders()), r.read().decode()
        conn.close()
        return out

    try:
        assert заявка("GET", "/api/integrations")[0] == 401
        _, заглавки, _ = заявка("POST", "/api/login", {"email": "shef@primer.bg", "password": "dulga-admin-parola"})
        бисквитка = заглавки["Set-Cookie"].split(";")[0]
        код, _, тяло = заявка("GET", "/api/integrations", cookie=бисквитка)
        assert код == 200 and json.loads(тяло)["tripo"] == {"configured": True, "model": "v3.0-20250812",
                                                             "endpoint": "multiview-to-model"}
        monkeypatch.setattr(tripo.Client, "balance", lambda self: {"balance": 900.0, "frozen": 30.0})
        код, _, тяло = заявка("POST", "/api/tripo-balance", {}, бисквитка)
        assert код == 200 and json.loads(тяло) == {"balance": 900.0, "frozen": 30.0} and КЛЮЧ not in тяло
        среда.pop("TRIPO_API_KEY")
        код, _, тяло = заявка("GET", "/api/integrations", cookie=бисквитка)
        assert json.loads(тяло)["tripo"]["configured"] is False
        код, _, тяло = заявка("POST", "/api/tripo-balance", {}, бисквитка)
        assert код == 400 and "TRIPO_API_KEY" in json.loads(тяло)["error"]
        админ = (Path(__file__).parent.parent / "web/admin/assets/admin.js").read_text(encoding="utf-8")
        assert "Tripo е настроен" in админ and "Липсва API ключ" in админ and "изпращат към Tripo" in админ
    finally:
        httpd.shutdown()
        auth.DB_PATH = стари
