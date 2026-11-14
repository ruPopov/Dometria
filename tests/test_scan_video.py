"""Сканиране „като видео“ (core/scan_video.py): човекът обикаля, кадрите се гледат заедно, излиза един модел.

Мрежата (Depth Anything 3) тук е лъчево проследяване на известна стая: връща това, което връща
и истинската — дълбочина в собствени единици и камерите спрямо първия кадър, без отвес и без
метри. Проверява се, че отвесът идва от сензора, метрите — от пода и височината на телефона,
и че от модела излиза вярната стая. Истинската мрежа се пробва отделно върху истински кадри."""
import base64
import importlib.util
import io
import math
import struct
from pathlib import Path

import numpy as np
import pytest

from core import scan, scan3d, scan_video

_spec = importlib.util.spec_from_file_location("_сцена_видео", Path(__file__).with_name("test_scan3d.py"))
Т = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Т)
H = 1400.0
ЕДИНИЦА = 1 / 1700.0          # мрежата мери в свои единици: 1 = 1,7 м


def гледка(око, към):
    """Ъглите на телефон на място `око`, гледащ към точката `към` (в рамката на човека, мм)."""
    v = np.array(към, float) - np.array(око, float)
    return Т.ъгли(math.degrees(math.atan2(v[1], v[0])), math.degrees(math.atan2(v[2], math.hypot(v[0], v[1]))))


def обиколка():
    """Човекът върви по малък кръг из стаята и гледа навън, нагоре и надолу — като при снимане на видео."""
    кадри = []
    for k in range(26):
        a = 2 * math.pi * k / 26
        око = (700 * math.cos(a + 0.6), 500 * math.sin(a + 0.6), H + 60 * math.sin(3 * a))
        наклон = (-28, 5, 30, -12)[k % 4]
        посока = math.degrees(a)
        кадри.append((np.array(око), Т.ъгли(посока, наклон)))
    return кадри


def мрежа_за(стени, кутии, места):
    def мрежа(снимки, сведения):
        n, Hh, W = снимки.shape[:3]
        f = (max(W, Hh) / 2) / math.tan(math.radians(33.0))
        X, Y = np.meshgrid((np.arange(W) + 0.5 - W / 2) / f, -(np.arange(Hh) + 0.5 - Hh / 2) / f)
        обърни = np.diag([1.0, -1.0, -1.0])
        D, външни = np.zeros((n, Hh, W), np.float32), np.zeros((n, 3, 4), np.float32)
        пози = []
        for к in сведения:
            око, ъгли_ = места[tuple(round(float(v), 3) for v in к["angles"][:3])]
            пози.append((np.asarray(око, float), scan3d.матрица(*ъгли_)))
        E0, R0 = пози[0][0], пози[0][1] @ обърни          # камерата на първия кадър: x надясно, y надолу, z напред
        for i, (E, Rs) in enumerate(пози):
            D[i] = Т.проследи(E, X[..., None] * Rs[:, 0] + Y[..., None] * Rs[:, 1] - Rs[:, 2], стени, кутии) * ЕДИНИЦА
            Rc = Rs @ обърни
            външни[i, :, :3] = Rc.T @ R0
            външни[i, :, 3] = Rc.T @ (E0 - E) * ЕДИНИЦА
        K = np.tile(np.array([[f, 0, W / 2], [0, f, Hh / 2], [0, 0, 1.0]], np.float32), (n, 1, 1))
        return D, np.full((n, Hh, W), 2.0, np.float32), външни, K

    return мрежа


