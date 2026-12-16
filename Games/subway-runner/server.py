#!/usr/bin/env python3
"""Tiny local server for Subway Runner.

Serves the game and keeps the best score in record.json:

    python3 server.py
    # open http://localhost:8000
"""

import json
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
RECORD = os.path.join(ROOT, "record.json")
PORT = int(os.environ.get("PORT", "8000"))


def read_best():
    try:
        with open(RECORD, "r", encoding="utf-8") as f:
            return max(0, int(json.load(f).get("best", 0)))
    except Exception:
        return 0


def write_best(best):
    best = max(0, int(best))
    with open(RECORD, "w", encoding="utf-8") as f:
        json.dump({"best": best}, f, ensure_ascii=False)
    return best


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def send_json(self, payload, code=200):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/api/record":
            self.send_json({"best": read_best()})
            return
        super().do_GET()

    def do_POST(self):
        if self.path.split("?", 1)[0] == "/api/record":
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b"{}"
                payload = json.loads(body.decode("utf-8") or "{}")
                self.send_json({"best": write_best(payload.get("best", 0))})
            except Exception as exc:  # noqa: BLE001
                self.send_json({"error": str(exc)}, 400)
            return
        self.send_error(404)

    def log_message(self, *args):  # keep the console quiet
        pass


if __name__ == "__main__":
    print("Subway Runner: http://localhost:%d" % PORT)
    print("Record file:", RECORD)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
