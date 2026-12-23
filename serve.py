"""숲속 호수 산책을 로컬에서 연다: python serve.py [포트]"""
import sys
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Handler(SimpleHTTPRequestHandler):
    # Windows 레지스트리에 따라 .js가 text/plain이 되면 모듈이 실행되지 않는다
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript", ".webp": "image/webp"}

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *args):
        pass


port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(Path(__file__).parent / "web")))
print(f"http://localhost:{port}  (끝내려면 Ctrl+C)", flush=True)
if "--no-open" not in sys.argv:
    webbrowser.open(f"http://localhost:{port}")
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
