# Suscine

Find a movie at Cinemark or Cinépolis in Chile and get an email when a new
showtime matches your plans. Pick the cinemas, dates, language and format
you want. No account required.

Suscine runs locally. You decide when to check schedules and send alerts.

[Architecture and cloud plan](docs/architecture.md) · [Branches and releases](docs/releases.md) · [Changelog](CHANGELOG.md)

![Suscine’s desktop catalog with movie search, chain filters and four illustrated demo posters](docs/images/catalog.jpg)

## Try the demo

With Python 3.12 and [uv](https://docs.astral.sh/uv/) installed, run these
commands from the project folder.

```bash
uv sync --locked --inexact
uv run python preview/large_demo.py
```

Open [the demo](http://127.0.0.1:8081/). It uses fictional listings for 36
cinemas and sends no email. You can try it without Gmail credentials or Chrome.

1. Choose **Cinépolis**, search for **Horizonte** and open the movie.
2. Choose **Rango** for 2–14 days, **Un día** for one day or **Cualquiera** for any date.
3. Under **Cines**, select one or more locations and press **Listo**.
   Choose a language and format, or leave both open.
4. Enter `demo@example.com` and select **Crear alerta**.
5. Open **Mis alertas** to edit or cancel. Each alert covers one chain.

<p align="center">
  <img src="docs/images/preferences.jpg" width="42%" alt="Mobile alert form with two cinemas, a date range, subtitles and 3D selected">
  <img src="docs/images/alerts.jpg" width="42%" alt="Saved Horizonte alert with controls to edit, cancel or copy its private link">
</p>

Press Ctrl+C to stop the demo. Each run starts with a fresh database.

## Run locally with Docker Compose

Docker Desktop can run the viewer and hourly worker together. From the
repository root, build the image, start both services and load real listings.

```bash
docker compose build web
docker compose up -d
docker compose run --rm worker discover
docker compose run --rm worker cinepolis --cinema "La Reina" --db data/suscine.db
```

Open [Suscine](http://127.0.0.1:8080/). The directory lists cinemas from
both chains. Select individual venues to start tracking them. **Todos**
covers the chain's venues with saved schedules.

For real email, configure Gmail in `.env` and copy `compose.email.yaml` to
`compose.override.yaml` **before** creating alerts. Run `docker compose up -d`
again. This enables confirmations and real delivery for confirmed alerts.

See the [Compose guide](docs/reference.md#docker-compose) for adding
Cinemark, checking logs, restarting and stopping. The commands below
describe the separate Python setup.

## Use real showtimes

Install Google Chrome, then collect the first available schedule for one cinema.
This example saves the schedule in `data/suscine.db` and starts the viewer.

```bash
uv run suscine cinepolis --cinema "La Reina" --db data/suscine.db
uv run suscine serve --port 8080
```

Open [your local catalog](http://127.0.0.1:8080/). To add another cinema,
run a [Cinemark](docs/reference.md#collect-a-cinemark-schedule-for-one-date)
or [Cinépolis](docs/reference.md#cinépolis-chile-cli) collection command
in a second terminal with the same database. The local viewer refreshes every
15 seconds and the cloud viewer every five minutes. Both pause in hidden tabs.

## Send email alerts

Email is off by default. Follow the [Gmail setup guide](docs/reference.md#optional-gmail-delivery)
to enable it, then create a new alert and confirm it on the same computer.
Keep your management link private. Anyone with it can edit or cancel that alert.

The first check for a movie, cinema and date saves a starting schedule.
Run the collection command again later for the same date to detect new
showtimes. Each check sends at most one email per alert, even if 21 new
showtimes match. Preview how many emails would go out before sending them.

```bash
uv run suscine notify --port 8080
uv run suscine notify --port 8080 --send
```

## Check automatically

[See how the worker shares checks across alerts](docs/architecture.md#what-happens-while-the-worker-sleeps)
and when a new alert starts being checked.

After confirming an alert, open a second terminal in the project folder.
Use the same database and port as the viewer.

```bash
uv run suscine worker --plan              # list checks without opening Chrome
uv run suscine worker --once              # collect once and count matches
uv run suscine worker --port 8080 --send  # check now, then hourly, and email matches
```

Leave the worker running while you want alerts. Press Ctrl+C to stop.
Use `worker --plan` to check each chain’s status. The [worker guide](docs/reference.md#local-worker)
explains date coverage, request limits and how to resume a suspended chain.

To run Cinépolis without opening windows on your desktop, use the
[Docker worker](docs/reference.md#docker-worker). It runs Chromium on a
virtual Linux display and can share the local viewer’s SQLite files.

## Review stored data

Run `uv run suscine cleanup` to preview expired records without changing
them. See [database maintenance](docs/reference.md#database-maintenance)
for the retention rules and the Compose database path.

## Learn more

- [Command reference](docs/reference.md) covers SQLite, the local API, offline previews and tests.
- [Terraform setup](infra/README.md) covers state, service accounts, GitHub federation, Artifact Registry and local tests.
- [Operations](docs/operations.md) covers health checks and the deployment checklist.
- [Project notes](IDEA.md) explain how Suscine detects new showtimes.
- [Legal context](LEGAL.md) covers this educational project's use of cinema data.
- [Contributor workflow](AGENTS.md) covers branches, Conventional Commits and pull requests.
