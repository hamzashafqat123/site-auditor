"""Offline demo: serve the bundled fixture site on localhost and audit it.

The fixture site (``demo_site/``) has deliberate problems: a 404 link, a
two-hop redirect chain, a 500, duplicate titles, broken JSON-LD, missing alt
text, a noindex page and a path blocked by robots.txt.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any, ClassVar

DEMO_PORT = 8104

# Dynamic routes that a static folder cannot express.
REDIRECTS = {"/old-page": "/older-page", "/older-page": "/blog/"}
ERRORS = {"/api/contact-form": 500}


class DemoHandler(SimpleHTTPRequestHandler):
    """Static files from ``directory`` plus a few scripted routes."""

    report_html: ClassVar[Path | None] = None

    def _scripted(self) -> bool:
        path = self.path.split("?", 1)[0]
        if path in REDIRECTS:
            self.send_response(301)
            self.send_header("Location", REDIRECTS[path])
            self.send_header("Content-Length", "0")
            self.end_headers()
            return True
        if path in ERRORS:
            self.send_error(ERRORS[path], "Deliberate demo error")
            return True
        if path in {"/report.html", "/__report__"} and self.report_html is not None:
            body = self.report_html.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command == "GET":
                self.wfile.write(body)
            return True
        return False

    def do_GET(self) -> None:
        if not self._scripted():
            super().do_GET()

    def do_HEAD(self) -> None:
        if not self._scripted():
            super().do_HEAD()

    def log_message(self, format: str, *args: Any) -> None:  # keep the console clean
        return


@contextmanager
def serve_directory(
    directory: Path,
    port: int = DEMO_PORT,
    host: str = "127.0.0.1",
    report_html: Path | None = None,
) -> Iterator[str]:
    """Run a threaded HTTP server for ``directory`` in the background."""
    handler_cls = type("BoundDemoHandler", (DemoHandler,), {"report_html": report_html})
    server = ThreadingHTTPServer((host, port), partial(handler_cls, directory=str(directory)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        public = "127.0.0.1" if host in {"", "0.0.0.0"} else host
        yield f"http://{public}:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


@contextmanager
def demo_site_path() -> Iterator[Path]:
    with as_file(files("site_auditor") / "demo_site") as path:
        yield Path(path)
