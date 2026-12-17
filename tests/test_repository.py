"""Storage contracts shared by SQLite and the optional emulator."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import Mock
from uuid import uuid4

import pytest

from suscine.browser import SANTIAGO
from suscine.feed import read_feed
from suscine.local import LocalRepository
from suscine.notify import notify
from suscine.repository import Repository
from suscine.server import PublicCatalog
from suscine.subscriptions import Subscription
from suscine.worker import Lookup, plan

URL = "https://www.cinemark.cl/pelicula/test"
TODAY = datetime.now(SANTIAGO).date()
DAY = TODAY + timedelta(days=2)
WATCH = Subscription.model_validate(
    {
        "chain": "cinemark",
        "url": URL,
        "title": "Example",
        "email": "test@example.cl",
        "mode": "one",
        "from": str(DAY),
        "to": str(DAY),
        "cinemas": [""],
        "language": "",
        "format": "",
    }
)


@pytest.fixture
def store(tmp_path) -> Repository:
    return LocalRepository(tmp_path / "contract.db")


def save(store, *hours, observed=None):
    rows = [
        dict(
            cinema="North",
            local_date=str(DAY),
            local_time=hour,
            timezone="America/Santiago",
            language="Español",
            format="2D",
        )
        for hour in hours
    ]
    movie = dict(title="Example", status="observed" if hours else "no_screenings", screenings=rows)
    return store.save_capture("North", DAY, observed or datetime.now(UTC), {URL: movie})


def confirm(store):
    mail = Mock()
    result = store.change_alert("POST", "", WATCH, mail)
    assert store.confirmed_alerts() == []
    challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
    assert store.change_alert("CONFIRM", challenge, None)
    assert not store.change_alert("CONFIRM", challenge, None)
    return result["token"]


EMULATOR = os.getenv("SUSCINE_TEST_FIRESTORE") == "1"


@pytest.fixture(params=["sqlite", "firestore"] if EMULATOR else ["sqlite"])
def schedules(request, store):
    if request.param == "sqlite":
        yield store
        return
    from suscine.firestore import FirestoreSchedules, emulator_client

    client = emulator_client()
    try:
        yield FirestoreSchedules(client, uuid4().hex)
    finally:
        client.close()


def test_baseline_replay_and_cache_revision(schedules):
    store = schedules
    store.check_ready()
    catalog = PublicCatalog(store, [])
    assert catalog.get()[0] == "[]"
    assert save(store)["baseline"] == [URL]
    previous = catalog.get()
    (event,) = save(store, "18:00")["events"]
    assert catalog.get()[1] != previous[1]
    stale = datetime.now(UTC) - timedelta(hours=1)
    assert save(store, "12:00", observed=stale)["skipped"] == [URL]
    assert read_feed(store, [])[0]["times"] == [["18:00", "2D", "Español"]]
    save(store)
    assert save(store, "18:00")["events"] == []
    assert [row["event_id"] for row, _ in store.events()] == [event["event_id"]]


def test_alert_lifecycle_and_grouped_receipts(store):
    token = confirm(store)
    save(store)
    assert plan(store, TODAY, 7) == [Lookup(DAY, "cinemark", "North", "test")]
    save(store, "16:00", "18:00")
    assert notify(store, 8000, verified=set()) == 0
    assert notify(store, 8000) == 1
    mail = Mock()
    mail.send.side_effect = OSError("Simulated failure")
    with pytest.raises(OSError):
        notify(store, 8000, mail)
    mail.send.side_effect = None
    assert notify(store, 8000, mail) == 1
    assert notify(store, 8000) == 0
    body = mail.send.call_args.args[2]
    assert "16:00 · 18:00" in body
    alias = body.split("#alerta=")[1].strip()
    assert store.change_alert("GET", alias, None)["email"] == WATCH.email
    assert store.change_alert("DELETE", alias, None)
    assert store.change_alert("GET", token, None) is None
    assert plan(store, TODAY, 7) == []


def test_competing_senders_share_one_receipt(store):
    confirm(store)
    save(store)
    save(store, "18:00")
    mail = Mock()
    start = Barrier(2)

    def run():
        start.wait(timeout=5)
        return notify(store, 8000, mail)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(run) for _ in range(2)]
        assert sorted(job.result() for job in results) == [0, 1]
    mail.send.assert_called_once()


def test_worker_state_survives_fresh_read(store):
    state = store.load_worker_state()
    state.cinemark.suspended = True
    store.save_worker_state(state)
    state.cinemark.suspended = False
    assert store.load_worker_state().cinemark.suspended


def test_injected_backend_does_not_require_local_files():
    backend = Mock(spec_set=Repository)
    backend.confirmed_alerts.return_value = [WATCH]
    backend.monitored_venues.return_value = {"cinemark": {"North"}}
    backend.has_schedules.return_value = True
    backend.read_schedules.return_value = []
    backend.catalog_revision.return_value = 1
    assert plan(backend, TODAY, 7) == [Lookup(DAY, "cinemark", "North", "test")]
    catalog = PublicCatalog(backend, [])
    assert catalog.get() == catalog.get()
    backend.read_schedules.assert_called_once_with()
    backend.catalog_revision.return_value = 2
    catalog.get()
    assert backend.read_schedules.call_count == 2


def test_concurrent_captures_emit_one_event(schedules):
    save(schedules)
    stamp = datetime.now(UTC) + timedelta(seconds=1)
    barrier = Barrier(2)

    def capture(_):
        barrier.wait(timeout=10)
        return save(schedules, "20:00", observed=stamp)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(capture, range(2)))
    assert sorted(len(result["events"]) for result in results) == [0, 1]
    assert len(list(schedules.events())) == 1


def test_cinepolis_repeated_showtimes_and_poster(schedules):
    url = "https://cinepolis.com/cl#example"
    poster = "https://pimcore-content.cinepolis.com/assets/Chile/Tickets/Movies/Test/Es/test.jpg"
    row = dict(
        cinema="North",
        local_date=str(DAY),
        local_time="19:00",
        timezone="America/Santiago",
        language="Subtitulada",
        format=None,
    )
    movie = dict(
        title="Test", cinema_id="north", poster_url=poster, status="observed", screenings=[row, row]
    )
    now = datetime.now(UTC)
    schedules.save_capture("North", DAY, now, {url: movie})
    movie["poster_url"] = None
    movie["screenings"].append(dict(row, local_time="21:00", format="4DX + 3D"))
    result = schedules.save_capture("North", DAY, now + timedelta(seconds=1), {url: movie})
    assert [event["local_time"] for event in result["events"]] == ["21:00"]
    (record,) = read_feed(schedules, [])
    assert record["poster_url"] == poster
    assert record["times"] == [["19:00", None, "Subtitulada"]] * 2 + [
        ["21:00", "4DX + 3D", "Subtitulada"]
    ]


def test_invalid_capture_preserves_schedule_and_revision(schedules):
    save(schedules, "19:00")
    revision = schedules.catalog_revision()
    with pytest.raises(ValueError, match="HH:MM"):
        save(schedules, "25:00", observed=datetime.now(UTC) + timedelta(seconds=1))
    assert schedules.catalog_revision() == revision
    assert read_feed(schedules, [])[0]["times"] == [["19:00", "2D", "Español"]]
    assert not list(schedules.events())


@pytest.mark.skipif(not EMULATOR, reason="Requires the optional Firestore package")
@pytest.mark.parametrize("host", ["", "example.com:8080", "127.0.0.1:0", "127.0.0.1:65536"])
def test_reject_non_emulator_target(monkeypatch, host):
    from suscine.firestore import emulator_client

    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", host)
    with pytest.raises(ValueError, match="local Firestore"):
        emulator_client()
