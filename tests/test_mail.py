from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from suscine.mail import Mail
from suscine.notify import matches, notify
from suscine.storage import save_capture
from suscine.subscriptions import Subscription, change_alert

DAY = datetime.now(UTC).date() + timedelta(days=2)
WATCH = Subscription.model_validate(
    {
        "email": "test@example.cl",
        "chain": "cinepolis",
        "url": "https://cinepolis.com/cl#test",
        "title": "Prueba",
        "mode": "any",
        "from": "",
        "to": "",
        "language": "",
        "format": "",
        "cinemas": [""],
    }
)


def capture(db, *hours):
    rows = [
        dict(
            cinema="La Reina",
            local_date=DAY.isoformat(),
            local_time=hour,
            timezone="America/Santiago",
            language="Español",
            format=None,
        )
        for hour in hours
    ]
    movie = dict(
        title="Prueba",
        status="observed" if rows else "no_screenings",
        cinema_id="cinepolis-la-reina",
        screenings=rows,
    )
    return save_capture(db, "La Reina", DAY, datetime.now(UTC), {WATCH.url: movie})


def test_mail_delivery_and_cancellation(tmp_path, monkeypatch):
    database = tmp_path / "test.db"
    path = database.with_suffix(".subscriptions.db")
    mail = Mock()
    capture(database)
    capture(database, "11:00")
    change_alert(path, "POST", "", WATCH.model_copy(update={"email": "legacy@example.cl"}))
    tokens = []
    for cinemas in [[""], ["La Reina"]]:
        alert = change_alert(path, "POST", "", WATCH.model_copy(update={"cinemas": cinemas}), mail)
        tokens.append(alert["token"])
        assert not change_alert(path, "CONFIRM", alert["token"], None)
        body = mail.send.call_args.args[2]
        challenge = body.split("&confirmar=")[1].split()[0]
        assert challenge not in str(alert)
        assert change_alert(path, "CONFIRM", challenge, None)
        assert not change_alert(path, "CONFIRM", challenge, None)
    change_alert(path, "POST", "", WATCH.model_copy(update={"email": "pending@example.cl"}), mail)
    assert notify(database, 8080) == 0
    capture(database, "11:00", "12:00", "13:00")
    with monkeypatch.context() as env:
        env.setenv("SUSCINE_ENABLE_CINEPOLIS", "false")
        assert notify(database, 8080, mail) == 0
    assert notify(database, 8080) == 1
    capture(database, "11:00", "12:00")
    mail.send.side_effect = OSError()
    with pytest.raises(OSError):
        notify(database, 8080, mail)
    mail.send.side_effect = None
    assert notify(database, 8080, mail) == 1
    address, _, body = mail.send.call_args.args
    assert address == WATCH.email and "12:00" in body
    alias = body.split("#alerta=")[1].strip()
    assert change_alert(path, "GET", alias, None)["delivery"] == "active"
    with pytest.raises(ValueError):
        change_alert(path, "PUT", alias, WATCH.model_copy(update={"email": "other@example.cl"}))
    assert change_alert(path, "DELETE", alias, None)
    assert not change_alert(path, "GET", tokens[0], None)
    assert not change_alert(path, "GET", alias, None)
    assert notify(database, 8080, mail) == 0


def test_confirmation_failure_and_expiry(tmp_path):
    path = tmp_path / "test.subscriptions.db"
    mail = Mock()
    mail.send.side_effect = OSError()
    with pytest.raises(OSError):
        change_alert(path, "POST", "", WATCH, mail)
    mail.send.side_effect = None
    change_alert(path, "POST", "", WATCH, mail)
    challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
    with patch("suscine.subscriptions.datetime") as clock:
        clock.now.return_value = datetime.now(UTC) + timedelta(days=2)
        assert not change_alert(path, "CONFIRM", challenge, None)


def test_preferences(tmp_path):
    db = tmp_path / "test.db"
    capture(db)
    event = capture(db, "13:20")["events"][0]
    assert matches(WATCH, event)
    assert matches(
        WATCH.model_copy(
            update={
                "language": "Español",
                "cinemas": ["Sur", "La Reina"],
                "mode": "range",
                "start": (DAY - timedelta(days=1)).isoformat(),
                "to": DAY.isoformat(),
            }
        ),
        event,
    )
    for update in [
        {"language": "Doblada"},
        {"format": "3D"},
        {"cinemas": ["Sur"]},
        {"url": "https://www.cinemark.cl/pelicula/test"},
        {"mode": "one", "start": "2000-01-01", "to": "2000-01-01"},
    ]:
        assert not matches(WATCH.model_copy(update=update), event)


