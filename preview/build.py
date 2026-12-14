"""Build one self-contained local prototype from explicit browser exports."""

import argparse
import json
from pathlib import Path

from suscine.diff import load_capture, screening_keys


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
                    "cinema": cinema,
                    "url": url,
                    "title": movie.get("title") or url.rsplit("/", 1)[1],
                    "times": sorted(keys) if keys is not None else None,
                },
            )
    if not latest:
        raise ValueError("No movies in the selected exports")
    records = [record for _, record in latest.values()]
    payload = json.dumps(records, ensure_ascii=False).replace("<", "\\u003c")
    return (
        Path(__file__)
        .with_name("template.html")
        .read_text(encoding="utf-8")
        .replace("/*CAPTURES*/", payload)
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exports", nargs="+", type=Path)
    args = parser.parse_args()
    output = Path("data/preview.html")
    try:
        html = build(args.exports)
        output.parent.mkdir(exist_ok=True)
        output.write_text(html, encoding="utf-8")
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(output.resolve().as_uri())
