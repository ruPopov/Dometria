"""Време до готов оглед при 20 и 5 Mbit/s (CDP), без кеш: python docs/perf/slownet.py"""
import sys, time
from playwright.sync_api import sync_playwright
READY = "(() => { const l = document.getElementById('loading'); return window.dbg && l && getComputedStyle(l).display === 'none'; })()"
with sync_playwright() as p:
    b = p.chromium.launch(args=["--use-angle=vulkan", "--enable-features=Vulkan", "--ignore-gpu-blocklist"])
    for mbit in (20, 5):
        c = b.new_context(viewport={"width": 1600, "height": 900}); pg = c.new_page()
        logs = []; pg.on("console", lambda m: logs.append(m.text)); pg.on("pageerror", lambda e: logs.append("ERR " + str(e)))
        cdp = c.new_cdp_session(pg)
        cdp.send("Network.enable"); cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})
        cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 40,
            "downloadThroughput": mbit * 1e6 / 8, "uploadThroughput": 2e6 / 8})
        t0 = time.time()
        pg.goto("http://127.0.0.1:8090/demo/viewer.html?style=modern&debug=scene", wait_until="commit")
        pg.wait_for_function(READY, timeout=300000, polling=100)
        t1 = time.time()
        pg.wait_for_function("(() => window.dbg && window.dbg.scene.getObjectByName('Мебели'))()", timeout=300000, polling=100)
        print(mbit, "Mbit/s ready", round(t1 - t0, 2), "s; furniture", round(time.time() - t0, 2), "s",
              [l for l in logs if "мебели" in l or l.startswith("ERR") or "Не се зареди" in l][:3], flush=True)
        c.close()
    b.close()
