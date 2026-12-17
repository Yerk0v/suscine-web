"""Serve the public catalog, protected API and account-free subscriptions."""

import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import quote, urlsplit

from suscine.auth import LIFETIME, Auth
from suscine.feed import read_feed
from suscine.mail import Mail
from suscine.subscriptions import ConfirmationLimit, DuplicateAlert, Subscription, change_alert
from suscine.venues import saved_venues

TEMPLATE = Path(__file__).with_name("template.html")


def render_page(payload: str = "null", email: bool = False) -> str:
    """Inline local assets for both the server and the offline HTML export."""
    html = TEMPLATE.read_text(encoding="utf-8")
    logo = TEMPLATE.with_name("logo.svg").read_text(encoding="utf-8").strip()
    html = html.replace("<!--LOGO-->", logo).replace("/*ICON*/", quote(logo))
    styles = TEMPLATE.with_name("styles.css").read_text(encoding="utf-8")
    scripts = "\n".join(
        TEMPLATE.with_name(name).read_text(encoding="utf-8") for name in ("posters.js", "viewer.js")
    )
    html = html.replace("/*STYLES*/", styles).replace("/*SCRIPT*/", scripts)
    html = html.replace("/*EMAIL*/false", json.dumps(email))
    return html.replace("/*CAPTURES*/", payload)


def storage_ready(database: Path, exports: list[Path]) -> bool:
    """Probe existing stores without initializing them or contacting providers."""
    try:
        if exports:
            read_feed(database, exports)
        elif database.exists():
            with closing(
                sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
            ) as db:
                db.execute("SELECT cinema, day, url, observed, movie FROM schedules LIMIT 1")
        elif not database.parent.is_dir():
            return False
        path = database.with_suffix(".subscriptions.db")
        if path.exists():
            with closing(
                sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
            ) as db:
                db.execute("SELECT id, email, preferences FROM subscriptions LIMIT 1")
    except (sqlite3.Error, ValueError, OSError):
        return False
    return True


def encode_feed(records: list[dict]) -> tuple[str, str, str]:
    count = sum(len(record["times"] or []) for record in records)
    latest = max((record["observed_at"] for record in records), default="none")
    summary = f"schedules={len(records)} showtimes={count} latest={latest}"
    body = json.dumps(records, ensure_ascii=False, separators=(",", ":"))
    etag = '"' + hashlib.sha256(body.encode()).hexdigest() + '"'
    return body, etag, summary


