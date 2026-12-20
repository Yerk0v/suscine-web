import base64
import json
import time
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import jwt
import pytest

from suscine.auth import Auth
from suscine.diff import parse_capture
from suscine.server import ScheduleHandler
from suscine.storage import save_capture

AUTH = Auth("sí-secret")
BASIC = "Basic " + base64.b64encode("suscine:sí-secret".encode()).decode()


def request(
    database: Path,
    path: str,
    method: str = "GET",
    authorization: str | None = None,
    exports: tuple[Path, ...] = (),
    auth: Auth | None = AUTH,
    headers: str = "",
    payload: bytes = b"",
) -> tuple[int, bytes, bytes]:
    """Exercise HTTP parsing and serialization without opening a network port."""
    if authorization is None:
        authorization = f"Bearer {AUTH.issue(BASIC)}"
    connection = Mock()
    connection.makefile.return_value = BytesIO(
        f"{method} {path} HTTP/1.0\r\nHost: localhost\r\n".encode()
        + f"Authorization: {authorization}\r\n{headers}".encode()
        + f"Content-Length: {len(payload)}\r\n\r\n".encode()
        + payload
    )
    output = BytesIO()
    connection.sendall.side_effect = output.write
    ScheduleHandler(
        connection, ("127.0.0.1", 1), Mock(), database=database, auth=auth, exports=list(exports)
    )
    headers, body = output.getvalue().split(b"\r\n\r\n", 1)
    return int(headers.split()[1]), headers, body


def test_routes_do_not_create_or_serve_database(tmp_path: Path):
    database = tmp_path / "private.db"
    status, headers, page = request(database, "/")
    assert status == 200 and b"text/html" in headers
    assert b"let captures = null;" in page and b"/cartelera.json" in page
    assert b"/api/token" not in page and b"Authorization" not in page
    assert b"<svg" in page and b"/*ICON*/" not in page
    assert b"function posterArt(" in page and b"function dateWindow(" in page
    assert b"/*STYLES*/" not in page and b"/*SCRIPT*/" not in page
    assert request(database, "/private.db")[0] == 404
    assert request(database, "/api/schedules", "POST")[0] == 405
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


def test_token_exchange_and_authorization(tmp_path):
    db = tmp_path / "missing.db"
    for header in ["", "Basic ???", "Basic d3Jvbmc=", "Bearer invalid"]:
        assert request(db, "/api/token", "POST", header)[0] == 401
    status, headers, body = request(db, "/api/token", "POST", BASIC)
    assert status == 200 and b"no-store" in headers
    token = json.loads(body)["access_token"]
    assert request(db, "/api/schedules", authorization=f"Bearer {token}")[0] == 503
    assert not Auth("sí-secret").accepts("Bearer " + token)
    for header in ["", BASIC, "Bearer invalid", "Bearer " + token + "x"]:
        status, headers, _ = request(db, "/api/schedules", authorization=header)
        assert status == 401 and b"WWW-Authenticate: Bearer" in headers
    with pytest.raises(ValueError):
        Auth(" ")


def test_rejects_expired_or_incomplete_tokens():
    now = int(time.time())
    for claims in [
        {"sub": "suscine", "iat": now - 100, "exp": now - 10},
        {"sub": "suscine", "iat": now},
        {"sub": "other", "iat": now, "exp": now + 60},
    ]:
        assert not AUTH.accepts("Bearer " + jwt.encode(claims, AUTH.key, algorithm="HS256"))


