"""Minimal JSON-over-HTTP helper (stdlib only). Connection failures become NetworkError."""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass

from .errors import NetworkError


@dataclass
class HttpResponse:
    status: int
    headers: dict
    text: str

    def json(self):
        try:
            return json.loads(self.text)
        except Exception:
            return None


def request_json(method: str, url: str, payload=None, headers=None, timeout: float = 60) -> HttpResponse:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return HttpResponse(r.status, {k.lower(): v for k, v in r.headers.items()},
                                r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace") if e.fp else ""
        return HttpResponse(e.code, {k.lower(): v for k, v in e.headers.items()}, body)
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
        # only the exception class/reason: never echo headers (they carry the API key)
        raise NetworkError(f"{type(e).__name__}: {getattr(e, 'reason', e)}") from None
