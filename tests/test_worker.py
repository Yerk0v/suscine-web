import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import ANY, Mock

import pytest

from suscine import cli, worker
from suscine.browser import SANTIAGO, AccessBlocked, open_public_page
from suscine.local import LocalRepository
from suscine.repository import repository_for
from suscine.storage import read_schedules
from suscine.subscriptions import Subscription, change_alert
from suscine.worker import Lookup

TODAY = datetime.now(SANTIAGO).date()
DAY = TODAY + timedelta(days=1)
CINEMARK = "https://www.cinemark.cl/pelicula/example"
CINEPOLIS = "https://cinepolis.com/cl#example"


@pytest.fixture
def db(tmp_path, monkeypatch):
    # No real network access or credentials in worker tests.
    for name in ("movie_session", "cinema_session"):
        monkeypatch.setattr(worker, name, Mock(side_effect=AssertionError("Unexpected lookup")))
    monkeypatch.setattr(worker.time, "sleep", Mock())
    monkeypatch.setattr(worker.Mail, "load", Mock(side_effect=AssertionError("Unexpected Gmail")))
    return tmp_path / "worker.db"


def subscribe(db, *, confirmed=True, **fields):
    store = repository_for(db)
    values = dict(
        email="demo@example.com",
        chain="cinepolis",
        url=CINEPOLIS,
        title="Example",
        mode="one",
        to=str(DAY),
        cinemas=["North"],
        language="",
        format="",
    )
    values["from"] = str(DAY)
    watch = Subscription.model_validate(values | fields)
    mail = Mock()
    result = store.change_alert("POST", "", watch, mail)
    if confirmed:
        challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
        assert store.change_alert("CONFIRM", challenge, None)
    return result["token"]


def capture(cinema, day, *times, cinemark=False):
    rows = [
        dict(
            cinema=cinema,
            local_date=str(day),
            local_time=t,
            format="2D",
            language="Doblada",
            timezone="America/Santiago",
            availability=None,
        )
        for t in times
    ]
    scope = dict(cinema=cinema, date=str(day))
    movie = dict(title="Example", status="observed", screenings=rows)
    if cinemark:
        movie["url"] = CINEMARK
    else:
        movie["slug"] = "example"
        scope["cinema_id"] = cinema.lower()
    return dict(
        source_kind="browser" if cinemark else "cinepolis",
        source_url=f"https://cinepolis.com/cl?cinema={cinema.lower()}",
        observed_at=datetime.now(UTC).isoformat(),
        capture_scope=scope,
        movies=[movie],
    )


def test_plan_uses_active_dates_chain_and_shared_lookups(db, monkeypatch):
    subscribe(db, confirmed=False, cinemas=["Pending"], email="pending@example.com")
    yesterday = str(TODAY - timedelta(days=1))
    subscribe(
        db, cinemas=["Expired"], email="past@example.com", **{"from": yesterday, "to": yesterday}
    )
    assert worker.plan(db, TODAY, 7) == []
    subscribe(db, mode="range", cinemas=["North", "South"], **{"from": yesterday})
    subscribe(db, url=CINEPOLIS + "-two", email="other@example.com")
    subscribe(db, chain="cinemark", url=CINEMARK)
    subscribe(db, chain="cinemark", url=CINEMARK + "-two")
    assert worker.plan(db, TODAY, 1) == sorted(
        [Lookup(day, "cinepolis", cinema) for day in [TODAY, DAY] for cinema in ["North", "South"]]
        + [Lookup(DAY, "cinemark", "North", s) for s in ["example", "example-two"]]
    )
    worker.check(db, Lookup(DAY, "cinepolis", "North"), capture("North", DAY, "12:00"))
    subscribe(db, mode="any", cinemas=[""], **{"from": "", "to": ""})
    subscribe(
        db, mode="any", cinemas=[""], chain="cinemark", url=CINEMARK, **{"from": "", "to": ""}
    )
    assert worker.plan(db, DAY, 3) == sorted(
        [Lookup(DAY, "cinemark", "North", s) for s in ["example", "example-two"]]
        + [Lookup(DAY, "cinepolis", "South")]
        + [Lookup(DAY + timedelta(days=i), "cinepolis", "North") for i in range(3)]
    )


