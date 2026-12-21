"""Serve the public catalog, protected API and account-free subscriptions."""

import hashlib
import json
import sys
from functools import partial
from http import HTTPStatus
from http.client import HTTPMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import quote, urlsplit

from suscine.auth import LIFETIME, Auth
from suscine.feed import read_feed
from suscine.mail import Mail, public_origin
from suscine.repository import Repository, repository_for
from suscine.runtime import enabled_chains
from suscine.subscriptions import ConfirmationLimit, DuplicateAlert, Subscription

TEMPLATE = Path(__file__).with_name("template.html")


def render_page(payload: str = "null", email: bool = False, cloud: bool = False) -> str:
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
    html = html.replace("/*CLOUD*/false", json.dumps(cloud))
    return html.replace("/*CAPTURES*/", payload)


def storage_ready(store: Repository, exports: list[Path]) -> bool:
    try:
        store.check_ready()
        if exports:
            read_feed(store, exports)
    except (ValueError, OSError):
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

    def __init__(self, database: Path | Repository, exports: list[Path]):
        self.store = repository_for(database)
        self.chains = enabled_chains()
        self.exports = exports if "cinepolis" in self.chains else []
        self.lock = Lock()
        self.revision = None
        self.response = None

    def records(self):
        return [row for row in read_feed(self.store, self.exports) if row["chain"] in self.chains]

    def signature(self):
        revision = self.store.catalog_revision()
        if revision is None:
            return None
        exports = []
        for path in self.exports:
            info = path.stat()
            exports.append(
                (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            )
        return revision, exports

    def get(self) -> tuple[str, str, str]:
        with self.lock:
            before = self.signature()
            if before is not None and before == self.revision and self.response is not None:
                return self.response

            self.revision = self.response = None
            records = []
            if self.store.has_schedules() or self.exports:
                records = self.records()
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


SECURITY_HEADERS = [
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
]


class Routes:
    """Shared viewer routes for the local HTTP handler and Cloud Run WSGI app."""

    cloud = False

    def respond(self, status: int, body: str, content_type: str, etag: str | None = None):
        headers = [("Cache-Control", "no-store")]
        if etag:
            headers.append(("ETag", etag))
            if self.headers.get("If-None-Match") == etag:
                self.write_response(304, headers, b"")
                return
        data = body.encode("utf-8")
        headers.append(("Content-Type", f"{content_type}; charset=utf-8"))
        headers.append(("Content-Length", str(len(data))))
        if status == 429:
            headers.append(("Retry-After", "3600"))
        if status == 401:
            challenge = (
                'Basic realm="Suscine", charset="UTF-8"' if self.command == "POST" else "Bearer"
            )
            headers.append(("WWW-Authenticate", challenge))
        self.write_response(status, headers, data)

    def subscription(self) -> None:
        if (
            self.cloud
            and not self.mail
            and self.command == "POST"
            and self.path == "/subscriptions"
        ):
            self.respond(403, '{"error":"Signups disabled"}', "application/json")
            return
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
                prior = self.store.change_alert("GET", token, None) if method == "PUT" else None
                if watch.chain not in self.catalog.chains or (
                    prior and prior["chain"] not in self.catalog.chains
                ):
                    self.respond(403, '{"error":"Chain paused"}', "application/json")
                    return
                if self.mail and method == "POST":
                    catalog = self.catalog.records()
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
            result = self.store.change_alert(method, token, watch, self.mail, self.port, poster)
        except ConfirmationLimit:
            self.respond(429, '{"error":"Confirmation limit reached"}', "application/json")
        except DuplicateAlert:
            self.respond(409, '{"error":"Duplicate alert"}', "application/json")
        except ValueError:
            self.respond(422, '{"error":"Invalid preferences"}', "application/json")
        except OSError:
            self.respond(503, '{"error":"Storage unavailable"}', "application/json")
        else:
            if method == "GET" and result and result["chain"] not in self.catalog.chains:
                result["paused"] = True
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
            if storage_ready(self.store, self.exports):
                self.respond(200, '{"status":"ready"}', "application/json")
            else:
                self.respond(503, '{"status":"unavailable"}', "application/json")
        elif self.path == "/subscriptions":
            self.subscription()
        elif path == "/cines.json":
            try:
                venues = {
                    chain: names
                    for chain, names in self.store.saved_venues().items()
                    if chain in self.catalog.chains
                }
            except (OSError, ValueError):
                self.respond(503, '{"error":"Venue directory unavailable"}', "application/json")
                return
            self.respond(200, json.dumps(venues), "application/json")
        elif path == "/":
            self.respond(
                200, render_page(email=self.mail is not None, cloud=self.cloud), "text/html"
            )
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
                    body, etag, self.feed_summary = encode_feed(self.catalog.records())
            except (ValueError, OSError) as error:
                self.feed_summary = f"error={type(error.__cause__ or error).__name__}"
                self.respond(503, '{"error":"Schedule feed unavailable"}', "application/json")
                return
            self.respond(200, body, "application/json", etag)
        else:
            self.send_error(404)


class ScheduleHandler(Routes, BaseHTTPRequestHandler):
    timeout = 15
    server_version = "Suscine"
    sys_version = ""

    feed_summary: str | None = None

    def __init__(
        self,
        *args,
        database: Path | Repository,
        auth: Auth | None,
        exports: list[Path],
        mail: Mail | None = None,
        catalog: PublicCatalog | None = None,
        **kwargs,
    ):
        self.catalog = catalog or PublicCatalog(database, exports)
        self.auth = auth
        self.mail = mail
        self.exports = self.catalog.exports
        self.store = repository_for(database)
        super().__init__(*args, **kwargs)

    @property
    def port(self):
        return self.server.server_port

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
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        super().end_headers()

    def write_response(self, status, headers, data):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)


