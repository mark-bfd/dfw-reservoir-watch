"""Serve the DFW Reservoir Watch page at http://127.0.0.1:7190/ and refresh the data
every 3 hours in the background. Local only (binds 127.0.0.1).

Usage:  python scripts/serve.py
"""
import http.server
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 7190
REFRESH_SECONDS = 3 * 3600
lock = threading.Lock()


def refresh() -> str:
    with lock:
        p = subprocess.run([sys.executable, str(ROOT / "scripts" / "fetch.py")],
                           capture_output=True, text=True, timeout=600)
        return (p.stdout + p.stderr).strip()


def loop():
    while True:
        try:
            print(refresh(), flush=True)
        except Exception as e:
            print(f"refresh failed: {e}", flush=True)
        time.sleep(REFRESH_SECONDS)


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.path = "/web/index.html"
        elif self.path.startswith("/api/refresh"):
            msg = refresh()
            body = json.dumps({"result": msg}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        elif not (self.path.startswith("/web/") or self.path.startswith("/data/snapshot.json")):
            self.send_error(404)
            return
        super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=loop, daemon=True).start()
    print(f"DFW Reservoir Watch on http://127.0.0.1:{PORT}/", flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
