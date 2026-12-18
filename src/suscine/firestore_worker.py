"""Transactional collection lease and persistent chain policies."""

import json
from datetime import timedelta
from uuid import uuid4

from google.cloud import firestore

from suscine.limits import WorkerState, WorkerUnavailable

LEASE_DURATION = timedelta(minutes=5)


class WorkerLease:
    def __init__(self, client: firestore.Client, namespace: str):
        self.client = client
        self.ref = (
            client.collection("runs")
            .document(namespace)
            .collection("worker_state")
            .document("collector")
        )
        self.owner = uuid4().hex

    def load(self) -> WorkerState:
        data = self.ref.get().to_dict() or {}
        if "state" not in data:
            return WorkerState()
        return WorkerState.model_validate_json(json.dumps(data["state"]), strict=True)

    def acquire(self) -> bool:
        @firestore.transactional
        def take(tx):
            snapshot = self.ref.get(transaction=tx)
            data = snapshot.to_dict() or {}
            if data.get("owner") and data["expires"] > snapshot.read_time:
                return False
            tx.set(
                self.ref,
                {"owner": self.owner, "expires": snapshot.read_time + LEASE_DURATION},
                merge=True,
            )
            return True

        return take(self.client.transaction())

    def check(self, tx):
        snapshot = self.ref.get(transaction=tx)
        data = snapshot.to_dict() or {}
        if data.get("owner") != self.owner or data["expires"] <= snapshot.read_time:
            raise WorkerUnavailable("Collection lease lost")
        return snapshot.read_time

    def renew(self, state: WorkerState | None = None) -> None:
        @firestore.transactional
        def extend(tx):
            updates = {"expires": self.check(tx) + LEASE_DURATION}
            if state is not None:
                updates["state"] = state.model_dump(mode="json")
            tx.update(self.ref, updates)

        extend(self.client.transaction())

    def release(self) -> None:
        @firestore.transactional
        def finish(tx):
            data = self.ref.get(transaction=tx).to_dict() or {}
            if data.get("owner") == self.owner:
                tx.update(
                    self.ref, {"owner": firestore.DELETE_FIELD, "expires": firestore.DELETE_FIELD}
                )

        finish(self.client.transaction())