class CloudRequest(Routes):
    cloud = True
    auth = None
    feed_summary = None

    def __init__(self, environ, catalog, mail, start_response):
        self.catalog = catalog
        self.exports = catalog.exports
        self.store = catalog.store
        self.mail = mail
        self.start_response = start_response
        self.port = int(environ["SERVER_PORT"])
        self.command = environ["REQUEST_METHOD"]
        self.path = environ["PATH_INFO"]
        self.rfile = environ["wsgi.input"]
        self.headers = HTTPMessage()
        for name in ("Content-Type", "Content-Length", "If-None-Match", "X-Subscription-Token"):
            key = name.upper().replace("-", "_")
            if not key.startswith("CONTENT_"):
                key = "HTTP_" + key
            if key in environ:
                self.headers[name] = environ[key]

    def run(self):
        methods = {
            "GET": self.do_GET,
            "POST": self.do_POST,
            "PUT": self.do_PUT,
            "DELETE": self.do_DELETE,
        }
        if self.path not in {
            "/",
            "/healthz",
            "/readyz",
            "/cines.json",
            "/cartelera.json",
            "/subscriptions",
            "/subscriptions/confirm",
        }:
            self.send_error(404)
        elif self.command not in methods:
            self.send_error(405)
        else:
            methods[self.command]()
        if self.feed_summary:
            outcome = "ok" if self.status in (200, 304) else "failed"
            print(f"schedule_refresh={outcome} http={self.status} {self.feed_summary}", flush=True)
        return [self.data]

    def send_error(self, status):
        self.respond(status, json.dumps({"error": HTTPStatus(status).phrase}), "application/json")

    def write_response(self, status, headers, data):
        self.data = data
        self.status = status
        self.start_response(f"{status} {HTTPStatus(status).phrase}", [*SECURITY_HEADERS, *headers])


def cloud_app(database, exports, mail=None):
    if mail and not public_origin():
        raise ValueError("Cloud email requires SUSCINE_PUBLIC_URL")
    catalog = PublicCatalog(database, exports)

    def application(environ, start_response):
        return CloudRequest(environ, catalog, mail, start_response).run()

    return application


def local_server(
    database: Path | Repository,
    port: int,
    password: str | None,
    exports: list[Path],
    mail: Mail | None = None,
    *,
    bind: str = "127.0.0.1",
) -> ThreadingHTTPServer:
    store = repository_for(database)
    handler = partial(
        ScheduleHandler,
        database=store,
        auth=Auth(password) if password else None,
        catalog=PublicCatalog(store, exports),
        exports=exports,
        mail=mail,
    )
    return ThreadingHTTPServer((bind, port), handler)


def serve(
    database: Path | Repository,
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
