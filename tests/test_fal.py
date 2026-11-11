"""TRELLIS през fal.ai: заявката, опашката, свалянето, грешките, ключът и кандидатът
в Studio. Нито една истинска заявка — мрежата е забранена във всеки тест,
отговорите на fal.ai са подменени."""
import base64
import io
import json

import pytest
import trimesh
from PIL import Image

from core.ingest import candidates, fal, record, web
from core.ingest.normalize import BLENDER
from core.ingest.record import Dimensions, ProductRecord

КЛЮЧ = "fal-ФАЛШИВ-ключ-0000:таен-дял-1111"        # не е истински — само за да се види, че не излиза никъде
РАЗМЕРИ = (520.0, 540.0, 840.0)
НОМЕР = "764cabcf-b745-4b3e-ae38-1200304cf45b"


@pytest.fixture
def среда(monkeypatch, tmp_path):
    стойности = {"FAL_KEY": КЛЮЧ}
    monkeypatch.setattr(fal, "_env", lambda name: стойности.get(name, ""))
    monkeypatch.setattr(record, "PRODUCTS", tmp_path / "products")
    monkeypatch.setattr(web, "PRODUCTS", tmp_path / "products")
    monkeypatch.setattr(candidates, "_blender_ok", lambda: (True, ""))

    def забранено(*a, **k):
        raise AssertionError("истинска мрежова заявка в тест")

    monkeypatch.setattr(fal.urllib.request, "urlopen", забранено)
    return стойности


def продукт(изгледи=("front", "side", "three_quarter", "back", "detail"), pid="stol-test") -> ProductRecord:
    rec = ProductRecord(id=pid, name="Кухненски стол ТЕСТ", category="chair", store="test",
                        source_url="https://shop.example/p/stol")
    rec.dimensions = Dimensions(width_mm=РАЗМЕРИ[0], depth_mm=РАЗМЕРИ[1], height_mm=РАЗМЕРИ[2], source="user",
                                confidence=1.0, verified=True)
    (rec.folder / "source").mkdir(parents=True)
    for i, вид in enumerate(изгледи):
        img = Image.new("RGB", (480, 480), (255, 255, 255))
        img.paste((150, 120, 90), (140 + 10 * i, 100, 340, 420))
        път = rec.folder / "source" / f"{i:02d}-{вид}.png"
        img.save(път)
        rec.images.append({"path": str(път), "processed": "", "view_hint": вид})
    rec.save()
    return rec


class Мрежа:
    """Подменените отговори на fal.ai, по ред; помни заявките."""

    def __init__(self, *отговори):
        self.отговори, self.заявки = list(отговори), []

    def __call__(self, method, url, headers, body, timeout):
        self.заявки.append({"method": method, "url": url, "headers": headers, "body": body})
        отговор = self.отговори.pop(0)
        if isinstance(отговор, Exception):
            raise отговор
        код, данни = отговор
        return код, {}, данни if isinstance(данни, bytes) else json.dumps(данни).encode()


def клиент(*отговори) -> tuple[fal.Client, Мрежа]:
    мрежа = Мрежа(*отговори)
    return fal.Client(КЛЮЧ, opener=мрежа, sleep=lambda s: None), мрежа


def test_ключът_не_излиза_никъде(среда):
    c, _ = клиент()
    assert "ФАЛШИВ" not in repr(c) and fal.config() == {"configured": True, "price_usd": 0.02,
                                                       "generators": fal.GENERATORS}
    assert "ФАЛШИВ" not in json.dumps(fal.config())
    почистен = fal.redact(f"грешка: Authorization: Key {КЛЮЧ} и пак {КЛЮЧ.split(':')[1]}")
    assert "ФАЛШИВ" not in почистен and "таен-дял" not in почистен
    среда["FAL_KEY"] = ""
    assert fal.config()["configured"] is False
    with pytest.raises(fal.GeneratorError) as грешка:
        fal.Client.from_env()
    assert грешка.value.kind == "no_key"


def test_снимката_става_вграден_jpeg(tmp_path):
    път = tmp_path / "a.png"
    Image.new("RGBA", (3000, 2000), (10, 20, 30, 0)).save(път)
    uri = fal.image_data_uri(път)
    assert uri.startswith("data:image/jpeg;base64,")
    img = Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1])))
    assert max(img.size) == fal.MAX_IMAGE_SIDE and img.getpixel((5, 5))[0] > 250      # прозрачното е бяло
    Image.new("RGB", (100, 100)).save(път)
    with pytest.raises(fal.GeneratorError):
        fal.image_data_uri(път)


