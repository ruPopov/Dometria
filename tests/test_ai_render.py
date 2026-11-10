"""Фотореалистичният изглед (core/ai_render.py и /api/render/realistic) — без истински Gemini."""
import base64
import io
import json
import time

import pytest
from PIL import Image

import server
from core import ai_render
from providers.base import ProviderError
from tests.test_server import ЗаписанGemini, изчакай, заявка, png, сървър  # noqa: F401 — сървърът е фикстура


def _png(size, colour="white", mode="RGB") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, size, colour).save(buf, "PNG")
    return buf.getvalue()


def _b64(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode()


def _mask(size, box) -> bytes:
    im = Image.new("L", size, 0)
    im.paste(255, box)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


# --- кадърът, маската, слепването ---------------------------------------------------

def test_съотношението_е_от_тези_на_модела():
    assert ai_render.nearest_aspect(1920, 1080) == "16:9"
    assert ai_render.nearest_aspect(2048, 1365) == "3:2"
    assert ai_render.nearest_aspect(1080, 1920) == "9:16"
    assert ai_render.nearest_aspect(2048, 878) == "21:9"


def test_заявката_се_проверява():
    кадър = _png((2048, 1152))
    with pytest.raises(ai_render.RenderError):
        ai_render.check_request({"capture": "не-е-base64!"})
    with pytest.raises(ai_render.RenderError):          # не PNG
        buf = io.BytesIO()
        Image.new("RGB", (800, 450)).save(buf, "JPEG")
        ai_render.check_request({"capture": _b64(buf.getvalue())})
    with pytest.raises(ai_render.RenderError):          # маска с друг размер
        ai_render.check_request({"capture": _b64(кадър), "mask": _b64(_mask((1024, 576), (0, 0, 10, 10)))})
    with pytest.raises(ai_render.RenderError):          # празна маска
        ai_render.check_request({"capture": _b64(кадър), "mask": _b64(_mask((2048, 1152), (0, 0, 0, 0)))})
    _, маска, _, _ = ai_render.check_request({"capture": _b64(кадър), "mask": _b64(_mask((2048, 1152), (0, 0, 2048, 1152)))})
    assert маска is None                                # всичко маркирано — целият кадър
    _, маска, омекотяване, контекст = ai_render.check_request({
        "capture": _b64(кадър), "mask": _b64(_mask((2048, 1152), (100, 100, 600, 500))), "feather": 999,
        "context": {"room": "Дневна", "time": "day", "evil": "x" * 10, "style": "y" * 500,
                    "seen": [{"node": "a", "pixels": 0.2}, {"pixels": 1}]}})
    assert маска is not None and омекотяване == 64
    assert "evil" not in контекст and "style" not in контекст      # непознато и твърде дълго — навън
    assert контекст["seen"] == [{"node": "a", "pixels": 0.2}]


def test_извън_маската_кадърът_остава_пиксел_по_пиксел():
    оригинал = _png((400, 300), (40, 60, 80))
    генерирано = _png((800, 600), (250, 10, 10))       # моделът връща друг размер — мащабира се
    маска = _mask((400, 300), (100, 100, 200, 200))
    резултат = Image.open(io.BytesIO(ai_render.composite(оригинал, генерирано, маска, 0))).convert("RGB")
    assert резултат.size == (400, 300)
    извън, вътре = резултат.getpixel((20, 20)), резултат.getpixel((150, 150))
    assert all(abs(a - b) <= 2 for a, b in zip(извън, (40, 60, 80)))     # JPEG — до 2 стъпки
    assert вътре[0] > 230 and вътре[1] < 30
    # без маска — целият кадър е генерираният
    цял = Image.open(io.BytesIO(ai_render.composite(оригинал, генерирано, None, 0))).convert("RGB")
    assert цял.getpixel((20, 20))[0] > 230


def test_водният_знак_е_логото_долу_вдясно():
    снимка = Image.open(io.BytesIO(ai_render.composite(_png((1600, 900), (235, 230, 222)), _png((1600, 900), (235, 230, 222)),
                                                      None, 0)))
    със_знак = Image.open(io.BytesIO(ai_render.watermark(ai_render.composite(
        _png((1600, 900), (235, 230, 222)), _png((1600, 900), (235, 230, 222)), None, 0)))).convert("RGB")
    assert със_знак.size == снимка.size
    import numpy as np
    разлика = np.abs(np.asarray(със_знак, int) - np.asarray(снимка.convert("RGB"), int)).sum(axis=2)
    ys, xs = np.nonzero(разлика > 40)
    assert len(xs) and xs.min() > 1600 * 0.75 and ys.min() > 900 * 0.75      # само в долния десен ъгъл
    # лилавата къща на логото е там
    лилави = [(x, y) for x, y in zip(xs, ys) if со_лилаво(със_знак.getpixel((int(x), int(y))))]
    assert лилави


def со_лилаво(rgb):
    r, g, b = rgb
    return b > 200 and r < 150 and g < 120


# --- сцената и промптът ---------------------------------------------------------------

МОДЕЛ = {"default_style": "modern", "styles": {"modern": {"items": [
    {"node": "Мебел__01__sofa", "category": "sofa", "room": "Дневна", "size_mm": [2100, 840, 850],
     "position": [8.5, 0, -6.1], "yaw_deg": 90, "product": {"name": "Диван GEDVED 3-местен", "shop": "JYSK", "price": 265,
     "image": "https://cdn1.jysk.com/getimage/sofa", "url": "https://jysk.bg/sofa"}},
    {"node": "Мебел__02__rug", "category": "rug", "room": "Дневна", "size_mm": [1600, 2300, 14],
     "position": [7.6, 0, -6.1], "yaw_deg": 0, "product": {"name": "Килим VILLAPAL", "shop": "JYSK", "price": 129}},
], "decor": [{"node": "Декор__ficus", "category": "plant", "room": "Дневна", "size_mm": [650, 650, 1700]}]}}}


def test_предметите_са_от_данните_на_плана_не_от_браузъра():
    видени = [{"node": "Мебел__01__sofa", "pixels": 0.2, "in_mask": 0.15},
              {"node": "Мебел__02__rug", "pixels": 0.1, "in_mask": 0.0},
              {"node": "измислен", "pixels": 0.5, "in_mask": 0.5}]
    обекти = ai_render.scene_objects(МОДЕЛ, "modern", видени)
    assert [o["node"] for o in обекти] == ["Мебел__01__sofa", "Мебел__02__rug"]   # непознатият — навън
    assert обекти[0]["name"] == "Диван GEDVED 3-местен" and обекти[0]["size_mm"] == [2100, 840, 850]
    # образец само за продукт със снимка, който е в маркираното
    assert [o["node"] for o in ai_render.references_for(обекти, masked=True)] == ["Мебел__01__sofa"]


def test_една_и_съща_снимка_се_праща_веднъж():
    обекти = [{"node": f"завеса{i}", "reference_image": "https://cdn.example/zavesa", "in_mask": 0.05, "pixels": 0.05}
              for i in range(4)] + [{"node": "диван", "reference_image": "https://cdn.example/divan", "in_mask": 0.1, "pixels": 0.1}]
    assert [o["node"] for o in ai_render.references_for(обекти, masked=True)] == ["завеса0", "диван"]


def test_промптът_пази_проекта_и_назовава_образците():
    обекти = ai_render.scene_objects(МОДЕЛ, "modern", [{"node": "Мебел__01__sofa", "pixels": 0.2, "in_mask": 0.15}])
    текст = ai_render.build_prompt({"room": "Дневна", "time": "night", "floor": "Паркет"}, обекти, обекти, masked=True)
    for задължително in ("Do NOT redesign", "Do NOT add furniture", "Do NOT move objects", "Do NOT change the camera",
                         "MASKED EDIT", "IMAGE 2 is a black-and-white mask", "IMAGE 3: sofa “Диван GEDVED 3-местен” (JYSK)",
                         "2100×840×850 mm", "lamps are on", "light oak stays light oak"):
        assert задължително in текст, задължително
    цял = ai_render.build_prompt({}, обекти, обекти, masked=False)
    assert "MASKED EDIT" not in цял and "IMAGE 2: sofa" in цял


# --- Gemini: повторни опити и резервен модел ---------------------------------------------

def test_временната_грешка_се_опитва_пак_а_липсващият_модел_се_прескача(monkeypatch):
    извиквания = []

    def отговор(key, model, prompt, images, aspect):
        извиквания.append(model)
        if model == ai_render.MODELS[0]:
            raise ProviderError("404", kind="model")
        if len(извиквания) == 2:
            raise ProviderError("503", kind="temporary")
        return b"IMG"

    monkeypatch.setattr(ai_render, "call_gemini", отговор)
    изображение, модел = ai_render.generate("k", "p", [], "16:9", sleep=lambda s: None)
    assert изображение == b"IMG" and модел == ai_render.MODELS[1]
    assert извиквания[0] == ai_render.MODELS[0] and ai_render.MODELS[0] not in извиквания[1:]


def test_изчерпаната_квота_не_се_опитва_до_безкрай(monkeypatch):
    извиквания = []

    def отговор(*a):
        извиквания.append(1)
        raise ProviderError("402", kind="quota")

    monkeypatch.setattr(ai_render, "call_gemini", отговор)
    with pytest.raises(ProviderError):
        ai_render.generate("k", "p", [], "16:9", sleep=lambda s: None)
    assert len(извиквания) == 1


# --- през сървъра ---------------------------------------------------------------------------

def _готов_план(сървър, monkeypatch, имейл):
    import providers.base
    from core import auth

    monkeypatch.setattr(providers.base, "get_provider", lambda *a, **k: ЗаписанGemini())
    _, знак = auth.register(имейл, "parola-za-proba")
    аз = {"Cookie": f"{auth.COOKIE}={знак}"}
    _, _, тяло = заявка(сървър, "POST", "/api/plans?style=modern", body=png(), headers={"Content-Type": "image/png", **аз})
    работа = изчакай(сървър, json.loads(тяло)["id"])
    assert работа["stage"] == "готово"
    return работа["id"], аз, auth.user_id_for(знак)


def test_изгледът_е_за_платените_планове_и_за_собственика(сървър, monkeypatch):
    from core import auth

    ид, аз, номер = _готов_план(сървър, monkeypatch, "ai-render@primer.bg")
    json_ = {"Content-Type": "application/json"}
    monkeypatch.setenv("GEMINI_API_KEY_PAID", "платен-ключ-за-проба")
    # безплатният план — не, с обяснение
    код, _, тяло = заявка(сървър, "GET", f"/api/render/realistic/status?plan={ид}", headers=аз)
    assert код == 200 and json.loads(тяло)["reason"] == "plan"
    кадър = _png((1024, 576), (90, 90, 120))
    тяло_ = json.dumps({"plan": ид, "capture": _b64(кадър), "mask": None}).encode()
    assert заявка(сървър, "POST", "/api/render/realistic", body=тяло_, headers={**аз, **json_})[0] == 402
    # без профил, чужд план, не-JSON
    assert заявка(сървър, "POST", "/api/render/realistic", body=тяло_, headers=json_)[0] == 401
    _, чужд_знак = auth.register("chuzhd-ai@primer.bg", "parola-za-proba")
    auth.set_plan(auth.user_id_for(чужд_знак), "max")
    чужд = {"Cookie": f"{auth.COOKIE}={чужд_знак}"}
    assert заявка(сървър, "POST", "/api/render/realistic", body=тяло_, headers={**чужд, **json_})[0] == 404
    assert заявка(сървър, "POST", "/api/render/realistic", body=тяло_, headers={**аз, "Content-Type": "text/plain"})[0] == 403

    # Про — може; Gemini се подменя: връща червено изображение в 2K
    auth.set_plan(номер, "pro")
    видени = []

    def gemini(key, model, prompt, images, aspect):
        видени.append((key, model, aspect, len(images), prompt))
        return _png((2048, 1152), (240, 20, 20))

    monkeypatch.setattr(ai_render, "call_gemini", gemini)
    състояние = json.loads(заявка(сървър, "GET", f"/api/render/realistic/status?plan={ид}", headers=аз)[2])
    assert състояние["allowed"] and състояние["limit"] == 20 and състояние["used"] == 0
    маска = _mask((1024, 576), (0, 0, 512, 576))           # лявата половина
    тяло_ = json.dumps({"plan": ид, "capture": _b64(кадър), "mask": _b64(маска), "feather": 0,
                        "context": {"time": "day", "style_id": "modern", "seen": []}}).encode()
    код, _, отговор = заявка(сървър, "POST", "/api/render/realistic", body=тяло_, headers={**аз, **json_})
    assert код == 202, отговор
    задача = json.loads(отговор)["job"]
    край = time.monotonic() + 30
    while time.monotonic() < край:
        данни_ = json.loads(заявка(сървър, "GET", f"/api/render/realistic/{задача}", headers=аз)[2])
        if данни_["status"] != "running":
            break
        time.sleep(0.2)
    assert данни_["status"] == "done", данни_
    assert видени[0][0] == "платен-ключ-за-проба" and видени[0][2] == "16:9" and видени[0][3] == 2   # кадър + маска
    код, заглавки, jpeg = заявка(сървър, "GET", данни_["result"], headers=аз)
    assert код == 200 and заглавки["Content-Type"] == "image/jpeg"
    резултат = Image.open(io.BytesIO(jpeg)).convert("RGB")
    assert резултат.size == (1024, 576)
    assert резултат.getpixel((100, 300))[0] > 220                       # маркираното — генерираното
    assert all(abs(a - b) <= 3 for a, b in zip(резултат.getpixel((900, 300)), (90, 90, 120)))   # извън — 3D кадърът
    # чужд не вижда задачата; броят е записан; файловете са при плана
    assert заявка(сървър, "GET", f"/api/render/realistic/{задача}", headers=чужд)[0] == 404
    assert auth.ai_render_usage(номер)["used"] == 1
    # настройките → „План и използване“: втората статистика, с плана (апартамента) на рендера
    използване = json.loads(заявка(сървър, "GET", "/api/auth/usage", headers=аз)[2])
    assert използване["ai_renders"]["used"] == 1 and използване["ai_renders"]["limit"] == 20
    assert използване["ai_renders"]["history"][0]["plan"] == ид
    assert (server.PLANS_DIR / ид / "ai-renders" / задача / "meta.json").exists()
    # генериранията на плана не се пипат
    assert auth.usage(номер)["used"] == 1


def test_грешката_на_gemini_не_се_брои(сървър, monkeypatch):
    from core import auth

    ид, аз, номер = _готов_план(сървър, monkeypatch, "ai-render-greshka@primer.bg")
    auth.set_plan(номер, "max")
    monkeypatch.setenv("GEMINI_API_KEY_PAID", "платен-ключ-за-проба")
    monkeypatch.setattr(ai_render, "ATTEMPTS", [(0, 0)])

    def gemini(*a):
        raise ProviderError("квота", kind="quota")

    monkeypatch.setattr(ai_render, "call_gemini", gemini)
    тяло_ = json.dumps({"plan": ид, "capture": _b64(_png((1024, 576))), "mask": None}).encode()
    код, _, отговор = заявка(сървър, "POST", "/api/render/realistic", body=тяло_,
                             headers={**аз, "Content-Type": "application/json"})
    задача = json.loads(отговор)["job"]
    край = time.monotonic() + 20
    while time.monotonic() < край:
        данни_ = json.loads(заявка(сървър, "GET", f"/api/render/realistic/{задача}", headers=аз)[2])
        if данни_["status"] != "running":
            break
        time.sleep(0.2)
    assert данни_["status"] == "error" and "квота" in данни_["error"]
    assert auth.ai_render_usage(номер)["used"] == 0
