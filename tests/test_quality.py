"""Качеството по устройство (viewer/quality.js): профилът по видеокартата,
плътността на пикселите по истинските кадри и връзката с огледа.

Логиката се проверява в node с изкуствени времена на кадър — без браузър и
без видеокарта; огледът — със статични проверки на изходния текст, както в
test_viewer.py. Кадрите в секунда се мерят отделно (docs/perf/)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.viewer_code import viewer_code

ROOT = Path(__file__).resolve().parent.parent
VIEWER = ROOT / "viewer"
NODE = shutil.which("node")

СИМУЛАЦИЯ = """
import {QualityManager, guessProfile, PROFILES} from '%s';
const desk = {hardwareConcurrency: 8, deviceMemory: 8, maxTouchPoints: 0};
const out = {profiles: Object.fromEntries(Object.entries(PROFILES).map(([k, p]) => [k, p]))};
out.guess = {
  gtx: guessProfile('ANGLE (NVIDIA, NVIDIA GeForce GTX 1660 SUPER Direct3D11 vs_5_0 ps_5_0, D3D11)', desk),
  iris: guessProfile('ANGLE (Intel, Intel(R) Iris(R) Xe Graphics Direct3D11 vs_5_0 ps_5_0, D3D11)', desk),
  adln: guessProfile('ANGLE (Intel, Vulkan 1.3.255 (Intel(R) Graphics (ADL-N) (0x000046D0)), Mesa)', {hardwareConcurrency: 4, maxTouchPoints: 0}),
  uhd: guessProfile('ANGLE (Intel, Intel(R) UHD Graphics 620 Direct3D11 vs_5_0 ps_5_0, D3D11)', desk),
  phone: guessProfile('Mali-G57', {hardwareConcurrency: 8, deviceMemory: 4, maxTouchPoints: 5}),
  swift: guessProfile('ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero)), SwiftShader driver)', desk),
  m1pro: guessProfile('ANGLE (Apple, ANGLE Metal Renderer: Apple M1 Pro, Unspecified Version)', {hardwareConcurrency: 10, maxTouchPoints: 0}),
  unknown: guessProfile('WebKit WebGL', desk),
};
function run(frames, opts = {}){
  let ratio = 0; const ratios = [], events = [];
  const renderer = {setPixelRatio(r){ ratio = r; }, getPixelRatio(){ return ratio; }};
  const q = new QualityManager({renderer, gpu: opts.gpu || 'NVIDIA GeForce RTX 3060', nav: desk,
    devicePixelRatio: opts.dpr || 1, viewport: () => opts.viewport || [1920, 1080], forced: opts.forced,
    onProfile: p => events.push(p.name), onExhausted: () => { events.push('exhausted'); return false; }});
  renderer.setPixelRatio(q.ratio);
  const start = q.ratio;
  const floors = [];
  for(const [count, ms] of frames){
    for(let i = 0; i < count; i++){
      q.sample(ms(q) / 1000);
      if(opts.reset && i === opts.reset){ floors.push(q.floor, q.ratio); q.reset(); }
    }
    ratios.push(q.ratio);
  }
  return {start, ratios, events, key: q.key, detected: q.detected, applied: ratio, floors,
          min: q.minRatio(), max: q.maxRatio()};
}
const pixels = q => 12 + 30 * q.ratio * q.ratio;
// видеокартата не стига дори с най-малко пиксели
const heavy = q => 20 + 70 * q.ratio * q.ratio;
out.slow = run([[900, heavy]]);
// процесорът: времето не зависи от пикселите
out.cpu = run([[600, () => 80]], {reset: 300});
out.settle = run([[400, pixels], [600, pixels]], {gpu: 'Intel(R) Iris(R) Xe Graphics'});
out.recover = run([[60, () => 60], [1400, () => 6]]);
out.forced = run([[900, heavy]], {forced: 'high'});
out.retina = run([[10, () => 5]], {dpr: 2, viewport: [1440, 900]});
out.phone = run([[10, () => 5]], {dpr: 3, viewport: [390, 844], gpu: 'Mali-G57'});
out.hidden = run([[5, () => 400], [300, () => 5]]);
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def симулация(tmp_path_factory):
    if NODE is None:
        pytest.skip("няма node")
    скрипт = tmp_path_factory.mktemp("quality") / "sim.mjs"
    скрипт.write_text(СИМУЛАЦИЯ % (VIEWER / "quality.js").as_uri(), encoding="utf-8")
    резултат = subprocess.run([NODE, str(скрипт)], capture_output=True, text=True, timeout=60)
    assert резултат.returncode == 0, резултат.stderr
    return json.loads(резултат.stdout)


def test_профилът_по_видеокартата(симулация):
    g = симулация["guess"]
    assert g["gtx"] == "high" and g["m1pro"] == "high"
    assert g["iris"] == "balanced"
    # вградените Intel от по-старите поколения, телефоните и софтуерното рисуване
    assert g["adln"] == g["uhd"] == g["phone"] == g["swift"] == "performance"
    assert g["unknown"] in ("balanced", "performance")


