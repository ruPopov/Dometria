"""Тестове за калибрирането на мащаба."""

import math

import pytest

from core.calibrate import Calibration, Measurement, calibrate, calibrate_from_area

TRUE_SCALE = 12.5  # mm на пиксел — истината, която алгоритъмът трябва да намери


def horizontal(x_from: float, x_to: float, y: float = 100.0, scale: float = TRUE_SCALE,
               error: float = 0.0, label: str = "") -> Measurement:
    """Хоризонтален размер с по желание внесена относителна грешка."""
    stated = (x_to - x_from) * scale * (1 + error)
    return Measurement(start_px=(x_from, y), end_px=(x_to, y), stated_mm=stated, label=label)


def test_идеални_размери_дават_точния_мащаб():
    m = [horizontal(0, 400), horizontal(0, 160), horizontal(50, 330)]
    result = calibrate(m)
    assert result.mm_per_px == pytest.approx(TRUE_SCALE, rel=1e-9)
    assert result.rms_error_pct == pytest.approx(0.0, abs=1e-9)
    assert not result.rejected


def test_сгрешен_надпис_се_изхвърля():
    """Един размер, прочетен като 5300 вместо 3500 — типична грешка при OCR."""
    good = [horizontal(0, 400), horizontal(0, 280), horizontal(0, 160)]
    bad = Measurement(start_px=(0, 200), end_px=(280, 200), stated_mm=5300, label="грешен")
    result = calibrate([*good, bad])

    assert bad in result.rejected
    assert len(result.used) == 3
    assert result.mm_per_px == pytest.approx(TRUE_SCALE, rel=1e-9)


def test_дългите_размери_тежат_повече():
    """Къс размер с 10 % грешка не бива да измества мащаба с 10 %."""
    long_ok = horizontal(0, 600)
    short_off = horizontal(0, 40, error=0.10)
    result = calibrate([long_ok, short_off], tolerance=0.20)

    assert len(result.used) == 2, "късият размер е в допустимите граници и трябва да участва"
    # при равно тегло грешката би била ~5 %; при тегло по дължина е под 0.1 %
    assert abs(result.mm_per_px - TRUE_SCALE) / TRUE_SCALE < 0.001


def test_шумът_се_осреднява():
    noise = [0.02, -0.015, 0.01, -0.02, 0.005]
    m = [horizontal(0, 200 + 60 * i, error=e) for i, e in enumerate(noise)]
    result = calibrate(m)
    assert abs(result.mm_per_px - TRUE_SCALE) / TRUE_SCALE < 0.015
    assert 0 < result.rms_error_pct < 3.0


def test_един_размер_минава_без_статистика():
    result = calibrate([horizontal(0, 400)])
    assert result.method == "single"
    assert result.mm_per_px == pytest.approx(TRUE_SCALE)


def test_празен_вход_дава_ясна_грешка():
    with pytest.raises(ValueError, match="нито един използваем размер"):
        calibrate([])


def test_нулева_дължина_в_пиксели_се_пропуска():
    zero = Measurement(start_px=(10, 10), end_px=(10, 10), stated_mm=3000)
    result = calibrate([zero, horizontal(0, 400), horizontal(0, 200)])
    assert zero not in result.used and zero not in result.rejected


def test_мащаб_от_известна_площ():
    # квадрат 400x400 px, за който знаем, че е 25 m²
    result = calibrate_from_area(pixel_area=400 * 400, known_area_m2=25.0)
    assert result.method == "from_area"
    # 25 m² = 25e6 mm²; страната е 5000 mm при 400 px → 12.5 mm/px
    assert result.mm_per_px == pytest.approx(12.5)


def test_преобразуването_обръща_оста_Y():
    calibration = Calibration(mm_per_px=10.0)
    # точка на 20 px надясно и 30 px НАДОЛУ от началото
    assert calibration.to_mm((120.0, 230.0), origin_px=(100.0, 200.0)) == (200.0, -300.0)


def test_максималната_грешка_се_отчита():
    m = [horizontal(0, 400), horizontal(0, 300, error=0.05)]
    result = calibrate(m, tolerance=0.20)
    assert result.max_error_pct > result.rms_error_pct or math.isclose(
        result.max_error_pct, result.rms_error_pct
    )
    assert result.max_error_pct > 1.0
