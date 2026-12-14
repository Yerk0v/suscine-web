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
