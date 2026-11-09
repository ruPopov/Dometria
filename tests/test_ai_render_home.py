"""AI Render на началната (09.11.2026): секцията с истинско сравнение от
примерния апартамент и пътят до самия AI Render — /upload?ai=1 (през входа,
заявката се пази) → последният готов план в 3D → огледът с ?ai=1 отваря AI
Render. Достъпът (Про/Макс, брой за месеца) остава на AI Render."""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def test_секцията_е_на_началната_и_в_менюто():
    текст = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="ai-render"' in текст
    assert текст.index('id="ogled"') < текст.index('id="ai-render"') < текст.index('id="stilove"')
    assert текст.count('href="/#ai-render"') == 2                      # лентата и менюто на телефона
    assert 'class="hp-ai-range"' in текст and "data-ai-plans" in текст


def test_сравнението_е_един_и_същ_кадър():
    for ширина in (960, 1800):
        преди = Image.open(WEB / "assets" / "home" / f"ai-3d-{ширина}.webp")
        след = Image.open(WEB / "assets" / "home" / f"ai-render-{ширина}.webp")
        assert преди.size == след.size == (ширина, ширина * 2 // 3)


def test_плановете_са_от_цените():
    текст = (WEB / "assets" / "home.js").read_text(encoding="utf-8")
    assert "data.plans.filter(p => p.ai_renders > 0)" in текст


def test_пътят_до_ai_render_е_истинският():
    табло = (WEB / "assets" / "upload.js").read_text(encoding="utf-8")
    assert "get('ai') === '1'" in табло
    assert "['add', 'room', 'ai'].forEach" in табло                     # предава се на огледа
    assert "p.stage === 'готово' && p.result" in табло                   # само готов план
    оглед = (ROOT / "viewer" / "viewer.html").read_text(encoding="utf-8")
    assert "const AI_ASKED = PARAMS.get('ai') === '1';" in оглед
    assert "aiPanel.open();" in оглед
    assert "!AI_ASKED && (guideUser" in оглед                            # разходката не застава отгоре
