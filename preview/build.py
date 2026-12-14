"""Build one self-contained local prototype from explicit browser exports."""

import argparse
import json
import sqlite3
from pathlib import Path

from suscine.diff import load_capture, screening_keys
from suscine.rendered import poster_url
from suscine.server import render_page
from suscine.storage import read_schedules


def build(paths: list[Path]) -> str:
    latest = {}
    for path in paths:
        cinema, day, observed, movies = load_capture(path)
        for url, movie in movies.items():
            key = (day.isoformat(), cinema, url)
            if key in latest and observed <= latest[key][0]:
                continue
            keys = screening_keys(movie, cinema, day)
            latest[key] = (
                observed,
                {
                    "date": day.isoformat(),
                    "observed_at": observed.isoformat(),
                    "cinema": cinema,
                    "url": url,
                    "poster_url": poster_url(movie.get("poster_url")),
                    "title": movie.get("title") or url.rsplit("/", 1)[1],
                    "times": sorted(keys) if keys is not None else None,
                },
            )
    return render([record for _, record in latest.values()])


def render(records: list[dict]) -> str:
    if not records:
        raise ValueError("No movies available for the preview")
    payload = json.dumps(records, ensure_ascii=False).replace("<", "\\u003c")
    return render_page(payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exports", nargs="*", type=Path)
    parser.add_argument("--db", type=Path, help="Read confirmed schedules from SQLite")
    args = parser.parse_args()
    if bool(args.db) == bool(args.exports):
        parser.error("Provide either --db PATH or browser exports")
    output = Path("data/preview.html")
    try:
        html = render(read_schedules(args.db)) if args.db else build(args.exports)
        output.parent.mkdir(exist_ok=True)
        output.write_text(html, encoding="utf-8")
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.error(str(error))
    print(output.resolve().as_uri())
