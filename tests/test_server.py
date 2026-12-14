import json
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

from suscine.diff import parse_capture
from suscine.server import ScheduleHandler
from suscine.storage import save_capture


def request(database: Path, path: str, method: str = "GET") -> tuple[int, bytes, bytes]:
    """Exercise HTTP parsing and serialization without opening a network port."""
    connection = Mock()
    connection.makefile.return_value = BytesIO(
        f"{method} {path} HTTP/1.0\r\nHost: localhost\r\n\r\n".encode()
    )
    output = BytesIO()
    connection.sendall.side_effect = output.write
    ScheduleHandler(connection, ("127.0.0.1", 1), Mock(), database=database)
    headers, body = output.getvalue().split(b"\r\n\r\n", 1)
    return int(headers.split()[1]), headers, body


def test_routes_do_not_create_or_serve_database(tmp_path: Path):
    database = tmp_path / "private.db"
    status, headers, page = request(database, "/")
    assert status == 200 and b"text/html" in headers
    assert b"let captures = null;" in page and b"/api/schedules" in page
    assert b"function posterArt(" in page and b"function dateWindow(" in page
    assert b"/*STYLES*/" not in page and b"/*SCRIPT*/" not in page
    assert request(database, "/private.db")[0] == 404
    assert request(database, "/api/schedules", "POST")[0] == 501
    assert request(database, "/api/schedules")[0] == 503
    assert not database.exists()


def test_schedule_feed_follows_confirmed_writes(tmp_path: Path):
    database = tmp_path / "test.db"
    scope = {"cinema": "Cinemark Test", "date": "2026-12-14"}
    movie = {
        "url": "https://www.cinemark.cl/pelicula/test",
        "title": "Película",
        "status": "no_screenings",
        "screenings": [],
    }
    capture = {
        "source_kind": "browser",
        "capture_scope": scope,
        "observed_at": "2026-12-13T15:00:00Z",
        "movies": [movie],
    }
    save_capture(database, *parse_capture(capture))
    status, headers, body = request(database, "/api/schedules")
    assert status == 200 and b"application/json" in headers and b"no-store" in headers
    assert json.loads(body)[0]["times"] == []
    capture["observed_at"] = "2026-12-13T16:00:00Z"
    movie.update(
        status="observed",
        screenings=[
            {
                "cinema": scope["cinema"],
                "local_date": scope["date"],
                "timezone": "America/Santiago",
                "local_time": "18:00",
                "format": "2D",
                "language": "Doblada",
            }
        ],
    )
    save_capture(database, *parse_capture(capture))
    record = json.loads(request(database, "/api/schedules")[2])[0]
    assert record["times"] == [["18:00", "2D", "Doblada"]]
    assert record["observed_at"] == "2026-12-13T16:00:00+00:00"
    assert record["title"] == "Película"


def test_refresh_logs_one_line_per_read(tmp_path, capsys):
    database = tmp_path / "test.db"
    request(database, "/api/schedules")
    failure = capsys.readouterr().err.splitlines()
    assert len(failure) == 1
    assert "schedule_refresh=failed http=503 error=OperationalError" in failure[0]
    capture = {
        "source_kind": "browser",
        "capture_scope": {"cinema": "Test", "date": "2026-12-14"},
        "observed_at": "2026-12-14T03:07:44Z",
        "movies": [],
    }
    save_capture(database, *parse_capture(capture))
    request(database, "/api/schedules")
    success = capsys.readouterr().err.splitlines()
    assert len(success) == 1
    assert "schedule_refresh=ok http=200 schedules=0 showtimes=0 latest=none" in success[0]
