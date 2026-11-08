"""Визуална проверка: старият оглед (old_viewer.py на 8097) срещу новия в HIGH
и PERFORMANCE, плътност 1. Пише /tmp/vr_<изглед>_{old,high,perf}.png и
сглобка /tmp/vr_<изглед>.jpg; печата средната разлика (0–255) спрямо стария.

    python docs/perf/visual_ab.py R2,R4,R2n      # само тези изгледи
"""
import sys
from playwright.sync_api import sync_playwright
from PIL import Image, ImageChops, ImageStat
VIEWS = [("R1", "camera=R1"), ("R2", "camera=R2"), ("R3", "camera=R3"), ("R4", "camera=R4"), ("R5", "camera=R5"), ("over", ""),
         ("R2n", "camera=R2&time=night"), ("R4n", "camera=R4&time=night"), ("overn", "time=night")]
if len(sys.argv) > 1: VIEWS = [v for v in VIEWS if v[0] in sys.argv[1].split(",")]
READY = "(() => { const l = document.getElementById('loading'); return window.dbg && l && getComputedStyle(l).display === 'none'; })()"
with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-angle=vulkan", "--enable-features=Vulkan", "--ignore-gpu-blocklist"])
    for tag, v in VIEWS:
        for label, url in (("old", f"http://127.0.0.1:8097/demo/viewer.html?style=modern&{v}&debug=scene"),
                           ("high", f"http://127.0.0.1:8090/demo/viewer.html?style=modern&{v}&debug=scene&quality=high"),
                           ("perf", f"http://127.0.0.1:8090/demo/viewer.html?style=modern&{v}&debug=scene&quality=performance")):
            c = b.new_context(viewport={"width": 1600, "height": 900}); pg = c.new_page()
            pg.goto(url, wait_until="commit")
            pg.wait_for_function(READY, timeout=300000, polling=200)
            pg.wait_for_timeout(4000)
            if label == "old":
                pg.evaluate("() => { window.dbg.occlusion.setQuality(0); window.dbg.occlusion.enabled = true; }")
            else:
                pg.evaluate("() => { const q = window.dbg.quality; q.paused = true; q.ratio = 0; q.setRatio(1); }")
            pg.wait_for_timeout(3500)
            pg.screenshot(path=f"/tmp/vr_{tag}_{label}.png", clip={"x": 0, "y": 60, "width": 1010, "height": 760})
            c.close()
        imgs = {k: Image.open(f"/tmp/vr_{tag}_{k}.png").convert("RGB") for k in ("old", "high", "perf")}
        d = {k: round(sum(ImageStat.Stat(ImageChops.difference(imgs["old"], imgs[k])).mean) / 3, 2) for k in ("high", "perf")}
        w, h = imgs["old"].size
        out = Image.new("RGB", (w * 3 // 2, h // 2))
        for i, k in enumerate(("old", "high", "perf")): out.paste(imgs[k].resize((w // 2, h // 2)), (i * w // 2, 0))
        out.save(f"/tmp/vr_{tag}.jpg", quality=86)
        print(tag, "mean |diff| vs old:", d, flush=True)
    b.close()
