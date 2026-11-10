"""Кое тежи: кадрите в секунда при неподвижна камера в дневната, като се
изключва по едно — SSAO, сенките, половин разделителна способност, декорът,
мебелите, сложните материали."""
import json
from playwright.sync_api import sync_playwright
U = "http://127.0.0.1:8090"
MEASURE = r"""
async (seconds) => {
  const times = []; let last = performance.now(); const t0 = last;
  await new Promise(done => { const step = now => { times.push(now - last); last = now;
    if(now - t0 < seconds * 1000) requestAnimationFrame(step); else done(); }; requestAnimationFrame(step); });
  const ft = times.slice(3).sort((a, b) => a - b); const avg = ft.reduce((s, x) => s + x, 0) / ft.length;
  return {fps: +(1000 / avg).toFixed(1), ms: +avg.toFixed(1), p95: +ft[Math.floor(ft.length * .95)].toFixed(1)};
}
"""
STEPS = [
  ("baseline", "() => {}"),
  ("no SSAO/post", "() => { window.dbg.occlusion.enabled = false; window.dbg.occlusion.quality = 3; }"),
  ("+ no shadows", "() => { const r = window.dbg.renderer; r.shadowMap.enabled = false; window.dbg.scene.traverse(o => { if(o.material){ (Array.isArray(o.material)?o.material:[o.material]).forEach(m => m.needsUpdate = true); } }); }"),
  ("+ half resolution", "() => { const r = window.dbg.renderer; r.setPixelRatio(0.5); dispatchEvent(new Event('resize')); }"),
  ("+ hide decor", "() => { window.dbg.scene.traverse(o => { if(o.name && o.name.startsWith('Декор__')) o.visible = false; }); }"),
  ("+ hide furniture", "() => { window.dbg.scene.traverse(o => { if(o.name && o.name.startsWith('Мебел__')) o.visible = false; }); }"),
]
with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-angle=vulkan", "--enable-features=Vulkan", "--ignore-gpu-blocklist"])
    for view in ("camera=R2", ""):
        c = b.new_context(viewport={"width": 1920, "height": 1080})
        pg = c.new_page()
        pg.goto(U + f"/demo/viewer.html?style=modern&{view}&debug=scene", wait_until="commit")
        pg.wait_for_function("(() => { const l = document.getElementById('loading'); return window.dbg && l && getComputedStyle(l).display === 'none'; })()", timeout=300000, polling=200)
        pg.wait_for_timeout(5000)
        print("==", view or "overview")
        for name, js in STEPS:
            pg.evaluate(js); pg.wait_for_timeout(1500)
            print(f"  {name:20}", json.dumps(pg.evaluate(MEASURE, 4)), flush=True)
        c.close()
    # и по отделно: само SSAO изключено, само сенките, само половин разделителна способност
    print("== поотделно (дневна)")
    for name, js in STEPS[1:4]:
        c = b.new_context(viewport={"width": 1920, "height": 1080}); pg = c.new_page()
        pg.goto(U + "/demo/viewer.html?style=modern&camera=R2&debug=scene", wait_until="commit")
        pg.wait_for_function("(() => { const l = document.getElementById('loading'); return window.dbg && l && getComputedStyle(l).display === 'none'; })()", timeout=300000, polling=200)
        pg.wait_for_timeout(5000)
        base = pg.evaluate(MEASURE, 3)
        pg.evaluate(js); pg.wait_for_timeout(1500)
        print(f"  само {name:18} {base['fps']} → {pg.evaluate(MEASURE, 4)['fps']} fps", flush=True)
        c.close()
    b.close()
