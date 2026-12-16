import json
from pathlib import Path

import pytest

from suscine.cli import main
from suscine.diff import parse_capture
from suscine.storage import read_schedules, save_capture


def snapshot(hour: int, *times: str, status: str = "observed") -> dict:
    cinema = "Cinemark Test"
    day = "2026-12-14"
    return {
        "source_kind": "browser",
        "capture_scope": {"cinema": cinema, "date": day},
        "observed_at": f"2026-12-13T{hour}:00:00Z",
        "movies": [
            {
                "url": "https://www.cinemark.cl/pelicula/test",
                "title": "Test",
                "status": status,
                "screenings": [
                    {
                        "cinema": cinema,
                        "local_date": day,
                        "timezone": "America/Santiago",
                        "local_time": start,
                        "format": "2D",
                        "language": "Doblada",
                    }
                    for start in times
                ],
            }
        ],
    }


def test_confirmed_state_survives_failures_reordering_and_reappearance(tmp_path: Path):
    database = tmp_path / "test.db"

    def save(data: dict) -> dict:
        return save_capture(database, *parse_capture(data))

    assert save(snapshot(12, status="no_screenings"))["baseline"]
    assert save(snapshot(14, "19:00"))["events"][0]["local_time"] == "19:00"
    assert save(snapshot(13, "20:00"))["skipped"]
    assert save(snapshot(15, status="unknown"))["skipped"]
    assert read_schedules(database)[0]["times"] == [("19:00", "2D", "Doblada")]
    assert save(snapshot(16, status="no_screenings"))["events"] == []
    assert read_schedules(database)[0]["times"] == []
    assert save(snapshot(17, "19:00"))["events"] == []
    assert save(snapshot(17, "19:00"))["skipped"]


def test_failed_write_rolls_back_baseline(tmp_path: Path):
    database = tmp_path / "test.db"
    save_capture(database, *parse_capture(snapshot(12, "12:00")))
    broken = snapshot(13, "12:00", "18:00")
    broken["movies"].append(
        {**broken["movies"][0], "title": object(), "url": "https://www.cinemark.cl/pelicula/zz"}
    )
    with pytest.raises(TypeError):
        save_capture(database, *parse_capture(broken))
    assert read_schedules(database)[0]["times"] == [("12:00", "2D", "Doblada")]


def test_store_and_browser_share_state(tmp_path, monkeypatch, capsys):
    database = tmp_path / "test.db"
    export = tmp_path / "test.json"
    export.write_text(json.dumps(snapshot(12, "16:00")))
    monkeypatch.setattr("sys.argv", ["suscine", "store", str(export), "--db", str(database)])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["baseline"]
    monkeypatch.setattr("suscine.cli.collect_schedule", lambda *_: snapshot(13, "16:00", "18:00"))
    monkeypatch.setattr(
        "sys.argv", ["suscine", "--browser", "--cinema", "Cinemark Test", "--db", str(database)]
    )
    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["changes"]["events"][0]["local_time"] == "18:00"
    assert len(read_schedules(database)[0]["times"]) == 2


def test_poster_metadata_survives_refresh_without_new_events(tmp_path):
    database = tmp_path / "test.db"
    old = snapshot(12, "19:00")
    save_capture(database, *parse_capture(old))
    assert read_schedules(database)[0]["poster_url"] is None
    url = "https://cdn.cinemark.cl/content/posters/HO123.jpg"
    newer = snapshot(13, "19:00")
    newer["movies"][0]["poster_url"] = url
    (tmp_path / "picker.json").write_text(json.dumps(newer))
    assert read_schedules(database)[0]["poster_url"] == url
    assert save_capture(database, *parse_capture(newer))["events"] == []
    (tmp_path / "picker.json").write_text("invalid")
    save_capture(database, *parse_capture(snapshot(14, "19:00")))
    assert read_schedules(database)[0]["poster_url"] == url


