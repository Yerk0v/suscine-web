"""Firestore schedule storage."""

import hashlib
import json
import os
import random
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime

from google.api_core.exceptions import Aborted, GoogleAPICallError, RetryError
from google.auth.credentials import AnonymousCredentials
from google.auth.exceptions import GoogleAuthError
from google.cloud import firestore

from suscine.diff import venue_key
from suscine.firestore_worker import WorkerLease
from suscine.storage import prepare_capture, schedule_record


def emulator_client() -> firestore.Client:
    host = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
    if not re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", host) or int(host.split(":")[1]) > 65535:
        raise ValueError("Expected a local Firestore emulator at 127.0.0.1:PORT")
    return firestore.Client(project="demo-suscine", credentials=AnonymousCredentials())


@contextmanager
def storage_errors():
    try:
        yield
    except (GoogleAPICallError, RetryError, GoogleAuthError) as exc:
        raise OSError("Firestore unavailable") from exc


def run_transaction(client, operation, *args, retry_aborted=True):
    """Retry one confirmed abort in a fresh transaction. Keep SMTP outside."""
    for attempt in range(2):
        try:
            return firestore.transactional(operation)(client.transaction(), *args)
        except (Aborted, ValueError) as exc:
            # The SDK wraps exhausted commit attempts in ValueError.
            if not isinstance(exc, Aborted) and not isinstance(exc.__cause__, Aborted):
                raise
            if not retry_aborted or attempt:
                raise OSError("Firestore transaction aborted") from exc
            time.sleep(random.uniform(0.05, 0.2))


class FirestoreSchedules:
    def __init__(self, client: firestore.Client, namespace: str):
        self.client = client
        self.lease: WorkerLease | None = None
        root = client.collection("runs").document(namespace)
        self.schedules = root.collection("schedules")
        self.additions = root.collection("events")
        self.catalog = root.collection("catalog").document("current")

    @storage_errors()
    def check_ready(self) -> None:
        self.catalog.get(timeout=2, retry=None)

    @storage_errors()
    def catalog_revision(self):
        snapshot = self.catalog.get()
        return snapshot.update_time if snapshot.exists else False

    def has_schedules(self) -> bool:
        return bool(self.catalog_revision())

    @storage_errors()
    def save_capture(self, cinema: str, day: date, observed: datetime, movies: dict) -> dict:
        venue = venue_key(cinema, movies)
        stamp = observed.astimezone(UTC).isoformat()
        refs = {}
        for url in movies:
            key = json.dumps([venue, day.isoformat(), url]).encode()
            refs[url] = self.schedules.document(hashlib.sha256(key).hexdigest())

        @firestore.transactional
        def commit(transaction):
            if self.lease:
                self.lease.check(transaction)
            stored = {}
            if refs:
                for snapshot in transaction.get_all(list(refs.values())):
                    if snapshot.exists:
                        row = snapshot.to_dict()
                        stored[row["url"]] = row["observed"], row["movie"]
            result, updates = prepare_capture(cinema, day, observed, movies, stored)
            if not updates:
                return result

            # Finish all reads before writes. A retry must recompute the entire diff.
            events = {event["event_id"]: event for event in result["events"]}
            if events:
                documents = [self.additions.document(key) for key in events]
                for snapshot in transaction.get_all(documents):
                    if snapshot.exists:
                        del events[snapshot.id]
            for url, movie in updates.items():
                transaction.set(
                    refs[url],
                    dict(venue=venue, day=day.isoformat(), url=url, observed=stamp, movie=movie),
                )
            for key, event in events.items():
                transaction.create(
                    self.additions.document(key), dict(payload=event, observed=stamp)
                )
            transaction.set(self.catalog, {"updated": firestore.SERVER_TIMESTAMP})
            result["events"] = list(events.values())
            return result

        return commit(self.client.transaction())

    @storage_errors()
    def read_schedules(self) -> list[dict]:
        rows = [doc.to_dict() for doc in self.schedules.stream()]
        rows.sort(key=lambda row: (row["day"], row["venue"], row["url"]))
        return [
            schedule_record(
                row["movie"].get("cinema", row["venue"]),
                date.fromisoformat(row["day"]),
                row["observed"],
                row["url"],
                row["movie"],
            )
            for row in rows
        ]

    def events(self) -> Iterator[tuple[dict, datetime]]:
        with storage_errors():
            for doc in self.additions.stream():
                row = doc.to_dict()
                yield row["payload"], datetime.fromisoformat(row["observed"])
