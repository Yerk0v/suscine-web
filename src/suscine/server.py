"""Serve the local schedule viewer and its read-only SQLite feed."""

import json
import sqlite3
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from suscine.auth import LIFETIME, Auth
from suscine.feed import read_feed

TEMPLATE = Path(__file__).with_name("template.html")


def render_page(payload: str = "null") -> str:
    """Inline local assets for both the server and the offline HTML export."""
    html = TEMPLATE.read_text(encoding="utf-8")
    styles = TEMPLATE.with_name("styles.css").read_text(encoding="utf-8")
    scripts = "\n".join(
        TEMPLATE.with_name(name).read_text(encoding="utf-8") for name in ("posters.js", "viewer.js")
    )
    html = html.replace("/*STYLES*/", styles).replace("/*SCRIPT*/", scripts)
    return html.replace("/*CAPTURES*/", payload)


class ScheduleHandler(BaseHTTPRequestHandler):
    feed_summary: str | None = None

    def __init__(self, *args, database: Path, auth: Auth, exports: list[Path], **kwargs):
        self.auth = auth
        self.exports = exports
        self.database = database
        super().__init__(*args, **kwargs)

    def log_request(self, code="-", size="-") -> None:
        if self.feed_summary:
            outcome = "ok" if code == 200 else "failed"
            self.log_message("schedule_refresh=%s http=%s %s", outcome, code, self.feed_summary)
            self.feed_summary = None
        else:
            super().log_request(code, size)

    def respond(self, status: int, body: str, content_type: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if status == 401:
            self.send_header(
                "WWW-Authenticate",
                'Basic realm="Suscine", charset="UTF-8"' if self.command == "POST" else "Bearer",
            )
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        if urlsplit(self.path).path != "/api/token":
            self.send_error(405)
            return
        token = self.auth.issue(self.headers.get("Authorization", ""))
        if token is None:
            self.respond(401, '{"error":"Invalid credentials"}', "application/json")
            return
        payload = {"access_token": token, "token_type": "Bearer", "expires_in": LIFETIME}
        self.respond(200, json.dumps(payload), "application/json")

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/":
            self.respond(200, render_page(), "text/html")
        elif path == "/api/schedules":
            if not self.auth.accepts(self.headers.get("Authorization", "")):
                self.respond(401, '{"error":"Sign in required"}', "application/json")
                return
            try:
                records = read_feed(self.database, self.exports)
            except (sqlite3.Error, ValueError, OSError) as error:
                self.feed_summary = f"error={type(error).__name__}"
                self.respond(503, '{"error":"Schedule feed unavailable"}', "application/json")
                return
            count = sum(len(record["times"] or []) for record in records)
            latest = max((record["observed_at"] for record in records), default="none")
            self.feed_summary = f"schedules={len(records)} showtimes={count} latest={latest}"
            self.respond(200, json.dumps(records, ensure_ascii=False), "application/json")
        else:
            self.send_error(404)


def local_server(
    database: Path, port: int, password: str, exports: list[Path]
) -> ThreadingHTTPServer:
    handler = partial(ScheduleHandler, database=database, auth=Auth(password), exports=exports)
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def serve(database: Path, port: int, password: str, exports: list[Path]) -> None:
    with local_server(database, port, password, exports) as server:
        print(f"Suscine at http://127.0.0.1:{server.server_port}/ (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
