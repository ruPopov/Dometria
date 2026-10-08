"""Стените, проверени по картинката (core/wall_trace.py).

Скицата тук е нарисувана като истинската, с която Gemini се провали:
10 × 8 м, вратите са празнини между парчета стена. Суровият отговор има
същите грешки като истинския — парчетата по една линия са отделни стени,
вратите са в празнините (извън стените), една врата е на грешното място.
Без уточняването дневната, спалнята и антрето се сливаха в едно лице."""
import pytest
from PIL import Image, ImageDraw

from core.geometry import detect_rooms, shared_faces
from core.plan_reader import read_plan
from core.rawplan import RawPlan
from core.wall_trace import trace_walls

T = 6   # дебелина на стените в пиксели


def скица(path):
    img = Image.new("L", (1000, 780), 255)
    d = ImageDraw.Draw(img)
    def стена(x1, y1, x2, y2):
        d.line([(x1, y1), (x2, y2)], fill=0, width=T)
    стена(130, 130, 830, 130); стена(830, 130, 830, 690); стена(130, 130, 130, 690)
    стена(130, 690, 430, 690); стена(541, 690, 830, 690)                       # входът
    стена(585, 130, 585, 445)
    стена(130, 445, 431, 445); стена(500, 445, 611, 445); стена(680, 445, 830, 445)
    стена(375, 445, 375, 556); стена(375, 625, 375, 690)
    стена(690, 445, 690, 511); стена(690, 580, 690, 690)
    d.line([(130, 90), (830, 90)], fill=0, width=1)                            # размерни линии — тънки
    d.line([(90, 130), (90, 690)], fill=0, width=1)
    for x, y, t in [(300, 290, "ДНЕВНА"), (690, 290, "СПАЛНЯ"), (230, 570, "ДЕТСКА"), (510, 570, "АНТРЕ"), (740, 560, "БАНЯ")]:
        d.text((x, y), t, fill=0)
    img.save(path)


def px(x, y):
    return {"x": x, "y": y}


def суров():
    стени = [("W1", 131, 130.7, 830, 130.7, True), ("W2", 830, 130.7, 830, 690, True), ("W3", 131, 690, 830, 690, True),
             ("W4", 131, 130.7, 131, 690, True), ("W5", 586, 130.7, 586, 445.4, False),
             ("W6", 131, 445.4, 376, 445.4, False), ("W7", 500, 445.4, 611, 445.4, False), ("W8", 686, 445.4, 830, 445.4, False),
             ("W9", 376, 445.4, 376, 690, False), ("W10", 686, 445.4, 686, 690, False)]
    отвори = [("D1", "door", "W3", 450, 690, 520, 690), ("P1", "passage", "W6", 376, 445.4, 500, 445.4),
              ("D2", "door", "W7", 611, 445.4, 686, 445.4), ("D3", "door", "W9", 376, 532, 376, 577.6),
              ("D4", "door", "W10", 686, 445.4, 686, 501.6)]                    # D4 — на грешното място
    стаи = [("R1", "Дневна", 350, 288), ("R2", "Спалня", 710, 288), ("R3", "Детска", 250, 570),
            ("R4", "Антре", 530, 570), ("R5", "Баня", 755, 570)]
    return RawPlan.model_validate({
        "measurements": [{"start_px": px(131, 89.7), "end_px": px(830, 89.7), "stated_mm": 10000, "label": "10 м"},
                         {"start_px": px(89, 130.7), "end_px": px(89, 690), "stated_mm": 8000, "label": "8 м"}],
        "walls": [{"id": i, "start_px": px(a, b), "end_px": px(c, d), "exterior": e} for i, a, b, c, d, e in стени],
        "openings": [{"id": i, "kind": k, "wall_id": w, "start_px": px(a, b), "end_px": px(c, d)} for i, k, w, a, b, c, d in отвори],
        "rooms": [{"id": i, "name": n, "marker_px": px(x, y)} for i, n, x, y in стаи],
    })