def test_профилите_пестят_по_стъпала(симулация):
    p = симулация["profiles"]
    high, mid, low = p["high"], p["balanced"], p["performance"]
    assert high["windows"] >= mid["windows"] >= low["windows"] >= 2
    assert high["sunShadow"] >= mid["sunShadow"] >= low["sunShadow"] >= 2048
    assert high["targetMs"] < mid["targetMs"] < low["targetMs"] <= 34
    assert high["minRatio"] > mid["minRatio"] > low["minRatio"] >= 0.6
    # сянката на небето е мека еднакво навсякъде: радиусът е в пиксели на картата
    for профил in p.values():
        assert профил["windowRadius"] * 2048 / профил["windowShadow"] == pytest.approx(6)
        assert профил["lampShadows"]["spot"] >= 1


def test_бавното_сваля_плътността_после_профила(симулация):
    s = симулация["slow"]
    assert s["start"] == 1 and s["detected"] == "high"
    assert s["events"][:2] == ["BALANCED", "PERFORMANCE"] and "exhausted" in s["events"]
    assert s["key"] == "performance"
    assert s["ratios"][-1] == pytest.approx(s["min"]) and s["applied"] == s["ratios"][-1]


def test_спира_там_където_стига_целта(симулация):
    s = симулация["settle"]
    assert s["detected"] == "balanced"
    # при 0,7 кадърът е ~27 мс — в целта на BALANCED (22 мс +15 %) не влиза, на PERFORMANCE — да
    assert s["ratios"][-1] == s["ratios"][-2], "плътността се люшка"
    assert s["ratios"][-1] >= 0.65


def test_връща_се_бавно_и_не_над_тавана(симулация):
    s = симулация["recover"]
    assert s["ratios"][0] < 1
    assert s["ratios"][1] > s["ratios"][0]
    assert max(s["ratios"]) <= s["max"]


def test_когато_чака_процесора_острота_не_се_губи(симулация):
    # по-малко пиксели не помагат — плътността се връща и профилът остава
    s = симулация["cpu"]
    assert s["events"] == []
    assert s["floors"][0] == 1 and s["floors"][1] == 1
    assert s["ratios"][-1] == 1 and s["key"] == "high"


def test_закованият_профил_не_слиза(симулация):
    s = симулация["forced"]
    assert s["key"] == "high" and s["events"] == []
    assert s["ratios"][-1] == pytest.approx(s["min"])


def test_пикселите_имат_таван(симулация):
    # ретина: до 1,5 както преди; телефон: плътността е по-висока, пикселите — по-малко
    assert симулация["retina"]["start"] == 1.5
    телефон = симулация["phone"]
    assert телефон["detected"] == "performance"
    assert 1 <= телефон["start"] <= 1.5


def test_замръзванията_не_се_броят(симулация):
    # пет кадъра по 0,4 s (зареждане, превеждане) не свалят нищо
    assert симулация["hidden"]["ratios"][0] == 1
    assert симулация["hidden"]["events"] == []


def _огледът():
    return viewer_code()


def test_огледът_ползва_профила():
    текст = _огледът()
    assert "from './quality.js'" in текст
    assert "adaptResolution" not in текст          # старото сваляне само до 1 е заменено
    assert "forced: CAPTURE ? 'high'" in текст      # кадрите за сайта — винаги в най-високия
    assert "key.shadow.mapSize.set(quality.profile.sunShadow" in текст
    assert "light.shadow.mapSize.set(profile.windowShadow" in текст
    assert "mapSize.set(2048, 2048)" not in текст
    # панелът с числата — само при ?perf=1 и не при заснемане
    assert "PARAMS.get('perf') === '1' && !CAPTURE ? new PerfPanel" in текст


def test_наборът_лампи_е_еднакъв_нощем():
    # с по-малко лампи нощем дневната потъмняваше (сравнено на кадър, 08.11.2026)
    текст = _огледът()
    assert "const NIGHT_POOL = {spot: 10, point: 4};" in текст
    assert "Object.assign(POOL_SHADOWS, profile.lampShadows)" in текст
    assert "profile.pool" not in текст


@pytest.mark.skipif(NODE is None, reason="няма node")
@pytest.mark.parametrize("файл", sorted(p.name for p in VIEWER.glob("*.js")))
def test_скриптовете_на_огледа_се_разчитат(файл):
    резултат = subprocess.run([NODE, "--check", str(VIEWER / файл)], capture_output=True, text=True, timeout=60)
    assert резултат.returncode == 0, резултат.stderr


def test_отразената_светлина_е_с_всички_прозорци():
    # пробите се пекат с всички прозорци и лампи — иначе по-пестеливият профил
    # затъмняваше стаите, чиито прозорци не са в набора (сравнено на кадър)
    текст = _огледът()
    assert "allWindows(on);" in текст and "bakingLight = on;" in текст
    assert "mode === 'walk' && !bakingLight ? DAY_WALK : DAY_ALL" in текст
    # новият изглед — нова преценка къде е тясното място
    assert "quality.reset();" in текст
