"""Select storage explicitly and share one client for the command lifetime."""

import argparse
import os
import re
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from suscine.repository import Repository, repository_for
from suscine.storage import DEFAULT_DB


def enabled_chains() -> set[str]:
    """Local runs support both chains unless explicitly configured."""
    enabled = set()
    for chain in ("cinemark", "cinepolis"):
        name = f"SUSCINE_ENABLE_{chain.upper()}"
        value = os.getenv(name, "true").lower()
        if value not in {"true", "false"}:
            raise ValueError(f"{name} must be true or false")
        if value == "true":
            enabled.add(chain)
    return enabled


def storage_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--db", type=Path, default=DEFAULT_DB)
    group.add_argument("--firestore-project", metavar="PROJECT_ID", help="Use Firestore Native")


@contextmanager
def open_store(args: argparse.Namespace) -> Iterator[Repository]:
    project = args.firestore_project
    if project is None:
        yield repository_for(args.db.resolve())
        return

    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
        raise ValueError("Expected a Google Cloud project ID")
    if (project == "demo-suscine") != ("FIRESTORE_EMULATOR_HOST" in os.environ):
        raise ValueError("Use demo-suscine only with a local FIRESTORE_EMULATOR_HOST")

    try:
        from google.auth.exceptions import GoogleAuthError
        from google.cloud import firestore

        from suscine.firestore import emulator_client
        from suscine.firestore_delivery import FirestoreStore
    except ImportError as exc:
        raise OSError("Install Firestore support with uv run --extra firestore") from exc

    demo = project == "demo-suscine"
    try:
        client = emulator_client() if demo else firestore.Client(project=project)
    except GoogleAuthError as exc:
        raise OSError("Firestore credentials unavailable") from exc
    with closing(client):
        yield FirestoreStore(client, "demo" if demo else "production")