def test_без_уточняване_стаите_се_сливат():
    проект = read_plan(суров()).project
    assert len(shared_faces(проект)) == 1                     # дневна, спалня и антре — едно лице


def test_стените_по_картинката_затварят_стаите(tmp_path):
    скица(tmp_path / "s.png")
    план, бележки = trace_walls(суров(), tmp_path / "s.png")
    проект = read_plan(план).project
    assert shared_faces(проект) == []
    площи = {g.name: g.area_m2 for g in detect_rooms(проект)}
    # светлата площ: по осите минус стените — малко под размерите от скицата
    очаквани = {"Дневна": 6.5 * 4.5, "Спалня": 3.5 * 4.5, "Детска": 3.5 * 3.5, "Антре": 4.5 * 3.5, "Баня": 2 * 3.5}
    for име, по_оси in очаквани.items():
        assert 0.85 * по_оси < площи[име] <= по_оси, (име, площи[име])
    assert 70 < sum(площи.values()) < 80
    врати = {o.id: o for o in план.openings}
    assert 505 <= врати["D4"].start_px.y <= 515 and 575 <= врати["D4"].end_px.y <= 585   # преместена в празнината
    assert врати["P1"].wall_id == врати["D2"].wall_id == "W6"
    assert any("W6, W7, W8" in б for б in бележки)


def test_бледа_снимка_не_се_пипа(tmp_path):
    Image.new("L", (1000, 780), 200).save(tmp_path / "blank.png")
    план, бележки = trace_walls(суров(), tmp_path / "blank.png")
    assert план == суров() and бележки == []


def test_врата_върху_плътна_стена_се_маха_прозорецът_остава(tmp_path):
    скица(tmp_path / "s.png")
    raw = суров()
    raw.openings.append(raw.openings[0].model_copy(update={"id": "X1", "wall_id": "W1", "start_px": raw.walls[0].start_px.model_copy(update={"x": 300}),
                                                          "end_px": raw.walls[0].start_px.model_copy(update={"x": 360})}))
    raw.openings.append(raw.openings[-1].model_copy(update={"id": "O1", "kind": "window"}))
    raw.openings[-1] = raw.openings[-1].model_copy(update={"wall_id": "W1", "start_px": raw.walls[0].start_px.model_copy(update={"x": 700}),
                                                          "end_px": raw.walls[0].start_px.model_copy(update={"x": 760})})
    план, бележки = trace_walls(raw, tmp_path / "s.png")
    ids = {o.id for o in план.openings}
    assert "X1" not in ids and "O1" in ids


# --- архитектурен чертеж: прозорци, врати с дъга, проход ------------------------
# Апартамент 600 × 400 px (по 10 mm/px → 6 × 4 м), две стаи. Прозорците са
# по общоприетия знак: стената прекъсва и по дължината на отвора минават
# тънки линии (рамка, стъкло); в краищата — къси напречни черти. Вратата е
# празнина с крило и дъга на отваряне; проходът е празнина без нищо.

import math