def test_cinepolis_storage_diff_and_replay(tmp_path):
    from suscine.diff import compare, load_capture
    from suscine.feed import read_feed

    db = tmp_path / "test.db"
    row = {
        "cinema": "La Reina",
        "local_date": "2026-12-16",
        "local_time": "00:00",
        "timezone": "America/Santiago",
        "language": "Subtitulada",
        "format": None,
        "availability": None,
    }
    movie = {
        "slug": "test",
        "title": "Test",
        "status": "observed",
        "poster_url": "https://pimcore-content.cinepolis.com/assets/Chile/Tickets/Movies/Test/Es/a.jpg",
        "screenings": [row, row],
    }
    capture = {
        "source_kind": "cinepolis",
        "source_url": "https://cinepolis.com/cl?cinema=la-reina",
        "observed_at": "2026-12-14T11:00:00Z",
        "capture_scope": {"cinema": "La Reina", "cinema_id": "la-reina", "date": "2026-12-16"},
        "movies": [movie],
    }
    paths = []
    for hour, added in [(11, []), (12, [{**row, "local_time": "16:30"}, {**row, "format": "3D"}])]:
        path = tmp_path / f"{hour}.json"
        capture["observed_at"] = f"2026-12-14T{hour}:00:00Z"
        movie["screenings"].extend(added)
        path.write_text(json.dumps(capture))
        paths.append(path)
        result = save_capture(db, *load_capture(path))
        assert len(result["events"]) == len(added)
        movie.pop("poster_url", None)
    assert compare(*paths)["events"] == result["events"]
    assert {e["format"] for e in result["events"]} == {None, "3D"}
    assert save_capture(db, *load_capture(paths[0]))["skipped"]
    (record,) = read_feed(db, paths)
    assert record["chain"] == "cinepolis" and record["cinema"] == "La Reina"
    assert record["poster_url"].endswith("a.jpg")
    assert len(record["times"]) == 4 and record["times"][0] == record["times"][1]
    assert not save_capture(db, *load_capture(paths[1]))["events"]


def test_cinepolis_cli_direct_save_and_export(tmp_path, monkeypatch, capsys):
    database = tmp_path / "cine.db"
    export = tmp_path / "movie.json"
    capture = snapshot(12, "15:00")
    capture.update(source_kind="cinepolis", source_url="https://cinepolis.com/cl?cinema=demo")
    capture["capture_scope"]["cinema_id"] = "demo"
    movie = capture["movies"][0]
    del movie["url"]
    movie["slug"] = "demo"
    movie["screenings"][0].update(availability=None, format=None)
    monkeypatch.setattr("suscine.cinepolis.collect", lambda *_: capture)
    monkeypatch.setattr(
        "sys.argv",
        [
            "suscine",
            "cinepolis",
            "--cinema",
            "Cinemark Test",
            "--db",
            str(database),
            "-o",
            str(export),
        ],
    )
    assert main() == 0
    assert "collection=ok" in capsys.readouterr().err
    assert read_schedules(database)[0]["chain"] == "cinepolis"
    monkeypatch.setattr("sys.argv", ["suscine", "store", str(export), "--db", str(database)])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["skipped"] == ["https://cinepolis.com/cl#demo"]


def test_cleanup_preview_and_retention_boundary(tmp_path, monkeypatch, capsys):
    from datetime import UTC, datetime

    from suscine.maintenance import cleanup
    from suscine.storage import monitored_venues

    database = tmp_path / "test.db"
    monkeypatch.setattr("sys.argv", ["suscine", "cleanup", "--db", str(database)])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "preview"
    assert not list(tmp_path.iterdir())
    save_capture(database, *parse_capture(snapshot(12, "13:00")))
    save_capture(database, *parse_capture(snapshot(13, "14:00")))
    now = datetime(2027, 1, 13, 15, tzinfo=UTC)
    assert cleanup(database, now, apply=True)["schedules"] == 0
    with pytest.raises(ValueError):
        cleanup(database, now, keep_days=0, apply=True)
    assert len(read_schedules(database)) == 1
    report = cleanup(database, now, keep_days=29, apply=True)
    assert report["events"] == report["schedules"] == 1
    assert monitored_venues(database)["cinemark"] == {"Cinemark Test"}
    assert cleanup(database, now, keep_days=29, apply=True)["schedules"] == 0
