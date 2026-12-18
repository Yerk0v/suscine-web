"""Local repository backed by SQLite and the existing worker and venue files."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from suscine import storage, subscriptions
from suscine.limits import WorkerState
from suscine.mail import Mail
from suscine.subscriptions import Subscription
from suscine.venues import saved_venues


@contextmanager
def storage_errors():
    try:
        yield
    except sqlite3.Error as exc:
        raise OSError("Local storage unavailable") from exc


def file_revision(path: Path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@dataclass(frozen=True)
class LocalRepository:
    database: Path

    @property
    def alerts(self) -> Path:
        return self.database.with_suffix(".subscriptions.db")

    @storage_errors()
    def check_ready(self) -> None:
        if not self.database.parent.is_dir():
            raise OSError("Missing data directory")
        for path, query in [
            (self.database, "SELECT cinema, day, url, observed, movie FROM schedules LIMIT 1"),
            (self.alerts, "SELECT id, email, preferences FROM subscriptions LIMIT 1"),
        ]:
            if path.exists():
                uri = path.resolve().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
                    db.execute(query)

    def catalog_revision(self):
        if any(Path(str(self.database) + suffix).exists() for suffix in ("-journal", "-wal")):
            return None
        return file_revision(self.database), file_revision(self.database.with_name("picker.json"))

    def has_schedules(self) -> bool:
        return self.database.exists()

    @storage_errors()
    def read_schedules(self) -> list[dict]:
        return storage.read_schedules(self.database)

    def saved_venues(self) -> dict[str, list[str]]:
        return saved_venues(self.database.parent)

    @storage_errors()
    def monitored_venues(self) -> dict[str, set[str]]:
        if not self.has_schedules():
            return {"cinemark": set(), "cinepolis": set()}
        return storage.monitored_venues(self.database)

    @storage_errors()
    def save_capture(self, cinema: str, day: date, observed: datetime, movies: dict) -> dict:
        return storage.save_capture(self.database, cinema, day, observed, movies)

    @storage_errors()
    def change_alert(
        self,
        method: str,
        token: str,
        watch: Subscription | None,
        mail: Mail | None = None,
        port: int = 8000,
        poster: str | None = None,
    ) -> dict | None:
        return subscriptions.change_alert(self.alerts, method, token, watch, mail, port, poster)

    @storage_errors()
    def confirmed_alerts(self) -> list[Subscription]:
        return subscriptions.confirmed_alerts(self.alerts)

    def events(self) -> Iterator[tuple[dict, datetime]]:
        uri = self.database.resolve().as_uri() + "?mode=ro"
        with storage_errors(), closing(sqlite3.connect(uri, uri=True)) as db:
            for payload, observed in db.execute("SELECT payload, observed FROM events"):
                yield json.loads(payload), datetime.fromisoformat(observed)

    @contextmanager
    def deliveries(self, *, preview: bool) -> Iterator["LocalDeliveries | None"]:
        if not self.alerts.exists():
            yield None
            return
        mode = "ro" if preview else "rw"
        uri = self.alerts.resolve().as_uri() + "?mode=" + mode
        with storage_errors(), closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            yield LocalDeliveries(db, preview)

    @contextmanager
    def worker_session(self):
        # The local CLI holds its file lock across all cycles and sleep intervals.
        yield self

    def renew_worker_lease(self) -> None:
        pass

    def load_worker_state(self) -> WorkerState:
        return WorkerState.load(self.database)

    def save_worker_state(self, state: WorkerState) -> None:
        state.save(self.database)


@dataclass
class LocalDeliveries:
    db: sqlite3.Connection
    preview: bool

    def confirmations(self) -> list[tuple[str, datetime]]:
        if not self.db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='confirmations'"
        ).fetchone():
            return []
        rows = self.db.execute(
            "SELECT id, confirmed FROM confirmations WHERE confirmed IS NOT NULL "
            "ORDER BY confirmed, id"
        )
        return [(key, datetime.fromisoformat(stamp)) for key, stamp in rows]

    @contextmanager
    def alert(self, key: str) -> Iterator[Subscription | None]:
        with self.db:
            if not self.preview:
                self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute(
                "SELECT email, preferences FROM subscriptions WHERE id=?", (key,)
            ).fetchone()
            yield Subscription(email=row[0], **json.loads(row[1])) if row else None

    def claim(self, recipient: str, events: list[str]) -> set[str]:
        # BEGIN IMMEDIATE already excludes competing senders until the alert exits.
        return {event for event in events if not self._delivered(event, recipient)}

    def _delivered(self, event_id: str, recipient: str) -> bool:
        return (
            self.db.execute(
                "SELECT 1 FROM deliveries WHERE event=? AND recipient=?", (event_id, recipient)
            ).fetchone()
            is not None
        )

    def record(self, key: str, recipient: str, events: list[str], management: str) -> None:
        self.db.executemany(
            "INSERT INTO deliveries(event,recipient,management,id) VALUES(?,?,?,?)",
            (
                (event, recipient, management if i == 0 else None, key)
                for i, event in enumerate(events)
            ),
        )
