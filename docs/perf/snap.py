"""Кадри от едни и същи изгледи (HIGH, плътност 1): python docs/perf/snap.py <етикет> [R1,R2,…] → /tmp/cap_<изглед>_<етикет>.png"""
import sys
from playwright.sync_api import sync_playwright
label = sys.argv[1]
VIEWS = [("R1", "camera=R1"), ("R2", "camera=R2"), ("R3", "camera=R3"), ("R4", "camera=R4"), ("over", ""), ("R2n", "camera=R2&time=night")]
if len(sys.argv) > 2: VIEWS = [v for v in VIEWS if v[0] in sys.argv[2].split(",")]
READY = "(() => { const l = document.getElementById('loading'); return window.dbg && l && getComputedStyle(l).display === 'none'; })()"
with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-angle=vulkan", "--enable-features=Vulkan", "--ignore-gpu-blocklist"])
    for tag, v in VIEWS:
        c = b.new_context(viewport={"width": 1600, "height": 900}); pg = c.new_page()
        errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"http://127.0.0.1:8090/demo/viewer.html?style=modern&{v}&debug=scene&quality=high", wait_until="commit")
        pg.wait_for_function(READY, timeout=300000, polling=200)
        pg.wait_for_timeout(4000)
        pg.evaluate("() => { const q = window.dbg.quality; q.paused = true; q.ratio = 0; q.setRatio(1); }")
        pg.wait_for_timeout(3500)
        pg.screenshot(path=f"/tmp/cap_{tag}_{label}.png", clip={"x": 0, "y": 60, "width": 1010, "height": 760})
        print(tag, label, "errors:", errs[:3], flush=True)
        c.close()
    b.close()