@pytest.mark.parametrize("cinemark", [True, False])
def test_collection_delivery_retry_and_cancellation(db, monkeypatch, cinemark, capsys):
    token = subscribe(db, **(dict(chain="cinemark", url=CINEMARK) if cinemark else {}))
    times = ["12:00"]
    collector = Mock(side_effect=lambda *a, **kw: capture("North", DAY, *times, cinemark=cinemark))
    session = Mock(side_effect=lambda *a, **kw: nullcontext(collector))
    monkeypatch.setattr(worker, "movie_session" if cinemark else "cinema_session", session)
    mail = Mock()
    monkeypatch.setattr(worker.Mail, "load", lambda: mail)
    args = ["--once", "--db", str(db), "--port", "8080"]
    assert worker.main(args + ["--send"]) == 0
    if cinemark:
        session.assert_called_once_with("North", "example", DAY, budget=ANY)
    else:
        session.assert_called_once_with("North", budget=ANY)
    mail.send.assert_not_called()
    times.append("18:00")
    assert worker.main(args) == 0
    assert "would_send=1" in capsys.readouterr().out
    mail.send.assert_not_called()
    mail.send.side_effect = OSError("private@example.com")
    assert worker.main(args + ["--send"]) == 1
    mail.send.side_effect = None
    with monkeypatch.context() as m:
        m.setattr(collector, "side_effect", ValueError("private@example.com"))
        assert worker.main(args + ["--send"]) == 1
        assert mail.send.call_count == 1
    assert len(read_schedules(db)[0]["times"]) == 2
    assert worker.main(args + ["--send"]) == 0
    assert worker.main(args + ["--send"]) == 0
    assert mail.send.call_count == 2
    body = mail.send.call_args.args[2]
    assert "18:00" in body and "127.0.0.1:8080/#alerta=" in body
    change_alert(db.with_suffix(".subscriptions.db"), "DELETE", token, None)
    assert worker.plan(db, TODAY, 7) == []
    output = capsys.readouterr().out
    assert "example.com" not in output and token not in output


def test_throttling_defers_only_one_chain(db, monkeypatch):
    subscribe(db, chain="cinemark", url=CINEMARK, cinemas=["A", "B"])
    subscribe(db)
    page = Mock()
    page.goto.return_value.status = 429
    with pytest.raises(AccessBlocked):
        open_public_page(page, "https://www.cinemark.cl/")
    monkeypatch.setattr(worker, "movie_session", Mock(side_effect=AccessBlocked()))
    read = Mock(return_value=capture("North", DAY, "12:00"))
    monkeypatch.setattr(worker, "cinema_session", Mock(return_value=nullcontext(read)))
    assert not worker.cycle(db, 7, 8000, None)
    assert worker.movie_session.call_count == 1
    assert worker.cinema_session.call_count == 1
    worker.time.sleep.assert_called_once_with(10)


def test_cli_plan_and_recurring_lock(db, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["suscine", "worker", "--db", str(db), "--plan"])
    assert cli.main() == 0
    assert "lookups=0" in capsys.readouterr().out
    assert not list(db.parent.iterdir())
    args = ["--db", str(db)]
    cycle = Mock(side_effect=[OSError(), True])
    monkeypatch.setattr(worker, "cycle", cycle)

    def wait(seconds):
        assert seconds == 3600
        assert worker.main(args + ["--once"]) == 1
        if cycle.call_count == 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(worker.time, "sleep", wait)
    assert worker.main(args) == 0
    assert cycle.call_count == 2
    assert "already_running" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args",
    [
        ["--interval", "0"],
        ["--days", "15"],
        ["--port", "65536"],
        ["--plan", "--send"],
        ["--max-requests", "0"],
        ["--resume", "cinemark", "--once"],
    ],
)
def test_invalid_options(args):
    with pytest.raises(SystemExit):
        worker.main(args)


