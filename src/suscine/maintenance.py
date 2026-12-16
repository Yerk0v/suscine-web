"""Preview or apply local retention rules across the two SQLite stores."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from suscine.browser import SANTIAGO
from suscine.storage import DEFAULT_DB

EXPIRED_ALERT = """
    (json_extract(preferences, '$.mode') IN ('one', 'range')
     AND json_extract(preferences, '$.to') < :cutoff)
    OR id IN (SELECT id FROM confirmations WHERE confirmed IS NULL AND expires <= :now)
"""
OLD_EVENT = "json_extract(payload, '$.local_date') < :cutoff"
# A receipt can also be the private link in a grouped email. Preserve the link
# for a live alert even when its screening has aged out of the event history.
OLD_RECEIPT = f"""
    (management IS NULL OR id IS NULL OR id IN
        (SELECT id FROM subscriptions WHERE {EXPIRED_ALERT}))
    AND NOT EXISTS (
        SELECT 1 FROM events WHERE event_id = deliveries.event AND NOT ({OLD_EVENT})
    )
"""


def cleanup(database: Path, now: datetime, *, keep_days: int = 30, apply: bool = False) -> dict:
    if keep_days < 1 or keep_days > 3650:
        raise ValueError("Keep between 1 and 3650 days")
    cutoff = now.astimezone(SANTIAGO).date() - timedelta(days=keep_days)
    params = {"cutoff": cutoff.isoformat(), "now": now.astimezone(UTC).isoformat()}
    report = {"mode": "apply" if apply else "preview", "before": params["cutoff"]}
    subscriptions = database.with_suffix(".subscriptions.db")
    files = [path for path in (database, subscriptions) if path.exists()]
    if not files:
        return report

    def uri(path):
        return path.resolve().as_uri() + ("?mode=rw" if apply else "?mode=ro")

    with closing(sqlite3.connect(uri(files[0]), uri=True)) as db, db:
        if len(files) == 2:
            db.execute("ATTACH DATABASE ? AS alerts", (uri(files[1]),))
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")

        def prune(table, condition):
            # Only internal table names and fixed predicates reach the query.
            query = f"FROM {table} WHERE {condition}"
            report[table] = db.execute(f"SELECT count(*) {query}", params).fetchone()[0]
            if apply and report[table]:
                db.execute(f"DELETE {query}", params)

        if subscriptions in files:
            if database in files:
                prune("deliveries", OLD_RECEIPT)
            prune("subscriptions", EXPIRED_ALERT)
        if database in files:
            if apply:
                db.execute("""CREATE TABLE IF NOT EXISTS past_venues (
                    chain TEXT, name TEXT, PRIMARY KEY (chain, name)
                )""")
                db.execute(
                    """
                    INSERT OR IGNORE INTO past_venues
                    SELECT CASE WHEN cinema LIKE 'cinepolis:%' THEN 'cinepolis'
                                ELSE 'cinemark' END,
                           coalesce(json_extract(movie, '$.cinema'), cinema)
                    FROM schedules WHERE day < :cutoff
                """,
                    params,
                )
            prune("events", OLD_EVENT)
            prune("schedules", "day < :cutoff")
    return report


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="suscine cleanup", description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--keep-days", type=int, default=30)
    parser.add_argument("--apply", action="store_true", help="Remove the eligible records")
    args = parser.parse_args(argv)
    try:
        report = cleanup(args.db, datetime.now(UTC), keep_days=args.keep_days, apply=args.apply)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"cleanup=failed error={type(exc).__name__}")
        return 1
    print(json.dumps(report))
    return 0
