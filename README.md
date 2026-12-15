# Suscine

Suscine reads public movie listings in Chile. Cinemark supports local schedule
storage and the viewer. The [Cinépolis Chile CLI](#cinépolis-chile-cli) is an
independent extraction experiment. Use Python 3.12 and uv.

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

Replace the example date with a day offered by the cinema. Omitting it uses
today in Santiago. The command opens a fresh Chrome session, selects one
cinema and reads all movies with visible showtimes for that day. JSON goes
to stdout or the output file. The collection summary goes to stderr.

The collector checks the selected cinema name, URL, schedule groups, active
date and movie timestamps. Parsed times must match the visible list in order,
including repeated midnight screenings. An unavailable day, empty listing or
failed check exits with an error before writing the export. A missing movie
does not establish that it has no showtimes.

Each movie has a Cinépolis slug and title. Screenings preserve the displayed
language and per-time badges such as `4DX + 3D`, `SJ`, `IMAX` or `VIP`.
An unmarked time has `format: null`. Seat availability is unknown. The
`cinepolis` source kind keeps this experimental export separate from the
Cinemark diff, store, API and viewer workflows.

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
See [IDEA.md](IDEA.md).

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

After saving a browser capture with `suscine store` or `--browser --db`, run

```bash
uv run --no-sync suscine serve
```

Open [Suscine on localhost](http://127.0.0.1:8000/). Use `--port 8080` to
choose another port or `--db PATH` to select a different SQLite file. Stop
the local server with Ctrl+C.

Each refresh logs its HTTP outcome, schedule and screening counts, and the
latest confirmed observation across the database in UTC. A successful read
can return older data. Look for the separate `collection=ok`, `partial` or
`failed` summary in the browser command's terminal to check collection health.
A skipped movie keeps its previous confirmed observation.

The page requests [the schedule feed](http://127.0.0.1:8000/api/schedules)
every 15 seconds. Each GET reads the latest confirmed schedules from SQLite
in read-only mode. Run the collector or import another export in a second
terminal to update that file. The selected movie shows its last confirmation
time in Santiago. A failed read leaves the last view visible with a warning.
Alerts are simulated in the current tab. This local development server
binds only to 127.0.0.1 and makes no requests to Cinemark.

### Movie posters and email preview

Browser captures can include a poster URL from the matching movie card.
For older schedules, use `uv run suscine --picker --output data/picker.json`
to refresh the optional catalog beside the SQLite database. The viewer uses
the movie URL to match posters. Both previews load available poster links
directly in the browser and fall back to generated artwork offline or on error.

The optional email field uses browser validation. Its value lives with the
simulated alert in the current tab and disappears on reload.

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

Open [the walkthrough](notebooks/cinemark.ipynb), choose `.venv/bin/python`
and run offline. The chart uses local exports and the simulated change runs
without any captures. The optional HTTPX cells expose decoded page bodies in
memory when enabled. Clear displayed previews before saving or sharing.

See [legal and commercial context](LEGAL.md) before using the data beyond this
educational project.

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

With Google Chrome installed, run `uv run pytest -q tests/viewer_chrome.py`
for the frontend regression tests. Playwright supplies a local test feed and
advances the browser clock to exercise refresh and recovery without a database
or a running server.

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

Replay saved browser exports through the application. The default database
is `data/suscine.db`. Each line of output summarizes one capture.

```bash
uv run suscine store screenings-test-8.json duna-test.json ebenezer-test.json gran-avenida-test.json
uv run python preview/build.py --db data/suscine.db
open data/preview.html
```

Use your own filenames, or collect and save in one command with a date
offered by the cinema. Omitting the date selects today in Santiago.

```bash
uv run suscine --browser --cinema "Cinemark Gran Avenida" --limit 4 --db data/suscine.db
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

Use [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/) for new commits and PR titles. See the [repository workflow](AGENTS.md) for examples, local checks and owner review.
