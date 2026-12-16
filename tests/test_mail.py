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


def test_mail_delivery_and_cancellation(tmp_path):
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
    assert notify(database, 8080) == 2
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
