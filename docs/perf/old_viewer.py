"""Огледът отпреди промените — за сравнение с visual_ab.py и bench.py (U=…8097).
Файловете на огледа са от /tmp/oldviewer, всичко друго (модели, API) — от 8090:

    rm -rf /tmp/oldviewer && mkdir /tmp/oldviewer
    git archive <commit> viewer | tar -x -C /tmp/oldviewer --strip-components=1
    python docs/perf/old_viewer.py &
"""
import http.server, re, mimetypes, urllib.request
from pathlib import Path
OLD = Path("/tmp/oldviewer")
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        p = self.path.split("?")[0]
        if p.startswith("/demo/"):
            rel = re.sub(r"^_v/[0-9a-f]+/", "", p[6:]) or "viewer.html"
            f = OLD / rel
            if f.is_file():
                data = f.read_bytes()
                t = "text/javascript" if f.suffix == ".js" else (mimetypes.guess_type(str(f))[0] or "application/octet-stream")
                self.send_response(200); self.send_header("Content-Type", t)
                self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data); return
        try:
            with urllib.request.urlopen("http://127.0.0.1:8090" + self.path) as r:
                data = r.read(); code = r.status; headers = r.headers
        except urllib.error.HTTPError as e:
            data = e.read(); code = e.code; headers = e.headers
        self.send_response(code)
        for k in ("Content-Type", "Content-Encoding"):
            if headers.get(k): self.send_header(k, headers[k])
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
http.server.ThreadingHTTPServer(("127.0.0.1", 8097), H).serve_forever()
