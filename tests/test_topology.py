"""Затворен план от непълен прочит (core/topology.py).

Случаят от живия сайт: фасадата има стъпало, а Gemini не прочете късото
парче (0,8 м) между двете вертикални стени — контурът остана отворен и
нито една стая не се затвори. Терасата е само с парапет — извън стените."""
from core.geometry import detect_rooms
from core.schema import Project
from core.topology import close_gaps, drop_outside_rooms


def стена(i, a, b, ext=False, t=250):
    return {"id": i, "start": a, "end": b, "thickness_mm": t, "exterior": ext}


def план(walls, rooms):
    return Project.model_validate({"name": "проба", "walls": walls, "rooms": rooms})


def test_стъпало_във_фасадата_се_затваря():
    # горе лявата стена е на x=800, долу — на x=0: стъпалото при y=4000 липсва
    проект = план([стена("TOP", [800, 8000], [8000, 8000], True), стена("R", [8000, 8000], [8000, 0], True),
                   стена("BOT", [8000, 0], [0, 0], True), стена("LB", [0, 0], [0, 4000], True),
                   стена("LT", [800, 4000], [800, 8000], True)],
                  [{"id": "R1", "name": "Дневна", "marker": [4000, 4000]}])
    проект, бележки = close_gaps(проект)
    assert any("LB" in б and "LT" in б for б in бележки)
    стая = detect_rooms(проект)[0]
    assert 55 < стая.area_m2 < 61                                   # 8×8 минус ъгъла 0,8×4 и стените


def test_празнина_по_една_линия_става_проход():
    проект = план([стена("A", [0, 0], [6000, 0], True), стена("B", [6000, 0], [6000, 4000], True),
                   стена("C", [6000, 4000], [0, 4000], True), стена("D", [0, 4000], [0, 0], True),
                   стена("M1", [3000, 0], [3000, 1500]), стена("M2", [3000, 2400], [3000, 4000])],
                  [{"id": "R1", "name": "Кухня", "marker": [1500, 2000]}, {"id": "R2", "name": "Дневна", "marker": [4500, 2000]}])
    проект, бележки = close_gaps(проект)
    проходи = [o for o in проект.openings if o.kind == "passage"]
    assert len(проходи) == 1 and 850 < проходи[0].width_mm < 950    # празнината остава отвор
    assert {s.name for s in detect_rooms(проект)} == {"Кухня", "Дневна"}


def test_стена_до_съседната_и_тераса_извън():
    проект = план([стена("A", [0, 0], [6000, 0], True), стена("B", [6000, 0], [6000, 4000], True),
                   стена("C", [6000, 4000], [0, 4000], True), стена("D", [0, 4000], [0, 0], True),
                   стена("M", [3000, 4000], [3000, 900])],              # свършва на 0,9 м от долната
                  [{"id": "R1", "name": "Спалня", "marker": [1500, 2000]}, {"id": "R2", "name": "Баня", "marker": [4500, 2000]},
                   {"id": "R3", "name": "Тераса", "marker": [-1000, 2000]}])
    проект, бележки = close_gaps(проект)
    assert any("продължена" in б for б in бележки)
    проект, извън = drop_outside_rooms(проект)
    assert [r.name for r in проект.rooms] == ["Спалня", "Баня"] and "Тераса" in извън[0]
    assert len(detect_rooms(проект)) == 2


def test_затворен_план_не_се_пипа():
    проект = план([стена("A", [0, 0], [6000, 0], True), стена("B", [6000, 0], [6000, 4000], True),
                   стена("C", [6000, 4000], [0, 4000], True), стена("D", [0, 4000], [0, 0], True)],
                  [{"id": "R1", "name": "Стая", "marker": [3000, 2000]}])
    assert close_gaps(проект) == (проект, [])


def test_ръчен_чертеж_стените_се_изправят():
    from core.rawplan import RawPlan
    from core.topology import straighten

    px = lambda x, y: {"x": x, "y": y}
    raw = RawPlan.model_validate({"walls": [
        {"id": "H", "start_px": px(100, 100), "end_px": px(500, 118)},        # 2,6° — на ръка
        {"id": "V", "start_px": px(100, 100), "end_px": px(122, 400)},        # 4,2°
        {"id": "D", "start_px": px(100, 100), "end_px": px(300, 300)}]})      # 45° — истински наклон
    изправен, брой = straighten(raw)
    h, v, d = изправен.walls
    assert брой == 2 and h.start_px.y == h.end_px.y == 109 and v.start_px.x == v.end_px.x == 111
    assert (d.start_px.x, d.end_px.y) == (100, 300)