def чертеж(path, кухи=False, T=12):
    img = Image.new("L", (800, 600), 255)
    d = ImageDraw.Draw(img)
    X0, Y0, X1, Y1, XM = 100, 100, 700, 500, 400          # XM — вътрешната стена

    def стена(x1, y1, x2, y2):
        if not кухи:
            d.line([(x1, y1), (x2, y2)], fill=0, width=T)
            return
        h = T // 2                                          # куха: двете лица
        if y1 == y2:
            d.line([(x1, y1 - h), (x2, y2 - h)], fill=0, width=1); d.line([(x1, y1 + h), (x2, y2 + h)], fill=0, width=1)
        else:
            d.line([(x1 - h, y1), (x2 - h, y2)], fill=0, width=1); d.line([(x1 + h, y1), (x2 + h, y2)], fill=0, width=1)

    def прозорец_хор(xa, xb, y):
        h = T // 2
        for dy in ((-h, 0, h) if кухи else (-h + 2, 0, h - 2)):
            d.line([(xa, y + dy), (xb, y + dy)], fill=0, width=1)
        d.line([(xa, y - h), (xa, y + h)], fill=0, width=1); d.line([(xb, y - h), (xb, y + h)], fill=0, width=1)

    def прозорец_верт(x, ya, yb):
        h = T // 2
        for dx in ((-h, 0, h) if кухи else (-h + 2, 0, h - 2)):
            d.line([(x + dx, ya), (x + dx, yb)], fill=0, width=1)
        d.line([(x - h, ya), (x + h, ya)], fill=0, width=1); d.line([(x - h, yb), (x + h, yb)], fill=0, width=1)

    # горна стена: прозорци 180–300 и 480–620
    стена(X0, Y0, 180, Y0); прозорец_хор(180, 300, Y0); стена(300, Y0, 480, Y0); прозорец_хор(480, 620, Y0); стена(620, Y0, X1, Y0)
    # долна стена: входна врата 520–610 с дъга навън
    стена(X0, Y1, 520, Y1); стена(610, Y1, X1, Y1)
    d.line([(520, Y1), (520, Y1 + 90)], fill=0, width=2)
    d.arc([520 - 90, Y1 - 90, 520 + 90, Y1 + 90], 0, 90, fill=0, width=1)
    # лява стена: прозорец 220–380
    стена(X0, Y0, X0, 220); прозорец_верт(X0, 220, 380); стена(X0, 380, X0, Y1)
    стена(X1, Y0, X1, Y1)
    # вътрешна стена: врата 200–290 с дъга, проход 380–470
    стена(XM, Y0, XM, 200); стена(XM, 290, XM, 380); стена(XM, 470, XM, Y1)
    d.line([(XM, 200), (XM + 90, 200)], fill=0, width=2)
    d.arc([XM - 90, 200 - 90, XM + 90, 200 + 90], 0, 90, fill=0, width=1)
    d.line([(150, 560), (650, 560)], fill=0, width=1)       # размерна линия — тънка, извън плана
    img.save(path)


def суров_чертеж():
    стени = [("W1", 100, 100, 700, 100, True), ("W2", 700, 100, 700, 500, True), ("W3", 100, 500, 700, 500, True),
             ("W4", 100, 100, 100, 500, True), ("W5", 400, 100, 400, 500, False)]
    отвори = [
        ("O1", "window", "W1", 185, 100, 295, 100),     # верен прозорец
        # вторият прозорец на W1 (480–620) — пропуснат от Gemini
        ("D1", "door", "W3", 470, 500, 560, 500),       # входът — малко встрани
        ("D2", "door", "W1", 520, 100, 600, 100),       # „врата“ върху прозореца — грешка на Gemini
        ("O2", "window", "W5", 210, 210, 400, 280),     # всъщност врата с дъга (сбъркан вид)
    ]
    отвори[-1] = ("O2", "window", "W5", 400, 205, 400, 285)
    return RawPlan.model_validate({
        "measurements": [{"start_px": px(100, 560), "end_px": px(700, 560), "stated_mm": 6000, "label": "6000"}],
        "walls": [{"id": i, "start_px": px(a, b), "end_px": px(c, d), "exterior": e} for i, a, b, c, d, e in стени],
        "openings": [{"id": i, "kind": k, "wall_id": w, "start_px": px(a, b), "end_px": px(c, d)} for i, k, w, a, b, c, d in отвори],
        "rooms": [{"id": "R1", "name": "Дневна", "marker_px": px(250, 300)}, {"id": "R2", "name": "Спалня", "marker_px": px(550, 300)}],
    })


