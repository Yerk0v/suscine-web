# Suscine reference

[Back to the quickstart](../README.md)

Run commands from the repository root with Python 3.12 and uv.

- **Collect** · [Cinemark](#collect-a-cinemark-schedule-for-one-date) · [Cinépolis](#cinépolis-chile-cli)
- **Store** · [SQLite](#save-confirmed-schedules-locally) · [Firestore](#firestore-storage) · [Compare exports](#compare-browser-exports-offline)
- **Run** · [Viewer](#serve-the-local-interface) · [Worker](#local-worker) · [Docker](#docker-worker) · [Gmail](#optional-gmail-delivery) · [API](#local-api)
- **Explore** · [Offline preview](#build-a-standalone-preview) · [Notebook](#notebook) · [Tests](#tests)

## Cinemark catalog

```bash
uv sync --locked
uv run suscine
uv run suscine --output movies.json
uv run suscine --picker --output picker.json
uv run suscine --movie avengers-doomsday --output movie.json
```

The homepage JSON-LD supplies movie titles and links. Use the last part of a
movie link as its slug. `--picker` reads the movie cards on `/which-movie`
and adds `duration_minutes` when it can parse the card text. The homepage output
keeps its original shape. Neither listing establishes a particular cinema's
schedule. A movie page can supply its heading and any supported
structured records directly present in its HTML. The JSON also includes the
source URL and UTC observation time. It can be read as a single document or
transformed into individual records for a document database.

**Screenings are still unverified on the public HTML pages.** The observed
homepage listed movies, and the reviewed Avengers page showed movie details
such as duration and release date. The browser previously loaded the schedule
separately. This CLI makes one GET to `www.cinemark.cl` per invocation.
`screenings: null` means no usable screening records were found in the
document. It says nothing about availability. The parser recognizes explicit
Schema.org `ScreeningEvent` records with a name, venue and offset-aware start.
That path has fixture coverage. Its presence on Cinemark remains unverified.

[Reviewed movie page](https://www.cinemark.cl/pelicula/avengers-doomsday) ·
[ScreeningEvent vocabulary](https://schema.org/ScreeningEvent)

## Cinépolis Chile CLI

Use installed Google Chrome and the exact cinema name under **Horarios** on
[Cinépolis Chile](https://cinepolis.com/cl). For example, `Plaza Egaña` and
`Plaza Egaña Premium` are separate choices.

```bash
uv run suscine cinepolis --cinema "La Reina"
uv run suscine cinepolis --cinema "Plaza Egaña" --date 2026-12-15 -o cinepolis.json
```

Replace the example date with a day offered by the cinema. Without a date,
Suscine selects today in Santiago if listed, otherwise the earliest upcoming
date. Explicit dates and worker lookups stay exact.

The command opens a fresh Chrome session, selects one
cinema and reads all movies with visible showtimes for that day. JSON goes
to stdout or the output file. The collection summary goes to stderr.

The collector checks the selected cinema name, URL, schedule groups, active
date and movie timestamps. Parsed times must match the visible list in order,
including repeated midnight screenings. An unavailable day, empty listing or
failed check exits with an error before writing the export. A missing movie
does not establish that it has no showtimes.

Each movie has a Cinépolis slug and title. Screenings preserve the displayed
language and per-time badges such as `4DX + 3D`, `SJ`, `IMAX` or `VIP`.
An unmarked time has `format: null`. Seat availability is unknown. Pass exports to
`suscine serve --cinepolis` to view them. Use `suscine store cinepolis.json` to save
an export or add `--db data/suscine.db` to the collector. Both chains support
`suscine diff`. Unmarked formats remain null and repeated showtimes remain
visible. Identical time, language and format combinations share an event.

Run `uv run pytest -q tests/cinepolis_chrome.py` to exercise the selectors and
date transition in Chrome using a synthetic page without contacting the site.

## Collect a Cinemark schedule for one date

With Chrome and Playwright installed in your project environment:

```bash
uv run --no-sync suscine --browser --date 2026-12-23 \
  --cinema "Cinemark Alto Las Condes" --movie avengers-doomsday \
  --output screenings-2026-12-23.json
```

With `--movie`, Suscine checks that movie directly even if its card disappears.
Add `--limit 4` to check it first and up to three other movies from the picker.
Each movie has its own result. Omit `--movie` to read the picker in order. Omitting `--date` uses today's date in Santiago. If
Playwright is absent, use `uv run --with 'playwright>=1.51,<2' suscine ...`.

Chrome opens the dated movie picker, chooses the cinema and clicks **Aplicar**.
Suscine confirms the cinema even if Aplicar clears the date from the URL.
The picker supplies candidate movies. Each movie page must
confirm the requested cinema and date, and the date control has to expose a
recognizable selected state. After a date change, Suscine waits for changed
showtimes, replacement cards, or a new empty message. If the site reuses the
same cards with identical times, the date change remains unverified and the
result is `unknown`.

- `observed` requires parsed times to match visible card times, including repeated
  hours. Compare `visible_cards` and `parsed_rows` when diagnosing missing rows.
  A mismatch returns `unknown` and excludes the rows from the schedule.
- `no_screenings` with `[]` means the site displayed its explicit empty message
  within a confirmed cinema/date scope.
- `unknown` with `null` means the schedule could not be confirmed or read.

For December 23–25, run the command once for each date and use a different
output file. The demo can group these dates and cinemas in one watch.
See [IDEA.md](../IDEA.md).

## Export one cinema and date from the browser

1. Open the public movie page in Chrome, choose a cinema, and select a date.
2. In DevTools **Elements**, select the HTML element enclosing only that cinema's
   schedule for that date. Use **Copy → Copy outerHTML** and paste it into
   `schedule.html`. The selected element needs to contain the format, language,
   and time for each screening.
3. Pass the cinema and exact selected date as capture labels:

```bash
uv run suscine --movie hechizo-bienvenidos-a-hexe \
  --rendered-html schedule.html --cinema "Cinemark Alto Las Condes" \
  --date 2026-12-13 --output screenings.json
```

This imports one rendered fragment offline. The cinema and date come from your
selection. Use a separate capture for each cinema and date. The parser uses the
three classes observed for time, format, and language, so it can miss records if
Cinemark changes its CSS or grouping. It leaves `screenings: null` when it finds
no recognizable rows. The availability legend describes possible states. It
does not tell us whether a particular showing has seats, so each row's
`availability` stays null. This path was tested with representative markup,
and still needs a check against a real copied fragment.

## Serve the local interface

Run the server with SQLite schedules from either chain, one or more Cinépolis exports, or both.

```bash
uv run suscine serve --port 8080 --cinepolis cinepolis.json
```

Use your own filenames after `--cinepolis`, separated by spaces. Omit that
option to read only the schedules saved in SQLite. The server reads `data/suscine.db` when present.
Use `--db PATH` to choose another file. Cinépolis also works without SQLite.

Open [Suscine on localhost](http://127.0.0.1:8080/) to browse immediately.
The homepage reads public listings from `/cartelera.json`. Anyone who can
reach the viewer can read those listings. The browser receives no API
credentials. Stop the server with Ctrl+C.

**Todas** groups cards by chain. Select **Cinemark** or **Cinépolis** to
narrow the search. Each alert belongs to one chain, including when
you select **Todos** under **Cines**. Create a separate alert for the other
chain. Cinépolis displays **Formato sin informar**
when no badge was present.

### Account-free subscriptions

Open a movie, expand **Cines**, search by name and check one or more cinemas.
Search ignores accents and keeps previous selections. **Todos** includes all
cinemas for the selected chain. Enter an email address and select **Crear
alerta**. No account is required.

**Mis alertas** lists this browser's alerts. **Copiar enlace privado** copies a
management link for one subscription. Anyone with that link can view the
email address, edit the preferences or choose **Cancelar alerta**. Save the
link privately before clearing browser storage. A localhost link works in
another browser on the same computer while the server is running.

By default the server saves alerts without sending email. These alerts
stay local even after you enable delivery. Cancel and recreate a local
alert to receive a confirmation email. If you lose all private links and
browser data, there is no self-service recovery.

The server keeps subscriptions in a separate file beside the schedule
database, by default `data/suscine.subscriptions.db`. Each row holds an
email address, preferences and a stable SHA-256 digest of a random private
token. Several alerts can share an address. Treat the file as private.
Cancellation removes the row. Browser local storage holds management tokens.
They stay separate from the JWT used by direct schedule API clients.

`POST /subscriptions` accepts JSON and returns a new token and alert.
`GET`, `PUT` and `DELETE` on that path require the corresponding
`X-Subscription-Token` header. The private link passes the token in the URL
fragment. There is no endpoint to list subscriptions by email.

### Optional Gmail delivery

Copy `.env.example` to `.env` if you do not already have one. Fill in the
sender address and Gmail app password. Keep this file private. Variables
in the process environment take precedence. SMTP uses STARTTLS on port 587.

```bash
uv run suscine serve --port 8080 --email
```

Create an alert, open the private confirmation link on the same computer
and accept the prompt within 24 hours. If the link expires, cancel and
recreate the alert. The confirmation token is single-use. Changing the
address requires a separate alert. Each email includes a private link
to edit or cancel that alert under **Mis alertas**.

Suscine allows up to five confirmation emails per address and 30 total
in a rolling hour per subscriptions database. These starting limits are
for a small private trial. Only successful confirmation sends count.
Canceling an alert does not reset the count. HTTP 429 asks the viewer to
wait an hour. Showtime notifications are independent of these limits.
The database keeps a bounded list of recipient hashes and send times,
pruning old entries on the next successful confirmation send.

Keep `SUSCINE_PUBLIC_URL` unset during local development. The default
links open on the computer running the viewer. For a future hosted viewer,
set the same trusted HTTPS origin in both viewer and worker process
environments, for example `https://alerts.example.cl`. Only a hostname
without credentials, custom port, query, path or fragment is accepted.
Verify ownership of that hostname before enabling email. The application
never builds private links from incoming request headers. The updated
`compose.email.yaml` passes the variable through to both services. Existing
local overrides can stay unchanged for loopback use.

After collecting new schedules into SQLite, use the same database and
port as the viewer. JSON files passed only to `serve --cinepolis` are
display-only. Use `store` or collect with `--db` to generate events.

```bash
uv run suscine notify --port 8080         # preview the count
uv run suscine notify --port 8080 --send  # send matching alerts
```

The first capture establishes a baseline. Only subsequent additions
observed after confirmation qualify. A screening must still appear in the
saved schedule and start in the future. Each run groups new showtimes into
one email per matching alert, sorted by date, cinema, language and format.
Preview and worker counts refer to emails. When alerts overlap for one
address, the earliest confirmed matching alert gets the shared showtime.
Each email manages only its own alert. Cancellation revokes the links and
removes the subscription. The delivery history retains a recipient digest
and event ID for deduplication. Failed sends can be retried by running
the command again. An interruption between SMTP acceptance and the SQLite
commit can cause a duplicate. For automatic checks, run the worker below.

### Local worker

Run the viewer with `--email` and confirm a subscription first. In another
terminal, use the same `--db` path and viewer `--port` (defaults are
`data/suscine.db` and 8000). The worker reads SQLite directly. The viewer
must be running to open links in email.

```bash
uv run suscine worker --plan
uv run suscine worker --once
uv run suscine worker --interval 60 --days 7 --port 8080 --send
```

- **Plan** lists the lookups and exits without writing, opening Chrome or
  contacting Gmail. If you see `lookups=0`, check for confirmed alerts
  with dates still ahead and saved cinemas for the selected chain.
- **Collect** runs immediately. Without `--once`, the worker waits
  `--interval` minutes after each cycle, then reads subscriptions again.
  The default is 60 minutes. Stop with Ctrl+C. A file lock prevents two
  workers from running against the same database on macOS and Linux.
- **Deliver** requires `--send`. Otherwise each cycle saves schedules and
  events and prints `would_send`. A later sending cycle can deliver those
  events if it verifies the same future showtimes again.

**Cualquiera** checks today in Santiago and the next six days by default.
Set `--days` to 1–14 to adjust this rolling window. Specific dates and
inclusive ranges use their own dates and skip past days. **Todos** uses
every venue saved for the chain in SQLite. To include venues shown only
through JSON exports, save them with `uv run suscine store cinepolis.json`
or select individual cinemas when creating the alert.

Cinemark opens one headless Chrome session per cinema and movie per cycle.
For example, checking one movie at two cinemas over seven days takes two
sessions and 14 date checks. Cinépolis lists all movies together, so it
uses one session per cinema. Both reuse the page across requested dates.
Each day must pass its own checks. An unlisted date is logged and skipped.
If the cinema shows an empty listing without date tabs, the worker logs
`EmptyListing` and defers the remaining dates for that cinema. It preserves
the previous schedules and retries on the next cycle.
Overlapping watches share the same lookup. Checks run one at a time with
a ten-second pause between them.

#### Traffic limits

Each chain gets a separate budget of 1,000 Playwright-routed browser requests
per cycle. This counts page assets and third-party requests. Redirect hops
may share a route. Routing disables the browser HTTP cache, so compare
`requests` in the logs before adjusting the limit. This is a local default,
not a rate published by either cinema. For a smaller one-time check use
`uv run suscine worker --once --max-requests 500`. An interrupted check
cannot replace a saved schedule. The next cycle prioritizes deferred work.

- HTTP 429 stops the chain for at least 1 hour, then 2, 4, 8, 16 and 24 hours
  on repeated limits. A longer valid `Retry-After` takes precedence.
- HTTP 403 or a detected navigation challenge suspends that chain until
  you explicitly resume it. The worker also checks 403 and 429 responses
  from the cinema domain and its subdomains while the page is open.
- The other chain keeps its own budget. `worker --plan` shows both states
  without collecting. It lists all desired lookups, including deferred ones.

The worker stores its progress beside the database in `*.worker.json`.
Keep the same directory mounted across restarts. After resolving an access
restriction, stop the worker, run `uv run suscine worker --resume cinemark`
(or `cinepolis`) with the same database, then check `worker --plan`.
For Compose use `docker compose stop worker` followed by
`docker compose run --rm worker worker --resume cinemark`.
Resume exits without opening a browser or sending email and preserves any
active 429 wait. These limits apply to the worker only. Avoid running
manual collectors while access is restricted.

A failed lookup preserves the previous schedule. Only movies verified
during this cycle qualify for delivery. The next cycle retries failed
checks and pending messages while they remain relevant. A one-time run
returns exit code 1 for an incomplete cycle, including deferred checks.
Inspect the plan and worker logs for details.

### Docker Compose

Run commands from the project root. Only the web service publishes a port,
bound to 127.0.0.1. The worker checks verified subscriptions immediately
and waits 60 minutes after each cycle. Both containers restart with Docker
unless stopped. Keep the Mac awake and Docker Desktop running.

```bash
docker compose build web
docker compose up -d --wait
docker compose run --rm worker discover
docker compose run --rm worker cinepolis --cinema "La Reina" --db data/suscine.db
docker compose run --rm worker --browser --cinema "Cinemark Gran Avenida" --limit 3 --db data/suscine.db
```

Both services mount `data/compose/` at `/app/data`. Schedules, cinema names,
private subscription records and delivery history survive container recreation.
Native Python commands use a different database by default. Keep the folder
private. Build again and run `docker compose up -d` after code changes.

**Discover** reads cinema names from public pickers without collecting each
cinema's schedules. Refresh the page after running it. To update the native
Python viewer, use `uv run suscine discover`. A named venue can be selected
before its schedule is stored. Its first successful observation establishes
a baseline. **Todos** remains limited to cinemas with saved schedules.

**Enable email** by following the [Gmail instructions](#optional-gmail-delivery)
for the sender settings. On a fresh setup with no existing Compose override,
run the following commands.

```bash
cp -n compose.email.yaml compose.override.yaml
docker compose up -d --wait
```

The override mounts `.env` read-only and enables real mail in both services.
Create a new alert and confirm it on the same computer. Confirmation and
showtime emails include a plain-text alternative. Keep the private links
to yourself. To run in preview mode again, move the email override out of
the way and recreate both services with `docker compose up -d`.

**Inspect and stop**

```bash
docker compose ps
docker compose exec worker suscine worker --plan
docker compose logs --tail=50 -f worker
docker stats --no-stream
docker compose down
```

Ctrl+C exits the log view. A healthy web service means the homepage responds.
Check the worker logs for attempted lookups, failures, deferred checks,
new events, delivery counts and cycle duration. Zero lookups means the plan
has no eligible checks. To pick up newly confirmed alerts immediately, use
`docker compose restart worker` after the previous cycle finishes.

### Docker worker

The Linux image uses the Chromium version bundled with Playwright and
[Xvfb](https://playwright.dev/python/docs/ci#running-headed) for a virtual
display. Cinépolis runs in headed mode inside the container. No window
opens on your desktop. Cinemark keeps its headless setting. Outside Docker,
Suscine uses Google Chrome unless you set `SUSCINE_BROWSER=chromium`.

Build from the repository root. Try one live collection without mounting
any databases or credentials. The default is the earliest listed day from today in Santiago.

```bash
docker build -t suscine:local .
docker run --rm --init --shm-size=512m suscine:local cinepolis --cinema "La Reina" > cinepolis.json
```

The JSON goes to the host file and the collection summary goes to stderr.
Add `--date YYYY-MM-DD` before the redirection to select a published date.
Keep the Playwright image tag in the Dockerfile aligned with the Python
version of Playwright pinned in `uv.lock` when upgrading.

To monitor confirmed alerts, keep the viewer on the host and mount its
database directory. Use a local directory the container user can access.
Run one worker per database, including across the host and Docker.

```bash
docker run --rm --init --network none -v "$PWD/data:/app/data:ro" suscine:local worker --plan
docker run --rm --init --shm-size=512m -v "$PWD/data:/app/data" suscine:local worker --once
```

The plan needs no network. The second command writes schedules and events
and previews the number of emails. Omit `--once` to repeat hourly. For
real delivery, mount the SMTP settings read-only at runtime and use the
port of the viewer running on your computer.

```bash
docker run --rm --init --shm-size=512m \
  -v "$PWD/data:/app/data" \
  --mount "type=bind,source=$PWD/.env,target=/app/.env,readonly" \
  suscine:local worker --port 8080 --send
```

The image excludes local data and credentials. No ports need publishing.
`BrowserStartError` indicates a browser launch failure. `ScheduleTimeout`
means Cinépolis did not finish a schedule check in time. `Forbidden` (403),
`RateLimited` (429) and `AccessChallenge` stop further checks for that
chain in the current cycle. Running with a virtual display does not
guarantee continued site access.

### Larger local demo

Run `uv run python preview/large_demo.py` and visit
[the fictional catalog](http://127.0.0.1:8081/). Each run creates a new
temporary database through the application storage layer. It contains 18
venues per chain, 12 titles per chain and four showtimes per day over a
week. This gives 12,096 showtimes without contacting cinema sites. The
demo has its own subscription file. Stop it with Ctrl+C.

### Local API

For direct API access, set `SUSCINE_PASSWORD` in the server environment
before starting it. With no password configured, the viewer works and token
issuance is disabled. Keep credentials out of Git.

Use HTTP Basic with username `suscine` on
`POST /api/token` to obtain a signed JWT. Send it as a Bearer token on
`GET /api/schedules`. For example, with the server running on port 8080,
this command prompts for the password without putting it in shell history.

```bash
token=$(curl -fsS -u suscine -X POST http://127.0.0.1:8080/api/token |
  uv run python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
curl -fsS -H "Authorization: Bearer $token" http://127.0.0.1:8080/api/schedules
unset token
```

Tokens expire after 30 minutes or when the process restarts. JWTs protect
the API endpoint. The schedules themselves are public. The viewer has a
fixed list of public fields so future private data stays out of the browser.
Keep this HTTP demo on loopback.

Pydantic checks each Cinépolis export and the combined response. The newest
observation wins per cinema ID, movie slug and day. The feed returns a list
of schedules with a `chain` field and ordered `[time, format, language]` rows.
A Cinépolis `url` with a slug fragment identifies a movie across venues.
Repeated times and null formats are preserved. Missing or invalid credentials
return HTTP 401. Unreadable or invalid exports return HTTP 503.

Each refresh logs its HTTP outcome, schedule and screening counts, and the
latest confirmed observation across the feed in UTC. A successful read
can return older data. Look for the separate `collection=ok`, `partial` or
`failed` summary in the browser command's terminal to check collection health.
A skipped movie keeps its previous confirmed observation.

The local viewer checks for updates every 15 seconds. The cloud viewer
checks every five minutes per visible tab. Both pause polling in hidden tabs,
refresh when the tab becomes visible and retry failed reads after 15
seconds while visible. These checks read saved listings and never start a
collection cycle.
Replace a Cinépolis export at the same path to refresh its schedules. The selected movie shows its last confirmation
time in Santiago. A failed read leaves the last view visible with a warning.
An unchanged public feed returns HTTP 304 with no response body. The server
binds only to 127.0.0.1 and makes no requests to Cinemark.

### Movie posters and email preview

Cinépolis captures include available poster URLs from the matching movie
cards under **Horarios**. For an older export, run `suscine cinepolis`
again with a date the site still offers and serve the new file.
Only Chilean movie poster paths on `pimcore-content.cinepolis.com` are accepted.

For older Cinemark schedules, use `uv run suscine --picker --output data/picker.json`
to refresh the optional catalog beside the SQLite database. The viewer uses
the movie URL to match posters. Both previews load available poster links
directly in the browser and fall back to generated artwork offline or on error.

The live viewer requires a valid email address. Only the standalone HTML
preview keeps simulated alerts in the current tab.

## Build a standalone preview

Build a standalone page using any saved browser exports. For example,

```bash
uv run python preview/build.py screenings-test-8.json duna-test.json ebenezer-test.json gran-avenida-test.json screenings-2026-12-23.json
open data/preview.html
```

Use your own filenames on a fresh checkout. The newest observation wins per
movie, cinema and day. The page embeds local schedule data and works offline.
Search for a movie and open its portrait card. Choose one date, a range of
2–14 days including both endpoints, or any date. Pick one or more cinemas or
leave Todos selected. Language and format preferences apply to the schedule
preview and the simulated watch. Open Horarios guardados for saved times
and confirmation dates. A missing capture stays unverified.

Create an alert even for a future date without a saved schedule. In Mis
alertas, edit or remove it. Reloading the tab clears the simulation.
No email, background collection or persistent subscription is involved.

## Notebook

```bash
uv sync --locked --group notebook
```

Open [the walkthrough](../notebooks/cinemark.ipynb), choose `.venv/bin/python`
and run offline. The chart uses local exports and the simulated change runs
without any captures. The optional HTTPX cells expose decoded page bodies in
memory when enabled. Clear displayed previews before saving or sharing.

See [legal and commercial context](../LEGAL.md) before using the data beyond this
educational project.

## Tests

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

With Google Chrome installed, run `uv run pytest -q tests/*chrome.py`
for all browser regressions, including the viewer, both collectors and
traffic limits. See [Reproduce CI](releases.md#reproduce-ci) for the
container checks.

## Firestore storage

SQLite is the default. The Docker image includes Firestore support.
For a local checkout use `uv run --extra firestore suscine`. Run
`scripts/test-firestore.sh` for a disposable test with a simulated
Cinépolis update, a real local HTTP viewer and a delivery preview.

With a separate emulator already running on loopback, try the following.
Replace the port with your emulator's port.

```bash
export FIRESTORE_EMULATOR_HOST=127.0.0.1:8081
uv run --extra firestore suscine worker --firestore-project demo-suscine --plan
uv run --extra firestore suscine serve --firestore-project demo-suscine
```

Use the same `--firestore-project` for `store`, `serve`, `worker` and `notify`.
It cannot be combined with `--db`. Firestore workers accept `--plan`, `--once`
or `--resume CHAIN`. Only SQLite supports the continuous loop.
An empty database needs a baseline from validated captures via `store`.
The cinema list comes from saved schedules. SQLite data is never copied
automatically.

Only `demo-suscine` accepts the emulator variable. Other project IDs select
the real default database using Application Default Credentials and can
incur charges. Keep the emulator variable unset for a cloud runtime.
There is no automatic fallback to SQLite.

## Compare browser exports offline

```bash
uv run suscine diff before.json
uv run suscine diff before.json after.json
```

The first command previews a baseline. The second prints new future screenings
for matching movie URLs at the same cinema and date. Future means after the
later capture time, so historical runs replay consistently. A confirmed empty
schedule counts as a baseline. The output lists newly baselined, compared and
skipped movies. Keep the last confirmed result per movie across failed runs.

The command is stateless. Replaying a changed pair prints the same event IDs.
Passing identical snapshots produces zero events. Earlier browser exports
without card counts rely on their original observed status. Use fresh exports
for notification baselines because older parsers could miss grouped times.

## Save confirmed schedules locally

Replay saved Cinemark and Cinépolis browser exports through the application. The default database
is `data/suscine.db`. Each line of output summarizes one capture.

```bash
uv run suscine store screenings-test-8.json cinepolis.json
uv run python preview/build.py --db data/suscine.db
open data/preview.html
```

Use your own filenames, or collect and save in one command with a date
offered by the cinema. Cinemark defaults to today in Santiago. Cinépolis
defaults to the earliest available day starting today.

```bash
uv run suscine --browser --cinema "Cinemark Gran Avenida" --limit 4 --db data/suscine.db
uv run suscine cinepolis --cinema "La Reina" --db data/suscine.db
```

The first confirmed observation per movie, cinema and date establishes a
baseline. A newer confirmed result replaces it. An explicit empty schedule
counts. Unknown movies, missing cards, retries and older captures preserve
the last confirmed state. Captures commit independently in time order.
SQLite saves the baseline and new pending events in one transaction.
A previously recorded event ID cannot trigger again for the same screening.

Rebuild the HTML after each run to see the last confirmed schedules, which
may be older than the last attempt. The preview reads SQLite in read-only
mode and embeds the results into a static file. Alerts still live in the tab.
No server is needed locally. For a later deployment, one HTTP service can
serve both the interface and API while a separate scheduled job checks
cinemas. Both would need a shared durable store.

## Contributing

Use [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/) for new commits and PR titles. See the [repository workflow](../AGENTS.md) for examples, local checks and owner review.

### Database maintenance

Run a preview periodically, for example once a month. Use the database
that your viewer and worker share. The default Python location is
`data/suscine.db`. For Compose use `--db data/compose/suscine.db`.

```bash
uv run suscine cleanup --db data/compose/suscine.db
```

The preview opens existing files read-only and prints counts. Before applying
changes, stop the worker and viewer, back up both SQLite files together in
a private location and check the preview. Repeat the command with `--apply`
only when you intend to permanently remove those records.

- Keep the previous 30 calendar days in Santiago, today and future dates.
  Set `--keep-days` to 1–3650 to change the history window. Records on
  the cutoff date stay.
- Remove older schedules, events and dated alerts whose last day is
  before the cutoff. Expired unconfirmed alerts are eligible immediately
  after the 24-hour confirmation window. Confirmed any-date alerts stay.
- Keep the cinema names needed for **Todos**. Keep delivery records that
  still provide a private link to a live alert. Once the alert is canceled,
  a later cleanup can remove those old receipts.

SQLite reuses freed pages. The database file may stay the same size.
Cleanup runs only on request. It does not send email or contact cinemas.
