"""Synthetic, loopback-only exercise. Run with uv run python tests/test_load.py --full."""

import argparse
import json
import math
import os
import resource
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest

from suscine.browser import SANTIAGO
from suscine.local import LocalRepository
from suscine.notify import notify
from suscine.server import local_server
from suscine.subscriptions import Subscription
from suscine.worker import plan


class Inbox:
    """Only retain confirmation challenges until used and count simulated digests."""

    def __init__(self):
        self.challenge = None
        self.count = 0

    def send(self, recipient, subject, body, *, html):
        if "&confirmar=" in body:
            self.challenge = body.split("&confirmar=")[1].split()[0]
        else:
            assert "19:00" in body and "19:00" in html
            self.count += 1


def seed_alerts(database, now, size, mail):
    # Simulate registrations over time, keeping the real hourly limits enabled.
    with patch("suscine.subscriptions.datetime") as clock:
        for index in range(size):
            clock.now.return_value = now - timedelta(minutes=3 * (size - index))
            venue, film = divmod(index, 50)
            cinema = venue % 60
            day = now.astimezone(SANTIAGO).date() + timedelta(days=1 + venue // 60)
            chain = "cinepolis" if cinema % 2 else "cinemark"
            url = movie_url(cinema, film)
            alert = Subscription.model_validate(
                {
                    "email": f"viewer-{index % (size // 10)}@example.com",
                    "chain": chain,
                    "url": url,
                    "title": f"Movie {film}",
                    "mode": "one",
                    "from": str(day),
                    "to": str(day),
                    "cinemas": [f"Cinema {cinema}"],
                    "language": "",
                    "format": "",
                }
            )
            database.change_alert("POST", "", alert, mail)
            confirmed = database.change_alert("CONFIRM", mail.challenge, None)
            assert confirmed
            mail.challenge = None


def movie_url(cinema, film):
    prefix = "https://cinepolis.com/cl#" if cinema % 2 else "https://www.cinemark.cl/pelicula/"
    return f"{prefix}movie-{film}"


def collect(database, now, size, step):
    """One added showtime per scope, then remove and restore it to replay the same event."""
    events = 0
    for venue in range(size // 50):
        cinema = venue % 60
        name = f"Cinema {cinema}"
        day = now.astimezone(SANTIAGO).date() + timedelta(days=1 + venue // 60)
        rows = [
            dict(
                cinema=name,
                local_date=str(day),
                local_time=f"{hour}:00",
                timezone="America/Santiago",
                language="Español",
                format="2D",
            )
            for hour in range(10, 19 + step % 2)
        ]
        movies = {}
        for film in range(50):
            movie = dict(title=f"Movie {film}", status="observed", screenings=rows)
            if cinema % 2:
                movie["cinema_id"] = f"cinema-{cinema}"
            movies[movie_url(cinema, film)] = movie
        result = database.save_capture(name, day, now + timedelta(seconds=step), movies)
        assert not result["skipped"]
        events += len(result["events"])
    return events


def measure_catalog(database, size, viewers):
    start = Barrier(viewers)
    with local_server(database, 0, None, []) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{server.server_port}", timeout=180, trust_env=False
            ) as client:
                before = perf_counter()
                response = client.get("/cartelera.json")
                response.raise_for_status()
                cold = perf_counter() - before
                screenings = sum(len(row["times"]) for row in response.json())
                assert screenings == size * 10

                def refresh(_):
                    start.wait(timeout=30)
                    before = perf_counter()
                    result = client.get(
                        "/cartelera.json", headers={"If-None-Match": response.headers["etag"]}
                    )
                    assert result.status_code == 304 and not result.content
                    return perf_counter() - before

                with ThreadPoolExecutor(max_workers=viewers) as pool:
                    times = sorted(pool.map(refresh, range(viewers)))
        finally:
            server.shutdown()
            thread.join()
    return {
        "screenings": screenings,
        "catalog_bytes": len(response.content),
        "cold_seconds": round(cold, 3),
        "viewers": viewers,
        "refresh_p95_seconds": round(times[math.ceil(viewers * 0.95) - 1], 3),
    }


def benchmark(directory: Path, size: int, viewers: int):
    report = run_profile(LocalRepository(directory / "benchmark.db"), size, viewers)
    report["database_bytes"] = sum(path.stat().st_size for path in directory.glob("*.db"))
    return report


def firestore_benchmark(size: int, viewers: int):
    from suscine.firestore import emulator_client
    from suscine.firestore_delivery import FirestoreStore

    client = emulator_client()
    try:
        store = FirestoreStore(client, uuid4().hex)
        # Observe this disposable client's SDK calls only. Count missing lookups too.
        api = client._firestore_api
        counts = Counter()
        get, query, commit = api.batch_get_documents, api.run_query, api.commit

        def counted_get(**kwargs):
            for row in get(**kwargs):
                counts["lookups"] += 1
                yield row

        def counted_query(**kwargs):
            for row in query(**kwargs):
                if row.document.name:
                    counts["query_documents"] += 1
                yield row

        def counted_commit(**kwargs):
            result = commit(**kwargs)
            counts["writes"] += len(result.write_results)
            return result

        with (
            patch.object(api, "batch_get_documents", counted_get),
            patch.object(api, "run_query", counted_query),
            patch.object(api, "commit", counted_commit),
        ):
            report = run_profile(store, size, viewers, counts)
        report["operations"] = dict(counts)
        return report
    finally:
        client.close()


def run_profile(database, size: int, viewers: int, counts=None):
    now = datetime.now(UTC)
    mail = Inbox()
    report = {"alerts": size, "recipients": size // 10}
    started = perf_counter()

    def timed(label, fn, *args):
        start_counts = counts.copy() if counts is not None else None
        before = perf_counter()
        result = fn(*args)
        report[label + "_seconds"] = round(perf_counter() - before, 3)
        if counts is not None:
            report[label + "_operations"] = dict(counts - start_counts)
        print(label, report[label + "_seconds"], file=sys.stderr, flush=True)
        return result

    timed("registration", seed_alerts, database, now, size, mail)
    jobs = timed("plan", plan, database, now.astimezone(SANTIAGO).date(), 7)
    report["lookups"] = len(jobs)
    assert len(jobs) == size // 2 + size // 100
    baseline = timed("baseline", collect, database, now, size, 0)
    added = timed("additions", collect, database, now, size, 1)
    assert baseline == 0 and added == size
    sent = timed("delivery", notify, database, 8000, mail)
    assert sent == mail.count == size
    timed("removal", collect, database, now, size, 2)
    replay = timed("reappearance", collect, database, now, size, 3)
    duplicates = timed("repeat_delivery", notify, database, 8000, mail)
    assert replay == duplicates == 0 and mail.count == size
    report.update(events=added, simulated_emails=sent, duplicate_emails=duplicates)
    report.update(timed("catalog", measure_catalog, database, size, viewers))
    report["elapsed_seconds"] = round(perf_counter() - started, 3)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report["peak_mib"] = round(peak / (1024**2 if sys.platform == "darwin" else 1024), 1)
    return report


def test_small_benchmark(tmp_path):
    report = benchmark(tmp_path, 100, 2)
    assert report["screenings"] == 1000
    assert report["duplicate_emails"] == 0


@pytest.mark.skipif(os.getenv("SUSCINE_TEST_FIRESTORE") != "1", reason="Requires the emulator")
def test_firestore_benchmark():
    report = firestore_benchmark(100, 2)
    assert report["screenings"] == 1000
    assert report["duplicate_emails"] == 0
    assert report["delivery_operations"]["writes"] > 0
    # One receipt lookup per replayed event plus two catalog revision reads.
    assert report["repeat_delivery_operations"]["lookups"] <= report["events"] + 2
    assert report["delivery_operations"]["lookups"] <= 4 * report["events"] + 2
    assert report["repeat_delivery_operations"].get("writes", 0) == 0
    assert report["catalog_operations"]["query_documents"] == 100
    assert report["catalog_operations"]["lookups"] >= 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firestore", action="store_true", help="Use the loopback emulator")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--viewers", type=int, choices=range(1, 51), default=2)
    args = parser.parse_args()
    size = 10000 if args.full else 100
    if args.firestore:
        result = firestore_benchmark(size, args.viewers)
    else:
        with TemporaryDirectory(prefix="suscine-load-") as directory:
            result = benchmark(Path(directory), size, args.viewers)
    print(json.dumps(result, indent=2))
