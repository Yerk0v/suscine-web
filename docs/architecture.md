# How Suscine works

Suscine watches public showtimes for a small group of people in Chile.
A new listing can trigger an email. It does not prove that seats are
available. Suscine never reserves or buys tickets.

## Local MVP · 0.1.0

The viewer and worker run independently on the same computer. The viewer
reads the last confirmed schedules, so opening a movie does not start a
collection job. The browser can load poster images from the cinema sites.

```mermaid
flowchart LR
    Browser[Browser] -->|Catalog and alert preferences| Web[Python HTTP server]
    Web -->|Read| Shows[(SQLite schedules and events)]
    Web -->|Create, confirm, edit, cancel| Alerts[(SQLite subscriptions and deliveries)]
    Web -->|Confirmation| Mail[Gmail SMTP]
    Worker[Local worker] -->|Read and record deliveries| Alerts
    Worker -->|Verify and compare| Shows
    Worker -->|Grouped notifications| Mail
    Worker -->|Playwright| Sites[Cinemark and Cinépolis]
    Worker --> State[Local worker state]
```

### What happens while the worker sleeps?

The viewer stays available while the local worker sleeps. When you confirm
an alert, the viewer saves it. Confirmation starts no browser or background
thread. The local worker runs once at startup and then waits 60 minutes
**after each cycle finishes** by default. A confirmation after the worker
has built its plan normally joins the following cycle.

Consider *Avengers: Doomsday* at Cinemark Mallplaza Mirador Bío Bío,
with **Cualquiera**, **Subtitulada** and **INFINITY VISION**.

1. On waking, the worker reads confirmed alerts. With none, it opens no
   browser. It builds a fresh list in memory each cycle. There is no
   persistent first-in, first-out queue of browser requests.
2. **Cualquiera** covers today in Santiago and the next six days by default.
   The worker plans seven checks for that cinema and movie. A friend who
   wants 2D on the same dates shares those seven checks. **Todos** instead
   expands the cinema selection to the chain's monitored venues.
3. The worker checks dates sequentially, normally reusing one browser
   session for that Cinemark cinema and movie. A check can involve several
   HTTP requests. Cinépolis can return multiple movies for a cinema and date.
4. A first successful observation for a movie, venue and date establishes
   a baseline. If a later check finds a new subtitled INFINITY VISION
   screening at 20:00, only the matching alert qualifies. A 2D screening
   matches the other alert. The worker checks the stored language and
   format labels exactly. It cannot infer a missing premium label.
5. If a chain reaches its request budget, the worker remembers where to
   resume. Each new plan reflects edits, cancellations and new confirmations.
   A date that leaves the rolling window drops out of the plan.

The [shared example test](../tests/test_worker.py) uses fictional schedules
for both backends. To inspect the plan for your local database without
scraping or sending email, run `uv run suscine worker --plan` with the
same `--db` path as your viewer. The proposed Cloud Scheduler trigger
will start a one-cycle job, so there is no need to keep a cloud worker
running between checks.

### Follow one alert through the code

1. The [viewer](../src/suscine/viewer.js) posts preferences to
   [the server](../src/suscine/server.py). No account is required. With email
   enabled, [subscriptions](../src/suscine/subscriptions.py) sends a
   single-use confirmation valid for 24 hours. The private management link
   can edit or cancel one alert. Keep it out of logs and screenshots.
2. The [worker](../src/suscine/worker.py) combines confirmed alerts into
   distinct checks. Cinépolis lists several movies on one cinema page.
   Cinemark uses one page per cinema and movie. Both reuse pages across
   dates and verify each date separately in Santiago time.
3. [Storage](../src/suscine/storage.py) saves a baseline for each movie,
   cinema and day. If a later verified check adds 21:30, the schedule
   and new event are committed together. An unlisted date or failed
   check leaves the last good observation intact.
4. [Delivery](../src/suscine/notify.py) filters future showtimes against
   confirmed preferences and groups additions into one email per alert
   per run. Overlapping alerts share a receipt keyed by recipient digest
   and event ID. SMTP acceptance followed by a crash before the receipt
   commits can still cause a duplicate.
