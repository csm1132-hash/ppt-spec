"""로컬 미리보기: python dev.py  ->  http://localhost:3000  (Vercel 없이 public/ + /api/spec 제공)"""
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "api"))
from spec import handler as ApiHandler  # noqa: E402


class Dev(ApiHandler, SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=os.path.join(ROOT, "public"), **k)

    def do_GET(self):
        if self.path.startswith("/api/spec"):
            return ApiHandler.do_GET(self)
        return SimpleHTTPRequestHandler.do_GET(self)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "3000"))
    print("http://localhost:%d" % port)
    ThreadingHTTPServer(("127.0.0.1", port), Dev).serve_forever()
