"""Match saved showtime additions against verified subscriptions."""

import secrets
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path

from suscine.browser import SANTIAGO
from suscine.mail import Mail, email_html, link
from suscine.repository import Repository, repository_for
from suscine.runtime import enabled_chains
from suscine.subscriptions import Subscription, digest


def matches(watch: Subscription, event: dict) -> bool:
    return (
        watch.url == event["url"]
        and (watch.mode == "any" or watch.start <= event["local_date"] <= watch.to)
        and (watch.cinemas == [""] or event["cinema"] in watch.cinemas)
        and (not watch.language or watch.language == event["language"])
        and (not watch.format or watch.format == event["format"])
    )


def current_events(store: Repository, now: datetime):
    # An added screening might have disappeared before the next delivery run.
    current = {
        (row["url"], row["cinema"], row["date"], *screening): row["poster_url"]
        for row in store.read_schedules()
        for screening in row["times"] or []
    }
    for event, observed in store.events():
        day, hour = event["local_date"], event["local_time"]
        start = datetime.fromisoformat(f"{day}T{hour}").replace(tzinfo=SANTIAGO)
        key = (event["url"], event["cinema"], day, hour, event["format"], event["language"])
        if start > now and key in current:
            event["poster_url"] = current[key]
            yield event, observed


def notify(
    database: Path | Repository,
    port: int,
    mail: Mail | None = None,
    *,
    verified: set[tuple[str, str, str]] | None = None,
) -> int:
    """Count emails by default. Reserve matching screenings before sending."""
    store = repository_for(database)
    if not store.has_schedules():
        return 0
    enabled = enabled_chains()
    count = 0
    with store.deliveries(preview=mail is None) as ledger:
        if ledger is None:
            return 0
        alerts = ledger.confirmations()
        if not alerts:
            return 0
        by_movie = defaultdict(list)
        for event, observed in current_events(store, datetime.now(UTC)):
            scope = (event["url"], event["cinema"], event["local_date"])
            if verified is None or scope in verified:
                by_movie[event["url"]].append((event, observed))
        if not by_movie:
            return 0
        seen = set()
        for key, confirmed in alerts:
            with ledger.alert(key) as watch:
                if watch is None or watch.chain not in enabled:
                    continue
                recipient = digest(watch.email.casefold())
                pending = []
                for event, observed in by_movie.get(watch.url, ()):
                    if confirmed > observed or not matches(watch, event):
                        continue
                    pair = (event["event_id"], recipient)
                    if pair in seen:
                        continue
                    pending.append(event)
                if not pending:
                    continue
                claimed = ledger.claim(recipient, [event["event_id"] for event in pending])
                # A stale alert must not suppress another matching alert for this recipient.
                seen.update((event_id, recipient) for event_id in claimed)
                pending = [event for event in pending if event["event_id"] in claimed]
                if not pending:
                    continue
                if mail:
                    token = secrets.token_urlsafe(32)
                    send_showtimes(mail, watch, pending, link(port, token))
                    ledger.record(
                        key, recipient, [event["event_id"] for event in pending], digest(token)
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