def test_cinepolis_feed_preserves_sessions_and_checks_scope(tmp_path, monkeypatch):
    db = tmp_path / "missing.db"
    path = tmp_path / "capture.json"
    row = {
        "cinema": "La Reina",
        "local_date": "2026-12-16",
        "local_time": "00:00",
        "timezone": "America/Santiago",
        "language": "Subtitulada",
        "format": None,
        "availability": None,
    }
    capture = {
        "source_kind": "cinepolis",
        "source_url": "https://cinepolis.com/cl?cinema=la-reina",
        "capture_scope": {"cinema": "La Reina", "cinema_id": "la-reina", "date": "2026-12-16"},
        "observed_at": "2026-12-15T01:40:44Z",
        "movies": [
            {
                "title": "Test",
                "slug": "test",
                "status": "observed",
                "screenings": [row, row, {**row, "format": "4DX + 3D"}],
            }
        ],
    }
    path.write_text(json.dumps(capture))
    older = tmp_path / "old.json"
    capture["observed_at"] = "2026-12-14T23:00:00Z"
    older.write_text(json.dumps(capture))

    def feed():
        return request(db, "/api/schedules", exports=(path, older))

    status, _, body = feed()
    assert status == 200 and not db.exists()
    (record,) = json.loads(body)
    assert record["chain"] == "cinepolis"
    assert record["observed_at"] == "2026-12-15T01:40:44+00:00"
    assert record["times"] == [["00:00", None, "Subtitulada"]] * 2 + [
        ["00:00", "4DX + 3D", "Subtitulada"]
    ]
    cinemark = {
        "source_kind": "browser",
        "capture_scope": {"cinema": "Cinemark Norte", "date": "2026-12-16"},
        "observed_at": "2026-12-15T01:40:44Z",
        "movies": [
            {
                "url": "https://www.cinemark.cl/pelicula/test",
                "title": "Test",
                "status": "no_screenings",
                "screenings": [],
            }
        ],
    }
    save_capture(db, *parse_capture(cinemark))
    first, second = json.loads(feed()[2])
    assert (first["chain"], second["chain"]) == ("cinemark", "cinepolis")
    assert first["url"] != second["url"]
    status, _, public = request(db, "/cartelera.json", authorization="", exports=(path,), auth=None)
    assert status == 200 and len(json.loads(public)) == 2
    with monkeypatch.context() as env:
        env.setenv("SUSCINE_ENABLE_CINEPOLIS", "false")
        assert json.loads(feed()[2]) == [first]
        assert json.loads(request(db, "/cartelera.json", exports=(path,))[2]) == [first]
        (tmp_path / "cinepolis.venues.json").write_text('["La Reina"]')
        assert json.loads(request(db, "/cines.json")[2]) == {}
    assert request(db, "/api/token", "POST", BASIC, auth=None)[0] == 403
    assert request(db, "/api/schedules", authorization="", auth=None)[0] == 401
    poster = "https://pimcore-content.cinepolis.com/assets/Chile/Tickets/Movies/Test/Es/720.jpg"
    capture["movies"][0]["poster_url"] = poster
    path.write_text(json.dumps(capture))
    assert json.loads(feed()[2])[1]["poster_url"] == poster
    capture["movies"][0]["poster_url"] = "https://example.org/movie.jpg"
    path.write_text(json.dumps(capture))
    assert feed()[0] == 503
    del capture["movies"][0]["poster_url"]
    for field, invalid in [
        ("cinema", "Other"),
        ("local_date", "2026-12-17"),
        ("local_time", "24:00"),
        ("timezone", "UTC"),
        ("language", ""),
    ]:
        original = row[field]
        row[field] = invalid
        path.write_text(json.dumps(capture))
        assert feed()[0] == 503
        row[field] = original
    path.write_text("invalid")
    assert feed()[0] == 503


def test_account_free_subscription_lifecycle(tmp_path, monkeypatch):
    db = tmp_path / "test.db"
    watch = {
        "chain": "cinepolis",
        "title": "Example",
        "url": "https://cinepolis.com/cl#example",
        "mode": "any",
        "from": "",
        "to": "",
        "cinemas": ["Norte", "Sur"],
        "language": "",
        "format": "",
        "email": "cine@example.cl",
    }

    def send(method, token="", data=None):
        headers = f"Content-Type: application/json\r\nX-Subscription-Token: {token}\r\n"
        status, _, body = request(
            db,
            "/subscriptions",
            method,
            authorization="",
            headers=headers,
            payload=json.dumps(data).encode(),
        )
        return status, json.loads(body)

    for invalid in [
        {"email": ""},
        {"email": "abc"},
        {"chain": "cinemark"},
        {"cinemas": []},
        {"cinemas": ["", "Norte"]},
        {"mode": "range", "from": "2026-12-01", "to": "2026-12-15"},
    ]:
        assert send("POST", data=watch | invalid)[0] == 422
    assert request(db, "/subscriptions", "POST")[0] == 422
    status, result = send("POST", data=watch)
    assert status == 201
    token = result["token"]
    assert send("GET", token) == (200, watch)
    assert send("POST", data=watch | {"cinemas": ["Sur", "Norte"]})[0] == 409
    second = send("POST", data=watch | {"format": "3D"})[1]["token"]
    assert token != second
    with monkeypatch.context() as env:
        env.setenv("SUSCINE_ENABLE_CINEPOLIS", "false")
        assert send("GET", token) == (200, watch | {"paused": True})
        assert send("PUT", token, watch)[0] == 403
        other = watch | {"chain": "cinemark", "url": "https://www.cinemark.cl/pelicula/example"}
        assert send("PUT", token, other)[0] == 403
        assert send("POST", data=watch)[0] == 403
    for other in ["", "a" * 43]:
        assert send("GET", other)[0] == 404
        assert send("PUT", other, watch)[0] == 404
        assert send("DELETE", other)[0] == 404
    assert send("PUT", token, watch | {"format": "3D"})[0] == 409
    updated = watch | {"mode": "range", "from": "2026-12-01", "to": "2026-12-14"}
    assert send("PUT", token, updated)[1]["token"] == token
    assert send("GET", token) == (200, updated)
    monkeypatch.setenv("SUSCINE_ENABLE_CINEPOLIS", "false")
    assert send("DELETE", token)[0] == 200
    assert send("GET", token)[0] == 404
    assert send("GET", second)[1]["format"] == "3D"
    assert not db.exists()


