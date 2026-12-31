"""Loopback HTTP receiver for the bundled browser extension.

The browser extension POSTs ``{"url": "https://atcoder.jp/..."}`` to
``http://127.0.0.1:<port>/problem``. The server only binds to loopback and only
accepts AtCoder / Codeforces problem URLs.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PySide6.QtCore import QObject, Signal

from . import APP_NAME, __version__
from .problems import canonical_problem_url

log = logging.getLogger(__name__)

DEFAULT_PORT = 17345
MAX_BODY_BYTES = 4 * 1024 * 1024
MAX_HTML_CHARS = 2 * 1024 * 1024


class ProblemReceiver(QObject):
    """Small HTTP server that emits problem URLs / pages from the extension."""

    problem_received = Signal(str)
    problem_html_received = Signal(str, str)

    def __init__(self, port: int = DEFAULT_PORT, parent=None) -> None:
        super().__init__(parent)
        self.port = int(port)
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self, port: int | None = None) -> bool:
        if self._server is not None:
            return True
        bind_port = self.port if port is None else int(port)
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "KyoproEditorReceiver/1.0"

            def log_message(self, format, *args) -> None:  # noqa: A002
                log.debug("receiver: " + format, *args)

            def _send_json(self, code: int, payload: dict | None = None) -> None:
                body = b"" if code == 204 else json.dumps(payload or {}).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header(
                    "Access-Control-Allow-Headers", "Content-Type, X-Kyopro-Editor"
                )
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_OPTIONS(self) -> None:  # noqa: N802 - HTTP method
                self._send_json(204)

            def do_GET(self) -> None:  # noqa: N802 - HTTP method
                if self.path.split("?", 1)[0].rstrip("/") == "/ping":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "app": APP_NAME,
                            "version": __version__,
                        },
                    )
                else:
                    self._send_json(404, {"error": "not found"})

            def do_POST(self) -> None:  # noqa: N802 - HTTP method
                if self.path.split("?", 1)[0].rstrip("/") not in (
                    "/problem",
                    "/import",
                ):
                    self._send_json(404, {"error": "not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                if length <= 0 or length > MAX_BODY_BYTES:
                    self._send_json(400, {"error": "invalid body size"})
                    return
                try:
                    payload = json.loads(self.rfile.read(length).decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    self._send_json(400, {"error": "invalid JSON"})
                    return
                if not isinstance(payload, dict):
                    self._send_json(400, {"error": "invalid JSON object"})
                    return
                canonical = canonical_problem_url(str(payload.get("url") or ""))
                if canonical is None:
                    self._send_json(422, {"error": "unsupported problem URL"})
                    return
                html_text = payload.get("html")
                if isinstance(html_text, str) and html_text.strip():
                    if len(html_text) > MAX_HTML_CHARS:
                        self._send_json(413, {"error": "problem page too large"})
                        return
                    receiver.problem_html_received.emit(canonical, html_text)
                    self._send_json(
                        200, {"ok": True, "url": canonical, "used_html": True}
                    )
                else:
                    receiver.problem_received.emit(canonical)
                    self._send_json(200, {"ok": True, "url": canonical})

        try:
            server = ThreadingHTTPServer(("127.0.0.1", bind_port), Handler)
        except OSError as exc:
            log.warning("could not start problem receiver on port %s: %s", bind_port, exc)
            return False
        server.daemon_threads = True
        self._server = server
        self.port = server.server_address[1]
        self._thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.2},
            name="kyopro-problem-receiver",
            daemon=True,
        )
        self._thread.start()
        log.info("problem receiver listening on 127.0.0.1:%s", self.port)
        return True

    def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            try:
                server.shutdown()
            except Exception:  # pragma: no cover - defensive
                pass
            try:
                server.server_close()
            except Exception:  # pragma: no cover - defensive
                pass
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)
