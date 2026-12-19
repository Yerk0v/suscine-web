# Local operations and deployment checklist

## Check the viewer

`suscine serve` binds to 127.0.0.1 by default. An explicit `--port` takes
precedence over `PORT`, which defaults to 8000. The Compose viewer listens
inside the container on 8080 and publishes only on the host loopback address.
For Compose, check both endpoints without starting another worker.

```bash
curl --fail http://127.0.0.1:8080/healthz
curl --fail http://127.0.0.1:8080/readyz
```

- `/healthz` responds when the HTTP process is alive.
- `/readyz` checks that existing schedule and subscription stores are readable
  and any configured exports can load. It accepts an empty data directory
  before the first capture. HTTP 503 means to check file paths, permissions,
  database schema or export format. Compose uses this endpoint.
- Neither endpoint checks writes, schedule freshness, SMTP or cinema access.
  Check the worker logs separately for failed checks and pending delivery.

HTTP logs include status codes and aggregate schedule counts. Keep logs
private. If debugging, omit request bodies, addresses, authorization headers,
management tokens and full request targets.

## Check the private Cloud Run viewer

With an authorized Google Cloud CLI account, start a temporary local proxy.

```bash
gcloud run services proxy scin-prod-web --project=suscine-side-project --region=southamerica-west1 --port=8085
```

Open [the viewer](http://127.0.0.1:8085/) or check
[readiness](http://127.0.0.1:8085/readyz) in another tab. The proxy uses
your signed-in account. Stop it with Ctrl+C after testing.

The v0.4.0 trial returned HTTP 404 for `/healthz` through the Cloud Run URL.
Use `/readyz` for the deployed service. It reads the Firestore catalog
revision and accepts an empty database. An empty catalog shows
“Aún no hay funciones guardadas.” The endpoint does not test worker access.

## Before any external rollout

1. Keep the viewer local until the target supports persistent state. A
   container's own filesystem cannot be the shared store for separate
   viewer and worker instances. Test restoration with copies of both SQLite
   stores together. Protect backups like the original data.
2. Check the last successful capture time for each chain. Confirm that
   running a second delivery pass sends no duplicates. Keep a single worker
   against a local database and verify its plan before enabling delivery.
3. Inject secrets at runtime. Exclude `.env`, local data, logs and backups
   from the build context. Rotate credentials after any exposure. The public
   catalog is intentionally readable. Set a strong `SUSCINE_PASSWORD` in the
   server process environment only when enabling the separate JWT API.
   Tokens currently belong to one process and expire on restart.
4. Verify HTTPS, trusted links in both email types, cancellation, abuse
   protection, durable delivery claims and restricted access to diagnostics.
   The standard-library local server still needs a production serving plan.
5. Review provider permissions, establish request and cost limits and test
   a small rollout. Stop the worker first during rollback. Preserve storage
   and avoid starting a second sender. Verify health and the pending
   delivery preview before resuming.

This checklist creates no cloud resources.
