# Changelog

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
