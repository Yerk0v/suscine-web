"""Run local subscription checks independently of the HTTP viewer."""

import argparse
import json
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import groupby
from pathlib import Path

from suscine.browser import (
    SANTIAGO,
    BrowserStartError,
    DateUnavailable,
    movie_session,
)
from suscine.captures import CinepolisCapture
from suscine.cinepolis import cinema_session
from suscine.diff import parse_capture
from suscine.limits import (
    DEFAULT_REQUESTS,
    AccessBlocked,
    BudgetExceeded,
    ChainState,
    RequestBudget,
    WorkerUnavailable,
)
from suscine.mail import Mail
from suscine.notify import notify
from suscine.repository import Repository, repository_for
from suscine.runtime import enabled_chains, open_store, storage_options


@dataclass(frozen=True, order=True)
class Lookup:
    day: date
    chain: str
    cinema: str
    # Cinépolis returns the entire cinema in a single lookup.
    slug: str = ""

    @property
    def cursor(self):
        return self.cinema, self.slug, self.day.isoformat()


def log(message: str) -> None:
    print(datetime.now(SANTIAGO).isoformat(timespec="seconds"), message, flush=True)


def plan(database: Path | Repository, today: date, days: int) -> list[Lookup]:
    store = repository_for(database)
    enabled = enabled_chains()
    watches = [watch for watch in store.confirmed_alerts() if watch.chain in enabled]
    known = {"cinemark": set(), "cinepolis": set()}
    if any(w.cinemas == [""] for w in watches):
        known = store.monitored_venues()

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


def check(database: Path | Repository, job: Lookup, result: dict) -> dict:
    if job.chain == "cinepolis":
        capture = CinepolisCapture.model_validate_json(json.dumps(result), strict=True).as_capture()
    else:
        capture = parse_capture(result)
    cinema, day, _, movies = capture
    if (cinema, day) != (job.cinema, job.day) or (
        job.slug and set(movies) != {f"https://www.cinemark.cl/pelicula/{job.slug}"}
    ):
        raise ValueError("Unexpected capture scope")
    return repository_for(database).save_capture(*capture)


def batches(jobs: list[Lookup], state: ChainState):
    """Start with deferred work and keep dates for the same page together."""
    ordered = sorted(jobs, key=lambda job: job.cursor)
    if state.next_lookup:
        for index, job in enumerate(ordered):
            if job.cursor >= state.next_lookup:
                ordered = ordered[index:] + ordered[:index]
                break
    return [list(group) for _, group in groupby(ordered, key=lambda job: (job.cinema, job.slug))]


def cycle(
    database: Path | Repository,
    days: int,
    port: int,
    mail: Mail | None,
    max_requests: int = DEFAULT_REQUESTS,
) -> bool:
    with repository_for(database).worker_session() as store:
        if store is None:
            log("worker=already_running")
            return False
        return _collect(store, days, port, mail, max_requests)


def _collect(store: Repository, days: int, port: int, mail: Mail | None, max_requests: int) -> bool:
    jobs = plan(store, datetime.now(SANTIAGO).date(), days)
    log(f"lookups={len(jobs)} delivery={'send' if mail else 'preview'}")
    state = store.load_worker_state()
    verified = set()
    attempted = failed = added = 0

    for chain, policy in state:
        targets = [job for job in jobs if job.chain == chain]
        if not targets:
            continue
        reason = policy.reason(datetime.now(UTC))
        if reason:
            log(f"chain={chain} deferred={len(targets)} reason={reason}")
            continue

        budget = RequestBudget(max_requests)
        groups = batches(targets, policy)
        policy.next_lookup = None
        for group_index, group in enumerate(groups):
            job = group[0]
            if budget.used >= budget.limit:
                policy.next_lookup = job.cursor
                log(f"chain={chain} reason=BudgetExceeded")
                break
            if attempted:
                time.sleep(10)
            store.renew_worker_lease()
            attempted += 1
            try:
                if chain == "cinemark":
                    session = movie_session(job.cinema, job.slug, job.day, budget=budget)
                else:
                    session = cinema_session(job.cinema, budget=budget)
                with session as read:
                    for index, job in enumerate(group):
                        if index:
                            time.sleep(10)
                            attempted += 1
                        store.renew_worker_lease()
                        log(f"lookup={attempted}/{len(jobs)} chain={chain} day={job.day}")
                        try:
                            result = read(job.day)
                        except DateUnavailable:
                            budget.check()
                            failed += 1
                            log(f"chain={chain} day={job.day} result=unlisted")
                            continue
                        budget.check()
                        changes = check(store, job, result)
                        for url in changes["baseline"] + changes["compared"]:
                            verified.add((url, job.cinema, job.day.isoformat()))
                        added += len(changes["events"])
                        if changes["skipped"]:
                            failed += 1
                            log(f"chain={chain} day={job.day} result=unverified")
                budget.check()
            except WorkerUnavailable:
                raise
            except (ValueError, OSError) as exc:
                error = budget.error or exc
                if isinstance(exc, AccessBlocked) and not isinstance(error, AccessBlocked):
                    error = exc
                failed += 1
                log(
                    f"chain={chain} cinema={job.cinema!r} day={job.day} "
                    f"error={type(error).__name__}"
                )
                if isinstance(error, AccessBlocked):
                    restrictions = [error]
                    if budget.rate_limit is not None and budget.rate_limit is not error:
                        restrictions.append(budget.rate_limit)
                    now = datetime.now(UTC)
                    for restriction in restrictions:
                        if restriction.response_summary:
                            log(f"chain={chain} {restriction.response_summary}")
                        policy.restrict(restriction, now)
                    log(f"chain={chain} reason={policy.reason(datetime.now(UTC))}")
                    break
                if isinstance(error, BudgetExceeded):
                    # Rotate even when a single page needs more than the whole budget.
                    if group_index == 0 and job == group[0] and len(groups) > 1:
                        job = groups[1][0]
                    policy.next_lookup = job.cursor
                    break
                if isinstance(error, BrowserStartError):
                    break
        else:
            policy.strikes = 0
            policy.retry_at = None
        store.save_worker_state(state)
        log(f"chain={chain} requests={budget.used} limit={budget.limit}")

    log(f"attempted={attempted} failed={failed} deferred={len(jobs) - attempted} events={added}")
    count = notify(store, port, mail, verified=verified) if verified else 0
    log(f"{'sent' if mail else 'would_send'}={count}")
    return failed == 0 and attempted == len(jobs)


