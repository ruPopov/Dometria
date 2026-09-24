"""Общуването с Tripo — без нито една истинска заявка."""
import json

import pytest

from tools import tripo_api


@pytest.fixture(autouse=True)
def ключ(monkeypatch):
    monkeypatch.setenv("TRIPO_API_KEY", "tsk_тест")


def test_без_ключ_казва_откъде_се_взема(monkeypatch):
    monkeypatch.delenv("TRIPO_API_KEY", raising=False)
    with pytest.raises(tripo_api.TripoError) as грешка:
        tripo_api.api_key()
    assert "platform.tripo3d.ai" in str(грешка.value)
    assert "TRIPO_API_KEY" in str(грешка.value)


def test_тялото_на_качването_е_редовно_multipart():
    body, kind = tripo_api._multipart("file", "divan.png", b"\x89PNG\r\n")
    assert kind.startswith("multipart/form-data; boundary=")
    граница = kind.split("boundary=")[1]
    assert body.startswith(f"--{граница}\r\n".encode())
    assert body.endswith(f"\r\n--{граница}--\r\n".encode())
    assert b'name="file"; filename="divan.png"' in body
    assert b"Content-Type: image/png" in body
    assert b"\x89PNG" in body


def отговор(monkeypatch, payloads):
    """Подставя заявките с готови отговори и записва какво е поискано."""
    повикани = []

    def фалшиво(url, data=None, headers=None, method="GET", timeout=60):
        повикани.append((method, url, json.loads(data) if data and
                         (headers or {}).get("Content-Type") == "application/json" else None))
        return payloads.pop(0)

    monkeypatch.setattr(tripo_api, "_request", фалшиво)
    return повикани


def test_качването_връща_белега(monkeypatch):
    отговор(monkeypatch, [{"image_token": "IMG-1"}])
    assert tripo_api.upload(b"...", "divan.png") == "IMG-1"


def test_качването_без_белег_е_грешка(monkeypatch):
    отговор(monkeypatch, [{"нещо": "друго"}])
    with pytest.raises(tripo_api.TripoError):
        tripo_api.upload(b"...")


def test_задачата_носи_вида_и_белега(monkeypatch):
    повикани = отговор(monkeypatch, [{"task_id": "T-1"}])
    assert tripo_api.start("IMG-1", "divan.jpg") == "T-1"
    method, url, тяло = повикани[0]
    assert method == "POST" and url.endswith("/task")
    assert тяло["type"] == "image_to_model"
    assert тяло["file"] == {"type": "jpeg", "file_token": "IMG-1"}


def test_разширението_се_превежда_във_вид():
    """Магазините дават и .jpg, и .png; Tripo иска „jpeg"."""
    import inspect
    assert "jpeg" in inspect.getsource(tripo_api.start)


def test_допитването_чака_и_връща_адреса(monkeypatch):
    monkeypatch.setattr(tripo_api.time, "sleep", lambda _: None)
    отговор(monkeypatch, [
        {"status": "running", "progress": 10},
        {"status": "running", "progress": 80},
        {"status": "success", "output": {"pbr_model": "https://x/model.glb"}},
    ])
    видени = []
    assert tripo_api.model_url(
        "T-1", lambda status, progress: видени.append((status, progress))
    ) == "https://x/model.glb"
    assert видени == [("running", 10), ("running", 80), ("success", 0)]


def test_провалената_задача_се_казва(monkeypatch):
    monkeypatch.setattr(tripo_api.time, "sleep", lambda _: None)
    отговор(monkeypatch, [{"status": "failed"}])
    with pytest.raises(tripo_api.TripoError) as грешка:
        tripo_api.model_url("T-1")
    assert "failed" in str(грешка.value)


def test_успех_без_модел_не_минава_за_успех(monkeypatch):
    monkeypatch.setattr(tripo_api.time, "sleep", lambda _: None)
    отговор(monkeypatch, [{"status": "success", "output": {}}])
    with pytest.raises(tripo_api.TripoError):
        tripo_api.model_url("T-1")


def test_версията_на_модела_се_подава_изрично(monkeypatch):
    """Старите версии спират да приемат заявки на 1 ноември 2026. Ако се
    разчита на подразбирането, проектът ще спре сам."""
    повикани = отговор(monkeypatch, [{"task_id": "T-1"}])
    tripo_api.start("IMG-1", "divan.png")
    _, _, тяло = повикани[0]
    assert тяло["model_version"] == tripo_api.MODEL_VERSION
    assert tripo_api.MODEL_VERSION.startswith("v3")
    assert тяло["texture"] is True


def test_броят_стени_се_ограничава_още_при_заявката(monkeypatch):
    """Без таван диванът излезе 1.4 млн стени и 40 MB. Орязването при Tripo
    пази текстурните координати; нашето `simplify` ги изхвърля."""
    повикани = отговор(monkeypatch, [{"task_id": "T-1"}])
    tripo_api.start("IMG-1", "divan.png")
    _, _, тяло = повикани[0]
    assert тяло["face_limit"] == tripo_api.FACE_LIMIT
    assert tripo_api.FACE_LIMIT <= 50_000
