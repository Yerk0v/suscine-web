"""Local confirmed schedules and pending showtime events."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path

from suscine.cinepolis import POSTER
from suscine.diff import compare_movies, screening_keys, venue_key
from suscine.rendered import poster_url

DEFAULT_DB = Path("data/suscine.db")


def save_capture(database: Path, cinema: str, day: date, observed: datetime, movies: dict) -> dict:
    database.parent.mkdir(parents=True, exist_ok=True)
    stamp = observed.astimezone(UTC).isoformat()
    scope = (venue_key(cinema, movies), day.isoformat())
    with closing(sqlite3.connect(database)) as db, db:
        # Serialize readers that intend to update the same baseline.
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS schedules (
                cinema TEXT, day TEXT, url TEXT, observed TEXT NOT NULL, movie TEXT NOT NULL,
                PRIMARY KEY (cinema, day, url)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY, payload TEXT NOT NULL, observed TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
            )
        """)
        stored = db.execute(
            "SELECT url, observed, movie FROM schedules WHERE cinema = ? AND day = ?", scope
        )
        stored = {url: (seen, json.loads(data)) for url, seen, data in stored if url in movies}
        result, updates = prepare_capture(cinema, day, observed, movies, stored)
        for url, payload in updates.items():
            db.execute(
                """
                INSERT INTO schedules (cinema, day, url, observed, movie) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (cinema, day, url) DO UPDATE SET
                    observed = excluded.observed, movie = excluded.movie
            """,
                (*scope, url, stamp, json.dumps(payload)),
            )
        added = []
        for event in result["events"]:
            cursor = db.execute(
                """
                INSERT INTO events (event_id, payload, observed) VALUES (?, ?, ?)
                ON CONFLICT (event_id) DO NOTHING
            """,
                (event["event_id"], json.dumps(event), stamp),
            )
            if cursor.rowcount:
                added.append(event)
        result["events"] = added
        return result


def prepare_capture(cinema: str, day: date, observed: datetime, movies: dict, stored: dict):
    """Compare against the requested movies inside the backend's transaction."""
    stamp = observed.astimezone(UTC).isoformat()
    previous = {}
    current = movies.copy()
    for url, (last_seen, payload) in stored.items():
        previous[url] = payload
        if stamp <= last_seen:
            current[url] = {}
    result = compare_movies(cinema, day, observed, previous, current)
    updates = {}
    for url in result["baseline"] + result["compared"]:
        movie = current[url]
        payload = {key: movie.get(key) for key in ("title", "status", "screenings")}
        if movie.get("cinema_id"):
            payload.update(cinema_id=movie["cinema_id"], cinema=cinema)
        payload["poster_url"] = movie_poster(movie) or previous.get(url, {}).get("poster_url")
        updates[url] = payload
    return result, updates


def picker_posters(path: Path) -> dict[str, str]:
    """Optional local picker export for schedules captured before posters were supported."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("movies"), list):
        return {}
    return {
        movie["url"]: image
        for movie in data["movies"]
        if isinstance(movie, dict)
        and isinstance(movie.get("url"), str)
        and (image := poster_url(movie.get("poster_url")))
    }


def movie_poster(movie: dict) -> str | None:
    image = movie.get("poster_url")
    if movie.get("cinema_id"):
        return image if isinstance(image, str) and POSTER.fullmatch(image) else None
    return poster_url(image)


def schedule_record(cinema: str, day: date, observed: str, url: str, movie: dict) -> dict:
    record = {
        "date": day.isoformat(),
        "observed_at": observed,
        "cinema": cinema,
        "url": url,
        "title": movie.get("title") or url.rsplit("/", 1)[1],
        "poster_url": movie_poster(movie),
    }
    if movie.get("cinema_id"):
        # The visible list preserves repeated showtimes and unknown formats.
        times = [(r["local_time"], r["format"], r["language"]) for r in movie["screenings"]]
        return dict(record, chain="cinepolis", cinema_id=movie["cinema_id"], times=times)
    keys = screening_keys(movie, cinema, day)
    return dict(record, chain="cinemark", times=sorted(keys) if keys is not None else None)


def read_schedules(database: Path) -> list[dict]:
    """Read the last confirmed result per scope for the local preview."""
    posters = picker_posters(database.with_name("picker.json"))
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT day, cinema, url, observed, movie FROM schedules ORDER BY day, cinema, url"
        )
        records = []
        for day, cinema, url, observed, payload in rows:
            movie = json.loads(payload)
            record = schedule_record(
                movie.get("cinema", cinema), date.fromisoformat(day), observed, url, movie
            )
            if record["chain"] == "cinemark" and not record["poster_url"]:
                record["poster_url"] = posters.get(url)
            records.append(record)
        return records


def monitored_venues(database: Path) -> dict[str, set[str]]:
    """Keep all-cinema watches working after old showtimes are pruned."""
    venues = {"cinemark": set(), "cinepolis": set()}
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for key, name in db.execute(
            "SELECT DISTINCT cinema, coalesce(json_extract(movie, '$.cinema'), cinema) "
            "FROM schedules"
        ):
            venues["cinepolis" if key.startswith("cinepolis:") else "cinemark"].add(name)
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='past_venues'").fetchone():
            for chain, name in db.execute("SELECT chain, name FROM past_venues"):
                venues[chain].add(name)
    return venues
