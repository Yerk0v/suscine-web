"""Run shared storage tests against a fresh namespace per emulator test."""

import os
from uuid import uuid4

import pytest

from suscine.local import LocalRepository


@pytest.fixture(
    params=["sqlite", "firestore"] if os.getenv("SUSCINE_TEST_FIRESTORE") == "1" else ["sqlite"]
)
def alert_store(request, tmp_path):
    if request.param == "sqlite":
        return LocalRepository(tmp_path / "alerts.db")
    return request.getfixturevalue("firestore_store")


@pytest.fixture
def firestore_store():
    if os.getenv("SUSCINE_TEST_FIRESTORE") != "1":
        pytest.skip("Requires the local Firestore emulator")
    from suscine.firestore import emulator_client
    from suscine.firestore_delivery import FirestoreStore

    client = emulator_client()
    try:
        yield FirestoreStore(client, uuid4().hex)
    finally:
        client.close()
