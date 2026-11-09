"""„Изход“ в демото, отворено от сайта (`/demo/viewer.html?present=1`), връща
в сайта — на страницата, от която е дошъл човекът, иначе на началната. Esc
води в огледа; наново пуснатата оттам презентация излиза пак в огледа."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_изходът_от_демото_връща_в_сайта():
    текст = (ROOT / "viewer" / "viewer.html").read_text(encoding="utf-8")
    assert "let presentFromSite = PARAMS.get('present') === '1' && /^\\/demo\\//.test(location.pathname)" in текст
    assert "window.top === window" in текст[текст.index("let presentFromSite"):текст.index("function leaveToSite")]
    assert "el('pvExit').addEventListener('click', () => (presentFromSite ? leaveToSite() : setPresent(false)));" in текст
    тяло = текст[текст.index("function leaveToSite(){"):текст.index("function setPresent(on){")]
    assert "history.back()" in тяло and "location.assign('/')" in тяло
    # след Esc / „Редактиране“ „Изход“ пак води в огледа
    assert "if(!on && presentFromSite){ presentFromSite = false;" in текст