def снимка(E, ъгли_, стени, кутии):
    from PIL import Image

    R = scan3d.матрица(*ъгли_)
    W, Hh = 240, 320
    f = (Hh / 2) / math.tan(math.radians(33.0))
    X, Y = np.meshgrid((np.arange(W) + 0.5 - W / 2) / f, -(np.arange(Hh) + 0.5 - Hh / 2) / f)
    лъчи = X[..., None] * R[:, 0] + Y[..., None] * R[:, 1] - R[:, 2]
    t = Т.проследи(E, лъчи, стени, кутии)
    b = io.BytesIO()
    Image.fromarray(Т.шарка(E + t[..., None] * лъчи)).save(b, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


@pytest.fixture
def стая(tmp_path, monkeypatch):
    стени, кутии = Т.сцена(Т.СТАЯ, [Т.ДИВАН, Т.МАСА])
    места = {}
    monkeypatch.setattr(scan, "SCANS", tmp_path)
    monkeypatch.setattr(scan_video, "много_кадри", мрежа_за(стени, кутии, места))
    monkeypatch.setattr(scan_video, "нов_кадър", lambda scan_id: None)       # пасовете се пускат от теста, не от нишката
    monkeypatch.setattr(scan_video, "_сцени", {})
    s = scan_video.start(7, "Проба", "Дневна", H)
    for око, ъгли_ in обиколка():
        места[tuple(round(float(v), 3) for v in ъгли_)] = (око, ъгли_)
        scan3d.add_frame(s["id"], 7, {"jpeg": снимка(око, ъгли_, стени, кутии), "alpha": ъгли_[0], "beta": ъгли_[1], "gamma": ъгли_[2]})
    return s


def test_подбират_се_разпръснати_кадри(стая):
    кадри = scan.load(стая["id"])["frames"]
    assert len(кадри) == 26 and all(к["state"] == "queued" for к in кадри)
    избрани = scan_video.избери(кадри, 14)
    assert len(избрани) == 14 and избрани[0] == 0 and избрани[-1] == 25 and избрани == sorted(set(избрани))
    assert max(np.diff(избрани)) <= 4                                     # без големи дупки във времето
    assert scan_video.избери(кадри[:9], 14) == list(range(9))


def test_моделът_на_живо_е_в_метри_и_по_отвеса(стая):
    assert scan_video._пас(стая["id"], scan_video.НА_ЖИВО) is False          # всичко заснето е влязло
    s = scan.load(стая["id"])
    състояние = scan.state(s)["auto"]
    assert състояние["video"] and състояние["mesh"] == 1 and състояние["ready"] and състояние["floor"]
    assert all(к["state"] == "ok" for к in s["frames"]) and sum(1 for к in s["frames"] if к["used"]) == 14
    парче = scan_video.mesh(стая["id"], 7, 0)
    assert парче[:4] == b"DSM1"
    версия, nv, nt = struct.unpack("<III", парче[4:16])
    assert версия == 1 and nv > 5000 and nt > 8000 and len(парче) == 16 + nv * 9 + nt * 12
    V = np.frombuffer(парче, "<i2", nv * 3, 16).reshape(-1, 3).astype(float)
    # подът е на нулата, таванът — на своите 2,64 м: мащабът и отвесът са намерени
    assert abs(float(np.percentile(V[:, 2], 2))) < 60 and abs(float(np.percentile(V[:, 2], 98)) - Т.ТАВАН) < 90
    assert scan_video.mesh(стая["id"], 7, 1)[8:16] == struct.pack("<II", 0, 0)   # няма по-нов
    with pytest.raises(KeyError):
        scan_video.mesh(стая["id"], 8, 0)                                  # чужд профил
    # мястото на човека — последният кадър от обиколката (спрямо първия, който е над началото)
    първи, последен = обиколка()[0][0], обиколка()[-1][0]
    assert np.linalg.norm(np.array(състояние["pos"][:2]) - (последен - първи)[:2]) < 120


def test_от_обиколката_до_план_на_dometria(стая):
    from core.catalogue import load

    състояние = scan3d.outline(стая["id"], 7)                              # окончателният пас + стените и мебелите
    assert len(състояние["polygon"]) == 4 and abs(състояние["area_m2"] - 16.56) < 1.0
    for има, трябва in zip(sorted(w["length_mm"] for w in състояние["walls"]), [3600, 3600, 4600, 4600]):
        assert abs(има - трябва) < 0.05 * трябва, състояние["walls"]
    assert abs(състояние["ceiling_mm"] - Т.ТАВАН) < 90
    assert "sofa" in {f["category"] for f in състояние["furniture"]}
    assert състояние["auto"]["outlined"] and len(състояние["auto"]["room"]["corners"]) == 4
    assert "много кадри" in състояние["accuracy"]
    project, поставени, _ = scan.to_project(scan.load(стая["id"]), load())
    assert len(project.walls) == 4 and len(поставени) >= 1


def test_малко_кадри_не_стигат(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, "SCANS", tmp_path)
    monkeypatch.setattr(scan_video, "нов_кадър", lambda scan_id: None)
    monkeypatch.setattr(scan_video, "_сцени", {})
    s = scan_video.start(7, "Проба", "Дневна", H)
    assert scan_video._пас(s["id"], scan_video.НА_ЖИВО) is False and scan.state(scan.load(s["id"]))["auto"]["mesh"] == 0
    with pytest.raises(scan_video.ScanError, match="твърде малко"):
        scan3d.outline(s["id"], 7)
