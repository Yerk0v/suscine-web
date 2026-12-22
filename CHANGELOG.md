# Changelog

## [0.7.0](https://github.com/Yerk0v/suscine-web/releases/tag/v0.7.0) · 2026-12-21

### Changes

- Retry an aborted Firestore schedule write once in a fresh transaction.
  Recheck stored showtimes and events to avoid duplicate notifications.
- Manage the worker interval, scheduling, cinema chains, email, browser
  request budget and any-date window through seven GitHub production
  variables. The default interval stays at 60 minutes.
- Preview settings with `scripts/plan-production.sh` or the manual
  **Configure production** workflow. A workflow apply requires a second
  approval and a fresh plan matching the reviewed changes.
- Add a separate, opt-in Workload Identity Federation provider for settings.
  The image publisher keeps its existing permissions.

### Upgrade and limits

No data migration is required. The settings workflow works with the existing
v0.6.0 image. Deploy v0.7.0 to pick up the Firestore retry. Publishing
alone leaves the running image, schedule and access settings unchanged.
Editing a GitHub variable takes effect only after a Terraform apply.

Follow the [one-time setup](infra/README.md#enable-the-settings-workflow)
before running a preview from the v0.7.0 tag. Review the project-wide
Scheduler permissions and production state access. Keep both bootstrap
switches enabled on subsequent plans while using the workflow.

### Rollback

Restore the previous variable values and review and apply a new settings
plan. To disable GitHub settings access, use the v0.7.0 bootstrap configuration
with `enable_github_settings = false` and retain `enable_github_deployments = true`.
Review the removal plan before applying. Removing workflow access leaves
the last applied runtime settings in place.

## [0.6.0](https://github.com/Yerk0v/suscine-web/releases/tag/v0.6.0) · 2026-12-20

### Changes

- Add `serve --cloud` for Cloud Run. Waitress serves the catalog, health
  checks and individual alert routes. The JWT API stays local.
- Show saved times without an email form while cloud email is off.
  New signups return HTTP 403. Existing private links still support
  confirmation, viewing, editing and cancellation.
- Add the Terraform setting `public_viewer`. The viewer stays private
  by default. Public access, email delivery and scheduling are separate
  decisions.

### Upgrade and limits

No data migration is required. Run `uv sync --locked --inexact` locally
or rebuild the image. Local `serve` behavior is unchanged.

Deploy the v0.6.0 image with its matching Terraform configuration.
Older images cannot start with `--cloud`. Preserve the worker network
and chain settings. Keep email and scheduling off during the
[private verification and public rollout](infra/README.md#public-https-viewer).
Cloud email requires a trusted HTTPS origin in `SUSCINE_PUBLIC_URL`.
Public requests can incur Cloud Run and Firestore costs.

### Rollback

Set `public_viewer = false` and verify anonymous access is denied.
Restore the v0.5.0 image digest together with its private Terraform
configuration. Preserve the worker network and chain settings.

## [0.5.0](https://github.com/Yerk0v/suscine-web/releases/tag/v0.5.0) · 2026-12-20

### Changes

- Enable Cinemark and Cinépolis independently across the catalog, API,
  worker and notifications. Local runs default to both chains. Production
  Terraform defaults to Cinemark only.
- Keep private links usable for viewing and canceling paused alerts.
  The subscription API returns `paused: true` for those alerts and HTTP 403
  when someone tries to create or edit an alert for a disabled chain.
- Retry an aborted Firestore notification claim or receipt once in a fresh
  transaction. The retry never repeats the email send.
- Add optional Direct VPC egress with one dedicated Cloud NAT address for
  the worker. The viewer keeps its existing network configuration.

### Upgrade and limits

No data migration is required. Restart local processes after updating with
`uv sync --locked --inexact` or rebuilding the image. Review the
[chain settings](docs/operations.md#run-with-one-cinema-chain) before rollout.

The Terraform-managed job now defaults to `worker --plan`. Scheduled
collection requires `enable_worker_egress = true`. Enabling it incurs
network charges and changes the job to `worker --once`, which can write
schedules even when email is off. Keep scheduling paused until the manual
trial passes. See [dedicated worker egress](infra/README.md#dedicated-worker-egress).

The Cloud Run browser trial used test pages. Live Cinemark access remains
unverified. The earlier Cinépolis HTTP 403 remains unexplained.

### Rollback

Stop worker executions and pause scheduling first. Restore the previous
image digest for both Cloud Run runtimes or use `v0.4.2` locally. That
version ignores chain flags, so keep collection and email off during
rollback. Preserve saved alerts and worker state. Review network removal
separately because releasing the address can change the IP on a later rollout.

## [0.4.2](https://github.com/Yerk0v/suscine-web/releases/tag/v0.4.2) · 2026-12-20

### Changes

- Allow up to 25 seconds for the initial Cinépolis “Horarios” button to
  become actionable. Subsequent steps keep their existing timeouts.
- When requests already in flight return both HTTP 403 and 429, log one
  example of each and suspend the chain. Count one rate-limit strike per
  cycle and honor the longest valid 429 `Retry-After` or the normal backoff,
  whichever is later. Manual resume preserves that cooldown.
- Report whether the first 403 included a `Retry-After` header. The
  [worker logs](docs/operations.md#troubleshoot-access) omit the raw value.

### Limits

A wait hint alone cannot establish why a server denied access. The cause
of the earlier Cinépolis 403 remains unknown. Keep collection paused while
investigating.

### Upgrade and rollback

No data migration is required. Stop local processes before rebuilding the
image or running `uv sync --locked --inexact`. To roll back, use `v0.4.1`.
For Cloud Run, review a Terraform plan using the same approved image digest
for both runtimes. Restore the previous digest to roll back. Preserve the
existing worker state, including suspensions and cooldowns.

## [0.4.1](https://github.com/Yerk0v/suscine-web/releases/tag/v0.4.1) · 2026-12-19

### Changes

- Report the HTTP status, hostname and browser resource type when the
  worker encounters a cinema's 403 or 429 response. Preserve the first
  403 even if other requests finish later. The diagnostic omits URL paths,
  query strings, headers and response bodies.
- Retry a Firestore signup once in a fresh transaction after a lock
  conflict exhausts the initial attempt. Keep confirmation email outside
  the retry. Persistent contention returns HTTP 503.
- Use Cloud Scheduler's default of zero retries so Terraform no longer
  proposes adding an empty retry configuration on every plan.
- Document [private viewer access and troubleshooting](docs/operations.md#check-the-private-cloud-run-viewer).

### Limits

These diagnostics apply to future worker runs. They cannot recover the
blocked request from the earlier Cinépolis trial or establish why it was
denied. Existing suspensions and cooldowns still apply.

### Upgrade and rollback

No data migration is required. Stop local processes before rebuilding the
image or running `uv sync --locked --inexact`. To roll back locally, repeat
with `v0.4.0`. For Cloud Run, review a Terraform plan with the new image
digest for both runtimes. To roll back, restore the previous digest while
keeping the same Firestore data and worker state.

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
