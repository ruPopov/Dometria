"""Профил на процесора: собственото време по функции за N секунди при въртене на камерата."""
import sys, json, collections
from playwright.sync_api import sync_playwright
q = sys.argv[1] if len(sys.argv) > 1 else "style=modern"
with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-angle=vulkan", "--enable-features=Vulkan", "--ignore-gpu-blocklist"])
    c = b.new_context(viewport={"width": 1920, "height": 1080}); pg = c.new_page()
    pg.goto(f"http://127.0.0.1:8090/demo/viewer.html?{q}&debug=scene&perf=1&quality=high", wait_until="commit")
    pg.wait_for_function("(() => { const l = document.getElementById('loading'); return window.dbg && l && getComputedStyle(l).display === 'none'; })()", timeout=300000, polling=200)
    pg.wait_for_timeout(5000)
    pg.evaluate("() => { const q = window.dbg.quality; q.paused = true; q.ratio = 0; q.setRatio(0.5); }")
    # въртене — както потребителят върти отгоре
    pg.evaluate("() => { const o = window.dbg.orbit; o.autoRotate = true; o.autoRotateSpeed = 6; }")
    pg.wait_for_timeout(2000)
    cdp = c.new_cdp_session(pg)
    cdp.send("Profiler.enable"); cdp.send("Profiler.setSamplingInterval", {"interval": 200})
    cdp.send("Profiler.start")
    pg.wait_for_timeout(6000)
    prof = cdp.send("Profiler.stop")["profile"]
    print(pg.locator(".perf-panel").inner_text())
    nodes = {n["id"]: n for n in prof["nodes"]}
    counts = collections.Counter(prof["samples"])
    total = sum(counts.values())
    self_t = collections.Counter()
    for nid, k in counts.items():
        f = nodes[nid]["callFrame"]
        self_t[(f["functionName"] or "(anon)", f["url"].split("/")[-1], f["lineNumber"])] += k
    for (fn, url, line), k in self_t.most_common(30):
        print(f"{100*k/total:5.1f}%  {fn}  {url}:{line}")
    b.close()
