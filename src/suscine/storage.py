"""Local confirmed schedules and pending showtime events."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path

from suscine.diff import compare_movies, screening_keys

DEFAULT_DB = Path("data/suscine.db")


def save_capture(database: Path, cinema: str, day: date, observed: datetime, movies: dict) -> dict:
    database.parent.mkdir(parents=True, exist_ok=True)
    stamp = observed.astimezone(UTC).isoformat()
    scope = (cinema, day.isoformat())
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
        previous = {}
        current = movies.copy()
        for url, last_seen, payload in stored:
            if url in movies:
                previous[url] = json.loads(payload)
                if stamp <= last_seen:
                    current[url] = {}
        result = compare_movies(cinema, day, observed, previous, current)
        for url in result["baseline"] + result["compared"]:
            movie = current[url]
            payload = {key: movie.get(key) for key in ("title", "status", "screenings")}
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


def read_schedules(database: Path) -> list[dict]:
    """Read the last confirmed result per scope for the local preview."""
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT day, cinema, url, observed, movie FROM schedules ORDER BY day, cinema, url"
        )
        records = []
        for day, cinema, url, observed, payload in rows:
            movie = json.loads(payload)
            keys = screening_keys(movie, cinema, date.fromisoformat(day))
            records.append(
                {
                    "date": day,
                    "observed_at": observed,
                    "cinema": cinema,
                    "url": url,
                    "title": movie.get("title") or url.rsplit("/", 1)[1],
                    "times": sorted(keys) if keys is not None else None,
                }
            )
        return records