def test_заявката_от_една_снимка(среда):
    rec = продукт()
    c, мрежа = клиент((200, {"request_id": НОМЕР, "status_url": "x", "response_url": "y"}))
    assert c.submit([rec.folder / "source" / "02-three_quarter.png"]) == НОМЕР
    з, = мрежа.заявки
    assert (з["method"], з["url"]) == ("POST", "https://queue.fal.run/fal-ai/trellis")
    assert з["headers"]["Authorization"] == f"Key {КЛЮЧ}"
    тяло = json.loads(з["body"])
    assert тяло["image_url"].startswith("data:image/jpeg;base64,") and "image_urls" not in тяло
    assert тяло["texture_size"] == 2048 and 0.9 <= тяло["mesh_simplify"] <= 0.98


def test_заявката_от_няколко_изгледа(среда):
    rec = продукт()
    c, мрежа = клиент((200, {"request_id": НОМЕР}))
    c.submit(sorted((rec.folder / "source").glob("*.png"))[:3], multi=True)
    з, = мрежа.заявки
    assert з["url"] == "https://queue.fal.run/fal-ai/trellis/multi"
    тяло = json.loads(з["body"])
    assert len(тяло["image_urls"]) == 3 and тяло["multiimage_algo"] == "stochastic"


@pytest.mark.parametrize("отговор, вид", [(ConnectionResetError("прекъсна"), "uncertain"), ((503, {}), "uncertain"),
                                          ((200, {}), "uncertain"), ((401, {"detail": "Invalid key"}), "auth"),
                                          ((403, {"detail": "User is locked. Exhausted balance."}), "no_credits"),
                                          ((422, {"detail": [{"msg": "bad image"}]}), "bad_image")])
def test_платената_заявка_не_се_повтаря(среда, отговор, вид):
    rec = продукт()
    c, мрежа = клиент(отговор)
    with pytest.raises(fal.GeneratorError) as грешка:
        c.submit([rec.folder / "source" / "00-front.png"])
    assert грешка.value.kind == вид and len(мрежа.заявки) == 1
    assert "ФАЛШИВ" not in грешка.value.message


def test_чакането_и_резултатът(среда):
    c, мрежа = клиент((200, {"status": "IN_QUEUE", "queue_position": 2}), (200, {"status": "IN_PROGRESS"}),
                      (503, {}),                                    # безплатната проверка се повтаря
                      (200, {"status": "COMPLETED", "metrics": {"inference_time": 21.5}}),
                      (200, {"model_mesh": {"url": "https://v3.fal.media/files/a/model.glb", "file_size": 123},
                             "timings": {}}))
    видени = []
    task = c.wait(НОМЕР, on_update=видени.append)
    assert task["output"]["model_url"] == "https://v3.fal.media/files/a/model.glb" and task["inference_time_s"] == 21.5
    assert [v["status"] for v in видени] == ["queued", "running"]
    основа = f"https://queue.fal.run/fal-ai/trellis/requests/{НОМЕР}"
    assert [з["url"] for з in мрежа.заявки] == [основа + "/status"] * 4 + [основа]
    assert "model_url" not in json.dumps(fal.public_task(task)) or "fal.media" not in json.dumps(fal.public_task(task))


def test_неуспешна_заявка_и_изтичане_на_времето(среда):
    c, _ = клиент((200, {"status": "COMPLETED", "error": "Runner failed", "error_type": "runner_server_error"}))
    with pytest.raises(fal.GeneratorError) as грешка:
        c.wait(НОМЕР)
    assert грешка.value.kind == "failed"
    часовник = iter([0.0, 10_000.0])
    c = fal.Client(КЛЮЧ, opener=Мрежа((200, {"status": "IN_QUEUE"})), sleep=lambda s: None, clock=lambda: next(часовник))
    with pytest.raises(fal.GeneratorError) as грешка:
        c.wait(НОМЕР)
    assert грешка.value.kind == "timeout"


def test_свалянето_приема_само_glb_от_fal(среда, tmp_path):
    glb = trimesh.exchange.gltf.export_glb(trimesh.Scene([trimesh.creation.box((1, 1, 1))]))
    c, мрежа = клиент((200, glb), (200, b"<html>"), (404, b""))
    assert c.download("https://v3.fal.media/files/a/model.glb", tmp_path / "raw.glb").read_bytes()[:4] == b"glTF"
    assert "Authorization" not in мрежа.заявки[0]["headers"]          # ключът не отива към адреса за сваляне
    with pytest.raises(fal.GeneratorError):
        c.download("https://v3.fal.media/files/a/model.glb", tmp_path / "x.glb")
    with pytest.raises(fal.GeneratorError) as грешка:
        c.download("https://v3.fal.media/files/a/model.glb", tmp_path / "x.glb")
    assert грешка.value.kind == "expired"
    for чужд in ("https://evil.example/model.glb", "http://v3.fal.media/a.glb", "https://fal.media.evil.example/a.glb"):
        with pytest.raises(fal.GeneratorError):
            c.download(чужд, tmp_path / "x.glb")
    assert len(мрежа.заявки) == 3


