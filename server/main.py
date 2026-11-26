#!/usr/bin/env python3
"""HTTP entry point for the independent dispatch console."""
import ipaddress
import json
import logging
import mimetypes
import os
import re
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from store import Problem, Store, allow_fields

BASE = Path(__file__).resolve().parents[1]
STATIC = BASE / "public"
DOWNLOADS = {"example.py": BASE / "tools/example.py", "openapi.json": BASE / "tools/openapi.json"}
RUN = re.compile(r"/api/v1/runs/(run_[0-9a-f]{32})(?:/(events|visibility|tickets))?/?$")
LOG = logging.getLogger("dispatch")


def data_dir():
    return os.environ.get("DISPATCH_DATA_DIR", str(Path.home() / ".local/share/agent-dispatch-console"))


def frame_policy(raw_origins):
    allowed = ["'self'"]
    for raw in raw_origins.split(","):
        origin = raw.strip().rstrip("/")
        if not origin:
            continue
        if not re.fullmatch(r"https://(?:[a-zA-Z0-9-]+\.)*[a-zA-Z0-9-]+(?::[0-9]{1,5})?", origin):
            raise ValueError("DISPATCH_FRAME_ORIGINS requires exact HTTPS origins")
        if urlsplit(origin).port == 0:
            raise ValueError("Invalid embed origin port")
        allowed.append(origin)
    return "frame-ancestors " + " ".join(allowed)


def integer(query, name, default, maximum, minimum=0):
    raw = query.get(name, [str(default)])
    if len(raw) != 1 or not re.fullmatch("[0-9]{1,10}", raw[0]):
        raise Problem(422, "Invalid "+name)
    number = int(raw[0])
    if not minimum <= number <= maximum:
        raise Problem(422, "Invalid "+name)
    return number


