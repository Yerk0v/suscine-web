"""Match saved showtime additions against verified subscriptions."""

import json
import secrets
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path

from suscine.browser import SANTIAGO
from suscine.mail import Mail, email_html, link
from suscine.storage import read_schedules
from suscine.subscriptions import Subscription, digest


def matches(watch: Subscription, event: dict) -> bool:
    return (
        watch.url == event["url"]
        and (watch.mode == "any" or watch.start <= event["local_date"] <= watch.to)
        and (watch.cinemas == [""] or event["cinema"] in watch.cinemas)
        and (not watch.language or watch.language == event["language"])
        and (not watch.format or watch.format == event["format"])
    )


def current_events(database: Path, now: datetime):
    # An added screening might have disappeared before the next delivery run.
    current = {
        (row["url"], row["cinema"], row["date"], *screening): row["poster_url"]
        for row in read_schedules(database)
        for screening in row["times"] or []
    }
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for payload, observed in db.execute("SELECT payload, observed FROM events"):
            event = json.loads(payload)
            day, hour = event["local_date"], event["local_time"]
            start = datetime.fromisoformat(f"{day}T{hour}").replace(tzinfo=SANTIAGO)
            key = (event["url"], event["cinema"], day, hour, event["format"], event["language"])
            if start > now and key in current:
                event["poster_url"] = current[key]
                yield event, observed


def notify(
    database: Path,
    port: int,
    mail: Mail | None = None,
    *,
    verified: set[tuple[str, str, str]] | None = None,
) -> int:
    """Count emails by default. Serialize delivery claims across local runs."""
    path = database.with_suffix(".subscriptions.db")
    if not path.exists() or not database.exists():
        return 0
    count = 0
    mode = "rw" if mail else "ro"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='confirmations'"
        ).fetchone():
            return 0  # Older databases contain only unverified local subscriptions.
        db.execute("PRAGMA foreign_keys=ON")
        events = [
            (event, observed)
            for event, observed in current_events(database, datetime.now(UTC))
            if verified is None or (event["url"], event["cinema"], event["local_date"]) in verified
        ]
        if not events:
            return 0
        alerts = db.execute(
            "SELECT id, confirmed FROM confirmations WHERE confirmed IS NOT NULL "
            "ORDER BY confirmed, id"
        ).fetchall()
        seen = set()
        for key, confirmed in alerts:
            with db:
                if mail:
                    db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT email, preferences FROM subscriptions WHERE id=?", (key,)
                ).fetchone()
                if not row:
                    continue
                email, preferences = row
                watch = Subscription(email=email, **json.loads(preferences))
                recipient = digest(email.casefold())
                pending = []
                for event, observed in events:
                    if confirmed > observed or not matches(watch, event):
                        continue
                    pair = (event["event_id"], recipient)
                    # Preview has no delivery rows for earlier alerts in this run.
                    if (
                        pair in seen
                        or db.execute(
                            "SELECT 1 FROM deliveries WHERE event=? AND recipient=?", pair
                        ).fetchone()
                    ):
                        continue
                    seen.add(pair)
                    pending.append(event)
                if not pending:
                    continue
                if mail:
                    token = secrets.token_urlsafe(32)
                    send_showtimes(mail, watch, pending, link(port, token))
                    # One unique management link per email, one receipt per screening.
                    db.executemany(
                        "INSERT INTO deliveries(event,recipient,management,id) VALUES(?,?,?,?)",
                        (
                            (event["event_id"], recipient, digest(token) if i == 0 else None, key)
                            for i, event in enumerate(pending)
                        ),
                    )
                count += 1
    return count


def schedule_text(events: list[dict]) -> str:
    groups = {}
    for event in events:
        key = (event["local_date"], event["cinema"], event["language"], event["format"] or "")
        groups.setdefault(key, []).append(event["local_time"])

    sections = []
    for (day, cinema, language, fmt), times in sorted(groups.items()):
        details = " · ".join(filter(None, [language, fmt]))
        sections.append(
            f"{date.fromisoformat(day):%d-%m-%Y} · {cinema}\n{details}\n{' · '.join(sorted(times))}"
        )
    return "\n\n".join(sections)


def send_showtimes(mail: Mail, watch: Subscription, events: list[dict], manage: str) -> None:
    title = events[0]["movie"] or watch.title
    heading = "Nueva función" if len(events) == 1 else f"{len(events)} nuevas funciones"
    chain = "Cinépolis" if watch.chain == "cinepolis" else "Cinemark"
    details = f"{chain}\n\n{schedule_text(events)}"
    mail.send(
        watch.email,
        f"Suscine · {heading}",
        f"{title}\n{details}\n\nHorarios en hora de Santiago.\n\n"
        f"Edita o cancela esta alerta:\n{manage}",
        html=email_html(
            title, details, manage, heading=heading, poster=events[0].get("poster_url")
        ),
    )
