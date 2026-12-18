"""Storage operations used by the viewer, collectors and notification worker."""

from collections.abc import Iterator
from contextlib import AbstractContextManager
from datetime import date, datetime
from pathlib import Path
from typing import Protocol

from suscine.limits import WorkerState
from suscine.mail import Mail
from suscine.subscriptions import Subscription


class Deliveries(Protocol):
    """One delivery pass. Each alert has its own commit or rollback boundary."""

    def confirmations(self) -> list[tuple[str, datetime]]:
        """Return alert IDs and confirmation times, earliest first."""
        ...

    def alert(self, key: str) -> AbstractContextManager[Subscription | None]:
        """Recheck the alert and release failed claims on exit."""
        ...

    def claim(self, recipient: str, events: list[str]) -> set[str]:
        """Reserve eligible event IDs for this alert. Preview only checks availability."""
        ...

    def record(self, key: str, recipient: str, events: list[str], management: str) -> None:
        """Record one private link and a receipt per event. Inputs are IDs and digests."""
        ...


class Repository(Protocol):
    """Backends report unavailable storage as OSError and invalid data as ValueError."""

    def check_ready(self) -> None: ...
    def catalog_revision(self) -> object | None:
        """Return a comparable revision, or None to skip caching."""
        ...

    def has_schedules(self) -> bool: ...
    def read_schedules(self) -> list[dict]: ...
    def saved_venues(self) -> dict[str, list[str]]: ...
    def monitored_venues(self) -> dict[str, set[str]]: ...

    def save_capture(self, cinema: str, day: date, observed: datetime, movies: dict) -> dict:
        """Commit verified baselines and new event IDs atomically."""
        ...

    def change_alert(
        self,
        method: str,
        token: str,
        watch: Subscription | None,
        mail: Mail | None = None,
        port: int = 8000,
        poster: str | None = None,
    ) -> dict | None: ...

    def confirmed_alerts(self) -> list[Subscription]: ...
    def events(self) -> Iterator[tuple[dict, datetime]]: ...
    def deliveries(self, *, preview: bool) -> AbstractContextManager[Deliveries | None]: ...
    def worker_session(self) -> AbstractContextManager["Repository | None"]:
        """Yield a scoped worker or None if another collector owns the lease."""
        ...

    def renew_worker_lease(self) -> None: ...
    def load_worker_state(self) -> WorkerState: ...
    def save_worker_state(self, state: WorkerState) -> None: ...


def repository_for(source: Path | Repository) -> Repository:
    """Preserve the local Path entry points and allow an injected backend."""
    if isinstance(source, Path):
        from suscine.local import LocalRepository

        return LocalRepository(source)
    return source
