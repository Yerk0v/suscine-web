"""Match saved showtime additions against verified subscriptions."""

import json
import secrets
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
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
    """Count matches by default. Serialize delivery claims across local runs."""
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
        for event, observed in current_events(database, datetime.now(UTC)):
            scope = (event["url"], event["cinema"], event["local_date"])
            if verified is not None and scope not in verified:
                continue
            seen = set()
            candidates = db.execute(
                "SELECT id FROM confirmations WHERE confirmed <= ? ORDER BY confirmed",
                (observed,),
            ).fetchall()
            for (key,) in candidates:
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
                    if recipient in seen or not matches(watch, event):
                        continue
                    seen.add(recipient)
                    pair = (event["event_id"], recipient)
                    if db.execute(
                        "SELECT 1 FROM deliveries WHERE event=? AND recipient=?", pair
                    ).fetchone():
                        continue
                    if mail:
                        token = secrets.token_urlsafe(32)
                        send_showtime(mail, watch, event, link(port, token))
                        db.execute(
                            "INSERT INTO deliveries VALUES(?,?,?,?)", (*pair, digest(token), key)
                        )
                    count += 1
    return count


def send_showtime(mail: Mail, watch: Subscription, event: dict, manage: str) -> None:
    details = " · ".join(filter(None, [event["language"], event["format"]]))
    chain = "Cinépolis" if watch.chain == "cinepolis" else "Cinemark"
    mail.send(
        watch.email,
        "Suscine · Nueva función",
        f"{event['movie']}\n{chain} · {event['cinema']}\n"
        f"{event['local_date']} a las {event['local_time']} "
        f"(hora de Chile)\n{details}\n\n"
        f"Edita o cancela esta alerta:\n{manage}",
        html=email_html(
            event["movie"] or watch.title,
            f"{chain} · {event['cinema']}\n"
            f"{event['local_date']} a las {event['local_time']}\n{details}",
            manage,
            poster=event.get("poster_url") if watch.chain == "cinepolis" else None,
        ),
    )