def test_gmail_transport(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name, value in dict(
        HOST="smtp.gmail.com",
        PORT="587",
        USERNAME="test@example.cl",
        PASSWORD="fake pass",
        FROM_NAME="Suscine",
    ).items():
        monkeypatch.setenv("SMTP_" + name, value)
    mail = Mail.load()
    assert "fakepass" not in repr(mail)
    with patch("suscine.mail.smtplib.SMTP") as smtp:
        mail.send(WATCH.email, "Prueba", "Función")
        client = smtp.return_value.__enter__.return_value
        assert client.starttls.call_args.kwargs["context"].check_hostname
        client.login.assert_called_once_with("test@example.cl", "fakepass")
        assert client.send_message.call_args.args[0].get_content().strip() == "Función"


def test_html_and_plain_text_have_the_same_confirmation_links(tmp_path):
    mail = Mail("sender@example.cl", "fake", "Suscine")
    poster = "https://example.com/film.jpg"
    watch = WATCH.model_copy(update={"title": "<Test> & Film"})
    with patch("suscine.mail.smtplib.SMTP") as smtp:
        result = change_alert(tmp_path / "alerts.db", "POST", "", watch, mail, 8080, poster)
        message = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
    plain = message.get_body(preferencelist=("plain",)).get_content()
    html = message.get_body(preferencelist=("html",)).get_content()
    challenge = plain.split("&confirmar=")[1].split()[0]
    manage = f"http://127.0.0.1:8080/#alerta={result['token']}"
    assert f'href="{manage}&amp;confirmar={challenge}"' in html
    assert f'href="{manage}"' in html
    assert "&lt;Test&gt; &amp; Film" in html and "<Test>" not in html
    assert poster in html


def test_grouped_delivery_retry_and_private_links(tmp_path):
    database = tmp_path / "test.db"
    path = database.with_suffix(".subscriptions.db")
    mail = Mock()
    capture(database)
    recipients = [WATCH.email, "second@example.cl"]
    for email in recipients:
        change_alert(path, "POST", "", WATCH.model_copy(update={"email": email}), mail)
        challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
        assert change_alert(path, "CONFIRM", challenge, None)
    mail.reset_mock()

    hours = [f"{hour:02}:00" for hour in range(1, 22)]
    capture(database, *hours)
    assert notify(database, 8080, verified=set()) == 0
    assert notify(database, 8080) == 2
    mail.send.side_effect = [None, OSError()]
    with pytest.raises(OSError):
        notify(database, 8080, mail)
    assert notify(database, 8080) == 1
    mail.send.side_effect = None
    assert notify(database, 8080, mail) == 1
    assert notify(database, 8080, mail) == 0
    assert [call.args[0] for call in mail.send.call_args_list] == recipients + [recipients[1]]
    for call in [mail.send.call_args_list[0], mail.send.call_args_list[-1]]:
        email, subject, body = call.args
        assert subject == "Suscine · 21 nuevas funciones"
        html = call.kwargs["html"]
        for content in (body, html):
            assert " · ".join(hours) in content
            assert content.count("La Reina") == 1
        alias = body.split("#alerta=")[1].strip()
        assert html.count(alias) == 1
        assert change_alert(path, "GET", alias, None)["email"] == email

    capture(database, *hours, "22:00")
    assert notify(database, 8080, mail) == 2
    _, subject, body = mail.send.call_args.args
    assert subject == "Suscine · Nueva función"
    assert "22:00" in body and "21:00" not in body


def test_schedule_keeps_dates_cinemas_and_formats_separate():
    from suscine.notify import schedule_text

    def screening(day, cinema, language, fmt, hour):
        return dict(local_date=day, cinema=cinema, language=language, format=fmt, local_time=hour)

    events = [
        screening("2026-12-24", "Norte", "Español", None, "12:00"),
        screening("2026-12-23", "Sur", "Subtitulada", "3D", "20:00"),
        screening("2026-12-23", "Sur", "Subtitulada", "2D", "20:00"),
        screening("2026-12-23", "Sur", "Subtitulada", "3D", "13:00"),
        screening("2026-12-23", "Norte", "Español", "3D", "19:00"),
    ]
    assert schedule_text(events) == (
        "23-12-2026 · Norte\nEspañol · 3D\n19:00\n\n"
        "23-12-2026 · Sur\nSubtitulada · 2D\n20:00\n\n"
        "23-12-2026 · Sur\nSubtitulada · 3D\n13:00 · 20:00\n\n"
        "24-12-2026 · Norte\nEspañol\n12:00"
    )


def test_cleanup_preserves_active_links_and_venue_coverage(tmp_path):
    from suscine.maintenance import cleanup
    from suscine.storage import monitored_venues, read_schedules

    database = tmp_path / "test.db"
    path = database.with_suffix(".subscriptions.db")
    mail = Mock()
    alert = change_alert(path, "POST", "", WATCH, mail)
    challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
    assert change_alert(path, "CONFIRM", challenge, None)
    capture(database)
    capture(database, "13:00", "14:00")
    assert notify(database, 8080, mail) == 1
    alias = mail.send.call_args.args[2].split("#alerta=")[1].strip()
    now = datetime.now(UTC) + timedelta(days=35)
    preview = cleanup(database, now)
    assert preview["deliveries"] == 1 and preview["events"] == 2
    assert preview["schedules"] == 1 and preview["subscriptions"] == 0
    assert len(read_schedules(database)) == 1
    assert cleanup(database, now, apply=True) == preview | {"mode": "apply"}
    assert read_schedules(database) == []
    assert monitored_venues(database)["cinepolis"] == {"La Reina"}
    assert change_alert(path, "GET", alias, None)["email"] == WATCH.email
    assert cleanup(database, now)["deliveries"] == 0
    assert change_alert(path, "DELETE", alert["token"], None)
    assert cleanup(database, now, apply=True)["deliveries"] == 1
    assert cleanup(database, now)["deliveries"] == 0


def test_cleanup_expired_confirmation_and_santiago_cutoff(tmp_path):
    from suscine.maintenance import cleanup

    database = tmp_path / "test.db"
    path = database.with_suffix(".subscriptions.db")
    now = datetime.now(UTC) + timedelta(days=3)
    mail = Mock()
    pending = change_alert(path, "POST", "", WATCH, mail)
    day = (now.date() - timedelta(days=31)).isoformat()
    dated = WATCH.model_copy(update={"mode": "one", "start": day, "to": day})
    token = change_alert(path, "POST", "", dated, mail)["token"]
    challenge = mail.send.call_args.args[2].split("&confirmar=")[1].split()[0]
    assert change_alert(path, "CONFIRM", challenge, None)
    # 01:00 UTC is still the previous day in Santiago.
    early = now.replace(hour=1)
    assert cleanup(database, early, apply=True)["subscriptions"] == 1
    assert change_alert(path, "GET", pending["token"], None) is None
    assert change_alert(path, "GET", token, None)
    assert cleanup(database, now.replace(hour=12), apply=True)["subscriptions"] == 1
    assert not change_alert(path, "GET", token, None)
    assert not database.exists()


def test_cloud_viewer_private_links(tmp_path, monkeypatch, capsys):
    import httpx

    from suscine.server import cloud_app

    database = tmp_path / "test.db"
    capture(database, "11:00")
    mail = Mock()
    monkeypatch.setenv("SUSCINE_PASSWORD", "local-only")
    monkeypatch.delenv("SUSCINE_PUBLIC_URL", raising=False)
    with pytest.raises(ValueError, match="SUSCINE_PUBLIC_URL"):
        cloud_app(database, [], mail)

    def client(sender=None):
        return httpx.Client(
            transport=httpx.WSGITransport(app=cloud_app(database, [], sender)),
            base_url="https://unexpected.example",
        )

    payload = WATCH.model_dump(by_alias=True)
    with client() as web:
        page = web.get("/")
        assert "const cloud = true" in page.text
        assert page.headers["referrer-policy"] == "no-referrer"
        assert page.headers["x-frame-options"] == "DENY"
        assert web.get("/api/schedules").status_code == 404
        assert web.post("/api/token").status_code == 404
        assert web.post("/subscriptions", json=payload).status_code == 403
        assert web.get("/subscriptions").status_code == 404
        assert web.options("/subscriptions").status_code == 405
        feed = web.get("/cartelera.json")
        assert feed.status_code == 200
        assert (
            web.get("/cartelera.json", headers={"If-None-Match": feed.headers["etag"]}).status_code
            == 304
        )

    monkeypatch.setenv("SUSCINE_PUBLIC_URL", "https://alerts.example")
    with client(mail) as web:
        created = web.post("/subscriptions", json=payload)
        assert created.status_code == 201
        token = created.json()["token"]
        body = mail.send.call_args.args[2]
        assert f"https://alerts.example/#alerta={token}" in body
        challenge = body.split("&confirmar=")[1].split()[0]
        assert challenge not in created.text

    with client() as web:
        headers = {"X-Subscription-Token": token}
        confirmation = {"X-Subscription-Token": challenge}
        assert web.get("/subscriptions", headers=confirmation).status_code == 404
        assert web.post("/subscriptions/confirm", headers=headers).status_code == 404
        assert web.post("/subscriptions/confirm", headers=confirmation).status_code == 200
        assert web.post("/subscriptions/confirm", headers=confirmation).status_code == 404
        assert (
            web.delete("/subscriptions", headers={"X-Subscription-Token": "a" * 43}).status_code
            == 404
        )
        alert = web.get("/subscriptions", headers=headers)
        assert alert.headers["cache-control"] == "no-store"
        assert alert.json()["delivery"] == "active"
        assert WATCH.email not in web.get("/cartelera.json").text
        assert web.delete("/subscriptions", headers=headers).status_code == 200
        assert web.get("/subscriptions", headers=headers).status_code == 404
    logs = str(capsys.readouterr())
    assert all(value not in logs for value in (WATCH.email, token, challenge))
