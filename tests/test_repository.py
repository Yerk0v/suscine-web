"""Storage contracts shared by SQLite and the optional emulator."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import Mock, patch

import pytest

from suscine.browser import SANTIAGO
from suscine.feed import read_feed
from suscine.notify import notify
from suscine.repository import Repository
from suscine.server import PublicCatalog
from suscine.subscriptions import DuplicateAlert, Subscription, digest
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


@pytest.fixture
def schedules(alert_store):
    return alert_store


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


def test_alert_lifecycle_and_grouped_receipts(alert_store):
    store = alert_store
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


def test_competing_senders_share_one_receipt(alert_store):
    store = alert_store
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


@pytest.mark.parametrize("fail_on", [1, 2], ids=["claim", "receipt"])
def test_aborted_delivery_transaction_does_not_repeat_email(firestore_store, fail_on):
    from google.api_core.exceptions import Aborted

    store = firestore_store
    confirm(store)
    save(store)
    save(store, "18:00")
    mail = Mock()
    transaction = store.client.transaction

    def abort(*args):
        raise ValueError("Exhausted attempts") from Aborted("Lock timeout")

    def contend():
        tx = transaction()
        if calls.call_count == fail_on:
            tx.get_all = abort
        return tx

    with patch.object(store.client, "transaction", side_effect=contend) as calls:
        assert notify(store, 8000, mail) == 1
        assert calls.call_count == 3
    assert notify(store, 8000, mail) == 0
    mail.send.assert_called_once()


def test_worker_state_survives_fresh_read(alert_store):
    with alert_store.worker_session() as store:
        state = store.load_worker_state()
        state.cinemark.suspended = True
        store.save_worker_state(state)
        state.cinemark.suspended = False
    assert alert_store.load_worker_state().cinemark.suspended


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


def test_capture_retries_aborted_transaction_once(firestore_store):
    from google.api_core.exceptions import Aborted

    store = firestore_store
    save(store)
    first = store.client.transaction()
    second = store.client.transaction()

    def abort(*args):
        raise ValueError("Exhausted attempts") from Aborted("Transaction lock timeout")

    first.get_all = abort
    stamp = datetime.now(UTC)
    with patch.object(store.client, "transaction", side_effect=[first, second]) as calls:
        assert len(save(store, "20:00", observed=stamp)["events"]) == 1
        assert calls.call_count == 2
    assert save(store, "20:00", observed=stamp)["events"] == []
    assert len(list(store.events())) == 1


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


def test_manage_confirmed_subscription(alert_store):
    change = alert_store.change_alert
    token = confirm(alert_store)
    active = change("GET", token, None)
    assert active["delivery"] == "active"
    assert active["id"] != token
    assert change("GET", active["id"], None) is None
    for field, value in [("email", "other@example.cl"), ("url", URL + "-other")]:
        with pytest.raises(ValueError, match="separate alert"):
            change("PUT", token, WATCH.model_copy(update={field: value}))
    edited = WATCH.model_copy(update={"cinemas": ["North"]})
    result = change("PUT", token, edited)
    assert result["token"] == token
    assert result["watch"] == change("GET", token, None)
    assert alert_store.confirmed_alerts() == [edited]
    other = change("POST", "", WATCH)
    assert "delivery" not in other["watch"]
    with pytest.raises(DuplicateAlert):
        change("PUT", other["token"], edited)
    assert change("DELETE", token, None) == {"removed": True}
    assert change("GET", token, None) is None
    assert alert_store.confirmed_alerts() == []
    assert change("PUT", other["token"], edited)


def test_confirmation_expiry_and_cancellation(alert_store):
    change = alert_store.change_alert
    mail = Mock()
    result = change("POST", "", WATCH, mail)
    token = result["token"]
    challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
    assert result["watch"]["delivery"] == "pending"
    assert challenge not in str(result)
    assert change("GET", challenge, None) is None
    assert change("CONFIRM", token, None) is None
    with patch("suscine.subscriptions.datetime") as clock:
        clock.now.return_value = datetime.now(UTC) + timedelta(hours=24)
        assert change("CONFIRM", challenge, None) is None
    assert change("DELETE", token, None)
    assert change("CONFIRM", challenge, None) is None
    assert alert_store.confirmed_alerts() == []


def test_concurrent_duplicate_subscription_sends_once(alert_store):
    mail = Mock()
    start = Barrier(2)

    def create(_):
        start.wait(timeout=10)
        try:
            return bool(alert_store.change_alert("POST", "", WATCH, mail))
        except DuplicateAlert:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(create, range(2))) == [False, True]
    mail.send.assert_called_once()


def test_signup_retries_aborted_commit_before_sending(firestore_store):
    from google.api_core.exceptions import Aborted

    alerts = firestore_store.alerts
    manage = alerts._manage
    mail = Mock()

    def race(tx, *args):
        if calls.call_count == 1:
            raise ValueError("Exhausted attempts") from Aborted("Lock timeout")
        return manage(tx, *args)

    with patch.object(alerts, "_manage", side_effect=race) as calls:
        result = firestore_store.change_alert("POST", "", WATCH, mail)
    first, second = calls.call_args_list
    assert first.args[0] is not second.args[0]
    assert first.args[1:] == second.args[1:]
    mail.send.assert_called_once()
    assert firestore_store.change_alert("GET", result["token"], None)


def test_persistent_signup_contention_is_unavailable(firestore_store):
    from google.api_core.exceptions import Aborted

    mail = Mock()
    with patch.object(firestore_store.alerts, "_manage", side_effect=Aborted("Busy")) as calls:
        with pytest.raises(OSError):
            firestore_store.change_alert("POST", "", WATCH, mail)
    assert calls.call_count == 2
    mail.send.assert_not_called()


def test_failed_confirmation_can_retry(alert_store):
    mail = Mock()
    mail.send.side_effect = OSError("Simulated failure")
    with pytest.raises(OSError):
        alert_store.change_alert("POST", "", WATCH, mail)
    challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
    assert alert_store.change_alert("CONFIRM", challenge, None) is None
    confirm(alert_store)
    assert alert_store.confirmed_alerts() == [WATCH]


def test_expired_firestore_signup_can_be_replaced(firestore_store):
    store = firestore_store
    mail = Mock()
    original = store.change_alert("POST", "", WATCH, mail)
    challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
    with patch("suscine.subscriptions.datetime") as clock:
        clock.now.return_value = datetime.now(UTC) + timedelta(hours=25)
        replacement = confirm(store)
        assert replacement != original["token"]
        assert store.change_alert("GET", original["token"], None) is None
        assert store.change_alert("CONFIRM", challenge, None) is None
        clock.now.return_value += timedelta(days=2)
        with pytest.raises(DuplicateAlert):
            store.change_alert("POST", "", WATCH, mail)
    assert store.confirmed_alerts() == [WATCH]


def test_overlapping_alerts_share_receipts_per_recipient(alert_store):
    store = alert_store
    confirm(store)
    for changes in [{"cinemas": ["North"]}, {"email": "another@example.cl"}]:
        mail = Mock()
        store.change_alert("POST", "", WATCH.model_copy(update=changes), mail)
        challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
        assert store.change_alert("CONFIRM", challenge, None)
    save(store)
    save(store, "18:00", "20:00")
    assert notify(store, 8000) == 2
    mail = Mock()
    assert notify(store, 8000, mail) == 2
    assert sorted(call.args[0] for call in mail.send.call_args_list) == [
        "another@example.cl",
        WATCH.email,
    ]
    assert notify(store, 8000, mail) == 0


def test_crash_leaves_temporary_claim_and_preview_is_read_only(firestore_store):
    store = firestore_store
    confirm(store)
    save(store)
    save(store, "18:00")
    assert notify(store, 8000) == 1
    assert not list(store.receipts.stream())
    mail = Mock()
    mail.send.side_effect = SystemExit()
    with pytest.raises(SystemExit):
        notify(store, 8000, mail)
    mail.send.side_effect = None
    assert notify(store, 8000, mail) == 0
    with patch(
        "suscine.firestore_delivery.now_utc", return_value=datetime.now(UTC) + timedelta(minutes=6)
    ):
        assert notify(store, 8000, mail) == 1
    assert notify(store, 8000, mail) == 0


@pytest.mark.parametrize("change", ["cancel", "edit", "remove_time"])
def test_claim_rechecks_snapshot(firestore_store, change):
    store = firestore_store
    token = confirm(store)
    save(store)
    (event,) = save(store, "18:00")["events"]
    with store.deliveries(preview=False) as ledger, ledger.alert(digest(token)):
        if change == "cancel":
            store.change_alert("DELETE", token, None)
        elif change == "edit":
            store.change_alert("PUT", token, WATCH.model_copy(update={"cinemas": ["South"]}))
        else:
            save(store)
        assert not ledger.claim(digest(WATCH.email), [event["event_id"]])
    assert not list(store.receipts.stream())


def test_expired_sender_cannot_overwrite_new_receipt(firestore_store):
    store = firestore_store
    key = digest(confirm(store))
    save(store)
    events = [event["event_id"] for event in save(store, "18:00")["events"]]
    recipient = digest(WATCH.email)
    with store.deliveries(preview=False) as ledger, ledger.alert(key):
        assert ledger.claim(recipient, events) == set(events)
        later = datetime.now(UTC) + timedelta(minutes=6)
        with patch("suscine.firestore_delivery.now_utc", return_value=later):
            assert notify(store, 8000, Mock()) == 1
        with pytest.raises(OSError, match="claim lost"):
            ledger.record(key, recipient, events, digest("expired"))
    assert notify(store, 8000) == 0


def test_receipt_failure_does_not_immediately_resend(firestore_store):
    store = firestore_store
    confirm(store)
    save(store)
    save(store, "18:00")
    mail = Mock()
    with (
        patch("suscine.firestore_delivery.FirestoreDeliveries._finish", side_effect=OSError),
        pytest.raises(OSError),
    ):
        notify(store, 8000, mail)
    assert notify(store, 8000, mail) == 0
    mail.send.assert_called_once()


def test_cancelled_snapshot_does_not_hide_an_overlapping_alert(firestore_store):
    store = firestore_store
    token = confirm(store)
    confirmation = Mock()
    other = WATCH.model_copy(update={"cinemas": ["North"]})
    store.change_alert("POST", "", other, confirmation)
    challenge = confirmation.send.call_args.args[2].split("&confirmar=")[1].split()[0]
    assert store.change_alert("CONFIRM", challenge, None)
    save(store)
    save(store, "18:00")

    # Cancellation happens after querying active alerts and before matching events.
    events = store.events

    def cancel_then_read():
        assert store.change_alert("DELETE", token, None)
        return events()

    mail = Mock()
    with patch.object(store, "events", cancel_then_read):
        assert notify(store, 8000, mail) == 1
    mail.send.assert_called_once()
    alias = mail.send.call_args.args[2].split("#alerta=")[1].strip()
    assert store.change_alert("GET", alias, None)["cinemas"] == ["North"]
    assert notify(store, 8000) == 0


def test_receipt_replay_with_one_new_showtime(firestore_store):
    store = firestore_store
    confirm(store)
    save(store)
    save(store, "18:00")
    assert notify(store, 8000, Mock()) == 1
    save(store, "18:00", "20:00")
    mail = Mock()
    assert notify(store, 8000, mail) == 1
    body = mail.send.call_args.args[2]
    assert "20:00" in body and "18:00" not in body
    assert notify(store, 8000) == 0
