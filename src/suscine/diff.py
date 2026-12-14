"""Compare local browser captures without contacting Cinemark."""

import hashlib
import json
import re
from datetime import UTC, date, datetime, time
from pathlib import Path

from suscine.browser import SANTIAGO


def load_capture(path: Path) -> tuple[str, date, datetime, dict]:
    return parse_capture(json.loads(path.read_text(encoding="utf-8")), str(path))


def parse_capture(data: dict, path: str = "browser capture") -> tuple[str, date, datetime, dict]:
    if not isinstance(data, dict) or data.get("source_kind") != "browser":
        raise ValueError(f"{path} must be a browser export")
    if (
        data.get("status", "success") != "success"
        or data.get("completeness", "complete") != "complete"
    ):
        raise ValueError(f"Cannot use an incomplete capture from {path}")
    scope = data.get("capture_scope")
    movies = data.get("movies")
    if not isinstance(scope, dict) or not isinstance(movies, list):
        raise ValueError(f"Missing scope or movies in {path}")
    cinema = scope.get("cinema")
    if not isinstance(cinema, str) or not cinema.strip():
        raise ValueError(f"Invalid cinema in {path}")
    day = date.fromisoformat(str(scope.get("date")))
    observed = datetime.fromisoformat(str(data.get("observed_at")))
    if observed.tzinfo is None:
        raise ValueError(f"Expected an observation timestamp with an offset in {path}")
    by_url = {}
    for movie in movies:
        url = movie.get("url") if isinstance(movie, dict) else None
        if (
            not isinstance(url, str)
            or not re.fullmatch(r"https://www\.cinemark\.cl/pelicula/[a-z0-9-]+", url)
            or url in by_url
        ):
            raise ValueError(f"Invalid or duplicate movie URL in {path}")
        by_url[url] = movie
    return cinema, day, observed, by_url


def screening_keys(movie: dict, cinema: str, day: date) -> set[tuple[str, str, str]] | None:
    rows = movie.get("screenings")
    if not isinstance(rows, list):
        return None
    for count in ("visible_cards", "parsed_rows"):
        if count in movie and movie[count] != len(rows):
            return None
    if movie.get("status") == "no_screenings" and rows == []:
        return set()
    if movie.get("status") != "observed" or not rows:
        return None
    keys = set()
    for row in rows:
        if not isinstance(row, dict) or (
            row.get("cinema") != cinema
            or row.get("local_date") != day.isoformat()
            or row.get("timezone") != "America/Santiago"
        ):
            raise ValueError("Screening does not match its capture scope")
        start, fmt, language = row.get("local_time"), row.get("format"), row.get("language")
        if not all(isinstance(field, str) and field.strip() for field in (start, fmt, language)):
            return None
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", start):
            raise ValueError("Expected a local screening time in HH:MM")
        keys.add((start, fmt, language))
    return keys


def compare(before: Path | None, after: Path) -> dict:
    cinema, day, observed, current = load_capture(after)
    previous = {}
    if before:
        old_cinema, old_day, earlier, previous = load_capture(before)
        if (cinema, day) != (old_cinema, old_day):
            raise ValueError("Compare captures for the same cinema and date")
        if earlier > observed or (earlier == observed and previous != current):
            raise ValueError("Supply the earlier capture first, with distinct observation times")

    return compare_movies(cinema, day, observed, previous, current)


def compare_movies(
    cinema: str, day: date, observed: datetime, previous: dict, current: dict
) -> dict:
    result = {
        "cinema": cinema,
        "date": day.isoformat(),
        "baseline": [],
        "compared": [],
        "skipped": [],
        "events": [],
    }
    for url in sorted(previous.keys() | current.keys()):
        new = screening_keys(current.get(url, {}), cinema, day)
        old = screening_keys(previous.get(url, {}), cinema, day)
        if new is None:
            result["skipped"].append(url)
            continue
        if old is None:
            result["baseline"].append(url)
            continue
        result["compared"].append(url)
        for start, fmt, language in sorted(new - old):
            local = datetime.combine(day, time.fromisoformat(start), SANTIAGO)
            if local.astimezone(UTC) <= observed:
                continue
            identity = ["SHOWTIME_ADDED", url, cinema, day.isoformat(), start, fmt, language]
            result["events"].append(
                {
                    "event": "SHOWTIME_ADDED",
                    "event_id": hashlib.sha256(json.dumps(identity).encode()).hexdigest(),
                    "movie": current[url].get("title"),
                    "url": url,
                    "cinema": cinema,
                    "local_date": day.isoformat(),
                    "local_time": start,
                    "timezone": "America/Santiago",
                    "format": fmt,
                    "language": language,
                }
            )
    return result