5. [Traffic limits](../src/suscine/limits.py) apply separately to each
   chain. A rate limit delays the next attempt. Access denial suspends
   the chain until explicit resume. See [worker operations](reference.md#traffic-limits).

Keep both databases and the worker state together across restarts.
[Maintenance](reference.md#database-maintenance) preserves the venue names
used by **Todos** and links that still manage active alerts.

## Proposed Google Cloud architecture

This is a design for a later deployment. The repository currently runs
locally. Start with one project, one region, one image and two entry points.

```mermaid
flowchart TB
    User[Browser] -->|HTTPS| Web[Cloud Run service]
    Scheduler[Cloud Scheduler] -->|Authenticated invocation| Job[Cloud Run Job]
    Job -->|Direct VPC egress| NAT[Cloud NAT with one static IPv4 address]
    NAT --> Sites[Enabled cinema chains]
    Web --> DB[(Firestore Native mode)]
    Job --> DB
    Secrets[Secret Manager] --> Web
    Secrets --> Job
    Web -->|Confirmations| SMTP[Gmail SMTP]
    NAT -->|Showtime digests| SMTP
    Web --> Logs[Cloud Logging and Monitoring]
    Job --> Logs
    Registry[Artifact Registry] -->|Image digest| Web
    Registry -->|Same digest| Job
```

- **Viewer** serves the catalog and token-based alert routes through Waitress. Start with zero minimum instances and
  a maximum of two. Use the same trusted HTTPS origin for both senders.
  Cloud Run always uses `serve --cloud`, even during private validation.
  It excludes the local JWT API and blocks new alerts while mail is off.
  Follow the [two-stage rollout](../infra/README.md#public-https-viewer)
  before sharing links. Keep the optional API local while its signing key
  is process-specific.
- **Worker** starts in `worker --plan` mode. With
  [dedicated egress](../infra/README.md#dedicated-worker-egress) enabled,
  it runs one cycle with `worker --once`. Start with delivery
  disabled, one task, parallelism one and no automatic job retries.
  A Firestore lease with expiry must also prevent separate job executions
  from overlapping. Preserve chain suspensions across deployments.
- **Scheduling** stays disabled through the first manual runs. Start
  hourly after measuring cost, volume and failure behavior. The
  [worker interval](../infra/README.md#change-the-production-interval)
  controls the Cloud Scheduler trigger. Keep
  collection, matching and delivery together until independent retries
  or scaling justify introducing Pub/Sub.
- **Observability** tracks last successful checks by chain, deferred
  lookups, request counts, job duration, delivery failures and stale data.
  Alert on missed cycles and suspensions. Keep email addresses, tokens,
  page contents and private URLs out of logs.

### Storage migration

The viewer, worker and collectors use the [repository contract](../src/suscine/repository.py).
A local database path selects [LocalRepository](../src/suscine/local.py).
It uses the same two SQLite stores, venue directory and worker state files.
Existing installations need no migration. The browser talks only to the viewer API.

The repository owns how data is saved. For example, a capture commits its
schedule and new event IDs together. The notification service decides which
events match, grouping them by movie before comparing preferences. Each
alert is rechecked during delivery. The local adapter serializes senders
and commits one receipt per screening after a successful email. A failed
send leaves the alert eligible for retry. Preview mode opens read-only storage.

Run `uv run pytest -q tests/test_repository.py` for the shared contract.
The [tests](../tests/test_repository.py) exercise replay, cache revisions,
worker state, private links, failure recovery and concurrent senders.
SQLite remains the default for every CLI command.
The local CLI process lock and SQLite cleanup command remain local concerns.
The [runtime](../src/suscine/runtime.py) opens one client per command when
[Firestore is selected](reference.md#firestore-storage). Commands share
`runs/production` in the project's default database or `runs/demo` on the
emulator. The worker uses the database lease for collection and manual
resumption. The viewer reads its venue directory from stored schedules.

#### Local Firestore tests

Run `scripts/test-firestore.sh` with Docker and uv. CI runs the same command.
The first run downloads the pinned Google Cloud CLI emulator image and the
optional Firestore Python dependencies. The script starts a temporary
container on a random loopback port and stops it on exit. It uses anonymous
credentials, the synthetic project `demo-suscine` and a separate document
namespace for each repository test. No database files or account credentials are mounted.

[FirestoreSchedules](../src/suscine/firestore.py) implements only the schedule
and event portion of the contract. A transaction reads the affected schedules
and checks existing event IDs before writing schedules, new events and the
catalog revision together. The tests compare both backends on stale and
concurrent captures, replay, invalid times, poster retention and repeated
Cinépolis showtimes.

[FirestoreSubscriptions](../src/suscine/firestore_subscriptions.py) stores the
address and preferences under a digest of the management token. A separate
digest of the address and preferences prevents concurrent duplicate signups.
A single-use challenge expires after 24 hours. Confirmation consumes the
challenge and activates the alert in one transaction. Cancelling an alert
revokes its management link and any pending challenge.

Confirmation emails use a shared hourly limit of five per recipient and 30
overall. Firestore reserves a slot before sending. Sending happens outside
the transaction so retries cannot resend mail. A reported send failure
triggers a second transaction to remove the pending alert and release its
slot. After a crash, a new signup with identical preferences can replace
the pending alert once its challenge expires. Replacement revokes both old
links. Active alerts and unexpired challenges keep duplicate protection.

The tests use simulated mail and a fictional catalog for the HTTP routes.
The emulator does not measure production latency or read costs.

#### Firestore worker cycles

Each Firestore cycle tries to acquire a five-minute [lease](../src/suscine/firestore_worker.py)
in the shared worker state document. Firestore transaction read times provide
the clock. A second cycle exits before planning or opening a browser while
the first lease is active. The owner renews before opening each browser
session, before each date lookup and when saving chain policies.

After each chain, the worker saves suspensions, rate-limit strikes, retry
deadlines and the next lookup after budget exhaustion. Request counts reset
each cycle. Normal exit releases the lease. A crashed worker leaves it to
expire. A replacement resumes from the last saved chain state.

A stalled browser request can outlast the lease. The worker checks ownership
inside capture, state and delivery claim transactions, so an old worker cannot
commit those changes or unlock a replacement. It cannot recall requests or
mail already in flight. Tests simulate both chains and never visit cinema sites.

#### Firestore delivery and recovery

[FirestoreStore](../src/suscine/firestore_delivery.py) combines both stores
for the viewer and worker. Each notification pass reuses its active subscription
query results for matching and discards each snapshot as it is processed.
Overlapping subscriptions share a receipt key for each recipient and event.

A transaction reads the matching receipts first. If every screening was
already sent or has an unexpired claim, it stops there. Otherwise it checks
the worker lease when present, the subscription version and the catalog
revision before reserving available screenings. A stale match cannot send
mail or suppress another eligible alert. Preview reads availability without
reserving anything.

SMTP runs outside the transaction. On success, the sender replaces its claims
with receipts and saves a digest of the private link in one transaction.
The link resolves through the original subscription, so cancellation disables
all its links. A reported send failure releases only that sender's claims.
If a process stops, another sender can reclaim the work after five minutes.
The previous owner cannot overwrite the replacement's receipts.

SMTP and Firestore cannot commit together. A crash after SMTP acceptance
but before recording receipts can leave a broken link and cause a duplicate
on retry. A send that outlasts its claim can also race a retry. This is a
local test implementation. Measure send duration and review recovery and
retention before enabling real email with Firestore.

#### Proposed cloud schema

| Proposed documents | Responsibility |
| --- | --- |
| `cinemas`, `movies` | Stable provider IDs, display names and validated poster URLs |
| `schedules` | Latest confirmed movie, cinema and local day with screening details |
| `subscriptions`, `confirmations` | Contact details, preferences, token digests and expiry |
| `events` | Deterministic IDs for screening additions without contact details |
| `deliveries` | Recipient digest and event ID, claim expiry, status and management reference |
| `worker_state` | Execution lease, per-chain budget progress, retry deadlines and suspension |
| `catalog` | Revision for conditional refresh and cache invalidation |

Update the schedule, new events and catalog revision transactionally.
Claim delivery work before sending. Keep SMTP outside any transaction
that can retry. Expire abandoned claims and recheck cancellation and
showtime eligibility before sending. Test the recovery window explicitly.

**Read costs matter even with five users.** A full scan of 165 documents
every five minutes for five visible cloud tabs would cost 9,900 document
reads per hour. Hidden tabs pause polling until they become visible.
The local viewer shares a rendered public catalog across requests.
It checks SQLite, picker and export file metadata before reuse and bypasses
the cache when a SQLite journal or WAL is present. The protected API reads
the feed independently. Firestore uses a small
catalog revision document. Measure reads in addition to latency.

Before cutover, stop local writers and back up the two stores and worker
state. Rehearse a migration with synthetic records, including private links,
delivery receipts and suspensions. Compare counts and pending deliveries
before enabling a single sender. Keep the rollback plan in
[operations](operations.md) close at hand.

## Identity and deployment plan

```mermaid
flowchart LR
    Owner[Project owner] -->|Initial setup| TF[Terraform]
    TF --> State[(Private GCS state bucket)]
    TF --> IAM[Workload Identity Federation and IAM]
    Actions[Approved GitHub Actions release] -->|OIDC| IAM
    IAM -->|Short-lived credentials| Deploy[Deployment account]
    Deploy --> Registry[Artifact Registry]
    Deploy --> Run[Cloud Run service and job]
```

The [Terraform setup](../infra/README.md) defines the state bucket in
`infra/bootstrap` and uses a separate state path for `infra/production`.
The [production root](../infra/README.md#production-image-repository)
defines one Docker repository, a repository-level grant for the deployer
and a [protected database](../infra/README.md#production-database).
The [release workflow](releases.md#publish-a-release-image) can publish
one image and output its digest. The owner can supply that digest to
[enable the private Cloud Run trial](../infra/README.md#private-cloud-run-trial)
for both entry points. The workflow does not apply Terraform or start a job.
Bootstrap also defines four service accounts and a disabled GitHub
federation provider. Migrate state to the private,
versioned bucket with [state locking](https://developer.hashicorp.com/terraform/language/backend/gcs).
Manage application resources in `infra/production` under a separate state
prefix. Keep privileged Terraform changes owner-reviewed. Terraform manages
[empty SMTP secrets and a paused schedule](../infra/README.md#email-and-scheduling).
Add secret values outside Git and Terraform state. Only the scheduled trigger
uses São Paulo. It calls the worker in the selected application region.

| Bootstrap identity | Planned resource access |
| --- | --- |
| `suscine-deployer` | Push images to one repository, update the service and job and act as their runtime accounts |
| `suscine-web` | Read the catalog, manage alerts and access required confirmation secrets |
| `suscine-worker` | Collect, store, match and deliver using required worker secrets |
| `suscine-scheduler` | Invoke only the designated job |

Use [Workload Identity Federation](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines)
with GitHub OIDC and short-lived service account credentials. Restrict trust
to the numeric repository and owner IDs, reviewed release refs and the
production environment. Keep identity-token permissions out of PR checks.
The publisher checks the tag against first-parent `main` history and waits
for owner approval before accessing the registry. Record previous digests
for rollback. Terraform plans and applies remain owner-managed. The
[activation checklist](../infra/README.md#github-workload-identity-federation)
covers the required GitHub protections and the owner-managed switch.

## How to validate the migration

1. **Local fixtures.** Increase synthetic load toward 60 venues, 100 movies,
   1,000 recipients, 10,000 alerts, 100,000 screenings and 50 concurrent
   viewers. Replay 10,000 duplicate events. Record wall time, peak memory,
   database growth, p95 request latency and duplicate delivery count.
   Simulate inboxes and providers. See the [local benchmark](benchmarks.md)
   for commands, measurements and limitations.
2. **Emulator.** Repeat the storage contracts and exercise simultaneous
   claims, canceled alerts, replays, stale observations and lease expiry.
3. **Cloud trial.** Review [provider restrictions](../LEGAL.md) first.
   Start manually with one cinema, movie and day. Then try additional dates,
   two venues per chain and five synthetic recipients. Stop on access
   restrictions. Review a controlled 24-hour run before expanding.
4. **Cost review.** Compare Santiago and US Central for service availability,
   latency and cost before selecting the database location. Start with a
   proposed US$10 monthly budget and alerts at 25%, 50%, 75%, 90% and 100%.
   Alerts alone do not cap spend. Bound job time, request volume, instance
   counts and image retention separately.
