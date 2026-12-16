import json
from datetime import date

import pytest

from suscine.cinepolis import parse_movies
from suscine.cli import main
from suscine.diff import parse_capture

DAY = date(2026, 12, 16)


@pytest.fixture
def listing():
    return {
        "text": "Example\nEspañol\n00:00\nSubtitulada\n00:00\n19:30",
        "movies": [
            {
                "slug": "example",
                "title": "Example",
                "stamp": "2026-12-16T19:30:00",
                "groups": [
                    {
                        "cinema": "north",
                        "language": "Español",
                        "slots": [{"time": "00:00", "badges": []}],
                    },
                    {
                        "cinema": "north",
                        "language": "Subtitulada",
                        "slots": [
                            {"time": "00:00", "badges": ["4DX", "3D"]},
                            {"time": "19:30", "badges": ["SJ"]},
                        ],
                    },
                ],
            }
        ],
    }


def test_preserves_midnight_duplicates_and_individual_badges(listing):
    (movie,) = parse_movies(listing, "Norte", "north", DAY)
    rows = movie["screenings"]
    assert [(r["local_time"], r["language"], r["format"]) for r in rows] == [
        ("00:00", "Español", None),
        ("00:00", "Subtitulada", "4DX + 3D"),
        ("19:30", "Subtitulada", "SJ"),
    ]
    assert all(r["availability"] is None and r["local_date"] == DAY.isoformat() for r in rows)


@pytest.mark.parametrize(
    "issue", ["day", "cinema", "language", "missing", "time", "duplicate", "empty"]
)
def test_rejects_unverified_listings(listing, issue):
    movie = listing["movies"][0]
    group = movie["groups"][0]
    if issue == "day":
        movie["stamp"] = "2026-12-15T19:30:00"
    elif issue == "cinema":
        group["cinema"] = "north-premium"
    elif issue == "language":
        group["language"] = ""
    elif issue == "missing":
        listing["text"] += "\n22:00"
    elif issue == "time":
        group["slots"][0]["time"] = "24:00"
    elif issue == "duplicate":
        listing["movies"].append(movie)
    else:
        listing["movies"] = []
    with pytest.raises(ValueError):
        parse_movies(listing, "Norte", "north", DAY)


def test_cli_isolated_export_and_failure_preserves_file(listing, monkeypatch, tmp_path):
    def collect(cinema, day):
        assert (cinema, day) == ("Norte", DAY)
        return {"source_kind": "cinepolis", "movies": parse_movies(listing, cinema, "north", day)}

    output = tmp_path / "result.json"
    monkeypatch.setattr("suscine.cinepolis.collect", collect)
    monkeypatch.setattr(
        "sys.argv",
        ["suscine", "cinepolis", "--cinema", "Norte", "--date", DAY.isoformat(), "-o", str(output)],
    )
    assert main() == 0
    original = output.read_text()
    with pytest.raises(ValueError, match="browser export"):
        parse_capture(json.loads(original))
    listing["movies"] = []
    assert main() == 1
    assert output.read_text() == original


def test_default_date_uses_earliest_listing_and_handles_new_year():
    from suscine.cinepolis import first_listed_day

    tabs = ["Jue\n17 Dic", "Mié\n16 Dic", "01 Ene"]
    assert first_listed_day(tabs, date(2026, 12, 15)) == DAY
    assert first_listed_day(tabs, DAY) == DAY
    assert first_listed_day(tabs, date(2026, 12, 31)) == date(2027, 1, 1)
    with pytest.raises(ValueError, match="No recognizable"):
        first_listed_day(["31 Feb", "unknown"], DAY)