@pytest.mark.parametrize("кухи", [False, True], ids=["плътни стени", "кухи стени"])
def test_прозорецът_не_е_дупка(tmp_path, кухи):
    чертеж(tmp_path / "p.png", кухи=кухи)
    план, бележки = trace_walls(суров_чертеж(), tmp_path / "p.png")
    по_стена = lambda w: sorted(((o.start_px.x if w in ("W1", "W3") else o.start_px.y), o.kind, o.id)
                                for o in план.openings if o.wall_id == w)
    w1 = по_стена("W1")
    # и двата прозореца на горната стена са прозорци; „вратата“ D2 не е отишла в прозорец
    assert [k for _, k, _ in w1] == ["window", "window"], w1
    assert all(i != "D2" or k == "window" for _, k, i in w1)
    assert 470 <= w1[1][0] <= 490
    # лявата стена — прозорец, намерен по чертежа
    assert [k for _, k, _ in по_стена("W4")] == ["window"]
    # вътрешната: вратата с дъга е врата (Gemini я сбърка за прозорец), проходът — празнина без дъга
    w5 = по_стена("W5")
    assert [k for _, k, _ in w5] == ["door", "passage"], w5      # чертежът е с дъги — празнина без дъга е проход
    assert w5[0][2] == "O2"
    # входът — врата, преместена в празнината
    w3 = по_стена("W3")
    assert [(k, i) for _, k, i in w3] == [("door", "D1")] and 515 <= w3[0][0] <= 525
    # стаите са затворени, площите — около 3 × 4 м всяка
    площи = {g.name: g.area_m2 for g in detect_rooms(read_plan(план).project)}
    assert all(9.5 < a <= 12 for a in площи.values()), площи



def test_врата_с_праг_е_врата_не_прозорец(tmp_path):
    """Врата, начертана с тънка линия през отвора (прагът) и дъга — врата.
    Без дъгата същите линии са прозорец."""
    img = Image.new("L", (800, 600), 255)
    d = ImageDraw.Draw(img)
    T = 14
    for a, b in [((100, 100), (700, 100)), ((700, 100), (700, 500)), ((100, 500), (300, 500)), ((390, 500), (700, 500)),
                 ((100, 100), (100, 500))]:
        d.line([a, b], fill=0, width=T)
    d.line([(300, 494), (390, 494)], fill=0, width=1)                        # прагът — тънка линия
    d.line([(300, 500), (300, 410)], fill=0, width=2)                        # крилото
    d.arc([300 - 90, 500 - 90, 300 + 90, 500 + 90], 270, 360, fill=0, width=1)   # дъгата
    d.line([(450, 494), (560, 494)], fill=0, width=1)                        # прозорец до нея: линии, без дъга
    d.line([(450, 506), (560, 506)], fill=0, width=1)
    img.save(tmp_path / "p.png")
    d2 = ImageDraw.Draw(img)
    d2.rectangle([450, 494 - 7, 560, 506 + 7], fill=255)
    d2.line([(450, 494), (560, 494)], fill=0, width=1); d2.line([(450, 500), (560, 500)], fill=0, width=1); d2.line([(450, 506), (560, 506)], fill=0, width=1)
    img.save(tmp_path / "p.png")
    raw = RawPlan.model_validate({
        "measurements": [{"start_px": px(100, 560), "end_px": px(700, 560), "stated_mm": 6000, "label": "6000"}],
        "walls": [{"id": "S", "start_px": px(100, 500), "end_px": px(700, 500), "exterior": True},
                  {"id": "N", "start_px": px(100, 100), "end_px": px(700, 100), "exterior": True},
                  {"id": "E", "start_px": px(700, 100), "end_px": px(700, 500), "exterior": True},
                  {"id": "W", "start_px": px(100, 100), "end_px": px(100, 500), "exterior": True}],
        "openings": [{"id": "D", "kind": "door", "wall_id": "S", "start_px": px(300, 500), "end_px": px(390, 500)}],
        "rooms": [{"id": "R", "name": "Стая", "marker_px": px(400, 300)}]})
    план, _ = trace_walls(raw, tmp_path / "p.png")
    видове = sorted((round(o.start_px.x), o.kind) for o in план.openings if o.wall_id == "S")
    assert [k for _, k in видове] == ["door", "window"], видове
