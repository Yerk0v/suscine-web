"""Firestore delivery claims."""

from contextlib import contextmanager
from copy import copy
from datetime import datetime, timedelta
from uuid import uuid4

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from suscine.firestore import FirestoreSchedules, storage_errors
from suscine.firestore_subscriptions import FirestoreSubscriptions
from suscine.firestore_worker import WorkerLease
from suscine.limits import WorkerState, WorkerUnavailable
from suscine.subscriptions import Subscription, digest, now_utc

CLAIM_DURATION = timedelta(minutes=5)


class FirestoreStore(FirestoreSchedules):
    """Combine schedule and subscription storage in one namespace."""

    def __init__(self, client: firestore.Client, namespace: str):
        super().__init__(client, namespace)
        self.namespace = namespace
        self.alerts = FirestoreSubscriptions(client, namespace)
        self.receipts = client.collection("runs").document(namespace).collection("deliveries")

    @contextmanager
    def worker_session(self):
        # Keep ownership local to this cycle even when callers share one store.
        worker = copy(self)
        worker.lease = WorkerLease(self.client, self.namespace)
        with storage_errors():
            if not worker.lease.acquire():
                yield None
                return
            try:
                yield worker
            finally:
                worker.lease.release()

    @storage_errors()
    def load_worker_state(self) -> WorkerState:
        return WorkerLease(self.client, self.namespace).load()

    def renew_worker_lease(self) -> None:
        self._renew(None)

    def save_worker_state(self, state: WorkerState) -> None:
        self._renew(state)

    def _renew(self, state):
        if not self.lease:
            raise WorkerUnavailable("Worker session required")
        try:
            with storage_errors():
                self.lease.renew(state)
        except OSError as exc:
            raise WorkerUnavailable("Cannot renew collection lease") from exc

    def change_alert(self, method, token, watch, mail=None, port=8000, poster=None):
        return self.alerts.change_alert(method, token, watch, mail, port, poster)

    def confirmed_alerts(self) -> list[Subscription]:
        return self.alerts.confirmed_alerts()

    def saved_venues(self) -> dict[str, list[str]]:
        return {chain: sorted(names) for chain, names in self.monitored_venues().items()}

    def monitored_venues(self) -> dict[str, set[str]]:
        venues = {"cinemark": set(), "cinepolis": set()}
        for row in self.read_schedules():
            venues[row["chain"]].add(row["cinema"])
        return venues

    @contextmanager
    def deliveries(self, *, preview: bool):
        with storage_errors():
            yield FirestoreDeliveries(self, preview)


class FirestoreDeliveries:
    def __init__(self, store: FirestoreStore, preview: bool):
        self.store = store
        self.preview = preview
        self.revision = store.catalog_revision()
        self.snapshots = {}

    def confirmations(self) -> list[tuple[str, datetime]]:
        query = self.store.alerts.subscriptions.where(
            filter=FieldFilter("delivery", "==", "active")
        )
        # Reuse this pass's query results for matching. Claims still validate the version.
        self.snapshots = {doc.id: doc for doc in query.stream()}
        rows = [(key, doc.get("confirmed")) for key, doc in self.snapshots.items()]
        return sorted(rows, key=lambda row: (row[1], row[0]))

    @contextmanager
    def alert(self, key: str):
        self.snapshot = self.snapshots.pop(key, None)
        if self.snapshot is None:
            self.snapshot = self.store.alerts.subscriptions.document(key).get()
        self.owner = uuid4().hex
        self.reserved = []
        if not self.snapshot.exists or self.snapshot.get("delivery") != "active":
            yield None
            return
        try:
            yield Subscription.model_validate(self.snapshot.get("watch"))
        except Exception:
            if self.reserved:
                self._finish(self.reserved, management=None)
            raise

    def claim(self, recipient: str, events: list[str]) -> set[str]:
        refs = {
            event: self.store.receipts.document(digest(f"{event}:{recipient}")) for event in events
        }

        @firestore.transactional
        def reserve(tx):
            rows = {doc.id: doc.to_dict() for doc in tx.get_all(list(refs.values()))}
            now = now_utc()
            available = set()
            for event, ref in refs.items():
                row = rows.get(ref.id)
                if row and (row.get("sent") or row["expires"] > now):
                    continue
                available.add(event)
            if not available:
                return set()

            # An edit, cancellation or schedule refresh invalidates the earlier match.
            if self.store.lease:
                self.store.lease.check(tx)
            current = self.snapshot.reference.get(transaction=tx)
            catalog = self.store.catalog.get(transaction=tx)
            if (
                current.update_time != self.snapshot.update_time
                or catalog.update_time != self.revision
            ):
                return set()
            if not self.preview:
                for event in available:
                    tx.set(refs[event], {"owner": self.owner, "expires": now + CLAIM_DURATION})
            return available

        available = reserve(self.store.client.transaction())
        if not self.preview:
            self.reserved = [refs[event] for event in available]
        return available

    def record(self, key: str, recipient: str, events: list[str], management: str) -> None:
        # SMTP succeeded. If finalization fails, retain claims until expiry.
        reserved, self.reserved = self.reserved, []
        expected = {digest(f"{event}:{recipient}") for event in events}
        if not reserved or key != self.snapshot.id or {ref.id for ref in reserved} != expected:
            raise ValueError("Receipts must match the current delivery claim")
        self._finish(reserved, management)

    def _finish(self, refs, management):
        @firestore.transactional
        def finish(tx):
            rows = list(tx.get_all(refs))
            owned = [
                doc.reference
                for doc in rows
                if doc.exists and doc.to_dict().get("owner") == self.owner
            ]
            if management is None:
                for ref in owned:
                    tx.delete(ref)
                return
            if len(owned) != len(refs):
                raise OSError("Delivery claim lost")
            for ref in owned:
                tx.set(ref, {"sent": firestore.SERVER_TIMESTAMP})
            alias = self.store.alerts.aliases.document(management)
            tx.create(alias, {"id": self.snapshot.id})

        finish(self.store.client.transaction())