def test_подборът_на_снимките(среда):
    rec = продукт()
    една = candidates.trellis_inputs(rec, fal.SINGLE)
    assert [s["key"] for s in една] == ["three_quarter"] and една[0]["path"] == "source/02-three_quarter.png"
    няколко = candidates.trellis_inputs(rec, fal.MULTI)
    assert [s["key"] for s in няколко] == ["three_quarter", "front", "side", "back"]       # детайлът не отива
    само_отпред = продукт(изгледи=("front", "detail", "context"), pid="stol-2")
    assert [s["key"] for s in candidates.trellis_inputs(само_отпред, fal.SINGLE)] == ["front"]


def test_проверките_преди_плащането(среда):
    rec = продукт(изгледи=("front", "detail"))
    with pytest.raises(ValueError, match="поне два"):
        candidates.prepare_trellis(rec.id, fal.MULTI)
    среда["FAL_KEY"] = ""
    with pytest.raises(ValueError, match="FAL_KEY"):
        candidates.prepare_trellis(rec.id, fal.SINGLE)
    код, отговор = web.post(f"/api/products/{rec.id}/generate", json.dumps({"method": fal.SINGLE}).encode())
    assert код == 400 and "FAL_KEY" in отговор["error"]
    среда["FAL_KEY"] = КЛЮЧ
    _, c = candidates.prepare_trellis(rec.id, fal.SINGLE)
    assert c.generator == fal.SINGLE and c.status == "creating" and c.label == "TRELLIS от една снимка"
    with pytest.raises(ValueError, match="вече има задача"):                              # втора не се пуска
        candidates.prepare_trellis(rec.id, fal.SINGLE)


def test_studio_показва_снимките_преди_заявката(среда):
    rec = продукт()
    код, отговор = web.post(f"/api/products/{rec.id}/trellis-check", json.dumps({"method": fal.MULTI}).encode())
    assert код == 200 and [i["key"] for i in отговор["inputs"]] == ["three_quarter", "front", "side", "back"]
    assert all(i["url"] for i in отговор["inputs"]) and отговор["fal"]["configured"] is True
    assert "ФАЛШИВ" not in json.dumps(отговор)
    assert ProductRecord.load(rec.id).candidates == []                                    # проверката не създава нищо


class ЛъжливFal:
    """Клиент без мрежа: една заявка, готова задача, GLB кутия."""

    def __init__(self, грешка=None):
        self.подадени, self.грешка = [], грешка

    def submit(self, images, multi=False):
        self.подадени.append((list(images), multi))
        if self.грешка:
            raise self.грешка
        return НОМЕР

    def wait(self, request_id, on_update=None, timeout=0):
        return {"task_id": request_id, "status": "success", "output": {"model_url": "https://v3.fal.media/f/m.glb"},
                "credits_consumed": None, "created_at": "", "completed_at": ""}

    def download(self, url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(trimesh.exchange.gltf.export_glb(trimesh.Scene([trimesh.creation.box((0.9, 1.3, 0.7))])))
        return dest


@pytest.mark.skipif(not BLENDER.exists(), reason="няма Blender")
def test_от_заявката_до_готов_кандидат_с_истинските_размери(среда):
    rec = продукт()
    _, c = candidates.prepare_trellis(rec.id, fal.SINGLE)
    лъжлив = ЛъжливFal()
    rec = candidates.run(rec.id, c.id, client=лъжлив)
    c = rec.candidates[0]
    assert c.status == "ready", c.error
    assert len(лъжлив.подадени) == 1 and лъжлив.подадени[0][1] is False                  # една платена заявка
    assert c.task_id == НОМЕР and c.model.builder == "trellis" and c.model.method == fal.SINGLE
    assert c.model.final_mm == list(РАЗМЕРИ)                                             # мащабиран до обявеното
    записано = (rec.folder / "candidates" / c.id / "fal.json").read_text(encoding="utf-8")
    assert "fal.media" not in записано and "ФАЛШИВ" not in записано
    assert rec.model is None                                                             # кандидат, не основен модел
    rec = candidates.use(rec.id, c.id)
    assert rec.model.builder == "trellis" and "TRELLIS от една снимка" in rec.history[-1].note


def test_неясна_заявка_не_се_пуска_пак(среда):
    rec = продукт()
    _, c = candidates.prepare_trellis(rec.id, fal.SINGLE)
    лъжлив = ЛъжливFal(fal.GeneratorError("uncertain", "не е ясно дали заявката е приета"))
    rec = candidates.run(rec.id, c.id, client=лъжлив)
    assert rec.candidates[0].status == "unknown" and len(лъжлив.подадени) == 1
    with pytest.raises(ValueError, match="вече има задача"):
        candidates.prepare_trellis(rec.id, fal.SINGLE)
