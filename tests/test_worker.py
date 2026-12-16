import sys
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from suscine import cli, worker
from suscine.browser import SANTIAGO, AccessBlocked, open_public_page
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
    for name in ("collect", "collect_schedule", "movie_session", "cinema_session"):
        monkeypatch.setattr(worker, name, Mock(side_effect=AssertionError("Unexpected lookup")))
    monkeypatch.setattr(worker.time, "sleep", Mock())
    monkeypatch.setattr(worker.Mail, "load", Mock(side_effect=AssertionError("Unexpected Gmail")))
    return tmp_path / "worker.db"


def subscribe(db, *, confirmed=True, **fields):
    path = db.with_suffix(".subscriptions.db")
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
    result = change_alert(path, "POST", "", watch, mail)
    if confirmed:
        challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
        assert change_alert(path, "CONFIRM", challenge, None)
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
        scope["cinema_id"] = "north"
    return dict(
        source_kind="browser" if cinemark else "cinepolis",
        source_url="https://cinepolis.com/cl?cinema=north",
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
    monkeypatch.setattr(worker, "collect", Mock(return_value=capture("North", DAY, "12:00")))
    worker.check(db, Lookup(DAY, "cinepolis", "North"))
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
    monkeypatch.setattr(worker, "collect_schedule" if cinemark else "collect", collector)
    mail = Mock()
    monkeypatch.setattr(worker.Mail, "load", lambda: mail)
    args = ["--once", "--db", str(db), "--port", "8080"]
    assert worker.main(args + ["--send"]) == 0
    if cinemark:
        collector.assert_called_once_with("North", 1, DAY, "example", headless=True)
    else:
        collector.assert_called_once_with("North", DAY)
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
    monkeypatch.setattr(worker, "collect_schedule", Mock(side_effect=AccessBlocked()))
    monkeypatch.setattr(worker, "collect", Mock(return_value=capture("North", DAY, "12:00")))
    assert not worker.cycle(db, 7, 8000, None)
    assert worker.collect_schedule.call_count == 1
    assert worker.collect.call_count == 1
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
    "args", [["--interval", "0"], ["--days", "15"], ["--port", "65536"], ["--plan", "--send"]]
)
def test_invalid_options(args):
    with pytest.raises(SystemExit):
        worker.main(args)


def test_cinepolis_reuses_session_and_keeps_other_dates(db, monkeypatch):
    from contextlib import nullcontext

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
    session.assert_called_once_with("North")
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
    def session(cinema, slug, first):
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
    from contextlib import nullcontext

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
    session.assert_called_once_with("A", "example", DAY)
    assert read.call_count == 2
    assert len(read_schedules(db)) == 1
    notify.assert_called_once_with(db, 8000, None, verified={(CINEMARK, "A", str(DAY))})
