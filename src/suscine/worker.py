"""Run local subscription checks independently of the HTTP viewer."""

import argparse
import json
import sqlite3
import time
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from suscine.browser import SANTIAGO, AccessBlocked, BrowserStartError, collect_schedule
from suscine.captures import CinepolisCapture
from suscine.cinepolis import DateUnavailable, cinema_session, collect
from suscine.diff import parse_capture
from suscine.mail import Mail
from suscine.notify import notify
from suscine.storage import DEFAULT_DB, read_schedules, save_capture
from suscine.subscriptions import confirmed_alerts


@dataclass(frozen=True, order=True)
class Lookup:
    day: date
    chain: str
    cinema: str
    # Cinépolis returns the entire cinema in a single lookup.
    slug: str = ""


def log(message: str) -> None:
    print(datetime.now(SANTIAGO).isoformat(timespec="seconds"), message, flush=True)


def plan(database: Path, today: date, days: int, *, include_cinemark: bool = False) -> list[Lookup]:
    watches = confirmed_alerts(database.with_suffix(".subscriptions.db"))
    if not include_cinemark:
        if any(w.chain == "cinemark" for w in watches):
            log("chain=cinemark monitoring=paused")
        watches = [w for w in watches if w.chain == "cinepolis"]
    known = {"cinemark": set(), "cinepolis": set()}
    if database.exists() and any(w.cinemas == [""] for w in watches):
        for row in read_schedules(database):
            known[row["chain"]].add(row["cinema"])

    jobs = set()
    for watch in watches:
        if watch.mode == "any":
            first, last = today, today + timedelta(days=days - 1)
        else:
            first = max(today, date.fromisoformat(watch.start))
            last = date.fromisoformat(watch.to)
        venues = known[watch.chain] if watch.cinemas == [""] else watch.cinemas
        if not venues and last >= first:
            log(f"chain={watch.chain} skipped=no_saved_cinemas")
        slug = watch.url.rsplit("/", 1)[1] if watch.chain == "cinemark" else ""
        for offset in range((last - first).days + 1):
            for cinema in venues:
                jobs.add(Lookup(first + timedelta(days=offset), watch.chain, cinema, slug))
    return sorted(jobs)


def check(database: Path, job: Lookup, result: dict | None = None) -> dict:
    if job.chain == "cinepolis":
        if result is None:
            result = collect(job.cinema, job.day)
        capture = CinepolisCapture.model_validate_json(json.dumps(result), strict=True).as_capture()
    else:
        result = collect_schedule(job.cinema, 1, job.day, job.slug, headless=True)
        capture = parse_capture(result)
    cinema, day, _, movies = capture
    if (cinema, day) != (job.cinema, job.day) or (
        job.slug and set(movies) != {f"https://www.cinemark.cl/pelicula/{job.slug}"}
    ):
        raise ValueError("Unexpected capture scope")
    return save_capture(database, *capture)


def cycle(
    database: Path, days: int, port: int, mail: Mail | None, *, include_cinemark: bool = False
) -> bool:
    jobs = plan(database, datetime.now(SANTIAGO).date(), days, include_cinemark=include_cinemark)
    log(f"lookups={len(jobs)} delivery={'send' if mail else 'preview'}")
    blocked = set()
    verified = set()
    attempted = failed = added = 0

    # Only Cinépolis exposes multiple dates on a single venue page.
    batches: dict[Lookup | str, list[Lookup]] = {}
    for job in jobs:
        key = job.cinema if job.chain == "cinepolis" else job
        batches.setdefault(key, []).append(job)

    for targets in batches.values():
        job = targets[0]
        chain = job.chain
        if chain in blocked:
            continue
        if attempted:
            time.sleep(10)
        try:
            attempted += 1
            session = cinema_session(job.cinema) if len(targets) > 1 else nullcontext(None)
            with session as read:
                for index, job in enumerate(targets):
                    if index:
                        time.sleep(10)
                        attempted += 1
                    log(f"lookup={attempted}/{len(jobs)} chain={chain} day={job.day}")
                    try:
                        changes = check(database, job, read(job.day) if read else None)
                    except DateUnavailable:
                        failed += 1
                        log(f"chain={chain} day={job.day} result=unlisted")
                        continue
                    for url in changes["baseline"] + changes["compared"]:
                        verified.add((url, job.cinema, job.day.isoformat()))
                    added += len(changes["events"])
                    if changes["skipped"]:
                        failed += 1
                        log(f"chain={chain} day={job.day} result=unverified")
        except (ValueError, OSError, sqlite3.Error) as exc:
            failed += 1
            if isinstance(exc, (AccessBlocked, BrowserStartError)):
                blocked.add(chain)
            log(f"chain={chain} cinema={job.cinema!r} day={job.day} error={type(exc).__name__}")
    log(f"attempted={attempted} failed={failed} deferred={len(jobs) - attempted} events={added}")
    count = notify(database, port, mail, verified=verified) if verified else 0
    log(f"{'sent' if mail else 'would_send'}={count}")
    return failed == 0


def main(argv: list[str]) -> int:
    import fcntl

    parser = argparse.ArgumentParser(prog="suscine worker", description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--port", type=int, default=8000, help="Viewer port for email links")
    parser.add_argument(
        "--interval", type=int, default=60, help="Minutes between runs (default 60)"
    )
    parser.add_argument(
        "--days", type=int, default=7, help="Any-date window including today (1–14)"
    )
    parser.add_argument(
        "--include-cinemark",
        action="store_true",
        help="Include Cinemark in an explicit --plan or --once only",
    )
    parser.add_argument("--once", action="store_true", help="Run one collection cycle and exit")
    parser.add_argument(
        "--plan", action="store_true", help="List lookups without collecting or sending"
    )
    parser.add_argument(
        "--send", action="store_true", help="Send email instead of counting matches"
    )
    args = parser.parse_args(argv)
    if args.interval < 1 or not 1 <= args.days <= 14 or not 1 <= args.port <= 65535:
        parser.error("Use a positive interval, 1–14 days and a port between 1 and 65535")
    if args.include_cinemark and not (args.plan or args.once):
        parser.error("Cinemark requires --plan or --once")
    if args.plan and args.send:
        parser.error("--plan cannot be combined with --send")
    database = args.db.resolve()
    try:
        if args.plan:
            jobs = plan(
                database,
                datetime.now(SANTIAGO).date(),
                args.days,
                include_cinemark=args.include_cinemark,
            )
            for job in jobs:
                log(f"{job.day} {job.chain} {job.cinema!r} {job.slug or 'all movies'}")
            log(f"lookups={len(jobs)}")
            return 0
        mail = Mail.load() if args.send else None
        database.parent.mkdir(parents=True, exist_ok=True)
        with database.with_suffix(".worker.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                log("worker=already_running")
                return 1
            while True:
                started = time.monotonic()
                try:
                    success = cycle(
                        database, args.days, args.port, mail, include_cinemark=args.include_cinemark
                    )
                except (ValueError, OSError, sqlite3.Error) as exc:
                    log(f"cycle=failed error={type(exc).__name__}")
                    success = False
                result = "ok" if success else "incomplete"
                log(f"result={result} elapsed_seconds={time.monotonic() - started:.1f}")
                if args.once:
                    return 0 if success else 1
                log(f"waiting_minutes={args.interval}")
                time.sleep(args.interval * 60)
    except KeyboardInterrupt:
        log("worker=stopped")
        return 0
    except (ValueError, OSError, sqlite3.Error) as exc:
        log(f"worker=failed error={type(exc).__name__}")
        return 1
