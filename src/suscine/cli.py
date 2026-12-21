"""Read public Cinemark pages and write the facts found in their HTML."""

import argparse
import json
import os
import re
import sys
from collections.abc import Iterator
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from suscine.browser import SANTIAGO, collect_schedule
from suscine.diff import compare, load_capture, parse_capture
from suscine.mail import Mail
from suscine.rendered import ORIGIN, Picker, rendered_screenings
from suscine.repository import repository_for
from suscine.runtime import open_store, storage_options
from suscine.storage import DEFAULT_DB


class Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.structured: list[object] = []
        self.heading = ""
        self._script: list[str] | None = None
        self._heading_open = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
            self._script = []
        if tag == "h1" and not self.heading:
            self._heading_open = True

    def handle_data(self, data: str) -> None:
        if self._script is not None:
            self._script.append(data)
        if self._heading_open:
            self.heading += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._script is not None:
            try:
                self.structured.append(json.loads("".join(self._script)))
            except (ValueError, RecursionError):
                pass
            self._script = None
        if tag == "h1":
            self._heading_open = False


def records(value: object) -> Iterator[dict]:
    """Follow Schema.org containers for lists and graphs."""
    stack = [value]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(reversed(node))
        elif isinstance(node, dict):
            yield node
            stack.extend(node[key] for key in ("@graph", "itemListElement", "item") if key in node)


def named(node: dict, key: str) -> str:
    value = node.get(key)
    return " ".join(value.split()) if isinstance(value, str) else ""


def has_type(node: dict, name: str) -> bool:
    value = node.get("@type")
    return value == name or (isinstance(value, list) and name in value)


def parse_page(html: str, url: str) -> dict[str, object]:
    page = Page()
    page.feed(html)
    page.close()
    movies = {}
    screenings = []
    for node in records(page.structured):
        title = named(node, "name")
        if has_type(node, "Movie") and title and (link := named(node, "url")):
            try:
                movie_url = urlsplit(urljoin(url, link))
            except ValueError:
                continue
            if movie_url.scheme == "https" and movie_url.netloc == "www.cinemark.cl":
                if re.fullmatch(r"/pelicula/[a-z0-9-]+/?", movie_url.path):
                    source_url = ORIGIN + movie_url.path
                    movies[source_url] = {"title": title, "url": source_url}
        if has_type(node, "ScreeningEvent"):
            try:
                starts = datetime.fromisoformat(named(node, "startDate"))
            except ValueError:
                continue
            location = node.get("location")
            cinema = (
                named(location, "name") if isinstance(location, dict) else named(node, "location")
            )
            if title and cinema and starts.utcoffset() is not None:
                screenings.append(
                    {
                        "title": title,
                        "cinema": cinema,
                        "starts_at": starts.isoformat(),
                        "source_url": url,
                    }
                )
    return {
        "source_url": url,
        "observed_at": datetime.now(UTC).isoformat(),
        "page_title": " ".join(page.heading.split()) or None,
        "movies": list(movies.values()),
        "screenings": screenings or None,
    }


def log_collection(result: dict) -> None:
    movies = result["movies"]
    confirmed = sum(movie["status"] in {"observed", "no_screenings"} for movie in movies)
    count = sum(len(movie["screenings"] or []) for movie in movies)
    outcome = "ok" if confirmed == len(movies) else "partial"
    if not confirmed:
        outcome = "failed"
    summary = f"collection={outcome} confirmed={confirmed}/{len(movies)} showtimes={count}"
    if "changes" in result:
        changes = result["changes"]
        summary += f" skipped={len(changes['skipped'])} events={len(changes['events'])}"
    print(summary, file=sys.stderr)


