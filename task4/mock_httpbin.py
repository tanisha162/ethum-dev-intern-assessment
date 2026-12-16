"""Tiny local stand-in for https://httpbin.org/status/200,500,503

httpbin answers a /status/200,500,503 request with ONE of those codes,
picked at random. This does the same, so you can demo retries offline:

    python mock_httpbin.py                      # listens on port 9000
    WEBHOOK_URL=http://127.0.0.1:9000/status/200,500,503 uvicorn app:app
"""

import random
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def _answer(self):
        # Path looks like /status/200,500,503 -> choose one code at random.
        try:
            codes = [int(c) for c in self.path.split("/status/")[1].split(",")]
        except (IndexError, ValueError):
            self.send_response(404)
            self.end_headers()
            return
        code = random.choice(codes)
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)  # read and ignore the body
        self.send_response(code)
        self.end_headers()
        print("mock_httpbin: answered", code, flush=True)

    do_GET = do_POST = _answer

    def log_message(self, *args):  # keep the console quiet
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 9000), Handler).serve_forever()
