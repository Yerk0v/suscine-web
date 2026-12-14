"""Serve the local schedule viewer and its read-only SQLite feed."""

import json
import sqlite3
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from suscine.storage import read_schedules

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

    def __init__(self, *args, database: Path, **kwargs):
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
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/":
            self.respond(200, render_page(), "text/html")
        elif path == "/api/schedules":
            try:
                records = read_schedules(self.database)
            except (sqlite3.Error, ValueError, OSError) as error:
                self.feed_summary = f"error={type(error).__name__}"
                self.respond(503, '{"error":"Schedule database unavailable"}', "application/json")
                return
            count = sum(len(record["times"] or []) for record in records)
            latest = max((record["observed_at"] for record in records), default="none")
            self.feed_summary = f"schedules={len(records)} showtimes={count} latest={latest}"
            self.respond(200, json.dumps(records, ensure_ascii=False), "application/json")
        else:
            self.send_error(404)


def local_server(database: Path, port: int) -> ThreadingHTTPServer:
    handler = partial(ScheduleHandler, database=database)
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def serve(database: Path, port: int) -> None:
    with local_server(database, port) as server:
        print(f"Suscine at http://127.0.0.1:{server.server_port}/ (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