def main(argv: list[str]) -> int:
    import fcntl

    parser = argparse.ArgumentParser(prog="suscine worker", description=__doc__)
    storage_options(parser)
    parser.add_argument("--port", type=int, default=8000, help="Viewer port for email links")
    parser.add_argument(
        "--interval", type=int, default=60, help="Minutes between runs (default 60)"
    )
    parser.add_argument(
        "--days", type=int, default=7, help="Any-date window including today (1–14)"
    )
    parser.add_argument("--once", action="store_true", help="Run one collection cycle and exit")
    parser.add_argument(
        "--plan", action="store_true", help="List lookups without collecting or sending"
    )
    parser.add_argument(
        "--send", action="store_true", help="Send email instead of counting matches"
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        default=DEFAULT_REQUESTS,
        help="Browser requests per chain per cycle (default 1000)",
    )
    parser.add_argument(
        "--resume",
        choices=["cinemark", "cinepolis"],
        help="Clear a manual suspension and exit without collecting",
    )
    args = parser.parse_args(argv)
    if args.max_requests < 1:
        parser.error("--max-requests must be positive")
    if args.resume and (args.plan or args.once or args.send):
        parser.error("--resume cannot be combined with --plan, --once or --send")
    if args.interval < 1 or not 1 <= args.days <= 14 or not 1 <= args.port <= 65535:
        parser.error("Use a positive interval, 1–14 days and a port between 1 and 65535")
    if args.plan and args.send:
        parser.error("--plan cannot be combined with --send")
    if args.firestore_project is not None and not (args.plan or args.once or args.resume):
        parser.error("Firestore requires --plan, --once or --resume")
    try:
        with open_store(args) as store:
            if args.plan or args.firestore_project is not None:
                return _run(args, store)
            database = args.db.resolve()
            database.parent.mkdir(parents=True, exist_ok=True)
            with database.with_suffix(".worker.lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    log("worker=already_running")
                    return 1
                return _run(args, store)
    except KeyboardInterrupt:
        log("worker=stopped")
        return 0
    except (ValueError, OSError) as exc:
        log(f"worker=failed error={type(exc).__name__}")
        return 1


def _run(args: argparse.Namespace, store: Repository) -> int:
    if args.plan:
        jobs = plan(store, datetime.now(SANTIAGO).date(), args.days)
        enabled = enabled_chains()
        for chain, policy in store.load_worker_state():
            if chain not in enabled:
                log(f"chain={chain} status=disabled")
                continue
            reason = policy.reason(datetime.now(UTC)) or "ready"
            log(f"chain={chain} status={reason} request_limit={args.max_requests}")
        for job in jobs:
            log(f"{job.day} {job.chain} {job.cinema!r} {job.slug or 'all movies'}")
        log(f"lookups={len(jobs)}")
        return 0
    mail = Mail.load() if args.send else None
    if args.resume:
        if args.resume not in enabled_chains():
            raise ValueError("Cannot resume a disabled chain")
        with store.worker_session() as session:
            if session is None:
                log("worker=already_running")
                return 1
            state = session.load_worker_state()
            policy = getattr(state, args.resume)
            if policy.suspended:
                policy.suspended = False
                session.save_worker_state(state)
            log(f"chain={args.resume} status={policy.reason(datetime.now(UTC)) or 'ready'}")
            return 0
    while True:
        started = time.monotonic()
        try:
            success = cycle(store, args.days, args.port, mail, args.max_requests)
        except (ValueError, OSError) as exc:
            log(f"cycle=failed error={type(exc).__name__}")
            success = False
        result = "ok" if success else "incomplete"
        log(f"result={result} elapsed_seconds={time.monotonic() - started:.1f}")
        if args.once:
            return 0 if success else 1
        log(f"waiting_minutes={args.interval}")
        time.sleep(args.interval * 60)
