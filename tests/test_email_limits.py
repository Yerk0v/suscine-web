from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from suscine.mail import public_origin
from suscine.notify import send_showtimes
from suscine.subscriptions import ConfirmationLimit, Subscription, change_alert

WATCH = Subscription.model_validate(
    {
        "email": "test@example.cl",
        "chain": "cinemark",
        "title": "Example",
        "url": "https://www.cinemark.cl/pelicula/example",
        "mode": "any",
        "from": "",
        "to": "",
        "cinemas": [""],
        "language": "",
        "format": "",
    }
)


def test_confirmation_limit_survives_cancellation_and_expires(tmp_path):
    db = tmp_path / "alerts.db"
    mail = Mock()
    for _ in range(5):
        result = change_alert(db, "POST", "", WATCH, mail)
        assert change_alert(db, "DELETE", result["token"], None)
    with pytest.raises(ConfirmationLimit):
        change_alert(db, "POST", "", WATCH.model_copy(update={"email": "TEST@example.cl"}), mail)
    assert mail.send.call_count == 5
    other = WATCH.model_copy(update={"email": "other@example.cl"})
    assert change_alert(db, "POST", "", other, mail)
    with patch("suscine.subscriptions.datetime") as clock:
        clock.now.return_value = datetime.now(UTC) + timedelta(hours=1)
        assert change_alert(db, "POST", "", WATCH, mail)


def test_global_confirmation_limit_and_failed_sends(tmp_path):
    db = tmp_path / "alerts.db"
    mail = Mock()
    mail.send.side_effect = OSError()
    with pytest.raises(OSError):
        change_alert(db, "POST", "", WATCH, mail)
    mail.send.side_effect = None
    for index in range(30):
        watch = WATCH.model_copy(update={"email": f"person{index}@example.cl"})
        assert change_alert(db, "POST", "", watch, mail)
    with pytest.raises(ConfirmationLimit):
        change_alert(db, "POST", "", WATCH, mail)
    assert mail.send.call_count == 31
    assert change_alert(db, "POST", "", WATCH, None)


@pytest.mark.parametrize(
    "value",
    [
        "http://example.cl",
        "https://user@example.cl",
        "https://example.cl/path",
        "https://example.cl?secret=abc",
        "https://example.cl#alerta=abc",
        "https://example.cl\\host",
        "https://example.cl\n",
        "https://.example.cl",
    ],
)
def test_invalid_public_origin_is_rejected(monkeypatch, value):
    monkeypatch.setenv("SUSCINE_PUBLIC_URL", value)
    with pytest.raises(ValueError) as error:
        public_origin()
    assert value not in str(error.value)


def test_https_link_in_both_messages(tmp_path, monkeypatch):
    from suscine.mail import link

    monkeypatch.setenv("SUSCINE_PUBLIC_URL", "https://alerts.example.cl/")
    mail = Mock()
    change_alert(tmp_path / "alerts.db", "POST", "", WATCH, mail)
    event = dict(
        movie="Example",
        local_date="2026-12-18",
        local_time="13:00",
        cinema="North",
        language="Español",
        format="2D",
    )
    send_showtimes(mail, WATCH, [event], link(8000, "example"))
    assert mail.send.call_count == 2
    for message in mail.send.call_args_list:
        for body in (message.args[2], message.kwargs["html"]):
            assert "https://alerts.example.cl/#alerta=" in body
            assert "127.0.0.1" not in body and "computador" not in body


def test_confirmation_limit_http_response(tmp_path):
    from threading import Thread

    import httpx

    from suscine.server import local_server

    database = tmp_path / "test.db"
    mail = Mock()
    catalog = [{"title": WATCH.title, "url": WATCH.url}]
    with (
        patch("suscine.server.read_feed", return_value=catalog),
        local_server(database, 0, None, [], mail) as server,
    ):
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{server.server_port}", trust_env=False
            ) as client:
                for i in range(6):
                    response = client.post(
                        "/subscriptions",
                        json=WATCH.model_dump(by_alias=True) | {"cinemas": [f"Venue {i}"]},
                    )
                    if i < 5:
                        assert response.status_code == 201
                assert response.status_code == 429
                assert response.headers["Retry-After"] == "3600"
                assert mail.send.call_count == 5
        finally:
            server.shutdown()
            thread.join()