def test_cinepolis_reuses_session_and_keeps_other_dates(db, monkeypatch):

    from suscine.cinepolis import EmptyListing

    last = DAY + timedelta(days=2)
    subscribe(db, mode="range", to=str(last))
    read = Mock(
        side_effect=[
            capture("North", DAY, "12:00"),
            worker.DateUnavailable(),
            capture("North", last, "15:00"),
        ]
    )
    session = Mock(return_value=nullcontext(read))
    monkeypatch.setattr(worker, "cinema_session", session)
    assert not worker.cycle(db, 7, 8000, None)
    session.assert_called_once_with("North", budget=ANY)
    assert [c.args[0] for c in read.call_args_list] == [DAY, DAY + timedelta(days=1), last]
    saved = read_schedules(db)
    assert [r["date"] for r in saved] == [str(DAY), str(last)]

    session.side_effect = EmptyListing()
    assert not worker.cycle(db, 7, 8000, None)
    assert session.call_count == 2
    assert read_schedules(db) == saved


def test_cinemark_groups_by_cinema_and_movie_and_skips_missing_days(db, monkeypatch):
    from contextlib import contextmanager

    last = DAY + timedelta(days=2)
    for url in (CINEMARK, CINEMARK + "-two"):
        subscribe(db, mode="range", to=str(last), chain="cinemark", url=url, cinemas=["A", "B"])

    sessions = []

    @contextmanager
    def session(cinema, slug, first, *, budget):
        sessions.append((cinema, slug, first))

        def read(day):
            if day == DAY + timedelta(days=1):
                raise worker.DateUnavailable()
            data = capture(cinema, day, "12:00", cinemark=True)
            data["movies"][0]["url"] = f"https://www.cinemark.cl/pelicula/{slug}"
            return data

        yield read

    monkeypatch.setattr(worker, "movie_session", session)
    assert not worker.cycle(db, 7, 8000, None)
    assert sessions == [(c, s, DAY) for c in ["A", "B"] for s in ["example", "example-two"]]
    assert worker.time.sleep.call_count == 11
    saved = read_schedules(db)
    assert len(saved) == 8
    assert {row["date"] for row in saved} == {str(DAY), str(last)}


def test_cinemark_failure_keeps_verified_day_and_defers_chain(db, monkeypatch):

    subscribe(
        db,
        mode="range",
        to=str(DAY + timedelta(days=2)),
        chain="cinemark",
        url=CINEMARK,
        cinemas=["A", "B"],
    )
    read = Mock(side_effect=[capture("A", DAY, "12:00", cinemark=True), AccessBlocked()])
    session = Mock(return_value=nullcontext(read))
    monkeypatch.setattr(worker, "movie_session", session)
    notify = Mock(return_value=0)
    monkeypatch.setattr(worker, "notify", notify)
    assert not worker.cycle(db, 7, 8000, None)
    session.assert_called_once_with("A", "example", DAY, budget=ANY)
    assert read.call_count == 2
    assert len(read_schedules(db)) == 1
    notify.assert_called_once_with(
        LocalRepository(db), 8000, None, verified={(CINEMARK, "A", str(DAY))}
    )


def test_log_blocked_resource_without_private_url(db, monkeypatch, capsys):
    subscribe(db)

    def session(cinema, *, budget):
        page = Mock()
        budget.attach(page, "cinepolis.com")
        observe = page.context.on.call_args.args[1]
        response = Mock(status=403, url="https://other.example/private", headers={})
        response.request.resource_type = "image"
        observe(response)
        assert budget.error is None
        response.url = "https://assets.cinepolis.com/private?token=secret"
        response.request.resource_type = "script"
        observe(response)
        response.url = "https://cinepolis.com/unrelated"
        observe(response)
        raise ValueError("Timeout with private details")

    monkeypatch.setattr(worker, "cinema_session", session)
    assert worker.main(["--once", "--db", str(db)]) == 1
    logs = capsys.readouterr().out
    assert "chain=cinepolis http=403 host=assets.cinepolis.com resource=script" in logs
    assert "retry_after=absent" in logs
    assert "reason=suspended" in logs
    assert "private" not in logs and "secret" not in logs and "unrelated" not in logs