class Handler(BaseHTTPRequestHandler):
    server_version = "DispatchConsole/1"
    sys_version = ""

    def log_message(self, format, *args):
        # Never log headers, query values, payloads, file names or private run IDs.
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def respond(self, status, content, kind="application/json; charset=utf-8"):
        if not isinstance(content, bytes):
            content = json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", self.server.frame_policy)
        self.send_header("Referrer-Policy", "no-referrer")
        if status == 429:
            self.send_header("Retry-After", "3600")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def object_body(self):
        if self.headers.get_content_type() != "application/json":
            raise Problem(415, "Send application/json")
        lengths = self.headers.get_all("Content-Length") or []
        if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not re.fullmatch("[0-9]{1,8}", lengths[0]):
            raise Problem(400, "Content-Length required")
        length = int(lengths[0])
        if not 1 <= length <= 16384:
            raise Problem(413, "Request body must be at most 16 KiB")
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            # Reject unpaired Unicode surrogates before passing any text to SQLite.
            json.dumps(body, ensure_ascii=False).encode("utf-8")
        except (ValueError, UnicodeError, RecursionError):
            raise Problem(400, "Invalid JSON")
        if not isinstance(body, dict):
            raise Problem(422, "Send a JSON object")
        return body

    def get_token(self):
        header = self.headers.get("Authorization", "")
        if not header:
            return ""
        if not re.fullmatch(r"Bearer [a-zA-Z0-9_-]{16,160}", header):
            raise Problem(401, "Invalid authorization")
        return header[7:]

    def file_response(self, path):
        if path in ("/downloads/example.py", "/downloads/openapi.json"):
            file = DOWNLOADS[path.split("/")[-1]]
        else:
            raw = unquote(path.strip("/"))
            if any(p.startswith(".") for p in raw.split("/")) or "\\" in raw or "\x00" in raw:
                raise Problem(404, "File unavailable")
            file = (STATIC / (raw or "index.html")).resolve()
            if STATIC not in file.parents:
                raise Problem(404, "File unavailable")
        if not file.is_file():
            raise Problem(404, "File unavailable")
        kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if file.suffix == ".py":
            kind = "text/plain; charset=utf-8"
        self.respond(200, file.read_bytes(), kind)

    def handle_request(self):
        url = urlsplit(self.path)
        path = url.path
        query = parse_qs(url.query)
        method = "GET" if self.command == "HEAD" else self.command
        if not path.startswith("/api/"):
            if method != "GET":
                raise Problem(405, "Unsupported method")
            return self.file_response(path)
        store = self.server.store
        if path == "/api/v1/health" and method == "GET":
            with store.connection() as db:
                db.execute("SELECT 1 FROM projects LIMIT 1").fetchone()
            return self.respond(200, {"status": "ok", "service": "agent-dispatch-console", "apiVersion": "v1"})
        if self.headers.get("Origin") and self.headers["Origin"] not in self.server.origins:
            raise Problem(403, "Origin not allowed")
        token = self.get_token()
        if path == "/api/v1/trials" and method == "POST":
            if not self.headers.get("Origin"):
                raise Problem(403, "A same-origin browser request is required")
            allow_fields(self.object_body(), "")
            source = self.client_address[0]
            if self.server.trust_proxy and ipaddress.ip_address(source).is_loopback:
                try:
                    source = str(ipaddress.ip_address(self.headers["X-Real-IP"]))
                except (ValueError, TypeError):
                    pass
            return self.respond(201, store.create_project(source=source))
        if path == "/api/v1/runs" and method == "POST":
            return self.respond(201, store.create_run(token, self.object_body()))
        if path in ("/api/v1/public/runs", "/api/v1/runs") and method == "GET":
            offset = integer(query, "offset", 0, 2**31-1)
            limit = integer(query, "limit", 20, 100, 1)
            return self.respond(200, store.list_runs(offset, limit, None if path.endswith("public/runs") else token))
        match = RUN.fullmatch(path)
        if not match:
            raise Problem(404, "Unknown endpoint")
        rid, action = match.groups()
        if not action and method == "GET":
            return self.respond(200, store.snapshot(rid, token, integer(query, "after", 0, 2**31-1)))
        if action == "events" and method == "POST":
            return self.respond(200, store.append(rid, token, self.object_body()))
        if action == "visibility" and method == "PATCH":
            return self.respond(200, store.visibility(rid, token, self.object_body()))
        if action == "tickets" and method == "POST":
            return self.respond(201, store.ticket(rid, token, self.object_body()))
        raise Problem(405, "Unsupported method")

    def dispatch(self):
        try:
            self.handle_request()
        except Problem as err:
            self.respond(err.status, {"error": str(err)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        except sqlite3.OperationalError:
            LOG.exception("Local storage unavailable")
            self.respond(503, {"error": "Storage unavailable"})
        except Exception:
            LOG.exception("Request processing failed")
            self.respond(500, {"error": "Internal service error"})

    do_GET = do_HEAD = do_POST = do_PATCH = dispatch


class Service(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def __init__(self, address, store, origins, trust_proxy=False, frame_origins=""):
        self.frame_policy = frame_policy(frame_origins)
        super().__init__(address, Handler)
        self.store = store
        self.origins = set(origins)
        self.trust_proxy = trust_proxy
        self.next_purge = 0
        self.capacity = threading.BoundedSemaphore(48)

    def process_request(self, request, client_address):
        if not self.capacity.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.capacity.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.capacity.release()

    def service_actions(self):
        if time.monotonic() >= self.next_purge:
            self.next_purge = time.monotonic() + 900
            try:
                self.store.purge()
            except sqlite3.OperationalError:
                LOG.warning("Deferred expired data cleanup")


def main():
    os.umask(0o077)
    host = os.environ.get("DISPATCH_HOST", "127.0.0.1")
    port = int(os.environ.get("DISPATCH_PORT", "18876"))
    origins = os.environ.get("DISPATCH_ORIGINS", "http://127.0.0.1:%s,http://localhost:%s" % (port, port))
    with Service((host, port), Store(data_dir()), [x.strip().rstrip("/") for x in origins.split(",")],
                 os.environ.get("DISPATCH_TRUST_LOOPBACK_PROXY") == "1",
                 os.environ.get("DISPATCH_FRAME_ORIGINS", "")) as service:
        print("Agent Dispatch Console listening on %s:%d" % service.server_address, flush=True)
        try:
            service.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
