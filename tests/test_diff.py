import json
from pathlib import Path

import pytest

from suscine.cli import main
from suscine.diff import compare

URL = "https://www.cinemark.cl/pelicula/example"


def capture(path: Path, hour: int, *times: str, status="observed", **extra) -> Path:
    rows = [
        {
            "local_time": start,
            "local_date": "2026-12-14",
            "cinema": "Test",
            "timezone": "America/Santiago",
            "language": "Doblada",
            "format": "2D",
        }
        for start in times
    ]
    movie = {"url": URL, "title": "Test", "status": status, "screenings": rows, **extra}
    path.write_text(
        json.dumps(
            {
                "source_kind": "browser",
                "capture_scope": {"cinema": "Test", "date": "2026-12-14"},
                "observed_at": f"2026-12-14T{hour}:00:00Z",
                "movies": [movie],
            }
        )
    )
    return path


def test_cli_baseline_and_added_future_screening(tmp_path, monkeypatch, capsys):
    old = capture(tmp_path / "old", 14, status="no_screenings")
    new = capture(tmp_path / "new", 15, "12:00", "12:01", "12:01")
    monkeypatch.setattr("sys.argv", ["suscine", "diff", str(new)])
    assert main() == 0
    first = json.loads(capsys.readouterr().out)
    assert first["baseline"] == [URL] and first["events"] == []
    monkeypatch.setattr("sys.argv", ["suscine", "diff", str(old), str(new)])
    assert main() == 0
    events = json.loads(capsys.readouterr().out)["events"]
    assert [event["local_time"] for event in events] == ["12:01"]
    assert events == compare(old, new)["events"]
    assert compare(new, new)["events"] == []


@pytest.mark.parametrize(
    "metadata", [{"status": "unknown"}, {"status": "partial"}, {"visible_cards": 3}]
)
def test_incomplete_movie_cannot_generate_events(tmp_path, metadata):
    old = capture(tmp_path / "old", 14, "18:00")
    new = capture(tmp_path / "new", 15, "20:00", **metadata)
    result = compare(old, new)
    assert result["skipped"] == [URL]
    assert result["events"] == []


def test_order_and_compatibility(tmp_path):
    before = capture(tmp_path / "old", 14, "18:00", "19:00")
    after = capture(tmp_path / "new", 15, "19:00", "18:00")
    assert compare(before, after)["events"] == []
    with pytest.raises(ValueError, match="earlier"):
        compare(after, before)
    data = json.loads(after.read_text())
    data["capture_scope"]["cinema"] = "Other"
    after.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="same cinema"):
        compare(before, after)