@pytest.mark.parametrize("statuses", [(403, 429, 429), (429, 429, 403)])
def test_inflight_denial_keeps_rate_limit(db, monkeypatch, capsys, statuses):
    from suscine.limits import WorkerState

    subscribe(db)

    def session(cinema, *, budget):
        page = Mock()
        budget.attach(page, "cinepolis.com")
        observe = page.context.on.call_args.args[1]
        delays = iter(["10800", "60"])
        for status in statuses:
            headers = {"retry-after": next(delays)} if status == 429 else {}
            response = Mock(status=status, url="https://cinepolis.com/private", headers=headers)
            response.request.resource_type = "script"
            observe(response)
        budget.check()

    lookup = Mock(side_effect=session)
    monkeypatch.setattr(worker, "cinema_session", lookup)
    args = ["--db", str(db)]
    assert worker.main(args + ["--once"]) == 1
    logs = capsys.readouterr().out
    assert logs.count("http=403") == logs.count("http=429") == 1
    assert "10800" not in logs and "private" not in logs
    policy = WorkerState.load(db).cinepolis
    assert policy.suspended and policy.strikes == 1
    assert policy.retry_at > datetime.now(UTC) + timedelta(hours=2)
    assert worker.main(args + ["--resume", "cinepolis"]) == 0
    assert worker.main(args + ["--once"]) == 1
    lookup.assert_called_once()


def test_suspension_persists_and_resume_is_offline(db, monkeypatch, capsys):
    subscribe(db, chain="cinemark", url=CINEMARK)
    subscribe(db)
    blocked = Mock(side_effect=AccessBlocked())
    monkeypatch.setattr(worker, "movie_session", blocked)
    read = Mock(return_value=capture("North", DAY, "12:00"))
    monkeypatch.setattr(worker, "cinema_session", lambda *a, **kw: nullcontext(read))
    args = ["--db", str(db)]
    assert worker.main(args + ["--once"]) == 1
    assert worker.main(args + ["--once"]) == 1
    assert blocked.call_count == 1 and read.call_count == 2
    assert worker.main(args + ["--plan"]) == 0
    assert "chain=cinemark status=suspended" in capsys.readouterr().out
    assert worker.main(args + ["--resume", "cinemark"]) == 0
    assert blocked.call_count == 1 and read.call_count == 2
    assert worker.main(args + ["--once"]) == 1
    assert blocked.call_count == 2


def test_budget_discards_partial_capture_and_rotates(db, monkeypatch):
    from suscine.limits import BudgetExceeded

    subscribe(db, cinemas=["A", "B", "C"])
    attempted = []

    def session(cinema, *, budget):
        def read(day):
            attempted.append(cinema)
            if budget.used + 2 > budget.limit:
                budget.error = BudgetExceeded()
            else:
                budget.used += 2
            return capture(cinema, day, "12:00")

        return nullcontext(read)

    monkeypatch.setattr(worker, "cinema_session", session)
    args = ["--db", str(db), "--once", "--max-requests", "3"]
    assert worker.main(args) == 1
    assert [row["cinema"] for row in read_schedules(db)] == ["A"]
    assert worker.main(args) == 1
    assert worker.main(args) == 1
    assert attempted == ["A", "B", "B", "C", "C", "A"]
    assert {row["cinema"] for row in read_schedules(db)} == {"A", "B", "C"}


