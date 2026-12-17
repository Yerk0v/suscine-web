# Changelog

## Unreleased

- Add a synthetic load benchmark and reuse unchanged public catalog responses.
- Separate storage access from worker planning, feed rendering and delivery.
  Local database paths and stored alerts remain compatible.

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