def test_public_catalog_revalidation(tmp_path):
    db = tmp_path / "test.db"
    data = {
        "source_kind": "browser",
        "capture_scope": {"cinema": "Test", "date": "2026-12-14"},
        "observed_at": "2026-12-13T12:00:00Z",
        "movies": [],
    }
    save_capture(db, *parse_capture(data))
    _, headers, _ = request(db, "/cartelera.json")
    tag = next(line for line in headers.splitlines() if line.startswith(b"ETag:")).split()[1]
    condition = f"If-None-Match: {tag.decode()}\r\n"
    status, _, body = request(db, "/cartelera.json", headers=condition)
    assert status == 304 and body == b""
    data["movies"] = [
        {
            "url": "https://www.cinemark.cl/pelicula/one",
            "title": "One",
            "status": "no_screenings",
            "screenings": [],
        }
    ]
    save_capture(db, *parse_capture(data))
    status, _, body = request(db, "/cartelera.json", headers=condition)
    assert status == 200 and json.loads(body)[0]["title"] == "One"


def test_viewer_handles_empty_compose_database_and_separate_venue_cache(tmp_path):
    db = tmp_path / "suscine.db"
    assert request(db, "/cartelera.json")[2] == b"[]"
    assert not db.exists()
    assert request(db, "/cines.json")[2] == b"{}"
    (tmp_path / "cinepolis.venues.json").write_text('["La Reina"]')
    (tmp_path / "cinemark.venues.json").write_text("invalid")
    assert json.loads(request(db, "/cines.json")[2]) == {"cinepolis": ["La Reina"]}


def test_probes_are_read_only_and_hide_storage_details(tmp_path):
    db = tmp_path / "private.db"
    for path in ("/healthz", "/readyz"):
        status, headers, _ = request(db, path, auth=None)
        assert status == 200
        assert b"no-store" in headers
    assert not list(tmp_path.iterdir())
    missing = tmp_path / "missing.json"
    status, _, body = request(db, "/readyz", exports=(missing,))
    assert status == 503 and json.loads(body) == {"status": "unavailable"}
    assert request(db, "/healthz", exports=(missing,))[0] == 200
    save_capture(db, "Test", date.today(), datetime.now(UTC), {})
    assert request(db, "/readyz")[0] == 200
    assert request(tmp_path / "missing" / "test.db", "/readyz")[0] == 503


def test_request_logs_exclude_paths_queries_and_secrets(tmp_path, capsys):
    db = tmp_path / "private.db"
    _, headers, _ = request(db, "/?token=secret-example", authorization="Bearer secret-example")
    assert b"X-Content-Type-Options: nosniff" in headers
    assert b"Referrer-Policy: no-referrer" in headers
    assert b"X-Frame-Options: DENY" in headers
    assert b"Python" not in headers
    request(db, "/secret-example", method="UNSUPPORTED")
    request(db, "/subscriptions", headers="X-Subscription-Token: secret-example\r\n")
    logs = capsys.readouterr().err
    assert "secret-example" not in logs and "127.0.0.1" not in logs
    assert "method=GET http=200" in logs


def test_viewer_reuses_public_catalog_until_storage_changes(tmp_path):
    from threading import Thread
    from unittest.mock import patch

    import httpx

    from suscine.server import local_server, read_feed

    database = tmp_path / "test.db"
    movie_url = "https://www.cinemark.cl/pelicula/example"
    movie = {"title": "A", "status": "no_screenings", "screenings": []}
    day = date(2026, 12, 23)

    def save(hour, title):
        observed = datetime(2026, 12, 20, hour, tzinfo=UTC)
        save_capture(database, "Cinema", day, observed, {movie_url: movie | {"title": title}})

    with (
        local_server(database, 0, None, []) as server,
        patch("suscine.server.read_feed", wraps=read_feed) as read,
    ):
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{server.server_port}", trust_env=False
            ) as client:
                assert client.get("/cartelera.json").json() == []
                save(10, "A")
                response = client.get("/cartelera.json")
                assert response.json()[0]["title"] == "A"
                headers = {"If-None-Match": response.headers["etag"]}
                assert client.get("/cartelera.json", headers=headers).status_code == 304
                assert client.get("/cartelera.json").content == response.content
                assert client.get("/api/schedules", headers=headers).status_code == 401
                assert read.call_count == 1
                save(11, "B")
                assert client.get("/cartelera.json", headers=headers).json()[0]["title"] == "B"
                poster = "https://cdn.cinemark.cl/content/posters/HO123.jpg"
                (tmp_path / "picker.json").write_text(
                    json.dumps({"movies": [{"url": movie_url, "poster_url": poster}]})
                )
                assert client.get("/cartelera.json").json()[0]["poster_url"] == poster
                assert read.call_count == 3
        finally:
            server.shutdown()
            thread.join()


def test_catalog_shares_concurrent_build_and_retries_changed_export(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from suscine.server import PublicCatalog

    export = tmp_path / "example.json"
    export.write_text("initial")
    read = Mock(return_value=[])
    monkeypatch.setattr("suscine.server.read_feed", read)
    catalog = PublicCatalog(tmp_path / "test.db", [export])
    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(lambda _: catalog.get(), range(20)))
    assert len(set(responses)) == 1
    assert read.call_count == 1
    export.write_text("invalid export")
    read.side_effect = [ValueError(), []]
    with pytest.raises(ValueError):
        catalog.get()
    assert catalog.get() == responses[0]
    assert read.call_count == 3