def test_rate_limit_persists_and_recovers(db, monkeypatch):
    from suscine.limits import RateLimited, WorkerState

    subscribe(db)
    session = Mock(side_effect=RateLimited(retry_after="10800"))
    monkeypatch.setattr(worker, "cinema_session", session)
    args = ["--db", str(db)]
    assert worker.main(args + ["--once"]) == 1
    assert worker.main(args + ["--resume", "cinepolis"]) == 0
    assert worker.main(args + ["--once"]) == 1
    assert session.call_count == 1
    state = WorkerState.load(db)
    assert state.cinepolis.retry_at > datetime.now(UTC) + timedelta(hours=2)
    state.cinepolis.retry_at = datetime.now(UTC) - timedelta(minutes=1)
    state.save(db)
    session.side_effect = None
    session.return_value = nullcontext(Mock(return_value=capture("North", DAY, "12:00")))
    assert worker.main(args + ["--once"]) == 0
    assert WorkerState.load(db).cinepolis.strikes == 0


def test_backoff_caps_and_honors_http_date():
    from suscine.limits import ChainState, RateLimited

    policy = ChainState()
    now = datetime(2026, 12, 16, tzinfo=UTC)
    for hours in (1, 2, 4, 8, 16, 24, 24):
        policy.restrict(RateLimited(retry_after="broken"), now)
        assert policy.retry_at == now + timedelta(hours=hours)
    policy.restrict(RateLimited(retry_after="Fri, 18 Dec 2026 00:00:00 GMT"), now)
    assert policy.retry_at == now + timedelta(days=2)


def test_invalid_worker_state_prevents_collection(db):
    subscribe(db)
    db.with_suffix(".worker.json").write_text("{")
    assert worker.main(["--db", str(db), "--once"]) == 1


def test_worker_restart_preserves_both_chain_policies(firestore_store, db, monkeypatch):
    from suscine.limits import RateLimited

    store = firestore_store
    subscribe(store, chain="cinemark", url=CINEMARK)
    subscribe(store)
    blocked = Mock(side_effect=AccessBlocked())
    limited = Mock(side_effect=RateLimited(retry_after="10800"))
    monkeypatch.setattr(worker, "movie_session", blocked)
    monkeypatch.setattr(worker, "cinema_session", limited)
    assert not worker.cycle(store, 7, 8000, None)
    restarted = type(store)(store.client, store.namespace)
    state = restarted.load_worker_state()
    assert state.cinemark.suspended
    assert state.cinepolis.strikes == 1
    assert state.cinepolis.retry_at > datetime.now(UTC) + timedelta(hours=2)
    assert not worker.cycle(restarted, 7, 8000, None)
    blocked.assert_called_once()
    limited.assert_called_once()


def test_worker_rotates_and_delivers_after_restart(firestore_store, db, monkeypatch):
    store = firestore_store
    subscribe(store, cinemas=["North", "South"])
    visits = []
    times = ["12:00"]

    def session(cinema, *, budget):
        visits.append(cinema)
        budget.used += 1
        return nullcontext(lambda day: capture(cinema, day, *times))

    monkeypatch.setattr(worker, "cinema_session", session)
    mail = Mock()
    assert not worker.cycle(store, 7, 8000, mail, max_requests=1)
    assert store.load_worker_state().cinepolis.next_lookup == ("South", "", str(DAY))
    restarted = type(store)(store.client, store.namespace)
    assert not worker.cycle(restarted, 7, 8000, mail, max_requests=1)
    mail.send.assert_not_called()
    times.append("18:00")
    assert worker.cycle(restarted, 7, 8000, mail)
    assert visits == ["North", "South", "North", "South"]
    assert store.load_worker_state().cinepolis.next_lookup is None
    mail.send.assert_called_once()
    assert worker.cycle(store, 7, 8000, mail)
    mail.send.assert_called_once()


def test_competing_cycle_skips_collection(firestore_store, db, capsys):
    store = firestore_store
    subscribe(store)
    with store.worker_session() as active:
        assert active
        assert not worker.cycle(store, 7, 8000, None)
        assert "worker=already_running" in capsys.readouterr().out
        active.renew_worker_lease()
    with store.worker_session() as replacement:
        assert replacement


