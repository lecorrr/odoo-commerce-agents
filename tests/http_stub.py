"""A real HTTP server that answers what the test tells it to. The adapters talk to it over a socket,
so their real clients, headers and bodies are what is tested.
"""

import json
import threading
from collections import deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit


@dataclass(frozen=True, slots=True)
class Request:
    method: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]  # names in lower case
    body: bytes

    @property
    def json(self) -> Any:
        return json.loads(self.body)


@dataclass(slots=True)
class HttpStub:
    requests: list[Request] = field(default_factory=list)
    # Answers by address, as often as asked, for requests that come in no certain order.
    pages: dict[str, tuple[int, Any]] = field(default_factory=dict)
    _replies: deque[tuple[int, dict[str, str], bytes]] = field(default_factory=deque)
    _server: ThreadingHTTPServer | None = None

    def reply(self, body: Any = None, status: int = 200, **headers: str) -> None:
        """Queue an answer. Headers are written with underscores: retry_after="5"."""
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        names = {name.replace("_", "-"): value for name, value in headers.items()}
        self._replies.append((status, {"content-type": "application/json", **names}, content))

    @property
    def url(self) -> str:
        if self._server is None:
            raise RuntimeError("the stub is not running")
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    @property
    def unused(self) -> int:
        return len(self._replies)

    def start(self) -> None:
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle_any(self) -> None:
                parts = urlsplit(self.path)
                body = self.rfile.read(int(self.headers.get("content-length", 0)))
                headers = {name.lower(): value for name, value in self.headers.items()}
                query = parse_qs(parts.query, keep_blank_values=True)
                stub.requests.append(Request(self.command, parts.path, query, headers, body))
                status, reply_headers, content = stub._answer(parts.path)
                self.send_response(status)
                for name, value in reply_headers.items():
                    self.send_header(name, value)
                self.send_header("content-length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

            def log_message(self, format: str, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, args=(0.02,), daemon=True).start()

    def _answer(self, path: str) -> tuple[int, dict[str, str], bytes]:
        if path in self.pages:
            status, body = self.pages[path]
            return status, {"content-type": "application/json"}, json.dumps(body).encode()
        if self._replies:
            return self._replies.popleft()
        return 500, {}, b'{"error": "the test expected no request here"}'

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
