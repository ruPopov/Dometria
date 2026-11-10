"""Базовата линия на 3D огледа: изтегляне, време до показване и до готовност,
draw calls, триъгълници, памет за геометрия и текстури, JS памет и кадри в
секунда по два пътя на камерата (обиколка отвън и поглед в дневната)."""
import json, sys, time
from playwright.sync_api import sync_playwright

U = "http://127.0.0.1:8090"
PROFILE = sys.argv[1] if len(sys.argv) > 1 else "gpu"          # gpu | soft
W, H = (1920, 1080)
ARGS = {"gpu": ["--use-angle=vulkan", "--enable-features=Vulkan", "--ignore-gpu-blocklist"],
        "soft": ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]}[PROFILE]

STATS = r"""
() => {
  const {renderer, scene} = window.dbg;
  const info = renderer.info;
  let triangles = 0, meshes = 0, geomBytes = 0, texBytes = 0;
  const geoms = new Set(), texs = new Set(), mats = new Set();
  scene.traverse(o => {
    if(!o.isMesh || !o.visible) return;
    meshes++;
    const g = o.geometry;
    if(g && !geoms.has(g)){
      geoms.add(g);
      for(const a of Object.values(g.attributes)) geomBytes += a.array.byteLength;
      if(g.index) geomBytes += g.index.array.byteLength;
    }
    const idx = g?.index ? g.index.count : (g?.attributes?.position?.count || 0);
    triangles += idx / 3 * (o.isInstancedMesh ? o.count : 1);
    for(const m of (Array.isArray(o.material) ? o.material : [o.material])){
      if(!m) continue;
      mats.add(m);
      for(const k of ['map','normalMap','roughnessMap','metalnessMap','aoMap','emissiveMap','alphaMap','bumpMap','sheenColorMap','clearcoatNormalMap']){
        const t = m[k];
        if(t && !texs.has(t)){
          texs.add(t);
          const img = t.image;
          const w = img?.width || img?.videoWidth || 0, h = img?.height || img?.videoHeight || 0;
          texBytes += w * h * 4 * (t.generateMipmaps === false ? 1 : 1.333);
        }
      }
    }
  });
  return {calls: info.render.calls, rendered_triangles: info.render.triangles, programs: info.programs?.length,
          gpu_geometries: info.memory.geometries, gpu_textures: info.memory.textures,
          scene_meshes: meshes, scene_triangles: Math.round(triangles), unique_geometries: geoms.size, unique_materials: mats.size,
          geometry_mb: +(geomBytes / 1048576).toFixed(1), texture_mb_est: +(texBytes / 1048576).toFixed(1),
          js_heap_mb: performance.memory ? +(performance.memory.usedJSHeapSize / 1048576).toFixed(1) : null,
          pixel_ratio: renderer.getPixelRatio(), shadow_maps: (() => { let n = 0; scene.traverse(o => { if(o.isLight && o.castShadow) n++; }); return n; })()};
}
"""
FRAMES = r"""
async (seconds) => {
  const {camera, orbit} = window.dbg;
  const target = orbit.target.clone();
  const start = camera.position.clone().sub(target);
  const r = Math.hypot(start.x, start.z), y = start.y, a0 = Math.atan2(start.z, start.x);
  const times = [];
  let last = performance.now();
  const t0 = last;
  await new Promise(done => {
    const step = now => {
      times.push(now - last); last = now;
      const k = (now - t0) / (seconds * 1000);
      const a = a0 + k * Math.PI * 0.9;
      camera.position.set(target.x + Math.cos(a) * r, target.y + y, target.z + Math.sin(a) * r);
      if(k < 1) requestAnimationFrame(step); else done();
    };
    requestAnimationFrame(step);
  });
  const ft = times.slice(5).sort((a, b) => a - b);
  const avg = ft.reduce((s, x) => s + x, 0) / ft.length;
  return {frames: ft.length, fps_avg: +(1000 / avg).toFixed(1), frame_ms_avg: +avg.toFixed(1),
          frame_ms_p95: +ft[Math.floor(ft.length * .95)].toFixed(1), frame_ms_worst: +ft[ft.length - 1].toFixed(1)};
}
"""
def run(path_query, label, b):
    ctx = b.new_context(viewport={"width": W, "height": H}, device_scale_factor=1)
    pg = ctx.new_page()
    cdp = ctx.new_cdp_session(pg)
    cdp.send("Network.enable")
    total = {"bytes": 0, "n": 0, "by": {}}
    def fin(e):
        total["bytes"] += e.get("encodedDataLength", 0); total["n"] += 1
    cdp.on("Network.loadingFinished", fin)
    types = {}
    def resp(e):
        u = e["response"]["url"]; ext = u.split("?")[0].rsplit(".", 1)[-1][:6]
        types[e["requestId"]] = ext
    cdp.on("Network.responseReceived", resp)
    sizes = {}
    def fin2(e):
        ext = types.get(e["requestId"], "?"); sizes[ext] = sizes.get(ext, 0) + e.get("encodedDataLength", 0)
    cdp.on("Network.loadingFinished", fin2)
    t0 = time.time()
    pg.goto(U + "/demo/viewer.html?" + path_query + "&debug=scene", wait_until="commit")
    pg.wait_for_function("window.dbg && window.dbg.renderer && window.dbg.renderer.info.render.frame > 0", timeout=180000, polling=50)
    first_frame = time.time() - t0
    # готов: зареждането скрито и мебели на сцената
    pg.wait_for_function("(() => { const l = document.getElementById('loading'); return l && getComputedStyle(l).display === 'none'; })()", timeout=300000, polling=100)
    interactive = time.time() - t0
    pg.wait_for_timeout(4000)                 # текстурите и сенките да се уталожат
    settled = time.time() - t0
    stats = pg.evaluate(STATS)
    frames = pg.evaluate(FRAMES, 10)
    stats_after = pg.evaluate(STATS)
    out = {"profile": PROFILE, "view": label, "first_frame_s": round(first_frame, 2), "interactive_s": round(interactive, 2),
           "settled_s": round(settled, 2), "download_mb": round(total["bytes"] / 1048576, 2), "requests": total["n"],
           "download_by_type_mb": {k: round(v / 1048576, 2) for k, v in sorted(sizes.items(), key=lambda kv: -kv[1])[:8]},
           **stats, **{"orbit_" + k: v for k, v in frames.items()}, "pixel_ratio_after": stats_after["pixel_ratio"]}
    ctx.close()
    return out

with sync_playwright() as p:
    b = p.chromium.launch(args=ARGS + ["--enable-precise-memory-info"])
    res = []
    for q, label in (("style=modern", "overview-day"), ("style=modern&camera=R2", "living-eye-day"), ("style=modern&time=night", "overview-night")):
        try:
            res.append(run(q, label, b))
        except Exception as e:
            res.append({"profile": PROFILE, "view": label, "error": str(e)[:300]})
        print(json.dumps(res[-1], ensure_ascii=False), flush=True)
    b.close()
json.dump(res, open(f"/tmp/bench_{PROFILE}.json", "w"), ensure_ascii=False, indent=1)
