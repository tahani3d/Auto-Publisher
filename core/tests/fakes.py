"""Test doubles: a real local HTTP server (for provider wire-format tests), a scripted
provider and a controllable clock."""
import json
import socket
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from autopublisher_core.ai.base import AIProvider, Availability, GenerationOutput


@dataclass
class Req:
    method: str
    path: str
    headers: dict
    body: object


class FakeServer:
    """Serves queued responses per (method, path); the last queued response repeats."""

    def __init__(self):
        self.routes: dict = {}
        self.requests: list[Req] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def _handle(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                owner.requests.append(Req(self.command, self.path,
                                          {k.lower(): v for k, v in self.headers.items()},
                                          json.loads(raw) if raw else None))
                q = owner.routes.get((self.command, self.path.split("?")[0]))
                if not q:
                    status, body = 404, {"error": {"message": "no route"}}
                else:
                    status, body = q.pop(0) if len(q) > 1 else q[0]
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _handle

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def add(self, method, path, status, body):
        self.routes.setdefault((method, path), []).append((status, body))

    def count(self, path):
        return len([r for r in self.requests if r.path.split("?")[0] == path])

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def closed_port_url() -> str:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


class FakeClock:
    def __init__(self, t=1_700_000_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class ScriptedProvider(AIProvider):
    """script items: str (response text) | Exception (raised) | callable(prompt, images)."""

    def __init__(self, name="p", script=None, kind="online", available=True, rpm=None, rpd=None):
        self.name = name
        self.kind = kind
        self.script = list(script or ["{}"])
        self.available = available
        self.rpm_limit = rpm
        self.rpd_limit = rpd
        self.calls = 0
        self.prompts: list[str] = []
        self.last_images: list[bytes] = []

    def is_available(self):
        return Availability(self.available, "" if self.available else "غیرفعال")

    def generate(self, prompt, images, system=None):
        self.calls += 1
        self.prompts.append(prompt)
        self.last_images = images
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        if callable(item):
            item = item(prompt, images)
        return GenerationOutput(item, "m-" + self.name)


def gem_ok(text: str) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}


def caps_json(*items) -> str:
    """items: (text, [hashtags]) tuples -> model JSON output."""
    return json.dumps({"captions": [{"text": t, "hashtags": h} for t, h in items]}, ensure_ascii=False)