def test_expired_worker_cannot_commit_or_unlock_successor(firestore_store, monkeypatch):
    from suscine import firestore_worker
    from suscine.limits import WorkerState, WorkerUnavailable
    from suscine.subscriptions import digest

    store = firestore_store
    with ExitStack() as old_session, ExitStack() as replacement:
        with monkeypatch.context() as clock:
            clock.setattr(firestore_worker, "LEASE_DURATION", timedelta(0))
            old = old_session.enter_context(store.worker_session())
        current = replacement.enter_context(store.worker_session())
        assert current
        state = WorkerState()
        state.cinemark.suspended = True
        current.save_worker_state(state)
        with pytest.raises(WorkerUnavailable):
            old.renew_worker_lease()
        with pytest.raises(WorkerUnavailable):
            old.save_worker_state(WorkerState())
        with pytest.raises(WorkerUnavailable):
            worker.check(old, Lookup(DAY, "cinepolis", "North"), capture("North", DAY, "12:00"))
        token = subscribe(store)
        with old.deliveries(preview=False) as ledger, ledger.alert(digest(token)):
            with pytest.raises(WorkerUnavailable):
                ledger.claim(digest("demo@example.com"), ["fictional-event"])
        old_session.close()
        current.renew_worker_lease()
    assert store.load_worker_state().cinemark.suspended
    assert not store.has_schedules()


def test_worker_exception_releases_lease(firestore_store):
    with pytest.raises(RuntimeError), firestore_store.worker_session():
        raise RuntimeError("Interrupted cycle")
    with firestore_store.worker_session() as worker_store:
        assert worker_store


def test_simultaneous_workers_have_one_owner(firestore_store):
    barrier = Barrier(2, timeout=20)

    def attempt(_):
        barrier.wait()
        with firestore_store.worker_session() as owner:
            barrier.wait()
            return owner is not None

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == [False, True]


def test_lost_lease_stops_next_date(firestore_store, db, monkeypatch):
    from suscine import firestore_worker
    from suscine.limits import WorkerUnavailable

    store = firestore_store
    subscribe(store, mode="range", to=str(DAY + timedelta(days=1)))
    visited = []

    def read(day):
        visited.append(day)
        return capture("North", day, "12:00")

    monkeypatch.setattr(worker, "cinema_session", lambda *a, **kw: nullcontext(read))
    original = firestore_worker.WorkerLease.renew

    def renew(lease, state=None):
        if visited:
            raise WorkerUnavailable("Lost lease")
        original(lease, state)

    monkeypatch.setattr(firestore_worker.WorkerLease, "renew", renew)
    with pytest.raises(WorkerUnavailable):
        worker.cycle(store, 7, 8000, None)
    assert visited == [DAY]


def test_cinemark_alerts_share_dates_but_filter_delivery(alert_store, db, monkeypatch):
    cinema = "Cinemark Mallplaza Mirador Bío Bío"
    preferences = {
        "chain": "cinemark",
        "url": CINEMARK,
        "cinemas": [cinema],
        "mode": "any",
        "from": "",
        "to": "",
        "language": "Subtitulada",
    }
    subscribe(alert_store, format="INFINITY VISION", **preferences)
    subscribe(alert_store, email="second@example.com", format="2D", **preferences)
    assert len(worker.plan(alert_store, TODAY, 7)) == 7

    times = ["12:00"]

    def read(day):
        result = capture(cinema, day, *(times if day == DAY else ["12:00"]), cinemark=True)
        for row in result["movies"][0]["screenings"]:
            row.update(language="Subtitulada", format="INFINITY VISION")
        return result

    session = Mock(return_value=nullcontext(read))
    monkeypatch.setattr(worker, "movie_session", session)
    mail = Mock()
    assert worker.cycle(alert_store, 7, 8000, mail)
    session.assert_called_once_with(cinema, "example", TODAY, budget=ANY)
    mail.send.assert_not_called()

    times.append("20:00")
    assert worker.cycle(alert_store, 7, 8000, mail)
    assert session.call_count == 2
    mail.send.assert_called_once()
    recipient, _, body = mail.send.call_args.args
    assert recipient == "demo@example.com"
    assert "20:00" in body and "12:00" not in body