class PublicCatalog:
    """Share one rendered public response across viewer requests in this process."""

    def __init__(self, database: Path, exports: list[Path]):
        self.database = database
        self.exports = exports
        self.lock = Lock()
        self.revision = None
        self.response = None

    def signature(self):
        # Bypass caching while SQLite may have changes outside the main file.
        if any(Path(str(self.database) + suffix).exists() for suffix in ("-journal", "-wal")):
            return None
        files = [self.database, self.database.with_name("picker.json"), *self.exports]
        revision = []
        for path in files:
            try:
                info = path.stat()
            except FileNotFoundError:
                revision.append(None)
            else:
                revision.append(
                    (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                )
        return revision

    def get(self) -> tuple[str, str, str]:
        with self.lock:
            before = self.signature()
            if before is not None and before == self.revision and self.response is not None:
                return self.response

            self.revision = self.response = None
            records = []
            if self.database.exists() or self.exports:
                records = read_feed(self.database, self.exports)
            # Keep any future private API fields out of the public response.
            fields = (
                "chain",
                "cinema",
                "date",
                "observed_at",
                "title",
                "url",
                "poster_url",
                "times",
            )
            response = encode_feed([{key: row[key] for key in fields} for row in records])
            if before is not None and before == self.signature():
                self.revision, self.response = before, response
            return response


class ScheduleHandler(BaseHTTPRequestHandler):
    timeout = 15
    server_version = "Suscine"
    sys_version = ""

    feed_summary: str | None = None

    def __init__(
        self,
        *args,
        database: Path,
        auth: Auth | None,
        exports: list[Path],
        mail: Mail | None = None,
        catalog: PublicCatalog | None = None,
        **kwargs,
    ):
        self.catalog = catalog or PublicCatalog(database, exports)
        self.auth = auth
        self.mail = mail
        self.exports = exports
        self.database = database
        super().__init__(*args, **kwargs)

    def log_error(self, format, *args):
        # BaseHTTPRequestHandler includes raw request lines in parsing errors.
        self.log_message("request_error")

    def log_message(self, format, *args):
        print(format % args, file=sys.stderr, flush=True)

    def log_request(self, code="-", size="-") -> None:
        if self.feed_summary:
            outcome = "ok" if code in (200, 304) else "failed"
            self.log_message("schedule_refresh=%s http=%s %s", outcome, code, self.feed_summary)
            self.feed_summary = None
        else:
            method = self.command if self.command in {"GET", "POST", "PUT", "DELETE"} else "other"
            self.log_message("method=%s http=%s", method, code)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def respond(self, status: int, body: str, content_type: str, etag: str | None = None) -> None:
        if etag and self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.end_headers()
            return
        data = body.encode("utf-8")
        self.send_response(status)
        if etag:
            self.send_header("ETag", etag)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if status == 429:
            self.send_header("Retry-After", "3600")
        if status == 401:
            self.send_header(
                "WWW-Authenticate",
                'Basic realm="Suscine", charset="UTF-8"' if self.command == "POST" else "Bearer",
            )
        self.end_headers()
        self.wfile.write(data)

    def subscription(self) -> None:
        token = self.headers.get("X-Subscription-Token", "")
        watch = None
        poster = None
        try:
            method = "CONFIRM" if self.path == "/subscriptions/confirm" else self.command
            if method in {"POST", "PUT"}:
                length = int(self.headers.get("Content-Length", "0"))
                if self.headers.get_content_type() != "application/json" or not 0 < length <= 32768:
                    raise ValueError("Expected JSON")
                watch = Subscription.model_validate_json(self.rfile.read(length))
                if self.mail and method == "POST":
                    catalog = read_feed(self.database, self.exports)
                    movie = next(
                        (
                            row
                            for row in catalog
                            if row["url"] == watch.url and row["title"] == watch.title
                        ),
                        None,
                    )
                    if movie is None:
                        raise ValueError("Unknown movie")
                    poster = movie.get("poster_url")
            path = self.database.with_suffix(".subscriptions.db")
            result = change_alert(
                path, method, token, watch, self.mail, self.server.server_port, poster
            )
        except ConfirmationLimit:
            self.respond(429, '{"error":"Confirmation limit reached"}', "application/json")
        except DuplicateAlert:
            self.respond(409, '{"error":"Duplicate alert"}', "application/json")
        except ValueError:
            self.respond(422, '{"error":"Invalid preferences"}', "application/json")
        except (sqlite3.Error, OSError):
            self.respond(503, '{"error":"Storage unavailable"}', "application/json")
        else:
            if result is None:
                self.respond(404, '{"error":"Unknown alert"}', "application/json")
            else:
                self.respond(
                    201 if method == "POST" else 200, json.dumps(result), "application/json"
                )

    def do_PUT(self) -> None:
        if self.path == "/subscriptions":
            self.subscription()
        else:
            self.send_error(405)

    do_DELETE = do_PUT

    def do_POST(self) -> None:
        if self.path in {"/subscriptions", "/subscriptions/confirm"}:
            self.subscription()
            return
        if urlsplit(self.path).path != "/api/token":
            self.send_error(405)
            return
        if self.auth is None:
            self.respond(403, '{"error":"API access disabled"}', "application/json")
            return
        token = self.auth.issue(self.headers.get("Authorization", ""))
        if token is None:
            self.respond(401, '{"error":"Invalid credentials"}', "application/json")
            return
        payload = {"access_token": token, "token_type": "Bearer", "expires_in": LIFETIME}
        self.respond(200, json.dumps(payload), "application/json")

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/healthz":
            self.respond(200, '{"status":"ok"}', "application/json")
        elif path == "/readyz":
            if storage_ready(self.database, self.exports):
                self.respond(200, '{"status":"ready"}', "application/json")
            else:
                self.respond(503, '{"status":"unavailable"}', "application/json")
        elif self.path == "/subscriptions":
            self.subscription()
        elif path == "/cines.json":
            self.respond(200, json.dumps(saved_venues(self.database.parent)), "application/json")
        elif path == "/":
            self.respond(200, render_page(email=self.mail is not None), "text/html")
        elif path in {"/api/schedules", "/cartelera.json"}:
            if path == "/api/schedules" and (
                self.auth is None or not self.auth.accepts(self.headers.get("Authorization", ""))
            ):
                self.respond(401, '{"error":"Sign in required"}', "application/json")
                return
            try:
                if path == "/cartelera.json":
                    body, etag, self.feed_summary = self.catalog.get()
                else:
                    body, etag, self.feed_summary = encode_feed(
                        read_feed(self.database, self.exports)
                    )
            except (sqlite3.Error, ValueError, OSError) as error:
                self.feed_summary = f"error={type(error).__name__}"
                self.respond(503, '{"error":"Schedule feed unavailable"}', "application/json")
                return
            self.respond(200, body, "application/json", etag)
        else:
            self.send_error(404)


def local_server(
    database: Path,
    port: int,
    password: str | None,
    exports: list[Path],
    mail: Mail | None = None,
    *,
    bind: str = "127.0.0.1",
) -> ThreadingHTTPServer:
    handler = partial(
        ScheduleHandler,
        database=database,
        auth=Auth(password) if password else None,
        catalog=PublicCatalog(database, exports),
        exports=exports,
        mail=mail,
    )
    return ThreadingHTTPServer((bind, port), handler)


def serve(
    database: Path,
    port: int,
    password: str | None,
    exports: list[Path],
    mail: Mail | None = None,
    *,
    bind: str = "127.0.0.1",
) -> None:
    with local_server(database, port, password, exports, mail, bind=bind) as server:
        print(f"Suscine listening on {bind}:{server.server_port} (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
