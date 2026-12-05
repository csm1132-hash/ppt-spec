"""Vercel Python 함수: POST /api/spec  (본문 = .pptx 바이트) -> {filename, markdown}"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _extract import SpecError  # noqa: E402
from _render import build_markdown  # noqa: E402

MAX_BYTES = 4_500_000  # Vercel 함수 요청 본문 한도(약 4.5MB)


class handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, {"ok": True, "usage": "POST .pptx bytes to /api/spec (header X-Filename: URL-encoded name)"})

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return self._send(400, {"error": "파일이 비어 있습니다."})
        if n > MAX_BYTES:
            return self._send(413, {"error": "파일이 너무 큽니다 (%.1fMB). 4.5MB 이하만 처리할 수 있습니다." % (n / 1e6)})
        name = unquote(self.headers.get("X-Filename") or "양식.pptx")
        name = os.path.basename(name.replace("\\", "/")) or "양식.pptx"
        try:
            md = build_markdown(self.rfile.read(n), name)
        except SpecError as e:
            return self._send(400, {"error": str(e)})
        except Exception as e:  # 깨진/특이한 파일
            return self._send(500, {"error": "분석 중 오류: %s: %s" % (type(e).__name__, e)})
        self._send(200, {"filename": os.path.splitext(name)[0] + "_명세서.md", "markdown": md})