def test_firestore_requires_explicit_target_and_worker_mode(db, monkeypatch):
    args = ["--firestore-project", "demo-suscine"]
    with pytest.raises(SystemExit):
        worker.main(args)
    with pytest.raises(SystemExit):
        worker.main(args + ["--plan", "--db", str(db)])
    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST", raising=False)
    assert worker.main(args + ["--plan"]) == 1
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8081")
    assert worker.main(["--firestore-project", "real-project", "--plan"]) == 1
    assert not db.exists()


def test_firestore_runtime(db, firestore_store, monkeypatch, capsys):
    import json
    from threading import Thread

    import httpx

    from suscine.server import local_server

    monkeypatch.chdir(db.parent)
    args = ["--firestore-project", "demo-suscine"]

    def run(*command):
        monkeypatch.setattr(sys, "argv", ["suscine", *command, *args])
        return cli.main()

    export = db.parent / "capture.json"
    export.write_text(json.dumps(capture("North", DAY, "12:00")))
    assert run("store", str(export)) == 0

    def inspect(store, *unused, **kwargs):
        with local_server(store, 0, None, []) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                with httpx.Client(base_url=url, trust_env=False) as client:
                    assert client.get("/readyz").status_code == 200
                    assert client.get("/cines.json").json()["cinepolis"] == ["North"]
                    assert "12:00" in client.get("/cartelera.json").text
            finally:
                server.shutdown()
                thread.join()
        subscribe(store, cinemas=[""])
        with store.worker_session():
            assert run("worker", "--resume", "cinepolis") == 1

    monkeypatch.setattr("suscine.server.serve", inspect)
    assert run("serve") == 0
    assert run("worker", "--resume", "cinepolis") == 0
    assert run("worker", "--plan") == 0
    assert "lookups=1" in capsys.readouterr().out
    collector = Mock(return_value=capture("North", DAY, "12:00", "20:00"))
    monkeypatch.setattr(worker, "cinema_session", lambda *a, **kw: nullcontext(collector))
    assert run("worker", "--once") == 0
    collector.assert_called_once()
    assert run("notify") == 0
    assert "Would send: 1" in capsys.readouterr().out
    assert list(db.parent.iterdir()) == [export]


def test_cloud_client_uses_selected_project_and_closes(firestore_store, monkeypatch):
    from google.cloud import firestore

    monkeypatch.delenv("FIRESTORE_EMULATOR_HOST")
    client = Mock()
    monkeypatch.setattr(firestore, "Client", client)
    monkeypatch.setattr(worker, "plan", Mock(side_effect=OSError))
    assert worker.main(["--firestore-project", "real-project", "--plan"]) == 1
    client.assert_called_once_with(project="real-project")
    client.return_value.close.assert_called_once()


def test_cinemark_only_keeps_paused_chain_alerts(alert_store, db, monkeypatch):
    subscribe(alert_store)
    subscribe(alert_store, chain="cinemark", url=CINEMARK)
    monkeypatch.setenv("SUSCINE_ENABLE_CINEPOLIS", "false")
    assert worker.plan(alert_store, TODAY, 1) == [Lookup(DAY, "cinemark", "North", "example")]
    read = Mock(return_value=capture("North", DAY, "12:00", cinemark=True))
    session = Mock(return_value=nullcontext(read))
    monkeypatch.setattr(worker, "movie_session", session)
    assert worker.cycle(alert_store, 1, 8000, None)
    session.assert_called_once_with("North", "example", DAY, budget=ANY)
    monkeypatch.setenv("SUSCINE_ENABLE_CINEMARK", "false")
    assert worker.plan(alert_store, TODAY, 1) == []
    monkeypatch.setenv("SUSCINE_ENABLE_CINEPOLIS", "true")
    assert worker.plan(alert_store, TODAY, 1) == [Lookup(DAY, "cinepolis", "North")]
    monkeypatch.setenv("SUSCINE_ENABLE_CINEPOLIS", "invalid")
    with pytest.raises(ValueError):
        worker.plan(alert_store, TODAY, 1)