def main() -> int:
    if sys.argv[1:2] == ["cleanup"]:
        from suscine.maintenance import main as cleanup

        return cleanup(sys.argv[2:])

    if sys.argv[1:2] == ["discover"]:
        from playwright.sync_api import Error

        from suscine.venues import discover

        parser = argparse.ArgumentParser(
            prog="suscine discover", description="Refresh cinema names"
        )
        parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Save beside this database")
        args = parser.parse_args(sys.argv[2:])
        try:
            discover(args.db.parent)
        except (Error, OSError, ValueError) as exc:
            print(f"Cinema discovery failed ({type(exc).__name__})", file=sys.stderr)
            return 1
        return 0

    if sys.argv[1:2] == ["worker"]:
        from suscine.worker import main as worker_main

        return worker_main(sys.argv[2:])

    if sys.argv[1:2] == ["cinepolis"]:
        from suscine.captures import CinepolisCapture
        from suscine.cinepolis import collect

        parser = argparse.ArgumentParser(prog="suscine cinepolis", description="Cinépolis Chile")
        parser.add_argument("--cinema", required=True, help="Exact cinema name, e.g. La Reina")
        parser.add_argument(
            "--date",
            type=date.fromisoformat,
            help="Listed date in YYYY-MM-DD (default: earliest listed day from today)",
        )
        parser.add_argument("-o", "--output", type=Path)
        parser.add_argument("--db", type=Path, help="Save the capture to SQLite")
        args = parser.parse_args(sys.argv[2:])
        if args.db and args.output and args.db.resolve() == args.output.resolve():
            parser.error("--db and --output must use different files")
        try:
            result = collect(args.cinema.strip(), args.date)
            if args.date is None:
                print(f"Selected date: {result['capture_scope']['date']}", file=sys.stderr)
            output = json.dumps(result, ensure_ascii=False, indent=2)
            if args.db:
                capture = CinepolisCapture.model_validate_json(output, strict=True)
                result["changes"] = repository_for(args.db).save_capture(*capture.as_capture())
            if args.output:
                args.output.write_text(output + "\n", encoding="utf-8")
            else:
                print(output)
            log_collection(result)
        except (ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        return 0

    if sys.argv[1:2] == ["notify"]:
        from suscine.notify import notify

        parser = argparse.ArgumentParser(prog="suscine notify")
        storage_options(parser)
        parser.add_argument("--port", type=int, default=8000)
        parser.add_argument("--send", action="store_true", help="Deliver matches via Gmail")
        args = parser.parse_args(sys.argv[2:])
        if not 1 <= args.port <= 65535:
            parser.error("--port must be between 1 and 65535")
        try:
            with open_store(args) as store:
                count = notify(store, args.port, Mail.load() if args.send else None)
        except (OSError, ValueError) as exc:
            print(f"Cannot process alerts ({type(exc).__name__})", file=sys.stderr)
            return 1
        print(f"{'Sent' if args.send else 'Would send'}: {count}")
        return 0

    if sys.argv[1:2] == ["serve"]:
        from suscine.server import serve

        parser = argparse.ArgumentParser(prog="suscine serve", description="Local schedule viewer")
        storage_options(parser)
        parser.add_argument("--port", type=int, default=os.getenv("PORT", "8000"))
        parser.add_argument(
            "--cloud",
            action="store_true",
            help="Serve the Cloud Run viewer with the private API disabled",
        )
        parser.add_argument("--bind", choices=["127.0.0.1", "0.0.0.0"], default="127.0.0.1")
        parser.add_argument("--email", action="store_true", help="Send Gmail confirmations")
        parser.add_argument(
            "--cinepolis",
            type=Path,
            nargs="+",
            default=[],
            metavar="FILE",
            help="Cinépolis JSON exports to include in the schedule feed",
        )
        args = parser.parse_args(sys.argv[2:])
        if not 1 <= args.port <= 65535:
            parser.error("--port must be between 1 and 65535")
        try:
            password = os.environ.get("SUSCINE_PASSWORD")
            with open_store(args) as store:
                mail = Mail.load() if args.email else None
                if args.cloud:
                    import waitress

                    from suscine.server import cloud_app

                    waitress.serve(
                        cloud_app(store, args.cinepolis, mail),
                        host=args.bind,
                        port=args.port,
                        max_request_body_size=32769,
                        max_request_header_size=16384,
                        channel_timeout=30,
                    )
                    return 0
                serve(
                    store,
                    args.port,
                    password,
                    args.cinepolis,
                    mail,
                    bind=args.bind,
                )
        except (ValueError, OSError) as exc:
            print(f"Cannot start local server: {exc}", file=sys.stderr)
            return 1
        return 0

    if sys.argv[1:2] == ["store"]:
        parser = argparse.ArgumentParser(prog="suscine store", description="Save browser captures")
        parser.add_argument("exports", nargs="+", type=Path)
        storage_options(parser)
        args = parser.parse_args(sys.argv[2:])
        try:
            captures = sorted((load_capture(path) for path in args.exports), key=lambda c: c[2])
            with open_store(args) as store:
                for capture in captures:
                    print(json.dumps(store.save_capture(*capture), ensure_ascii=False))
        except (ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        return 0

    if sys.argv[1:2] == ["diff"]:
        parser = argparse.ArgumentParser(prog="suscine diff", description="Compare browser exports")
        parser.add_argument("before", nargs="?", type=Path, help="Earlier export, if available")
        parser.add_argument("after", type=Path, help="Latest export")
        args = parser.parse_args(sys.argv[2:])
        try:
            changes = compare(args.before, args.after)
        except (ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(changes, ensure_ascii=False, indent=2))
        return 0

    parser = argparse.ArgumentParser(
        description="Export Chilean cinema listings as JSON (default: Cinemark)",
        epilog="Commands: cinepolis, discover, serve, worker, notify, diff, store",
    )
    page = parser.add_mutually_exclusive_group()
    parser.add_argument("--movie", help="Movie slug, e.g. hechizo-bienvenidos-a-hexe")
    page.add_argument("--picker", action="store_true", help="Read movie cards with durations")
    parser.add_argument(
        "--rendered-html", type=Path, help="Read a saved single-day schedule fragment"
    )
    page.add_argument(
        "--browser", action="store_true", help="Read a dated cinema schedule in Chrome"
    )
    parser.add_argument(
        "--limit", type=int, help="Check up to N movies, starting with --movie if given"
    )
    parser.add_argument("--db", type=Path, help="Save a browser run to SQLite")
    parser.add_argument("--cinema", help="Cinema to match in the schedule")
    parser.add_argument("--date", type=date.fromisoformat, help="Selected date in YYYY-MM-DD")
    parser.add_argument(
        "-o", "--output", type=Path, help="Write JSON to this file instead of stdout"
    )
    args = parser.parse_args()
    if args.movie and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", args.movie):
        parser.error("--movie expects a movie slug")
    if args.limit is not None and (not args.browser or args.limit < 1):
        parser.error("--limit requires --browser and a positive number")
    if args.picker and args.movie:
        parser.error("--picker cannot be combined with --movie")
    if args.db and not args.browser:
        parser.error("--db requires --browser or the store command")
    if args.db and args.output and args.db.resolve() == args.output.resolve():
        parser.error("--db and --output must use different files")
    if args.browser:
        if not (args.cinema and args.cinema.strip()):
            parser.error("--browser requires --cinema")
        today = datetime.now(SANTIAGO).date()
        if args.date and args.date < today:
            parser.error("--date cannot be in the past for a browser lookup")
    elif args.rendered_html:
        if not (args.movie and args.cinema and args.cinema.strip() and args.date):
            parser.error("--rendered-html requires --movie, --cinema and --date")
    elif args.cinema or args.date:
        parser.error("Use --browser or --rendered-html to select a cinema")
    url = ORIGIN + "/"
    if args.movie:
        url += f"pelicula/{args.movie}"
    elif args.picker:
        url += "which-movie"
    try:
        if args.browser:
            result = collect_schedule(
                args.cinema.strip(), args.limit, args.date or today, args.movie
            )
            if args.db:
                result["changes"] = repository_for(args.db).save_capture(*parse_capture(result))
        else:
            if args.rendered_html:
                html = args.rendered_html.read_text(encoding="utf-8")
            else:
                response = httpx.get(url, timeout=10, follow_redirects=False, trust_env=False)
                response.raise_for_status()
                if (
                    response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                    != "text/html"
                ):
                    raise ValueError("Expected an HTML document")
                html = response.text
            result = parse_page(html, url)
            if args.rendered_html:
                result["screenings"] = rendered_screenings(html, args.cinema.strip(), args.date)
                result["capture_scope"] = {
                    "cinema": args.cinema.strip(),
                    "date": args.date.isoformat(),
                }
                result["source_kind"] = "rendered_html"
            elif args.picker:
                picker = Picker()
                picker.feed(html)
                picker.close()
                result["movies"] = picker.movies
                if not picker.movies:
                    raise ValueError("No titled movie cards found in the picker HTML")
            elif args.movie and not (
                result["page_title"] or result["movies"] or result["screenings"]
            ):
                raise ValueError("No movie data found in the page HTML")
            elif not args.movie and not result["movies"]:
                raise ValueError("No movie catalog found in the homepage HTML")
        output = json.dumps(result, ensure_ascii=False, indent=2)
        if args.output is None:
            print(output)
        else:
            args.output.write_text(output + "\n", encoding="utf-8")
        if args.browser:
            log_collection(result)
    except (httpx.HTTPError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0
