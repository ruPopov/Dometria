import json
from playwright.sync_api import sync_playwright
U = "http://127.0.0.1:8090"
DIAG = r"""
async () => {
  const {renderer, scene} = window.dbg;
  const sm = renderer.shadowMap;
  let shadowRenders = 0, renders = 0, cpu = 0;
  const origSM = sm.render.bind(sm);
  sm.render = (lights, sc, cam) => { if(sc === scene && (sm.autoUpdate || sm.needsUpdate) && sm.enabled) shadowRenders++; return origSM(lights, sc, cam); };
  const origR = renderer.render.bind(renderer);
  renderer.render = (s, c) => { const t = performance.now(); origR(s, c); cpu += performance.now() - t; renders++; };
  const lights = []; scene.traverse(o => { if(o.isLight) lights.push({type: o.type, shadow: o.castShadow, size: o.castShadow ? o.shadow.mapSize.x : 0, on: o.visible && o.intensity > 0}); });
  let frames = 0; const t0 = performance.now();
  await new Promise(done => { const step = () => { frames++; if(performance.now() - t0 < 5000) requestAnimationFrame(step); else done(); }; requestAnimationFrame(step); });
  sm.render = origSM; renderer.render = origR;
  const secs = (performance.now() - t0) / 1000;
  let longTasks = null;
  return {fps: +(frames / secs).toFixed(1), shadow_map_updates_per_s: +(shadowRenders / secs).toFixed(1), renders_per_frame: +(renders / frames).toFixed(1),
          cpu_ms_in_render_per_frame: +(cpu / frames).toFixed(1),
          lights: lights.length, shadow_lights: lights.filter(l => l.shadow).map(l => `${l.type}:${l.size}${l.on ? '' : '(off)'}`),
          point_lights_on: lights.filter(l => l.on && l.type === 'PointLight').length, spot_on: lights.filter(l => l.on && l.type === 'SpotLight').length};
}
"""
with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-angle=vulkan", "--enable-features=Vulkan", "--ignore-gpu-blocklist"])
    for q in ("style=modern&camera=R2", "style=modern", "style=modern&camera=R2&time=night"):
        c = b.new_context(viewport={"width": 1920, "height": 1080}); pg = c.new_page()
        pg.goto(U + f"/demo/viewer.html?{q}&debug=scene", wait_until="commit")
        pg.wait_for_function("(() => { const l = document.getElementById('loading'); return window.dbg && l && getComputedStyle(l).display === 'none'; })()", timeout=300000, polling=200)
        pg.wait_for_timeout(8000)
        print(q, json.dumps(pg.evaluate(DIAG), ensure_ascii=False), flush=True)
        c.close()
    b.close()
