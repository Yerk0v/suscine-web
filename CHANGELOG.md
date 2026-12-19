# Changelog

## [0.4.0](https://github.com/Yerk0v/suscine-web/releases/tag/v0.4.0) · 2026-12-19

### Changes

- Select [Firestore storage](docs/reference.md#firestore-storage) with
  `--firestore-project` for `serve`, `store`, `worker` and `notify`. The
  Docker image includes the Firestore client. SQLite remains the default.
- Define [Google Cloud infrastructure](infra/README.md) with Terraform.
  Use separate development and production projects, versioned remote
  state, a protected database and an immutable image repository.
- Publish a tested image through [GitHub Actions](docs/releases.md#publish-a-release-image)
  after tag CI and owner approval. Workload Identity Federation provides
  short-lived credentials. The workflow leaves Terraform under owner control.

### Limits

Publishing an image does not deploy Cloud Run or start collection. The
private viewer and single-cycle worker require an explicit image digest.
Email and scheduling are separate opt-ins. Preview mode can still collect
and write schedules. A controlled cloud trial is pending.

### Upgrade and rollback

Local users can rebuild the image or run `uv sync --locked --inexact`.
Existing SQLite data and alert links need no migration. For Firestore,
use `uv run --extra firestore suscine` or the Docker image. Test with
`scripts/test-firestore.sh` first. Firestore workers require `--plan`,
`--once` or `--resume`. SQLite data is not copied automatically.

To roll back locally, stop the viewer and worker, back up both SQLite
databases and the worker state, then restore the `v0.3.0` application
with the same data directory. That version cannot serve Firestore data.
Before switching stores, stop all writers and reconcile alert links and
delivery history. Follow the [state migration guide](infra/README.md#move-the-original-production-state)
for existing cloud installations with the original bucket.

## [0.3.0](https://github.com/Yerk0v/suscine-web/releases/tag/v0.3.0) · 2026-12-18

### Changes

- Add an optional [Firestore emulator suite](docs/architecture.md#local-firestore-tests)
  for schedules, showtime events, subscriptions, email confirmation and
  private alert links. Run `scripts/test-firestore.sh` with Docker and uv.
- Test concurrent workers with a renewable five-minute collection lease.
  Preserve each chain's suspension, retry deadline and next lookup across
  restarts. Reserve deliveries per recipient and screening before sending.
- Keep overlapping alerts eligible when another match becomes stale.
  Recheck the subscription and schedule before claiming new deliveries.
- Compare SQLite and Firestore with [synthetic workloads](docs/benchmarks.md).
  Reusing alert snapshots and checking receipts first reduced emulator
  replay reads from 70,002 to 40,002 in the 10,000-alert profile. Both
  backends produced zero duplicate messages on replay.

### Limits

Firestore support is for local emulator tests only. The CLI and Compose
services still use SQLite. The benchmarks simulate showtimes and email.
A crash after SMTP accepts a message but before its receipt is saved can
still cause a duplicate on retry.

### Upgrade and rollback

Existing SQLite databases, private links, CLI commands and HTTP routes
remain compatible. No data migration or cloud credentials are required.

Stop the worker and viewer and back up both databases and the worker state
together. Rebuild the Docker image or run `uv sync --locked --inexact` for
a Python installation. Check `worker --plan` against the same database
before enabling email. To roll back, repeat these steps with `v0.2.0`
and keep the current data directory to preserve delivery history.

## [0.2.0](https://github.com/Yerk0v/suscine-web/releases/tag/v0.2.0) · 2026-12-17

### Changes

- Reuse the public catalog across concurrent requests. The viewer refreshes
  its cache after schedule, poster or export changes.
- Group events by movie before matching them to confirmed alerts. Keep one
  receipt per recipient and screening even when alerts overlap.
- Move storage access behind a [repository contract](docs/architecture.md#storage-migration).
  SQLite remains the only backend in this release.
- Add a [synthetic load test](docs/benchmarks.md) for registration, delivery,
  event replay and simultaneous catalog refreshes.

### Upgrade and rollback

No database migration, new credentials or configuration changes are required.
Existing private links and subscriptions continue to work. Stop the worker
and viewer before switching versions. Back up both databases and the worker
state together. Rebuild the image or run `uv sync --locked --inexact` for a
Python installation. Check the worker plan before re-enabling email.

To roll back, follow the same steps with `v0.1.0` and keep the current data
directory. Restoring an older delivery history could resend notifications.
The catalog cache is local to each process. The load test uses simulated
mail and showtimes, so its timings exclude live extraction and Gmail.

## [0.1.0](https://github.com/Yerk0v/suscine-web/releases/tag/v0.1.0) · 2026-12-16

First local release for Chilean cinema alerts.

- Browse Cinemark and Cinépolis schedules, search movies and choose dates,
  cinemas, language and format from a mobile-friendly Spanish interface.
- Confirm alerts by email and use private links to edit or cancel them.
  New matching showtimes are grouped into one message per alert per run.
- Save verified schedules in SQLite and detect additions after a baseline.
  Run one collection cycle or schedule the worker locally with Docker Compose.
- Limit requests per chain, persist suspensions across restarts and preview
  cleanup before removing expired records.
- Check viewer health and readiness and exercise offline flows in CI.

### Before using this version

Follow the [local setup](README.md). Email delivery is opt-in. Keep the
viewer on loopback and treat management links as private. A listing does
not guarantee ticket availability. A failed collection can leave older
showtimes visible. SMTP retries can duplicate a message after an interrupted
send. This version has no hosted deployment or Firestore dependency.
